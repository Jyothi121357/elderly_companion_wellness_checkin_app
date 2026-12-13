"""QR-code phone setup, the weekly summary email, demo mode without SMS, and login page pictures."""
from datetime import date, datetime, time, timedelta

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import (Alert, AlertType, CareLink, CheckIn, Elder, LoginPhoto, Medicine, MedicineLog,
                        MedicineLogStatus, SetupLink, User, VoiceCall, utcnow)
from app.services import photos, summary
from tests.conftest import login

ORIGIN = "https://elder-companion.example.app"


def email_login(client, email, name):
    code = client.post("/auth/request-otp", json={"email": email}).json()["dev_otp"]
    res = client.post("/auth/verify-otp", json={"email": email, "code": code, "name": name}).json()
    res["headers"] = {"Authorization": f"Bearer {res['access_token']}"}
    return res


def make_link(client, family, elder):
    res = client.post(f"/elders/{elder['id']}/setup-link", headers=family["headers"], json={"origin": ORIGIN})
    assert res.status_code == 201, res.text
    return res.json()


# ---------- QR code setup ----------
def test_setup_link_logs_the_elder_in_once(client, family, elder, db):
    link = make_link(client, family, elder)
    assert link["url"].startswith(ORIGIN + "/app/#/setup/") and link["qr_svg"].startswith("<svg")
    token = link["url"].rsplit("/", 1)[1]
    assert db.scalar(select(SetupLink.token_hash)) != token  # only a hash is stored
    status = client.get(f"/elders/{elder['id']}/setup-link", headers=family["headers"]).json()
    assert status["active"] is True

    res = client.post("/auth/setup-login", json={"token": token})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["user"]["role"] == "elder" and data["elder_id"] == elder["id"]
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {data['access_token']}"})
    assert me.json()["name"] == "Amma"
    # the elder can now use their own screen
    assert client.get(f"/elders/{elder['id']}", headers={"Authorization": f"Bearer {data['access_token']}"}).status_code == 200
    assert client.get(f"/elders/{elder['id']}", headers=family["headers"]).json()["has_app"] is True

    again = client.post("/auth/setup-login", json={"token": token})
    assert again.status_code == 400 and "already used" in again.json()["detail"]
    # Later the elder logs in with their number: same account
    assert login(client, "9876500002")["user"]["id"] == data["user"]["id"]


def test_setup_link_for_elder_who_already_uses_the_app(client, family, elder):
    first = login(client, "9876500002")
    token = make_link(client, family, elder)["url"].rsplit("/", 1)[1]
    data = client.post("/auth/setup-login", json={"token": token}).json()
    assert data["user"]["id"] == first["user"]["id"]


def test_new_link_cancels_old_and_cancel_works(client, family, elder):
    old = make_link(client, family, elder)["url"].rsplit("/", 1)[1]
    new = make_link(client, family, elder)["url"].rsplit("/", 1)[1]
    assert client.post("/auth/setup-login", json={"token": old}).status_code == 400
    assert client.delete(f"/elders/{elder['id']}/setup-link", headers=family["headers"]).status_code == 204
    assert client.post("/auth/setup-login", json={"token": new}).status_code == 400
    assert client.get(f"/elders/{elder['id']}/setup-link", headers=family["headers"]).json()["active"] is False


def test_expired_link_and_wrong_token(client, family, elder, db):
    token = make_link(client, family, elder)["url"].rsplit("/", 1)[1]
    s = db.get(SetupLink, 1)
    s.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert client.post("/auth/setup-login", json={"token": token}).status_code == 400
    assert client.post("/auth/setup-login", json={"token": "x" * 32}).status_code == 400


def test_only_family_make_links_and_origin_is_checked(client, family, elder):
    e = login(client, "9876500002")
    res = client.post(f"/elders/{elder['id']}/setup-link", headers=e["headers"], json={"origin": ORIGIN})
    assert res.status_code == 403
    stranger = login(client, "9876500009")
    res = client.post(f"/elders/{elder['id']}/setup-link", headers=stranger["headers"], json={"origin": ORIGIN})
    assert res.status_code == 404
    for bad in ["javascript:alert(1)", "https://evil.example/path?x=", "ftp://x.y"]:
        res = client.post(f"/elders/{elder['id']}/setup-link", headers=family["headers"], json={"origin": bad})
        assert res.status_code == 422, bad


def test_deleting_the_elder_removes_setup_links(client, family, elder, db):
    make_link(client, family, elder)
    assert client.request("DELETE", "/auth/me", headers=family["headers"], json={"confirm": "DELETE"}).status_code == 204
    db.expire_all()
    assert db.scalar(select(SetupLink.id)) is None


# ---------- Weekly summary ----------
SUNDAY = date(2026, 12, 13)


def summary_elder(db):
    elder = Elder(name="Amma", phone="+919876500002", timezone="Asia/Kolkata", checkin_deadline=time(10, 0),
                  created_at=datetime(2026, 11, 1))
    reader = User(email="priya@example.com", name="Priya")
    db.add_all([elder, reader])
    db.flush()
    db.add(CareLink(user_id=reader.id, elder_id=elder.id))
    for d in (8, 9, 11, 12, 13):  # missed Mon 7 and Thu 10
        db.add(CheckIn(elder_id=elder.id, local_date=date(2026, 12, d)))
    med = Medicine(elder_id=elder.id, name="Amlodipine", times="08:00", stock=2, tablets_per_dose=1)
    db.add(med)
    db.flush()
    for d, st in [(8, MedicineLogStatus.taken), (9, MedicineLogStatus.missed), (10, MedicineLogStatus.taken)]:
        db.add(MedicineLog(medicine_id=med.id, elder_id=elder.id, local_date=date(2026, 12, d),
                           scheduled_time=time(8, 0), status=st))
    db.add_all([VoiceCall(elder_id=elder.id, local_date=date(2026, 12, 9), status="done", message="x"),
                VoiceCall(elder_id=elder.id, local_date=date(2026, 12, 10), status="ignored", message="x", attempt=2),
                VoiceCall(elder_id=elder.id, local_date=date(2026, 12, 1), status="done", message="old week")])
    db.add(Alert(elder_id=elder.id, type=AlertType.missed_checkin, created_at=datetime(2026, 12, 10, 6, 0)))
    db.add(Alert(elder_id=elder.id, type=AlertType.sos, created_at=datetime(2026, 12, 1, 6, 0)))  # last week
    db.commit()
    return elder, reader


def test_week_is_counted_and_written_plainly(db):
    elder, reader = summary_elder(db)
    week = summary.collect_week(db, elder, SUNDAY)
    assert [d.day for d in week.missed_days] == [7, 10]
    assert (week.doses_taken, week.doses_missed) == (2, 1)
    assert (week.reminders_done, week.reminders_unanswered) == (1, 1)
    assert week.alerts == {"missed check-in": 1}
    assert week.running_low == [("Amlodipine", 2)]
    subject, body = summary.write_email(week, "Priya")
    assert subject == "Elder Companion: Amma's week (7 Dec to 13 Dec)"
    for line in ["Hi Priya,", "Daily check-in: 5 of 7 days", "No check-in on: Mon 7 Dec, Thu 10 Dec",
                 "Medicines: 2 of 3 doses taken (1 missed)", "Spoken reminders: 1 done, 1 not answered",
                 "Alerts: 1 (1 missed check-in)", "Running low: Amlodipine, about 2 days left"]:
        assert line in body, line


@pytest.fixture()
def sent(monkeypatch):
    out = []

    def fake(to, subject, body, footer):
        out.append((to, subject, body))
        from app.services.notifications import SendResult
        return SendResult(True, "fake")
    monkeypatch.setattr("app.services.notifications.send_email", fake)
    return out


def test_summary_goes_out_once_on_sunday_evening(db, sent):
    elder, reader = summary_elder(db)
    summary.run_summary_cycle(db, datetime(2026, 12, 13, 13, 0))  # 18:30 IST: too early
    summary.run_summary_cycle(db, datetime(2026, 12, 12, 14, 0))  # Saturday 19:30 IST
    assert sent == []
    summary.run_summary_cycle(db, datetime(2026, 12, 13, 13, 31))  # 19:01 IST Sunday
    summary.run_summary_cycle(db, datetime(2026, 12, 13, 13, 32))
    assert len(sent) == 1 and sent[0][0] == "priya@example.com"
    summary.run_summary_cycle(db, datetime(2026, 12, 20, 13, 31))  # next Sunday
    assert len(sent) == 2


def test_summary_skips_people_who_turned_it_off(db, sent):
    elder, reader = summary_elder(db)
    reader.weekly_summary = False
    db.commit()
    summary.run_summary_cycle(db, datetime(2026, 12, 13, 13, 31))
    assert sent == []


def test_turn_off_and_send_now_from_the_app(client, sent):
    fam = email_login(client, "priya@example.com", "Priya")
    elder = client.post("/elders", headers=fam["headers"], json={
        "name": "Amma", "phone": "9876500002", "contacts": [{"name": "Priya", "phone": "9876500001"}]}).json()
    res = client.patch("/auth/me", headers=fam["headers"], json={"weekly_summary": False})
    assert res.status_code == 200 and res.json()["weekly_summary"] is False
    res = client.post(f"/elders/{elder['id']}/weekly-summary/send", headers=fam["headers"])
    assert res.status_code == 200 and res.json()["sent_to"] == "priya@example.com"
    assert "Here's how Amma's week went" in res.json()["body"] and len(sent) == 1
    phone_user = login(client, "9876500001")  # logged in with a number: no email address
    client.post("/elders", headers=phone_user["headers"], json={"name": "Appa", "phone": "9876500004"})
    appa = client.get("/elders", headers=phone_user["headers"]).json()[0]
    assert client.post(f"/elders/{appa['id']}/weekly-summary/send", headers=phone_user["headers"]).status_code == 400


# ---------- Demo mode off without SMS ----------
def test_demo_numbers_only_on_a_developers_computer(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "environment", "development")
    assert client.get("/health").json()["demo_numbers"] is True
    monkeypatch.setattr(s, "environment", "staging")
    assert client.get("/health").json()["demo_numbers"] is False


def test_mobile_login_without_sms_says_what_to_do(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "otp_dev_mode", False)
    monkeypatch.setattr(s, "notify_mode", "live")
    monkeypatch.setattr(s, "fast2sms_api_key", "")
    res = client.post("/auth/request-otp", json={"phone": "9876500002"})
    assert res.status_code == 503 and "QR code" in res.json()["detail"]


# ---------- Login page pictures ----------
@pytest.fixture()
def fake_pictures(monkeypatch):
    calls = []

    def fake(scene):
        calls.append(scene)
        return b"\xff\xd8 jpeg " + str(len(calls)).encode(), "image/jpeg"
    monkeypatch.setattr(photos, "fetch_picture", fake)
    return calls


def test_one_new_picture_a_minute_for_everyone(client, db, fake_pictures):
    assert client.get("/login-photo/latest").json() == {"id": None}
    first = client.post("/login-photo/refresh").json()["id"]
    assert first and client.post("/login-photo/refresh").json()["id"] == first  # too soon: same picture
    assert len(fake_pictures) == 1
    img = client.get(f"/login-photo/{first}")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg" and img.content.startswith(b"\xff\xd8")
    db.get(LoginPhoto, first).created_at = utcnow() - timedelta(minutes=2)
    db.commit()
    second = client.post("/login-photo/refresh").json()["id"]
    assert second != first and client.get("/login-photo/latest").json()["id"] == second


def test_only_the_last_few_pictures_are_kept(client, db, fake_pictures, monkeypatch):
    monkeypatch.setattr(get_settings(), "login_photo_seconds", 0)
    for _ in range(8):
        client.post("/login-photo/refresh")
    db.expire_all()
    assert db.query(LoginPhoto).count() == photos.KEEP


def test_failed_picture_keeps_the_last_one(client, db, monkeypatch, fake_pictures):
    first = client.post("/login-photo/refresh").json()["id"]
    db.get(LoginPhoto, first).created_at = utcnow() - timedelta(minutes=2)
    db.commit()

    def broken(scene):
        raise RuntimeError("Pollinations answered 402")
    monkeypatch.setattr(photos, "fetch_picture", broken)
    assert client.post("/login-photo/refresh").json()["id"] == first
    monkeypatch.setattr(photos, "fetch_picture", lambda s: (b"\xff\xd8 new", "image/jpeg"))
    assert client.post("/login-photo/refresh").json()["id"] != first  # the lock was released


def test_busy_lock_means_no_second_picture(client, db, fake_pictures):
    from app.models import ServerKey
    db.add(ServerKey(name=photos.LOCK, value=utcnow().isoformat()))
    db.commit()
    assert client.post("/login-photo/refresh").json() == {"id": None}
    assert fake_pictures == []


def test_key_goes_in_a_header_never_the_address(monkeypatch):
    monkeypatch.setattr(get_settings(), "pollinations_key", "sk_secret123")
    url, headers = photos.picture_request("a grandmother")
    assert "sk_secret123" not in url and headers == {"Authorization": "Bearer sk_secret123"}
    assert url.startswith("https://gen.pollinations.ai/image/")
    monkeypatch.setattr(get_settings(), "pollinations_key", "")
    url, headers = photos.picture_request("a grandmother")
    assert url.startswith("https://image.pollinations.ai/prompt/") and headers == {}


def test_code_still_works_if_login_fails_halfway(client, monkeypatch):
    """A crash after the code was checked must not use the code up."""
    code = client.post("/auth/request-otp", json={"email": "kishan@example.com"}).json()["dev_otp"]
    import app.routers.auth as auth_router
    real = auth_router.create_access_token
    monkeypatch.setattr(auth_router, "create_access_token", lambda uid: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        client.post("/auth/verify-otp", json={"email": "kishan@example.com", "code": code, "name": "Kishan"})
    monkeypatch.setattr(auth_router, "create_access_token", real)
    res = client.post("/auth/verify-otp", json={"email": "kishan@example.com", "code": code, "name": "Kishan"})
    assert res.status_code == 200, res.text
