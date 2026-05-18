#!/bin/sh
set -e

python - <<'EOF'
from sqlalchemy import create_engine, inspect
from server.config import settings

engine = create_engine(settings.DATABASE_URL)
with engine.connect() as conn:
    tables = inspect(engine).get_table_names()
    if tables and "alembic_version" not in tables:
        print("Untracked database detected — stamping alembic to head before migrating.")
        from alembic.config import Config
        from alembic import command
        command.stamp(Config("alembic.ini"), "head")
EOF

alembic upgrade head
exec python run.py
