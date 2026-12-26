#!/bin/sh
set -e

# -- Wait for PostgreSQL readiness --
# Loop until pg_isready reports the database is ready.
# This ensures the backend does not attempt to connect before PostgreSQL is up.
echo "Waiting for PostgreSQL to become ready..."
MAX_WAIT=${DB_WAIT_TIMEOUT:-60}
ELAPSED=0

while [ $ELAPSED -lt $MAX_WAIT ]; do
    if pg_isready -h "${DB_HOST:-db}" -p "${DB_PORT:-5432}" -U "${DB_USER:-yieldmax_user}" -d "${DB_NAME:-yieldmax_db}" 2>/dev/null; then
        echo "PostgreSQL is ready."
        break
    fi
    echo "PostgreSQL not yet ready, waiting... (${ELAPSED}s/${MAX_WAIT}s)"
    sleep 2
    ELAPSED=$((ELAPSED + 2))
done

if [ $ELAPSED -ge $MAX_WAIT ]; then
    echo "ERROR: PostgreSQL did not become ready within ${MAX_WAIT}s"
    exit 1
fi

# -- Create migrations for new V2 apps (safe to run repeatedly) --
echo "Creating migrations for V2 apps..."
python manage.py makemigrations geo satellite weather soil --noinput 2>/dev/null || true

# -- Run database migrations --
echo "Running database migrations..."
python manage.py migrate --noinput

# -- Seed demo farmer/farm, prediction, boundary and verified guidelines --
echo "Seeding demo data..."
python manage.py seed_demo_data

# -- Collect static files for the single-container image --
if [ "${YIELDMAX_MULTI_PROCESS:-0}" = "1" ]; then
    echo "Collecting static files..."
    python manage.py collectstatic --noinput >/dev/null
fi

# -- Start the requested process --
# An explicit command (for example the Celery worker) always takes precedence.
if [ "$#" -gt 0 ]; then
    echo "Starting command: $*"
    exec "$@"
fi

# -- Single-container image: Django + Nginx under supervisord --
if [ "${YIELDMAX_MULTI_PROCESS:-0}" = "1" ]; then
    echo "Starting Django + Nginx with supervisord..."
    exec supervisord -c /etc/supervisor/supervisord.conf -n
fi

# -- Default: Django development server --
echo "Starting Django server..."
exec python manage.py runserver 0.0.0.0:8000