#!/bin/bash
set -e

if [ -n "$GITTO_DATABASE_URL" ]; then
    echo "Waiting for database..."
    python - <<'EOF'
import os, sys, time
url = os.environ["GITTO_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
for i in range(30):
    try:
        import psycopg
        conn = psycopg.connect(url)
        conn.close()
        print("Database ready.")
        sys.exit(0)
    except Exception as e:
        print(f"  waiting ({e})")
        time.sleep(1)
print("ERROR: database not ready after 30s", file=sys.stderr)
sys.exit(1)
EOF
    echo "Running migrations..."
    alembic upgrade head
fi

exec uvicorn app.main:app --host 0.0.0.0 --port 8000
