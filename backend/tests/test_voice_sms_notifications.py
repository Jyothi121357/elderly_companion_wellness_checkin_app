"""SMS through Fast2SMS (faked - nothing is really sent), the notifications bell, and the call webhook.

Spoken reminders are tested in test_spoken_reminders.py."""
import httpx
import pytest

from app.config import get_settings
from tests.conftest import login


# ---------- Old phone-call webhook (kept for a future calling service) ----------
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
