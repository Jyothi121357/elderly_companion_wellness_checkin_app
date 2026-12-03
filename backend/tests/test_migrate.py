"""The automatic upgrade adds new columns to an old database without losing data."""
import os

from sqlalchemy import create_engine, inspect, text

from app.migrate import upgrade_database


def make_old_database(engine):
    """A database from before the medicine-stock update (no category / stock columns)."""
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE elders (id INTEGER PRIMARY KEY, user_id INTEGER, name VARCHAR(100), "
                          "phone VARCHAR(20), language VARCHAR(10), timezone VARCHAR(50), checkin_deadline TIME, "
                          "is_active BOOLEAN, created_at TIMESTAMP)"))
        conn.execute(text("CREATE TABLE medicines (id INTEGER PRIMARY KEY, elder_id INTEGER, name VARCHAR(100), "
                          "dose VARCHAR(50), times VARCHAR(100), instructions TEXT, is_active BOOLEAN, "
                          "created_at TIMESTAMP)"))
        conn.execute(text("INSERT INTO elders VALUES (1, NULL, 'lokesh', '+919876500002', 'kn', 'Asia/Kolkata', "
                          "'10:00:00', true, '2026-12-01 00:00:00')"))
        conn.execute(text("INSERT INTO medicines VALUES (1, 1, 'Metformin', '500 mg', '08:00,20:00', NULL, true, "
                          "'2026-12-01 00:00:00')"))


def check_upgrade(engine):
    make_old_database(engine)
    added = upgrade_database(engine)
    assert "medicines.category" in added and "medicines.stock" in added
    cols = {c["name"] for c in inspect(engine).get_columns("medicines")}
    assert {"category", "tablets_per_dose", "stock", "low_stock_notified"} <= cols
    with engine.connect() as conn:
        row = conn.execute(text("SELECT name, category, tablets_per_dose, stock, low_stock_notified FROM medicines")).one()
        elder = conn.execute(text("SELECT name FROM elders")).one()
    assert row[0] == "Metformin" and row[1] == "other" and row[2] == 1.0 and row[3] is None and not row[4]
    assert elder[0] == "lokesh"  # existing data kept
    assert "otp_codes" in inspect(engine).get_table_names()  # missing tables created too
    assert upgrade_database(engine) == []  # running again changes nothing


def test_upgrade_sqlite(tmp_path):
    check_upgrade(create_engine(f"sqlite:///{tmp_path / 'old.db'}"))


def test_upgrade_postgres_if_available():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        return  # only runs when a Postgres test database is configured
    engine = create_engine(url.replace("postgresql://", "postgresql+psycopg://", 1))
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    check_upgrade(engine)
