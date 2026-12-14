from datetime import date, timedelta

from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.auth import (
    active_session_user,
    authenticate_user,
    create_session,
    ensure_session_table,
    ensure_user_table,
    revoke_session,
)
from app.database import engine


app = FastAPI(
    title="PlayRena BI API",
    description="Dashboard data served from the PostgreSQL ETL tables",
    version="1.0.0",
)

class LoginRequest(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=1024)


@app.on_event("startup")
def initialize_auth():
    ensure_user_table()
    ensure_session_table()


@app.get("/")
def root():
    return {"message": "PlayRena BI API", "dashboard": "/dashboard"}


@app.get("/health")
def health_check():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="PostgreSQL is unavailable") from exc
    return {"status": "healthy"}


def authenticated_user(authorization):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Sign in is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    username = active_session_user(authorization.removeprefix("Bearer ").strip())
    if not username:
        raise HTTPException(
            status_code=401,
            detail="Your session is invalid or expired. Sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return username


@app.post("/auth/login")
def login(credentials: LoginRequest):
    account = authenticate_user(credentials.username, credentials.password)
    if not account:
        raise HTTPException(status_code=401, detail="Username or password is incorrect.")
    return {
        "access_token": create_session(account["username"], account["auth_version"]),
        "token_type": "bearer",
        "expires_in": 8 * 60 * 60,
    }


@app.get("/auth/verify")
def verify_auth(authorization: str | None = Header(default=None)):
    return {"username": authenticated_user(authorization)}


@app.post("/auth/logout")
def logout(authorization: str | None = Header(default=None)):
    if authorization and authorization.startswith("Bearer "):
        revoke_session(authorization.removeprefix("Bearer ").strip())
    return {"status": "signed_out"}


@app.get("/dashboard")
def dashboard(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    authorization: str | None = Header(default=None),
):
    try:
        authenticated_user(authorization)
        with engine.connect() as connection:
            bounds = connection.execute(
                text("SELECT MIN(booking_date), MAX(booking_date) FROM booking_facts")
            ).one()
            data_min, data_max = bounds
            if data_min is None or data_max is None:
                raise HTTPException(status_code=503, detail="No booking data is loaded. Run the ingestion profile.")

            if start_date is None and end_date is None:
                start = max(data_min, data_max.replace(day=1))
                end = data_max
            else:
                end = end_date or data_max
                start = start_date or max(data_min, end - timedelta(days=29))
            if start > end:
                raise HTTPException(status_code=422, detail="start_date must be on or before end_date")

            summary = connection.execute(
                text(
                    """
                    SELECT
                        COALESCE(SUM(booking_count), 0) AS bookings,
                        SUM(participants) AS participants,
                        SUM(revenue_eur) AS revenue_eur,
                        COUNT(*) FILTER (WHERE revenue_eur IS NULL) AS facts_without_revenue,
                        COUNT(*) AS fact_rows
                    FROM booking_facts
                    WHERE booking_date BETWEEN :start AND :end
                    """
                ),
                {"start": start, "end": end},
            ).mappings().one()

            trend = connection.execute(
                text(
                    """
                    SELECT
                        COALESCE(w.weather_date, b.booking_date) AS booking_date,
                        COALESCE(b.bookings, 0) AS bookings,
                        b.revenue_eur,
                        b.participants,
                        w.precipitation_mm,
                        w.mean_temperature_c
                    FROM weather_daily w
                    FULL OUTER JOIN (
                        SELECT booking_date, SUM(booking_count) AS bookings,
                               SUM(revenue_eur) AS revenue_eur,
                               SUM(participants) AS participants
                        FROM booking_facts
                        WHERE booking_date BETWEEN :start AND :end
                        GROUP BY booking_date
                    ) b ON b.booking_date = w.weather_date
                    WHERE COALESCE(w.weather_date, b.booking_date) BETWEEN :start AND :end
                    ORDER BY COALESCE(w.weather_date, b.booking_date)
                    """
                ),
                {"start": start, "end": end},
            ).mappings().all()

            activity_mix = connection.execute(
                text(
                    """
                    SELECT activity, SUM(booking_count) AS bookings,
                           SUM(participants) AS participants, SUM(revenue_eur) AS revenue_eur
                    FROM booking_facts
                    WHERE booking_date BETWEEN :start AND :end
                    GROUP BY activity
                    ORDER BY revenue_eur DESC NULLS LAST, activity
                    """
                ),
                {"start": start, "end": end},
            ).mappings().all()

            booking_type_rows = connection.execute(
                text(
                    """
                    SELECT booking_type, SUM(booking_count) AS bookings
                    FROM booking_facts
                    WHERE booking_date BETWEEN :start AND :end
                    GROUP BY booking_type
                    """
                ),
                {"start": start, "end": end},
            ).mappings().all()
            booking_type_counts = {
                row["booking_type"]: int(row["bookings"] or 0)
                for row in booking_type_rows
            }

            booking_method_rows = connection.execute(
                text(
                    """
                    SELECT booking_method, SUM(booking_count) AS bookings
                    FROM booking_facts
                    WHERE booking_date BETWEEN :start AND :end
                    GROUP BY booking_method
                    """
                ),
                {"start": start, "end": end},
            ).mappings().all()
            booking_method_counts = {
                row["booking_method"]: int(row["bookings"] or 0)
                for row in booking_method_rows
            }

            holiday_rows = connection.execute(
                text(
                    """
                    SELECT holiday_date, holiday_name, holiday_type, region_codes, nationwide
                    FROM holiday_calendar
                    WHERE holiday_date BETWEEN :start AND :end
                    ORDER BY holiday_date, holiday_type, holiday_name
                    """
                ),
                {"start": start, "end": end},
            ).mappings().all()
            local_holidays = [
                row
                for row in holiday_rows
                if row["nationwide"]
                or "NL-ZU" in (row["region_codes"] or "").split(",")
                or "NL-NB" in (row["region_codes"] or "").split(",")
                or any(
                    code.startswith("NL-NB-")
                    for code in (row["region_codes"] or "").split(",")
                )
            ]
            local_holiday_dates = {row["holiday_date"] for row in local_holidays}
            holiday_bookings_by_date = {}
            for row in local_holidays:
                holiday_bookings_by_date.setdefault(row["holiday_date"], []).append(
                    {"name": row["holiday_name"], "type": row["holiday_type"]}
                )

            daily_booking_rows = connection.execute(
                text(
                    """
                    SELECT booking_date, SUM(booking_count) AS bookings
                    FROM booking_facts
                    WHERE booking_date BETWEEN :start AND :end
                    GROUP BY booking_date
                    """
                ),
                {"start": start, "end": end},
            ).mappings().all()
            daily_bookings = {
                row["booking_date"]: int(row["bookings"] or 0)
                for row in daily_booking_rows
            }
            observed_weather_dates = connection.execute(
                text(
                    """
                    SELECT weather_date
                    FROM weather_daily
                    WHERE weather_date BETWEEN :start AND :end
                    """
                ),
                {"start": start, "end": end},
            ).scalars().all()
            holiday_day_bookings = [
                daily_bookings.get(day, 0)
                for day in observed_weather_dates
                if day in local_holiday_dates
            ]
            other_day_bookings = [
                daily_bookings.get(day, 0)
                for day in observed_weather_dates
                if day not in local_holiday_dates
            ]

            ads = connection.execute(
                text(
                    """
                    SELECT
                        platform,
                        SUM(spend_eur) AS spend_eur,
                        SUM(impressions) AS impressions,
                        SUM(clicks) AS clicks,
                        SUM(leads) AS leads,
                        COUNT(*) FILTER (WHERE spend_eur IS NULL) AS rows_without_spend,
                        SUM(reported_conversions) AS reported_conversions,
                        SUM(reported_conversion_value_eur) AS reported_conversion_value_eur
                    FROM ad_performance
                    WHERE period_start <= :end AND period_end >= :start
                    GROUP BY platform
                    ORDER BY platform
                    """
                ),
                {"start": start, "end": end},
            ).mappings().all()

            quality = connection.execute(
                text(
                    """
                    SELECT source, metric, value, details, loaded_at_utc
                    FROM etl_quality
                    ORDER BY source, metric
                    """
                )
            ).mappings().all()

            revenue = summary["revenue_eur"]
            bookings = int(summary["bookings"] or 0)
            revenue_available = revenue is not None
            revenue_complete = int(summary["facts_without_revenue"] or 0) == 0
            observed_weather = [
                row for row in trend if row["precipitation_mm"] is not None and row["bookings"] is not None
            ]
            wet_days = [row for row in observed_weather if float(row["precipitation_mm"]) >= 1]
            dry_days = [row for row in observed_weather if float(row["precipitation_mm"]) < 1]

            return {
                "period": {"start": start.isoformat(), "end": end.isoformat()},
                "data_period": {"start": data_min.isoformat(), "end": data_max.isoformat()},
                "summary": {
                    "bookings": bookings,
                    "participants": int(summary["participants"]) if summary["participants"] is not None else None,
                    "revenue_eur": float(revenue) if revenue_available else None,
                    "average_revenue_per_booking_eur": float(revenue) / bookings
                    if revenue_available and revenue_complete and bookings
                    else None,
                    "revenue_complete": revenue_complete,
                    "facts_without_revenue": int(summary["facts_without_revenue"] or 0),
                    "fact_rows": int(summary["fact_rows"] or 0),
                },
                "booking_type_breakdown": [
                    {"type": booking_type, "bookings": booking_type_counts.get(booking_type, 0)}
                    for booking_type in ("Customer", "Business", "Unknown")
                ],
                "booking_method_breakdown": [
                    {"type": booking_method, "bookings": booking_method_counts.get(booking_method, 0)}
                    for booking_method in ("Booked ahead", "Walk-in", "Unknown")
                ],
                "holidays": [
                    {
                        "date": holiday_date.isoformat(),
                        "name": holiday["name"],
                        "type": holiday["type"],
                    }
                    for holiday_date, holiday_events in sorted(holiday_bookings_by_date.items())
                    for holiday in holiday_events
                ],
                "holiday_comparison": {
                    "holiday_days": len(holiday_day_bookings),
                    "holiday_average_bookings": sum(holiday_day_bookings) / len(holiday_day_bookings)
                    if holiday_day_bookings
                    else None,
                    "other_days": len(other_day_bookings),
                    "other_average_bookings": sum(other_day_bookings) / len(other_day_bookings)
                    if other_day_bookings
                    else None,
                    "note": "Descriptive comparison of days with loaded weather observations; not evidence of causation.",
                },
                "trend": [
                    {
                        "date": row["booking_date"].isoformat(),
                        "bookings": int(row["bookings"] or 0),
                        "revenue_eur": float(row["revenue_eur"]) if row["revenue_eur"] is not None else None,
                        "participants": int(row["participants"]) if row["participants"] is not None else None,
                        "precipitation_mm": float(row["precipitation_mm"])
                        if row["precipitation_mm"] is not None
                        else None,
                        "mean_temperature_c": float(row["mean_temperature_c"])
                        if row["mean_temperature_c"] is not None
                        else None,
                    }
                    for row in trend
                ],
                "weather_comparison": {
                    "threshold_mm": 1,
                    "wet_days": {
                        "days": len(wet_days),
                        "average_bookings": sum(int(row["bookings"] or 0) for row in wet_days) / len(wet_days)
                        if wet_days
                        else None,
                    },
                    "drier_days": {
                        "days": len(dry_days),
                        "average_bookings": sum(int(row["bookings"] or 0) for row in dry_days) / len(dry_days)
                        if dry_days
                        else None,
                    },
                    "note": "Descriptive comparison only; weather does not establish cause.",
                },
                "activity_mix": [
                    {
                        "activity": row["activity"],
                        "bookings": int(row["bookings"] or 0),
                        "participants": int(row["participants"]) if row["participants"] is not None else None,
                        "revenue_eur": float(row["revenue_eur"]) if row["revenue_eur"] is not None else None,
                    }
                    for row in activity_mix
                ],
                "advertising": [
                    {
                        "platform": row["platform"],
                        "spend_eur": float(row["spend_eur"]) if row["spend_eur"] is not None else None,
                        "spend_complete": int(row["rows_without_spend"] or 0) == 0,
                        "impressions": int(row["impressions"]) if row["impressions"] is not None else None,
                        "clicks": int(row["clicks"]) if row["clicks"] is not None else None,
                        "leads": int(row["leads"]) if row["leads"] is not None else None,
                        "reported_conversions": float(row["reported_conversions"])
                        if row["reported_conversions"] is not None
                        else None,
                        "reported_conversion_value_eur": float(row["reported_conversion_value_eur"])
                        if row["reported_conversion_value_eur"] is not None
                        else None,
                    }
                    for row in ads
                ],
                "data_quality": [
                    {
                        "source": row["source"],
                        "metric": row["metric"],
                        "value": int(row["value"]) if row["value"] is not None else None,
                        "details": row["details"],
                        "loaded_at_utc": row["loaded_at_utc"].isoformat()
                        if row["loaded_at_utc"] is not None
                        else None,
                    }
                    for row in quality
                ],
                "limitations": [
                    "Operating costs are not available; profit and cost KPIs are intentionally omitted.",
                    "Ad-platform conversions and conversion values are reported by the platforms and are not matched to bookings.",
                    "Capacity utilization is not calculated because booking duration and simultaneous occupancy are not confirmed in the source.",
                ],
            }
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail="Dashboard tables are not ready. Run the ingestion profile and check the loader output.",
        ) from exc
