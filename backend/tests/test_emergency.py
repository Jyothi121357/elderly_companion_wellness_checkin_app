"""SOS and fall alerts reach the family: email, phone notifications, the alarm screen, and "I'm safe"."""
import json

import pytest
from sqlalchemy import select

from app.models import AlertEvent
from app.services import push
from tests.conftest import login


def email_login(client, email, name):
    code = client.post("/auth/request-otp", json={"email": email}).json()["dev_otp"]
    res = client.post("/auth/verify-otp", json={"email": email, "code": code, "name": name}).json()
    res["headers"] = {"Authorization": f"Bearer {res['access_token']}"}
    return res


@pytest.fixture()
def pushes(monkeypatch):
    sent = []
    monkeypatch.setattr(push, "webpush", lambda sub, data, **kw: sent.append((sub["endpoint"], json.loads(data), kw)))
    return sent


@pytest.fixture()
def home(client):
    """Jyothi uses the app (email login); the caregiver list has Ravi with a different email."""
    fam = email_login(client, "jyothi@example.com", "Jyothi")
    elder = client.post("/elders", headers=fam["headers"], json={
        "name": "Bhagya", "phone": "9876511111",
        "contacts": [{"name": "Ravi", "phone": "9876522222", "email": "ravi@example.com"}]}).json()
    amma = login(client, "9876511111")  # Bhagya's own phone
    return fam, elder, amma


def subscribe(client, who, endpoint):
    body = {"endpoint": endpoint, "keys": {"p256dh": "p" * 20, "auth": "a" * 10}}
    assert client.post("/push/subscribe", json=body, headers=who["headers"]).status_code in (200, 204)


def events(db, alert_id):
    return db.scalars(select(AlertEvent).where(AlertEvent.alert_id == alert_id)).all()


def test_sos_reaches_family_by_email_and_notification(client, db, home, pushes):
    fam, elder, amma = home
    subscribe(client, fam, "https://push.example/jyothi-laptop")
    res = client.post(f"/elders/{elder['id']}/sos", headers=amma["headers"], json={"latitude": 12.9, "longitude": 77.6})
    assert res.status_code == 201
    ev = events(db, res.json()["id"])
    emailed = {e.recipient for e in ev if e.channel == "email" and e.success}
    assert emailed == {"ravi@example.com", "jyothi@example.com"}  # caregiver AND the family account
    [(endpoint, data, kw)] = pushes
    assert endpoint.endswith("jyothi-laptop") and data["kind"] == "emergency" and "Bhagya pressed SOS" in data["title"]
    assert data["url"] == "/app/#/family" and kw["headers"] == {"Urgency": "high"}
    assert any(e.channel == "push" and e.success for e in ev)


def test_family_email_not_sent_twice(client, db, pushes):
    fam = email_login(client, "jyothi@example.com", "Jyothi")
    elder = client.post("/elders", headers=fam["headers"], json={
        "name": "Bhagya", "phone": "9876511111",
        "contacts": [{"name": "Jyothi", "phone": "9876522222", "email": "Jyothi@example.com"}]}).json()
    amma = login(client, "9876511111")
    alert = client.post(f"/elders/{elder['id']}/sos", headers=amma["headers"], json={}).json()
    emails = [e for e in events(db, alert["id"]) if e.channel == "email"]
    assert len(emails) == 1


def test_alarm_list_until_someone_answers(client, home, pushes):
    fam, elder, amma = home
    assert client.get("/emergencies", headers=fam["headers"]).json() == []
    alert = client.post(f"/elders/{elder['id']}/fall", headers=amma["headers"], json={}).json()
    [e] = client.get("/emergencies", headers=fam["headers"]).json()
    assert e["id"] == alert["id"] and e["elder_name"] == "Bhagya" and e["type"] == "fall"
    assert e["elder_phone"] == "+919876511111"
    stranger = email_login(client, "someone@example.com", "X")
    assert client.get("/emergencies", headers=stranger["headers"]).json() == []
    assert client.post(f"/alerts/{alert['id']}/acknowledge", headers=fam["headers"]).status_code == 200
    assert client.get("/emergencies", headers=fam["headers"]).json() == []


def test_elder_cancels_with_im_safe(client, db, home, pushes):
    fam, elder, amma = home
    subscribe(client, fam, "https://push.example/jyothi-phone")
    alert = client.post(f"/elders/{elder['id']}/sos", headers=amma["headers"], json={}).json()
    assert client.post(f"/alerts/{alert['id']}/cancel", headers=fam["headers"]).status_code == 403
    res = client.post(f"/alerts/{alert['id']}/cancel", headers=amma["headers"])
    assert res.status_code == 200 and res.json()["status"] == "resolved"
    assert "safe" in res.json()["resolution_note"]
    assert client.get("/emergencies", headers=fam["headers"]).json() == []
    assert pushes[-1][1]["title"] == "✅ Bhagya is safe" and pushes[-1][1]["kind"] == "update"
    safe_mails = {e.recipient for e in events(db, alert["id"]) if e.channel == "email" and "says they're safe" in e.message}
    assert safe_mails == {"ravi@example.com", "jyothi@example.com"}
    assert client.post(f"/alerts/{alert['id']}/cancel", headers=amma["headers"]).status_code == 400


def test_family_without_notifications_still_logged(client, db, home, pushes):
    fam, elder, amma = home
    alert = client.post(f"/elders/{elder['id']}/sos", headers=amma["headers"], json={}).json()
    [p] = [e for e in events(db, alert["id"]) if e.channel == "push"]
    assert p.success is False and "no device" in p.detail
