"""Automatic database upgrade.

When the code adds a new column (or a new choice to a list like alert types),
an existing database doesn't have it yet. Instead of deleting the database,
this runs at startup, adds whatever is missing, and keeps all existing data.

It only ever ADDS things - it never deletes or renames columns. For bigger
changes later (renaming, splitting tables), switch to Alembic migrations.
"""
import enum
import logging

from sqlalchemy import Boolean, Enum, inspect, text
from sqlalchemy.engine import Engine

from app.database import Base

logger = logging.getLogger("migrate")


def _default_sql(column, dialect) -> str | None:
    """A SQL literal for the column's Python default, so existing rows get a value."""
    default = column.default
    if default is None or not default.is_scalar:
        return None
    value = default.arg
    if isinstance(value, enum.Enum):
        value = value.value
    if isinstance(column.type, Boolean) or isinstance(value, bool):
        return ("true" if value else "false") if dialect == "postgresql" else ("1" if value else "0")
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return None


def _add_missing_enum_values(conn, engine: Engine) -> None:
    """Postgres stores choice lists as types; add any new choices to them."""
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            col_type = column.type
            if not isinstance(col_type, Enum) or not col_type.name:
                continue
            existing = {row[0] for row in conn.execute(text(
                "SELECT e.enumlabel FROM pg_enum e JOIN pg_type t ON t.oid = e.enumtypid WHERE t.typname = :n"
            ), {"n": col_type.name})}
            if not existing:
                continue  # the type doesn't exist yet; create_all makes it
            for value in col_type.enums:
                if value not in existing:
                    conn.execute(text(f'ALTER TYPE "{col_type.name}" ADD VALUE IF NOT EXISTS \'{value}\''))
                    logger.warning("Database upgrade: added '%s' to %s", value, col_type.name)


# Small data fixes when the meaning of a value changes. Each is safe to run again.
DATA_FIXES = [
    # Reminders went from four delivery choices to two: voice or text.
    "UPDATE voice_reminders SET delivery = 'voice' WHERE delivery IN ('both', 'speak', 'recording')",
]


# Any number; it names the lock that lets only one server run the upgrade at a time.
MIGRATION_LOCK = 724501


def upgrade_database(engine: Engine) -> list[str]:
    """Create missing tables, then add missing columns. Returns what was added.

    On Vercel several copies of the app can start at the same moment. On Postgres they take turns
    (a database lock), and every change is written so that running it twice is harmless.
    """
    added = []
    dialect = engine.dialect.name
    with engine.begin() as conn:
        if dialect == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": MIGRATION_LOCK})
        Base.metadata.create_all(bind=conn)
        if dialect == "postgresql":
            _add_missing_enum_values(conn, engine)
        inspector = inspect(conn)
        for table in Base.metadata.sorted_tables:
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                col_type = column.type.compile(dialect=engine.dialect)
                if_missing = " IF NOT EXISTS" if dialect == "postgresql" else ""
                sql = f'ALTER TABLE "{table.name}" ADD COLUMN{if_missing} "{column.name}" {col_type}'
                default = _default_sql(column, dialect)
                if default is not None:
                    sql += f" DEFAULT {default}"
                conn.execute(text(sql))
                added.append(f"{table.name}.{column.name}")
                logger.warning("Database upgrade: added column %s.%s", table.name, column.name)
        for sql in DATA_FIXES:
            conn.execute(text(sql))
    return added
