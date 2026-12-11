"""Privacy consent and "Delete my account"."""
from sqlalchemy import func, select

from app.models import (Alert, AlertEvent, CareLink, CheckIn, Elder, Medicine, MedicineLog, PushSubscription, User,
                        VoiceCall, VoiceReminder)
from tests.conftest import TestingSession, login


def count(model) -> int:
    with TestingSession() as s:
        return s.scalar(select(func.count()).select_from(model))


# ---------- Consent ----------
def test_consent_is_asked_once(client):
    u = login(client, "9876500011")
    assert u["user"]["consent_needed"] is True and u["user"]["consent_at"] is None
    assert client.post("/auth/consent", json={"agree": True}).status_code == 401
    assert client.post("/auth/consent", headers=u["headers"], json={"agree": False}).status_code == 400
    res = client.post("/auth/consent", headers=u["headers"], json={"agree": True})
    assert res.status_code == 200 and res.json()["consent_needed"] is False and res.json()["consent_at"]
    assert client.get("/auth/me", headers=u["headers"]).json()["consent_needed"] is False
    again = login(client, "9876500011")  # next login: not asked again
    assert again["user"]["consent_needed"] is False


def test_policy_change_asks_again(client, monkeypatch):
    u = login(client, "9876500011")
    client.post("/auth/consent", headers=u["headers"], json={"agree": True})
    monkeypatch.setattr("app.models.PRIVACY_POLICY_VERSION", "2099-01-01")
    assert client.get("/auth/me", headers=u["headers"]).json()["consent_needed"] is True


# ---------- Deleting an account ----------
def fill_with_data(client, family, elder):
    """Give the elder some of everything: check-in, SOS with alert events, medicine + dose, reminder + prompt."""
    eid = elder["id"]
    e = login(client, "9876500002")
    client.post(f"/elders/{eid}/checkins", headers=e["headers"], json={"mood": "good"})
    client.post(f"/elders/{eid}/sos", headers=e["headers"], json={})
    med = client.post(f"/elders/{eid}/medicines", headers=family["headers"],
                      json={"name": "Metformin", "times": ["00:00"], "stock": 10}).json()
    took = client.post(f"/elders/{eid}/medicines/{med['id']}/take", headers=e["headers"], json={"scheduled_time": "00:00"})
    assert took.status_code == 200, took.text
    r = client.post(f"/elders/{eid}/voice/reminders", headers=family["headers"],
                    json={"label": "Check", "kind": "checkin", "times": ["08:00"]}).json()
    client.post(f"/elders/{eid}/voice/reminders/{r['id']}/test", headers=family["headers"])
    client.post("/push/subscribe", headers=e["headers"],
                json={"endpoint": "https://push.example/e1", "keys": {"p256dh": "p" * 20, "auth": "a" * 10}})
    assert count(CheckIn) == 1 and count(Alert) >= 1 and count(AlertEvent) >= 1 and count(MedicineLog) == 1
    assert count(VoiceCall) == 1 and count(PushSubscription) == 1
    return e


def test_delete_needs_confirmation(client, family):
    assert client.request("DELETE", "/auth/me", json={"confirm": "DELETE"}).status_code == 401
    res = client.request("DELETE", "/auth/me", headers=family["headers"], json={"confirm": "yes"})
    assert res.status_code == 400
    assert count(User) == 1


def test_only_family_member_deletes_everything(client, family, elder):
    fill_with_data(client, family, elder)
    res = client.request("DELETE", "/auth/me", headers=family["headers"], json={"confirm": "delete"})
    assert res.status_code == 204
    for model in (User, Elder, CareLink, CheckIn, Alert, AlertEvent, Medicine, MedicineLog,
                  VoiceReminder, VoiceCall, PushSubscription):
        assert count(model) == 0, model.__name__
    assert client.get("/auth/me", headers=family["headers"]).status_code == 401  # logged out


def test_elder_stays_when_other_family_look_after_them(client, family, elder):
    fill_with_data(client, family, elder)
    other = login(client, "9876500009", "Ravi")
    with TestingSession() as s:
        s.add(CareLink(user_id=other["user"]["id"], elder_id=elder["id"], relation="son"))
        s.commit()
    assert client.request("DELETE", "/auth/me", headers=family["headers"], json={"confirm": "DELETE"}).status_code == 204
    assert count(Elder) == 1 and count(CheckIn) == 1
    assert [x["name"] for x in client.get("/elders", headers=other["headers"]).json()] == ["Amma"]


def test_elder_deletes_their_own_record(client, family, elder):
    e = fill_with_data(client, family, elder)
    assert client.request("DELETE", "/auth/me", headers=e["headers"], json={"confirm": "DELETE"}).status_code == 204
    for model in (Elder, CheckIn, Alert, AlertEvent, Medicine, MedicineLog, VoiceCall, PushSubscription):
        assert count(model) == 0, model.__name__
    assert count(User) == 1  # the family member's own login stays
    assert client.get("/elders", headers=family["headers"]).json() == []
