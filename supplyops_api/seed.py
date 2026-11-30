"""Load the Stage 1 schema and demo rows into the local SQLite database."""

import sqlite3
from pathlib import Path

from sqlalchemy.engine import make_url

from supplyops_api.database import SessionLocal
from supplyops_api.demo_users import ensure_demo_users
from supplyops_api.settings import settings


def main() -> None:
    url = make_url(settings.database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise SystemExit("Seed script expects a file-backed SQLite database URL.")

    database_path = Path(url.database)
    if not database_path.is_absolute():
        database_path = Path.cwd() / database_path
    database_path.parent.mkdir(parents=True, exist_ok=True)

    seed_file = Path(__file__).resolve().parent.parent / "stage1_seed.sql"
    with sqlite3.connect(database_path) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        existing_tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        if existing_tables:
            raise SystemExit(
                f"Database already contains tables ({', '.join(row[0] for row in existing_tables)}). "
                "Use a fresh database file to load the demo seed."
            )
        connection.executescript(seed_file.read_text(encoding="utf-8"))

    with SessionLocal() as session:
        ensure_demo_users(session)

    print(f"Loaded demo schema, records, and local demo users into {database_path}")


if __name__ == "__main__":
    main()
