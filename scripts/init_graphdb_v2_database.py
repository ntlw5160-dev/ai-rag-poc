from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / "backend" / ".env"
load_dotenv(ENV_PATH, override=True)

database_url = os.getenv("DATABASE_URL", "").strip()
if not database_url:
    raise RuntimeError(f"DATABASE_URL is missing from {ENV_PATH}")

url = make_url(database_url)
target_database = url.database
if target_database != "rfp_analysis_graph":
    raise RuntimeError(
        "Safety check failed: DATABASE_URL must point to rfp_analysis_graph, "
        f"not {target_database!r}."
    )

admin_url = url.set(database="postgres")
admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
try:
    with admin_engine.connect() as connection:
        exists = connection.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"),
            {"name": target_database},
        )
        if not exists:
            safe_name = target_database.replace('"', '""')
            connection.execute(text(f'CREATE DATABASE "{safe_name}"'))
            print(f"Created PostgreSQL database: {target_database}")
        else:
            print(f"PostgreSQL database already exists: {target_database}")
finally:
    admin_engine.dispose()

from app.database import Base, engine  # noqa: E402
import app.models  # noqa: E402,F401

Base.metadata.create_all(bind=engine)
print("GraphDB V2 schema initialization completed.")
