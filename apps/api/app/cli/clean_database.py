"""Erases leftovers of previously deleted data from the local database file."""

from __future__ import annotations

from pathlib import Path
import sys

from sqlalchemy.exc import OperationalError

from app.db.session import engine


def main() -> int:
    database = engine.url.database
    if engine.dialect.name != "sqlite" or not database or not Path(database).is_file():
        print("No local database file was found, so there is nothing to clean.")
        return 1
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql("VACUUM")
    except OperationalError as exc:
        print(f"Could not clean {database}: {exc.orig}. Stop Lucy, check free disk space, and try again.")
        return 1
    print(f"Cleaned {database}. Saved cases were kept.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
