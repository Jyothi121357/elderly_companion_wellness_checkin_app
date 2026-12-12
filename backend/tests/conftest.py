import os

# Must be set before the app is imported
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["OTP_DEV_MODE"] = "true"
os.environ["NOTIFY_MODE"] = "console"
# Never use real Gmail / SMS accounts from .env while testing
os.environ["GMAIL_ADDRESS"] = ""
os.environ["GMAIL_APP_PASSWORD"] = ""
os.environ["FAST2SMS_API_KEY"] = ""
os.environ["BHASHINI_INFERENCE_API_KEY"] = ""
os.environ["WEBHOOK_SECRET"] = "test-secret"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app

# Tests use in-memory SQLite. Set TEST_DATABASE_URL to run them against Postgres instead.
_test_url = os.environ.get("TEST_DATABASE_URL")
if _test_url:
    engine = create_engine(_test_url.replace("postgresql://", "postgresql+psycopg://", 1))
else:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = TestingSession()
    yield session
    session.close()


@pytest.fixture()
def client(db):
    def _get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def login(client: TestClient, phone: str, name: str | None = None) -> dict:
    otp = client.post("/auth/request-otp", json={"phone": phone}).json()["dev_otp"]
    res = client.post("/auth/verify-otp", json={"phone": phone, "code": otp, "name": name})
    assert res.status_code == 200, res.text
    data = res.json()
    data["headers"] = {"Authorization": f"Bearer {data['access_token']}"}
    return data


@pytest.fixture()
def family(client):
    return login(client, "9876500001", "Priya")


@pytest.fixture()
def elder(client, family):
    res = client.post("/elders", headers=family["headers"], json={
        "name": "Amma", "phone": "9876500002", "relation": "daughter",
        "checkin_deadline": "10:00",
        "contacts": [
            {"name": "Priya", "phone": "9876500001", "priority": 1},
            {"name": "Ravi", "phone": "9876500003", "priority": 2},
        ],
    })
    assert res.status_code == 201, res.text
    return res.json()


from app.services import translate as _translate  # noqa: E402

REAL_MYMEMORY = _translate._mymemory  # for the one test that checks the real request (against a fake server)


@pytest.fixture(autouse=True)
def fake_translation(monkeypatch):
    """Never call real translation services in tests: "[kn] text" stands for a Kannada translation."""
    calls = []

    def fake(text, source, target):
        calls.append((text, source, target))
        return f"[{target}] {text}"
    monkeypatch.setattr("app.services.translate._mymemory", fake)
    monkeypatch.setattr("app.services.translate._bhashini", lambda text, source, target, key: f"[bhashini-{target}] {text}")
    return calls
