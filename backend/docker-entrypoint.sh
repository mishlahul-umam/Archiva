#!/bin/sh
set -e

# Database schema, in this order: Alembic creates the base tables, migration.py adds
# the rest. Both can run on every start. The "might already exist" messages printed
# by migration.py are expected.
alembic upgrade head
python migration.py

# exec makes uvicorn PID 1, so it receives the stop signal from Docker directly.
# --root-path /api: nginx serves the API under /api and strips the prefix; this lets
# the interactive docs at /api/docs find their OpenAPI schema.
exec uvicorn main:app --host 0.0.0.0 --port 8000 --root-path /api
