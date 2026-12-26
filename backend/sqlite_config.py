"""Shared SQLite connection settings for SQLAlchemy and aiosqlite."""

from sqlalchemy import event
from sqlalchemy.engine import Engine


def configure_sqlite(engine: Engine) -> None:
    if engine.dialect.name != "sqlite":
        return

    @event.listens_for(engine, "connect")
    def set_pragmas(connection, _record):
        # The busy timeout is per connection. Set it before negotiating WAL.
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA busy_timeout=5000;")
            cursor.execute("PRAGMA journal_mode=WAL;")
        finally:
            cursor.close()
