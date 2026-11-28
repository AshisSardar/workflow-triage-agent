#!/bin/sh
# Every step is idempotent, so restarting the container is safe.
set -e

echo "[entrypoint] bootstrap roles + database (superuser, ADMIN_DATABASE_URL)"
python -m triage.db.bootstrap

echo "[entrypoint] migrate schema (owner, MIGRATION_DATABASE_URL)"
python -m triage.db.migrate

echo "[entrypoint] load sample work items (app role, DATABASE_URL)"
python -m triage.data.load

echo "[entrypoint] starting reviewer UI on :8501"
exec streamlit run app/streamlit_app.py --server.address=0.0.0.0 --server.port=8501
