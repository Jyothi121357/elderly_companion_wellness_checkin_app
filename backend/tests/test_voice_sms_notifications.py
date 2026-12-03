"""Voice reminder calls, SMS through Fast2SMS (faked - nothing is really sent), and the notifications bell."""
from datetime import datetime, time

import httpx
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import Alert, Elder, EmergencyContact, VoiceCall, VoiceReminder
from app.services.voice import run_voice_cycle
from tests.conftest import login


# ---------- Voice reminders: API ----------
def test_voice_reminder_api(client, family, elder):
    url = f"/elders/{elder['id']}/voice/reminders"
    e = login(client, "9876500002")
    assert client.post(url, headers=e["headers"], json={"label": "X", "times": ["08:00"]}).status_code == 403
    assert client.post(url, headers=family["headers"],
                       json={"label": "X", "kind": "custom", "times": ["08:00"]}).status_code == 422  # no message
    assert client.post(url, headers=family["headers"],
                       json={"label": "X", "times": ["08:00"], "language": "fr"}).status_code == 422

    res = client.post(url, headers=family["headers"], json={
        "label": "Morning check-in", "kind": "checkin", "language": "kn", "times": ["21:00", "08:00"], "days": [0, 2, 4]})
    assert res.status_code == 201, res.text
    r = res.json()
    assert r["times"] == ["08:00", "21:00"] and r["days"] == [0, 2, 4]
    assert "Amma" in r["preview"] and "1" in r["preview"]  # Kannada check-in message with "press 1"

    res = client.patch(f"{url}/{r['id']}", headers=family["headers"], json={"is_active": False, "language": "hi"})
    assert res.json()["is_active"] is False and res.json()["language"] == "hi"

    test = client.post(f"{url}/{r['id']}/test", headers=family["headers"]).json()
    assert test["status"] == "logged" and test["attempt"] == 0  # test mode: printed in the terminal
    calls = client.get(f"/elders/{elder['id']}/voice/calls", headers=family["headers"]).json()
    assert len(calls) == 1
    assert client.delete(f"{url}/{r['id']}", headers=family["headers"]).status_code == 204


def test_medicine_voice_message_names_the_medicines(client, family, elder):
    client.post(f"/elders/{elder['id']}/medicines", headers=family["headers"],
                json={"name": "Metformin", "times": ["08:00"]})
    r = client.post(f"/elders/{elder['id']}/voice/reminders", headers=family["headers"],
                    json={"label": "Tablets", "kind": "medicine", "language": "en", "times": ["08:00"]}).json()
    assert "Metformin" in r["preview"]


# ---------- Voice reminders: scheduler, retry, family alert, press 1 ----------
def make_elder_with_reminder(db, **reminder):
    elder = Elder(name="Amma", phone="+919876500002", timezone="Asia/Kolkata",
                  checkin_deadline=time(10, 0), created_at=datetime(2026, 11, 1))
    elder.contacts = [EmergencyContact(name="Priya", phone="+919876500001", priority=1)]
    db.add(elder)
    db.flush()
    r = VoiceReminder(elder_id=elder.id, label="Morning check-in", kind="checkin", language="kn",
                      times="08:00", days="0123456", created_at=datetime(2026, 11, 1), **reminder)
    db.add(r)
    db.commit()
    return elder, r


def test_scheduler_rings_at_the_time_once(db):
    elder, r = make_elder_with_reminder(db)
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 29))  # 07:59 IST
    assert db.scalars(select(VoiceCall)).all() == []
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 31))  # 08:01 -> ring
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 40))  # no second call
    calls = db.scalars(select(VoiceCall)).all()
    assert len(calls) == 1 and calls[0].status == "logged" and "ನಮಸ್ಕಾರ" in calls[0].message


def test_skips_days_not_chosen_and_late_starts(db):
    elder, r = make_elder_with_reminder(db)
    r.days = "0"  # Mondays only; 1 Dec 2026 is a Tuesday
    db.commit()
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 31))
    assert db.scalars(select(VoiceCall)).all() == []
    r.days = "0123456"
    db.commit()
    run_voice_cycle(db, datetime(2026, 12, 1, 6, 0))  # 11:30 - more than 30 min late: don't ring now
    assert db.scalars(select(VoiceCall)).all() == []


def test_unanswered_rings_again_then_tells_family(db, monkeypatch):
    elder, r = make_elder_with_reminder(db)
    # pretend a real calling service is connected
    from app.services import voice

    class FakeCaller:
        def call(self, to, message, language, ref):
            return voice.SendResult(True, "ringing")
    monkeypatch.setattr(voice, "get_voice_provider", lambda: FakeCaller())

    run_voice_cycle(db, datetime(2026, 12, 1, 2, 31))
    first = db.scalars(select(VoiceCall)).one()
    assert first.status == "calling"
    first.status, first.updated_at = "no_answer", datetime(2026, 12, 1, 2, 32)
    db.commit()
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 35))  # too soon to retry (10 min)
    assert len(db.scalars(select(VoiceCall)).all()) == 1
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 43))  # retry
    second = db.scalars(select(VoiceCall).where(VoiceCall.attempt == 2)).one()
    second.status = "no_answer"
    db.commit()
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 50))  # family told, once
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 55))
    alerts = db.scalars(select(Alert).where(Alert.rule == "voice_unanswered")).all()
    assert len(alerts) == 1 and "didn't answer" in alerts[0].message


def test_live_mode_without_calling_service_does_not_alert(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "notify_mode", "live")
    elder, r = make_elder_with_reminder(db)
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 31))
    assert db.scalars(select(VoiceCall)).one().status == "not_configured"
    run_voice_cycle(db, datetime(2026, 12, 1, 3, 30))
    assert db.scalars(select(Alert)).all() == []


def test_pressing_1_counts_as_check_in(client, family, elder):
    r = client.post(f"/elders/{elder['id']}/voice/reminders", headers=family["headers"],
                    json={"label": "Check-in", "kind": "checkin", "times": ["08:00"]}).json()
    call = client.post(f"/elders/{elder['id']}/voice/reminders/{r['id']}/test", headers=family["headers"]).json()
    body = {"call_id": call["id"], "status": "answered", "digit": "1"}
    assert client.post("/webhooks/voice/status", json=body).status_code == 401
    res = client.post("/webhooks/voice/status", json=body, headers={"X-Webhook-Secret": "test-secret"})
    assert res.json() == {"ok": True, "status": "pressed_1", "checked_in": True}
    status = client.get(f"/elders/{elder['id']}/status", headers=family["headers"]).json()
    assert status["checked_in_today"] is True and status["last_checkin"]["method"] == "ivr"


# ---------- SMS (Fast2SMS, faked) ----------
@pytest.fixture()
def live_sms(monkeypatch):
    sent = []

    def fake_post(url, headers=None, data=None, timeout=None):
        sent.append({"url": url, "key": headers["authorization"], **data})
        return httpx.Response(200, json={"return": True, "request_id": "abc123", "message": ["Message sent"]})
    monkeypatch.setattr(httpx, "post", fake_post)
    s = get_settings()
    monkeypatch.setattr(s, "notify_mode", "live")
    monkeypatch.setattr(s, "fast2sms_api_key", "test-key")
    return sent


def test_login_code_sent_by_sms(client, live_sms, monkeypatch):
    monkeypatch.setattr(get_settings(), "otp_dev_mode", False)
    res = client.post("/auth/request-otp", json={"phone": "9876543210"})
    assert res.status_code == 200 and res.json()["dev_otp"] is None and res.json()["delivered"] is True
    assert live_sms[0]["numbers"] == "9876543210" and live_sms[0]["route"] == "q" and live_sms[0]["key"] == "test-key"
    assert "login code is" in live_sms[0]["message"]


def test_sms_missing_key_is_reported(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "notify_mode", "live")
    monkeypatch.setattr(s, "fast2sms_api_key", "")
    res = client.post("/auth/request-otp", json={"phone": "9876543210"})  # demo mode: still shows the code
    assert res.json()["delivered"] is False and "FAST2SMS_API_KEY" in res.json()["delivery_error"]
    monkeypatch.setattr(s, "otp_dev_mode", False)
    assert client.post("/auth/request-otp", json={"phone": "9876543210"}).status_code == 503


def test_sos_goes_out_on_every_channel(client, family, elder, live_sms):
    e = login(client, "9876500002")
    alert = client.post(f"/elders/{elder['id']}/sos", headers=e["headers"], json={}).json()
    sms = [ev for ev in alert["events"] if ev["channel"] == "sms" and ev["success"]]
    assert {ev["recipient"] for ev in sms} == {"+919876500001", "+919876500003"}  # both contacts got an SMS


# ---------- Notifications bell ----------
def test_notifications_unread_and_seen(client, family, elder):
    e = login(client, "9876500002")
    client.post(f"/elders/{elder['id']}/sos", headers=e["headers"], json={})
    client.post(f"/elders/{elder['id']}/medicines", headers=family["headers"],
                json={"name": "Metformin", "times": ["08:00"], "stock": 2})  # low stock alert
    data = client.get("/notifications", headers=family["headers"]).json()
    assert data["unread"] == 2 and len(data["items"]) == 2
    assert {i["elder_name"] for i in data["items"]} == {"Amma"} and all(i["unread"] for i in data["items"])
    assert client.get("/notifications/count", headers=family["headers"]).json() == {"unread": 2}

    client.post("/notifications/seen", headers=family["headers"])
    data = client.get("/notifications", headers=family["headers"]).json()
    assert data["unread"] == 0 and not any(i["unread"] for i in data["items"])

    stranger = login(client, "9000000009")  # someone else sees nothing
    assert client.get("/notifications", headers=stranger["headers"]).json() == {"unread": 0, "items": []}
