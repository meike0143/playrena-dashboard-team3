PlayRena BI dashboard

Architecture
- data-loader reads source files from the read-only /data mount, transforms them, and loads PostgreSQL tables.
- FastAPI reads the PostgreSQL tables; the SvelteKit server loads dashboard data from the API.
- Historical daily weather for the Roosendaal area is retrieved from Open-Meteo during ingestion, up to the current date. Future booking dates remain visible without weather observations.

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

The loader replaces its staging, curated, weather, and quality tables in one PostgreSQL transaction.
Re-run step 3 after updating the source files to refresh the dashboard.