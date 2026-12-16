PlayRena BI dashboard

Architecture
- data-loader reads source files from the read-only /data mount, transforms them, and loads PostgreSQL tables.
- FastAPI reads the PostgreSQL tables; the SvelteKit server loads dashboard data from the API.
- Historical daily weather for the Roosendaal area is retrieved from Open-Meteo during ingestion, up to the current date. Future booking dates remain visible without weather observations.
- OpenHolidays provides Dutch public holidays and school vacations. The ETL stores all regions, and the dashboard includes school vacations from every Dutch region.
- The dashboard displays customer and business booking revenue alongside the unchanged period total, plus year-to-date revenue progress toward the annual goal.
- Weather and booking demand are compared visually by average bookings on wet and drier days. This is descriptive and does not establish causation.
- Occupancy is shown as a weekday-by-hour heatmap based on activity date, start/end times, and participants, against a 27-player capacity.

Run the ETL and dashboard
1. Configure POSTGRES_DB, POSTGRES_USER, and POSTGRES_PASSWORD in the local .env file. Use single quotes around a password containing `$` so Compose reads it literally. Keep the .env file private; rotate credentials if they appear in logs.
2. Set AUTH_COOKIE_SECURE=false for local HTTP development; set it to true when serving the dashboard over HTTPS.
3. Load or refresh all source data:
   docker compose --profile ingestion run --rm data-loader
4. Start the dashboard services:
   docker compose up -d
5. Create the owner and manager accounts separately:
   docker compose exec api python -m app.manage_users create
   Run this command once per account; it prompts for the username and password without echoing the password.
6. Open http://localhost:5173 and sign in.

The loader replaces its staging, curated booking and occupancy, weather, holiday, and quality tables in one PostgreSQL transaction.
Re-run step 3 after updating the source files to refresh the dashboard.

The holiday data comes from the [OpenHolidays API](https://www.openholidaysapi.org/) (public holidays and school vacations, available from 2020 onward). The dashboard marks local holiday/vacation dates on the daily booking chart and compares average bookings on those dates with other days that have weather observations. The comparison is descriptive, not causal.