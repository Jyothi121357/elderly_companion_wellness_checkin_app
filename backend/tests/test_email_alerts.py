"""Email alerts through AWS SES, tested against a fake AWS (moto) - no real emails are sent."""

import boto3
import pytest
from moto import mock_aws

from app.config import get_settings
from app.services import notifications as n
from tests.conftest import login


@pytest.fixture()
def live_ses(monkeypatch):
    """Switch to live mode with a fake SES that has a verified sender."""
    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                 "AWS_DEFAULT_REGION": "ap-south-1"}.items():
        monkeypatch.setenv(k, v)
    settings = get_settings()
    monkeypatch.setattr(settings, "notify_mode", "live")
    monkeypatch.setattr(settings, "ses_from_email", "alerts@example.com")
    with mock_aws():
        n._ses_client.cache_clear()
        boto3.client("ses", region_name="ap-south-1").verify_email_identity(EmailAddress="alerts@example.com")
        yield
    n._ses_client.cache_clear()


def test_contact_email_saved_and_validated(client, family, elder):
    url = f"/elders/{elder['id']}/contacts"
    res = client.post(url, headers=family["headers"],
                      json={"name": "Ravi", "phone": "9876500005", "email": " Ravi@Example.com "})
    assert res.status_code == 201 and res.json()["email"] == "ravi@example.com"
    bad = client.post(url, headers=family["headers"], json={"name": "X", "phone": "9876500006", "email": "nope"})
    assert bad.status_code == 422


def test_sos_emails_contacts_with_email(client, family, live_ses, db):
    res = client.post("/elders", headers=family["headers"], json={
        "name": "Amma", "phone": "9876500002",
        "contacts": [{"name": "Priya", "phone": "9876500001", "email": "priya@example.com", "priority": 1},
                     {"name": "Ravi", "phone": "9876500003", "priority": 2}],
    })
    elder_id = res.json()["id"]
    e = login(client, "9876500002")
    alert = client.post(f"/elders/{elder_id}/sos", headers=e["headers"], json={}).json()

    events = {(ev["channel"], ev["recipient"]): ev for ev in alert["events"]}
    # Priya has an email: delivered by SES on the first try
    assert events[("email", "priya@example.com")]["success"] is True
    assert "SES message" in events[("email", "priya@example.com")]["detail"]
    # Ravi has no email: other channels aren't set up yet, so every attempt fails (and is logged)
    ravi = [ev for ev in alert["events"] if ev["recipient"] == "+919876500003"]
    assert ravi and not any(ev["success"] for ev in ravi)

    sent = boto3.client("ses", region_name="ap-south-1").get_send_statistics()["SendDataPoints"]
    assert sum(p["DeliveryAttempts"] for p in sent) == 1


def test_missing_sender_is_reported_not_crashed(client, family, live_ses, monkeypatch, db):
    monkeypatch.setattr(get_settings(), "ses_from_email", "")
    res = client.post("/elders", headers=family["headers"], json={
        "name": "Amma", "phone": "9876500002",
        "contacts": [{"name": "Priya", "phone": "9876500001", "email": "priya@example.com"}],
    })
    e = login(client, "9876500002")
    alert = client.post(f"/elders/{res.json()['id']}/sos", headers=e["headers"], json={}).json()
    first = alert["events"][0]
    assert first["channel"] == "email" and first["success"] is False
    assert "SES_FROM_EMAIL" in first["detail"]


def test_login_code_emailed_through_ses(client, live_ses, monkeypatch):
    monkeypatch.setattr(get_settings(), "otp_dev_mode", False)
    res = client.post("/auth/request-otp", json={"email": "priya@example.com"})
    assert res.status_code == 200 and res.json()["dev_otp"] is None
    sent = boto3.client("ses", region_name="ap-south-1").get_send_statistics()["SendDataPoints"]
    assert sum(p["DeliveryAttempts"] for p in sent) == 1


def test_failed_login_email_is_reported(client, live_ses, monkeypatch):
    monkeypatch.setattr(get_settings(), "ses_from_email", "")
    res = client.post("/auth/request-otp", json={"email": "someone@example.com"})
    # demo mode: still returns the on-screen code, but says the email didn't go out
    assert res.status_code == 200 and res.json()["delivered"] is False and res.json()["dev_otp"]
    assert "SES_FROM_EMAIL" in res.json()["delivery_error"]
    monkeypatch.setattr(get_settings(), "otp_dev_mode", False)
    res = client.post("/auth/request-otp", json={"email": "someone@example.com"})
    assert res.status_code == 503


def test_ses_uses_keys_from_env_file(monkeypatch):
    """Keys in .env (loaded into settings) must reach boto3, even with no AWS env variables set."""
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_PROFILE"):
        monkeypatch.delenv(k, raising=False)
    s = get_settings()
    monkeypatch.setattr(s, "aws_access_key_id", "AKIAFROMDOTENV")
    monkeypatch.setattr(s, "aws_secret_access_key", "secret-from-dotenv")
    n._ses_client.cache_clear()
    try:
        creds = n._ses_client()._request_signer._credentials
        assert creds.access_key == "AKIAFROMDOTENV" and creds.secret_key == "secret-from-dotenv"
    finally:
        n._ses_client.cache_clear()
