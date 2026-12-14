import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import pandas as pd
from sqlalchemy import Date, Float, Integer, URL, create_engine, text


DATA_DIR = Path("/data")
BOOKING_FILE = DATA_DIR / "activity_series_per_date_PlayRena_synthetic_Names_imputed.xlsx"
GOOGLE_ADS_FILE = DATA_DIR / "Campaign_Performance_Playrena_20261120.csv"
META_ADS_FILE = DATA_DIR / "Naamloos-rapport-Okt-25-2023-tot-Nov-25-2026.csv"
BOOKING_SHEET = "Alle reserveringen"
WEATHER_URL = "https://archive-api.open-meteo.com/v1/archive"


def normalize_name(value):
    value = unicodedata.normalize("NFKD", str(value))
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def find_column(columns, aliases):
    normalized = {column: normalize_name(column) for column in columns}
    for alias in aliases:
        target = normalize_name(alias)
        for column, name in normalized.items():
            if name == target:
                return column
    for alias in aliases:
        target = normalize_name(alias)
        for column, name in normalized.items():
            if target and target in name:
                return column
    return None


def classify_booking_type(activity):
    if pd.isna(activity):
        return "Unknown"
    activity = str(activity).strip()
    if not activity or activity.casefold() == "unspecified":
        return "Unknown"
    if "bedrijfsuitje" in activity.casefold():
        return "Business"
    return "Customer"


def classify_booking_method(created_by):
    if pd.isna(created_by):
        return "Unknown"
    created_by = str(created_by).strip().casefold()
    if created_by == "gast":
        return "Booked ahead"
    if created_by == "werknemer":
        return "Walk-in"
    return "Unknown"


def numeric_series(series):
    values = series.astype("string").str.strip()
    values = values.str.replace(r"[€$£\s]", "", regex=True)
    values = values.str.replace(r"\.(?=\d{3}(?:\D|$))", "", regex=True)
    values = values.str.replace(",", ".", regex=False)
    return pd.to_numeric(values, errors="coerce")


def load_bookings():
    if not BOOKING_FILE.is_file():
        raise FileNotFoundError(f"Booking workbook not found: {BOOKING_FILE.name}")

    workbook = pd.ExcelFile(BOOKING_FILE)
    if BOOKING_SHEET not in workbook.sheet_names:
        raise ValueError(
            f"Sheet '{BOOKING_SHEET}' not found in {BOOKING_FILE.name}. "
            f"Available sheets: {workbook.sheet_names}"
        )
    source = pd.read_excel(workbook, sheet_name=BOOKING_SHEET)
    source.columns = [str(column).strip() for column in source.columns]
    raw_source = source.copy()
    original_rows = len(source)
    duplicate_rows = int(source.duplicated().sum())
    source = source.drop_duplicates().copy()

    date_column = find_column(
        source.columns,
        ["date", "datum", "reserveringsdatum", "booking date", "reservation date", "startdatum"],
    )
    if date_column is None:
        raise ValueError(
            f"No booking date column found in '{BOOKING_SHEET}'. "
            f"Available columns: {list(source.columns)}"
        )
    source["_date"] = pd.to_datetime(source[date_column], errors="coerce", dayfirst=True).dt.date
    invalid_dates = int(source["_date"].isna().sum())
    source = source[source["_date"].notna()].copy()

    activity_column = find_column(
        source.columns,
        ["activity", "activiteit", "product", "game", "experience", "simulator"],
    )
    created_by_column = find_column(source.columns, ["aangemaakt door", "created by"])
    revenue_column = find_column(
        source.columns,
        ["revenue", "omzet", "bedrag", "prijs", "totaalbedrag", "total price", "amount"],
    )
    people_column = find_column(
        source.columns,
        ["participants", "people", "persons", "aantal personen", "aantal deelnemers", "guests", "totaal"],
    )
    booking_id_column = find_column(
        source.columns,
        ["booking id", "reservation id", "reserveringsnummer", "boekingsnummer", "booking number"],
    )
    source["_booking_method"] = (
        source[created_by_column].map(classify_booking_method) if created_by_column else "Unknown"
    )

    if activity_column:
        if booking_id_column:
            booking_keys = source[booking_id_column].astype("string")
            booking_keys = booking_keys.where(
                booking_keys.notna(),
                "source-row-" + source.index.astype(str),
            )
            unique_bookings = ~pd.DataFrame(
                {
                    "date": source["_date"],
                    "activity": source[activity_column],
                    "booking_id": booking_keys,
                }
            ).duplicated()
        else:
            unique_bookings = pd.Series(True, index=source.index)
        facts = pd.DataFrame(
            {
                "booking_date": source["_date"],
                "activity": source[activity_column].fillna("Unspecified").astype(str).str.strip(),
                "booking_count": unique_bookings.astype(int).values,
                "booking_method": source["_booking_method"],
            }
        )
        if revenue_column:
            facts["revenue_eur"] = numeric_series(source[revenue_column]).values
        else:
            facts["revenue_eur"] = None
        if people_column:
            facts["participants"] = numeric_series(source[people_column]).values
        else:
            facts["participants"] = None
    else:
        excluded = {date_column, revenue_column, people_column, booking_id_column, "_booking_method"}
        numeric_columns = [
            column
            for column in source.columns
            if column not in excluded
            and column != "_date"
            and numeric_series(source[column]).notna().mean() >= 0.8
        ]
        if numeric_columns and not revenue_column and not people_column:
            wide = source[["_date"] + numeric_columns].melt(
                id_vars=["_date", "_booking_method"], var_name="activity", value_name="booking_count"
            )
            wide["booking_count"] = numeric_series(wide["booking_count"]).fillna(0)
            wide = wide[wide["booking_count"] > 0]
            facts = wide.rename(columns={"_date": "booking_date", "_booking_method": "booking_method"})
            facts["revenue_eur"] = None
            facts["participants"] = None
        else:
            facts = pd.DataFrame(
                {
                    "booking_date": source["_date"],
                    "activity": "All bookings",
                    "booking_count": 1,
                    "revenue_eur": numeric_series(source[revenue_column]).values
                    if revenue_column
                    else None,
                    "participants": numeric_series(source[people_column]).values
                    if people_column
                    else None,
                    "booking_method": source["_booking_method"],
                }
            )

    facts["activity"] = facts["activity"].replace("", "Unspecified")
    if activity_column:
        facts["booking_type"] = facts["activity"].map(classify_booking_type)
    else:
        facts["booking_type"] = "Unknown"
    facts["booking_count"] = pd.to_numeric(facts["booking_count"], errors="coerce").fillna(0)
    facts["participants"] = pd.to_numeric(facts["participants"], errors="coerce")
    facts["revenue_eur"] = pd.to_numeric(facts["revenue_eur"], errors="coerce")
    facts = facts[facts["booking_count"] > 0].copy()
    facts = (
        facts.groupby(
            ["booking_date", "activity", "booking_type", "booking_method"],
            as_index=False,
        )
        .agg(
            booking_count=("booking_count", "sum"),
            participants=("participants", lambda values: values.sum(min_count=1)),
            revenue_eur=("revenue_eur", "sum"),
            revenue_rows=("revenue_eur", "count"),
        )
    )
    facts["revenue_eur"] = facts["revenue_eur"].where(facts["revenue_rows"] > 0)
    facts = facts.drop(columns=["revenue_rows"])

    quality = [
        {
            "source": BOOKING_FILE.name,
            "metric": "source_rows",
            "value": original_rows,
            "details": "Rows read from the selected worksheet",
        },
        {
            "source": BOOKING_FILE.name,
            "metric": "exact_duplicate_rows_removed",
            "value": duplicate_rows,
            "details": "Exact duplicate source rows removed",
        },
        {
            "source": BOOKING_FILE.name,
            "metric": "invalid_date_rows_removed",
            "value": invalid_dates,
            "details": f"Rows with an unreadable date in '{date_column}'",
        },
        {
            "source": BOOKING_FILE.name,
            "metric": "rows_without_revenue",
            "value": int(facts["revenue_eur"].isna().sum()),
            "details": "Revenue is not estimated where no source amount is present",
        },
        {
            "source": BOOKING_FILE.name,
            "metric": "revenue_outliers_flagged",
            "value": int(outlier_mask(facts["revenue_eur"]).sum()),
            "details": "IQR flags over daily activity aggregates; values are not removed",
        },
        {
            "source": BOOKING_FILE.name,
            "metric": "activity_field_used",
            "value": 1 if activity_column else 0,
            "details": f"Mapped field: {activity_column}" if activity_column else "No activity field found; labeled records All bookings",
        },
        {
            "source": BOOKING_FILE.name,
            "metric": "revenue_field_used",
            "value": 1 if revenue_column else 0,
            "details": f"Mapped field: {revenue_column}" if revenue_column else "No revenue field found; revenue remains unavailable",
        },
    ]
    quality.extend(profile_source(raw_source, BOOKING_FILE.name))
    return facts, quality, raw_source


def profile_source(frame, source_name):
    profile = []
    for column in frame.columns:
        missing = int(frame[column].isna().sum())
        profile.append(
            {
                "source": source_name,
                "metric": f"column_profile:{column}",
                "value": missing,
                "details": (
                    f"type={frame[column].dtype}; missing={missing}/{len(frame)}; "
                    f"distinct={frame[column].nunique(dropna=True)}"
                ),
            }
        )
    return profile


def outlier_mask(series):
    values = series.dropna()
    if len(values) < 4:
        return pd.Series(False, index=series.index)
    q1 = values.quantile(0.25)
    q3 = values.quantile(0.75)
    spread = q3 - q1
    return series.notna() & ((series < q1 - 1.5 * spread) | (series > q3 + 1.5 * spread))


def load_google_ads():
    if not GOOGLE_ADS_FILE.is_file():
        raise FileNotFoundError(f"Google Ads export not found: {GOOGLE_ADS_FILE.name}")
    source = pd.read_csv(
        GOOGLE_ADS_FILE,
        sep="\t",
        skiprows=2,
        dtype="string",
        encoding="utf-16",
    )
    raw_source = source.copy()
    date_column = find_column(source.columns, ["dag", "date"])
    spend_column = find_column(source.columns, ["kosten", "cost", "spend"])
    if date_column is None or spend_column is None:
        raise ValueError(f"Unexpected Google Ads columns: {list(source.columns)}")
    currency_column = find_column(source.columns, ["valutacode", "currency"])
    if currency_column:
        currencies = source[currency_column].dropna().str.strip().str.upper().unique()
        unsupported = [currency for currency in currencies if currency != "EUR"]
        if unsupported:
            raise ValueError(f"Google Ads export contains unsupported currencies: {unsupported}")

    parsed_dates = pd.to_datetime(source[date_column], errors="coerce", dayfirst=True).dt.date
    result = pd.DataFrame(
        {
            "platform": "Google Ads",
            "period_start": parsed_dates,
            "period_end": parsed_dates,
            "placement": source[find_column(source.columns, ["advertentiegroep", "ad group", "campagne"])].fillna("Unspecified")
            if find_column(source.columns, ["advertentiegroep", "ad group", "campagne"])
            else "Unspecified",
            "spend_eur": numeric_series(source[spend_column]),
            "impressions": numeric_series(source[find_column(source.columns, ["vertoningen", "impressions"])])
            if find_column(source.columns, ["vertoningen", "impressions"])
            else 0,
            "clicks": numeric_series(source[find_column(source.columns, ["aantal klikken", "clicks"])])
            if find_column(source.columns, ["aantal klikken", "clicks"])
            else 0,
            "leads": None,
            "reported_conversions": numeric_series(source[find_column(source.columns, ["conversies", "conversions"])])
            if find_column(source.columns, ["conversies", "conversions"])
            else None,
            "reported_conversion_value_eur": None,
        }
    )
    result = result[result["period_start"].notna()]
    quality = [
        {
            "source": GOOGLE_ADS_FILE.name,
            "metric": "invalid_date_rows_removed",
            "value": int(parsed_dates.isna().sum()),
            "details": f"Rows without a valid date in '{date_column}' excluded from curated ad data",
        },
        {
            "source": GOOGLE_ADS_FILE.name,
            "metric": "spend_outliers_flagged",
            "value": int(outlier_mask(result["spend_eur"]).sum()),
            "details": "IQR flags are reported only; values are not removed",
        },
    ]
    return result, raw_source, quality


def load_meta_ads():
    if not META_ADS_FILE.is_file():
        raise FileNotFoundError(f"Meta Ads export not found: {META_ADS_FILE.name}")
    source = pd.read_csv(META_ADS_FILE, dtype="string")
    raw_source = source.copy()
    start_column = find_column(source.columns, ["start rapportage", "reporting start"])
    end_column = find_column(source.columns, ["einde rapportage", "reporting end"])
    spend_column = find_column(source.columns, ["besteed bedrag eur", "amount spent", "spend"])
    if start_column is None or end_column is None or spend_column is None:
        raise ValueError(f"Unexpected Meta Ads columns: {list(source.columns)}")

    def metric(aliases):
        column = find_column(source.columns, aliases)
        return numeric_series(source[column]) if column else None

    parsed_start = pd.to_datetime(source[start_column], errors="coerce").dt.date
    parsed_end = pd.to_datetime(source[end_column], errors="coerce").dt.date
    result = pd.DataFrame(
        {
            "platform": source[find_column(source.columns, ["platform"])].fillna("Meta Ads")
            if find_column(source.columns, ["platform"])
            else "Meta Ads",
            "period_start": parsed_start,
            "period_end": parsed_end,
            "placement": source[find_column(source.columns, ["plaatsing", "placement"])].fillna("Unspecified")
            if find_column(source.columns, ["plaatsing", "placement"])
            else "Unspecified",
            "spend_eur": numeric_series(source[spend_column]),
            "impressions": metric(["weergaven", "impressions"]),
            "clicks": metric(["klikken op links", "link clicks"]),
            "leads": metric(["leads"]),
            "reported_conversions": metric(["aankopen", "purchases"]),
            "reported_conversion_value_eur": metric(["conversiewaarde aankopen", "purchase conversion value"]),
        }
    )
    result = result[result["period_start"].notna() & result["period_end"].notna()]
    quality = [
        {
            "source": META_ADS_FILE.name,
            "metric": "invalid_period_rows_removed",
            "value": int((parsed_start.isna() | parsed_end.isna()).sum()),
            "details": "Rows without valid reporting-period start and end dates excluded from curated ad data",
        },
        {
            "source": META_ADS_FILE.name,
            "metric": "spend_outliers_flagged",
            "value": int(outlier_mask(result["spend_eur"]).sum()),
            "details": "IQR flags are reported only; values are not removed",
        },
    ]
    return result, raw_source, quality


def load_weather(start_date, end_date):
    end_date = min(end_date, datetime.now(timezone.utc).date())
    if start_date > end_date:
        return pd.DataFrame(
            {
                "weather_date": pd.Series(dtype="object"),
                "precipitation_mm": pd.Series(dtype="float64"),
                "mean_temperature_c": pd.Series(dtype="float64"),
                "weather_code": pd.Series(dtype="int64"),
            }
        )

    params = urlencode(
        {
            "latitude": 51.515,
            "longitude": 4.46,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "daily": "precipitation_sum,temperature_2m_mean,weather_code",
            "timezone": "Europe/Amsterdam",
        }
    )
    request_url = f"{WEATHER_URL}?{params}"
    try:
        with urlopen(request_url, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Weather API rejected {start_date} through {end_date} "
            f"(HTTP {exc.code}): {body}"
        ) from exc
    daily = payload.get("daily")
    if not daily or not daily.get("time"):
        raise ValueError("Weather service returned no daily observations")
    return pd.DataFrame(
        {
            "weather_date": pd.to_datetime(daily["time"]).date,
            "precipitation_mm": daily["precipitation_sum"],
            "mean_temperature_c": daily["temperature_2m_mean"],
            "weather_code": daily["weather_code"],
        }
    )


def main():
    bookings, quality, raw_bookings = load_bookings()
    if bookings.empty:
        raise ValueError(f"No valid booking rows found in '{BOOKING_SHEET}'")

    google_ads, raw_google_ads, google_quality = load_google_ads()
    meta_ads, raw_meta_ads, meta_quality = load_meta_ads()
    ads = pd.concat([google_ads, meta_ads], ignore_index=True)
    quality.extend(profile_source(raw_google_ads, GOOGLE_ADS_FILE.name))
    quality.extend(profile_source(raw_meta_ads, META_ADS_FILE.name))
    quality.extend(google_quality)
    quality.extend(meta_quality)

    min_date = min(bookings["booking_date"])
    max_date = max(bookings["booking_date"])
    weather_end = min(max_date, datetime.now(timezone.utc).date())
    weather = load_weather(min_date, weather_end)

    quality.extend(
        [
            {
                "source": GOOGLE_ADS_FILE.name,
                "metric": "source_rows_loaded",
                "value": len(google_ads),
                "details": "Daily Google Ads device/ad-group rows; conversions are platform-reported",
            },
            {
                "source": META_ADS_FILE.name,
                "metric": "source_rows_loaded",
                "value": len(meta_ads),
                "details": "Meta reporting-period and placement rows; conversions are platform-reported",
            },
            {
                "source": "Open-Meteo archive API",
                "metric": "weather_days_loaded",
                "value": len(weather),
                "details": f"Roosendaal area daily observations from {min_date} through {weather_end}",
            },
        ]
    )

    database_url = URL.create(
        "postgresql+psycopg",
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        host="database",
        port=5432,
        database=os.environ["POSTGRES_DB"],
    )
    engine = create_engine(database_url, pool_pre_ping=True)
    quality_frame = pd.DataFrame(quality)
    quality_frame["loaded_at_utc"] = datetime.now(timezone.utc).replace(tzinfo=None)

    with engine.begin() as connection:
        raw_bookings.to_sql("booking_raw", connection, if_exists="replace", index=False)
        raw_google_ads.to_sql("google_ads_raw", connection, if_exists="replace", index=False)
        raw_meta_ads.to_sql("meta_ads_raw", connection, if_exists="replace", index=False)
        bookings.to_sql("booking_facts", connection, if_exists="replace", index=False)
        ads.to_sql("ad_performance", connection, if_exists="replace", index=False)
        weather.to_sql(
            "weather_daily",
            connection,
            if_exists="replace",
            index=False,
            dtype={
                "weather_date": Date(),
                "precipitation_mm": Float(),
                "mean_temperature_c": Float(),
                "weather_code": Integer(),
            },
        )
        quality_frame.to_sql("etl_quality", connection, if_exists="replace", index=False)
        connection.execute(text("CREATE INDEX IF NOT EXISTS idx_booking_facts_date ON booking_facts (booking_date)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS idx_ad_performance_period ON ad_performance (period_start, period_end)"))

    print(
        "ETL complete: "
        f"{len(bookings)} booking/activity facts, {len(ads)} ad rows, "
        f"{len(weather)} weather days loaded to PostgreSQL."
    )
    print(f"Booking dates: {min_date} to {max_date}")
    print(quality_frame[["source", "metric", "value"]].to_string(index=False))
    engine.dispose()


if __name__ == "__main__":
    main()
