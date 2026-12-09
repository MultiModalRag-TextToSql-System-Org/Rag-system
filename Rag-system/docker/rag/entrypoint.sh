#!/bin/bash
set -e

mkdir -p /app/assets/files \
         /app/assets/database \
         /app/assets/database/excel \
         /app/assets/database/sql

if [ "${RUN_DB_MIGRATIONS:-true}" = "true" ]; then
    echo "Running database migrations..."
    cd /app/models/db_schemes/ragsystem/
    alembic upgrade head
    cd /app
else
    echo "Skipping database migrations..."
fi

echo "Starting application..."
exec "$@"
