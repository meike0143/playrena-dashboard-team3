# 1. Import data into PostgreSQL (database)
docker compose --profile ingestion run --rm data-loader

# 2. Start the dashboard
docker compose up -d