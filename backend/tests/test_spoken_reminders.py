"""Spoken reminders: said aloud on the elder's device, Done button, repeat, family alert, phone notifications."""
from datetime import datetime, time

import pytest
from sqlalchemy import select

from app.models import (Alert, CheckIn, Elder, EmergencyContact, Medicine, MedicineLog, PushSubscription,
                        VoiceCall, VoiceReminder)
from app.services import push
from app.services.voice import run_voice_cycle
from tests.conftest import login


# ---------- Setting up reminders (family) ----------
def test_reminder_api_and_test_on_elder_device(client, family, elder):
    url = f"/elders/{elder['id']}/voice/reminders"
    e = login(client, "9876500002")
    assert client.post(url, headers=e["headers"], json={"label": "X", "kind": "checkin", "times": ["08:00"]}).status_code == 403
    assert client.post(url, headers=family["headers"],
                       json={"label": "X", "kind": "custom", "times": ["08:00"]}).status_code == 422  # no message
    assert client.post(url, headers=family["headers"],
                       json={"label": "X", "times": ["08:00"], "language": "fr"}).status_code == 422

    res = client.post(url, headers=family["headers"], json={
        "label": "Morning check-in", "kind": "checkin", "language": "kn", "times": ["21:00", "08:00"], "days": [0, 2, 4]})
    assert res.status_code == 201, res.text
    r = res.json()
    assert r["times"] == ["08:00", "21:00"] and r["days"] == [0, 2, 4]
    assert "Amma" in r["preview"] and "ಆಯಿತು" in r["preview"]  # Kannada message names the Done button

    # Family sends a test: it waits for the elder's screen
    test = client.post(f"{url}/{r['id']}/test", headers=family["headers"]).json()
    assert test["status"] == "pending" and test["attempt"] == 0
    due = client.get(f"/elders/{elder['id']}/voice/due", headers=e["headers"]).json()
    assert len(due) == 1 and due[0]["done_word"] == "ಆಯಿತು" and due[0]["label"] == "Morning check-in"

    pid = due[0]["id"]
    prompt_url = f"/elders/{elder['id']}/voice/prompts/{pid}"
    assert client.post(f"{prompt_url}/done", headers=family["headers"]).status_code == 403  # only the elder
    assert client.post(f"{prompt_url}/spoken", headers=e["headers"]).json()["status"] == "spoken"
    assert client.post(f"{prompt_url}/done", headers=e["headers"]).status_code == 200
    assert client.post(f"{prompt_url}/done", headers=e["headers"]).status_code == 409
    assert client.get(f"/elders/{elder['id']}/voice/due", headers=e["headers"]).json() == []

    # A test reminder doesn't count as a check-in
    status = client.get(f"/elders/{elder['id']}/status", headers=family["headers"]).json()
    assert status["checked_in_today"] is False
    history = client.get(f"/elders/{elder['id']}/voice/calls", headers=family["headers"]).json()
    assert [h["status"] for h in history] == ["done"]
    assert client.delete(f"{url}/{r['id']}", headers=family["headers"]).status_code == 204


def test_medicine_message_names_the_medicines(client, family, elder):
    client.post(f"/elders/{elder['id']}/medicines", headers=family["headers"],
                json={"name": "Metformin", "times": ["08:00"]})
    r = client.post(f"/elders/{elder['id']}/voice/reminders", headers=family["headers"],
                    json={"label": "Tablets", "kind": "medicine", "language": "en", "times": ["08:00"]}).json()
    assert "Metformin" in r["preview"] and "Done" in r["preview"]


# ---------- Scheduler ----------
def make_elder_with_reminder(db, **reminder):
    elder = Elder(name="Amma", phone="+919876500002", timezone="Asia/Kolkata",
                  checkin_deadline=time(10, 0), created_at=datetime(2026, 11, 1))
    elder.contacts = [EmergencyContact(name="Priya", phone="+919876500001", priority=1)]
    db.add(elder)
    db.flush()
    fields = dict(label="Morning check-in", kind="checkin", language="kn", times="08:00", days="0123456",
                  created_at=datetime(2026, 11, 1))
    fields.update(reminder)
    r = VoiceReminder(elder_id=elder.id, **fields)
    db.add(r)
    db.commit()
    return elder, r


def test_reminder_is_queued_at_the_time_once(db):
    make_elder_with_reminder(db)
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 29))  # 07:59 IST
    assert db.scalars(select(VoiceCall)).all() == []
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 31))  # 08:01 -> queued for the elder's screen
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 35))  # not again
    prompts = db.scalars(select(VoiceCall)).all()
    assert len(prompts) == 1 and prompts[0].status == "pending" and "ನಮಸ್ಕಾರ" in prompts[0].message


def test_skips_days_not_chosen_and_late_starts(db):
    elder, r = make_elder_with_reminder(db)
    r.days = "0"  # Mondays only; 1 Dec 2026 is a Tuesday
    db.commit()
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 31))
    assert db.scalars(select(VoiceCall)).all() == []
    r.days = "0123456"
    db.commit()
    run_voice_cycle(db, datetime(2026, 12, 1, 6, 0))  # 11:30 - more than 30 min late: skip
    assert db.scalars(select(VoiceCall)).all() == []


def test_ignored_reminder_repeats_then_tells_family(db):
    make_elder_with_reminder(db)
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 31))  # 08:01 said
    first = db.scalars(select(VoiceCall)).one()
    first.created_at = datetime(2026, 12, 1, 2, 31)
    first.status = "spoken"  # the screen said it, nobody tapped Done
    db.commit()
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 36))  # too soon to repeat (10 min)
    assert len(db.scalars(select(VoiceCall)).all()) == 1
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 42))  # repeat
    second = db.scalars(select(VoiceCall).where(VoiceCall.attempt == 2)).one()
    assert db.get(VoiceCall, first.id).status == "repeated" and second.status == "pending"
    second.created_at = datetime(2026, 12, 1, 2, 42)
    db.commit()
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 50))  # still within the wait
    assert db.scalars(select(Alert)).all() == []
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 53))  # family told, once
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 58))
    alerts = db.scalars(select(Alert).where(Alert.rule == "voice_unanswered")).all()
    assert len(alerts) == 1 and "said twice" in alerts[0].message and alerts[0].escalation_level == 1
    assert db.get(VoiceCall, second.id).status == "ignored"


def test_done_after_first_reminder_stops_the_repeat(db):
    elder, _ = make_elder_with_reminder(db)
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 31))
    first = db.scalars(select(VoiceCall)).one()
    first.status = "done"
    db.commit()
    run_voice_cycle(db, datetime(2026, 12, 1, 3, 0))
    assert len(db.scalars(select(VoiceCall)).all()) == 1 and db.scalars(select(Alert)).all() == []


# ---------- Done button: check-in and medicines ----------
def test_done_on_checkin_reminder_counts_as_checkin(client, family, elder):
    e = login(client, "9876500002")
    r = client.post(f"/elders/{elder['id']}/voice/reminders", headers=family["headers"],
                    json={"label": "Check-in", "kind": "checkin", "times": ["00:00"]}).json()
    from tests.conftest import TestingSession
    from app.services.escalation import elder_local_now
    from app.models import utcnow
    with TestingSession() as s:
        el = s.get(Elder, elder["id"])
        s.add(VoiceCall(reminder_id=r["id"], elder_id=el.id, local_date=elder_local_now(el, utcnow()).date(),
                        scheduled_time=time(0, 0), attempt=1, status="spoken", language="en", message="hi"))
        s.commit()
    pid = client.get(f"/elders/{elder['id']}/voice/due", headers=e["headers"]).json()[0]["id"]
    client.post(f"/elders/{elder['id']}/voice/prompts/{pid}/done", headers=e["headers"])
    status = client.get(f"/elders/{elder['id']}/status", headers=family["headers"]).json()
    assert status["checked_in_today"] is True and status["last_checkin"]["method"] == "voice"


def test_done_on_medicine_reminder_marks_doses_taken(db):
    elder, r = make_elder_with_reminder(db, kind="medicine", language="en")
    db.add(Medicine(elder_id=elder.id, name="Metformin", times="08:00", stock=10, tablets_per_dose=1))
    db.add(Medicine(elder_id=elder.id, name="Night pill", times="21:00"))
    db.commit()
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 31))
    prompt = db.scalars(select(VoiceCall)).one()
    assert "Metformin" in prompt.message and "Night pill" not in prompt.message

    from app.services.voice import mark_done
    mark_done(db, prompt, elder)
    db.commit()
    logs = db.scalars(select(MedicineLog)).all()
    assert len(logs) == 1 and logs[0].status.value == "taken" and logs[0].scheduled_time == time(8, 0)
    assert db.scalars(select(Medicine).where(Medicine.name == "Metformin")).one().stock == 9
    assert db.scalars(select(CheckIn)).all() == []  # a medicine reminder isn't a check-in


# ---------- Phone notifications (Web Push, faked) ----------
@pytest.fixture()
def fake_webpush(monkeypatch):
    sent = []

    def fake(subscription_info, data, vapid_private_key=None, vapid_claims=None, ttl=0, headers=None):
        if "gone" in subscription_info["endpoint"]:
            class Gone:
                status_code = 410
            raise push.WebPushException("gone", response=Gone())
        sent.append({"endpoint": subscription_info["endpoint"], "data": data, "claims": vapid_claims,
                     "headers": headers})
    monkeypatch.setattr(push, "webpush", fake)
    return sent


def test_push_key_and_subscribe(client, family, elder):
    key = client.get("/push/key").json()["public_key"]
    assert len(key) == 87 and "=" not in key  # 65-byte public key, base64url
    assert client.get("/push/key").json()["public_key"] == key  # made once, then kept
    e = login(client, "9876500002")
    body = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "p" * 20, "auth": "a" * 10}}
    assert client.post("/push/subscribe", json=body).status_code == 401
    assert client.post("/push/subscribe", headers=e["headers"], json=body).status_code == 204
    assert client.post("/push/subscribe", headers=e["headers"], json=body).status_code == 204  # no duplicate


def test_reminder_wakes_the_phone_and_drops_dead_subscriptions(db, fake_webpush):
    from app.models import User, UserRole
    user = User(phone="+919876500002", role=UserRole.elder)
    db.add(user)
    db.flush()
    elder, _ = make_elder_with_reminder(db)
    elder.user_id = user.id
    db.add_all([PushSubscription(user_id=user.id, endpoint="https://push.example/ok", p256dh="p", auth="a"),
                PushSubscription(user_id=user.id, endpoint="https://push.example/gone", p256dh="p", auth="a")])
    db.commit()
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 31))
    assert len(fake_webpush) == 1 and "Morning check-in" in fake_webpush[0]["data"]
    assert fake_webpush[0]["claims"]["sub"].startswith("mailto:")
    assert [s.endpoint for s in db.scalars(select(PushSubscription))] == ["https://push.example/ok"]
    assert "1 device" in db.scalars(select(VoiceCall)).one().detail


# ---------- Typed or recorded messages, delivery choices, "just once" ----------
def test_custom_message_delivery_and_recording(client, family, elder):
    url = f"/elders/{elder['id']}/voice/reminders"
    r = client.post(url, headers=family["headers"], json={
        "label": "Water", "kind": "custom", "message": "  Amma, please drink water  ", "times": ["15:00"]}).json()
    assert r["delivery"] == "voice" and r["preview"] == "Amma, please drink water" and r["has_recording"] is False
    assert client.post(url, headers=family["headers"], json={
        "label": "X", "kind": "custom", "times": ["15:00"], "delivery": "loud"}).status_code == 422

    # A recorded message needs no typed text
    rec = client.post(url, headers=family["headers"], json={
        "label": "From Ravi", "kind": "custom", "times": ["18:00"], "with_recording": True}).json()
    assert rec["preview"] == "From Ravi"
    rurl = f"{url}/{rec['id']}/recording"
    audio = b"\x1aE\xdf\xa3" + b"0" * 2000  # looks like a small webm file
    e = login(client, "9876500002")
    assert client.put(rurl, headers={**e["headers"], "Content-Type": "audio/webm"}, content=audio).status_code == 403
    assert client.put(rurl, headers={**family["headers"], "Content-Type": "text/plain"}, content=b"hi").status_code == 415
    too_big = b"0" * 1_000_001
    assert client.put(rurl, headers={**family["headers"], "Content-Type": "audio/webm"}, content=too_big).status_code == 413
    saved = client.put(rurl, headers={**family["headers"], "Content-Type": "audio/webm;codecs=opus"}, content=audio)
    assert saved.status_code == 200 and saved.json()["has_recording"] is True

    # Both the family and the elder can play it
    for who in (family, e):
        got = client.get(rurl, headers=who["headers"])
        assert got.status_code == 200 and got.content == audio and got.headers["content-type"] == "audio/webm"

    # The elder's screen is told to play the recording
    client.post(f"{url}/{rec['id']}/test", headers=family["headers"])
    due = client.get(f"/elders/{elder['id']}/voice/due", headers=e["headers"]).json()[0]
    assert due["delivery"] == "voice" and due["has_recording"] is True and due["reminder_id"] == rec["id"]

    # Removing the recording: the voice assistant reads the label instead
    after = client.delete(rurl, headers=family["headers"]).json()
    assert after["has_recording"] is False and after["delivery"] == "voice" and after["preview"] == "From Ravi"
    assert client.get(rurl, headers=family["headers"]).status_code == 404

    # Change how it's delivered
    upd = client.patch(f"{url}/{r['id']}", headers=family["headers"], json={"delivery": "text"}).json()
    assert upd["delivery"] == "text"
    assert client.patch(f"{url}/{r['id']}", headers=family["headers"], json={"message": "   "}).status_code == 422


def test_just_once_reminder_fires_only_on_its_date(db):
    from datetime import date
    elder, r = make_elder_with_reminder(db, kind="custom", message="Doctor at 4", times="08:00",
                                        once_date=date(2026, 12, 2))
    run_voice_cycle(db, datetime(2026, 12, 1, 2, 31))  # the day before
    assert db.scalars(select(VoiceCall)).all() == []
    run_voice_cycle(db, datetime(2026, 12, 2, 2, 31))  # on the day
    assert len(db.scalars(select(VoiceCall)).all()) == 1
    run_voice_cycle(db, datetime(2026, 12, 3, 2, 31))  # day after: switched off, nothing new
    assert len(db.scalars(select(VoiceCall)).all()) == 1 and db.get(VoiceReminder, r.id).is_active is False


def test_once_and_repeat_switch(client, family, elder):
    url = f"/elders/{elder['id']}/voice/reminders"
    r = client.post(url, headers=family["headers"], json={
        "label": "Doctor", "kind": "custom", "message": "Doctor today at 4", "times": ["14:00"],
        "once_date": "2026-12-15"}).json()
    assert r["once_date"] == "2026-12-15"
    back = client.patch(f"{url}/{r['id']}", headers=family["headers"], json={"repeat": True, "days": [0, 3]}).json()
    assert back["once_date"] is None and back["days"] == [0, 3]


# ---------- Two options and translation ----------
def test_only_voice_or_text(client, family, elder):
    url = f"/elders/{elder['id']}/voice/reminders"
    base = {"label": "Water", "message": "Drink water", "times": ["10:00"]}
    for old in ("both", "speak", "recording"):
        assert client.post(url, headers=family["headers"], json={**base, "delivery": old}).status_code == 422
    assert client.post(url, headers=family["headers"], json={**base, "delivery": "text"}).json()["delivery"] == "text"


def test_message_is_translated_for_the_elder(client, family, elder, fake_translation):
    url = f"/elders/{elder['id']}/voice/reminders"
    # The family checks a translation first...
    t = client.post(f"/elders/{elder['id']}/voice/translate", headers=family["headers"],
                    json={"text": "Please take your BP tablet now", "source": "en", "target": "kn"}).json()
    assert t == {"text": "[kn] Please take your BP tablet now", "provider": "mymemory"}
    # ...corrects it, and saves: the elder gets exactly the checked words
    r = client.post(url, headers=family["headers"], json={
        "label": "BP tablet", "message": "Please take your BP tablet now", "source_language": "en",
        "language": "kn", "translated": "ದಯವಿಟ್ಟು ಈಗ ನಿಮ್ಮ ಬಿಪಿ ಮಾತ್ರೆ ತೆಗೆದುಕೊಳ್ಳಿ", "times": ["07:45"]}).json()
    assert r["preview"] == "ದಯವಿಟ್ಟು ಈಗ ನಿಮ್ಮ ಬಿಪಿ ಮಾತ್ರೆ ತೆಗೆದುಕೊಳ್ಳಿ" and r["message"] == "Please take your BP tablet now"

    # Saved without checking: translated automatically
    auto = client.post(url, headers=family["headers"], json={
        "label": "Walk", "message": "Time for your walk", "language": "hi", "times": ["17:00"]}).json()
    assert auto["preview"] == "[hi] Time for your walk"
    # Changing the language translates again
    upd = client.patch(f"{url}/{auto['id']}", headers=family["headers"], json={"language": "fr"}).json()
    assert upd["preview"] == "[fr] Time for your walk"
    # The elder's screen gets the translated words
    client.post(f"{url}/{r['id']}/test", headers=family["headers"])
    e = login(client, "9876500002")
    due = client.get(f"/elders/{elder['id']}/voice/due", headers=e["headers"]).json()[0]
    assert due["message"] == "ದಯವಿಟ್ಟು ಈಗ ನಿಮ್ಮ ಬಿಪಿ ಮಾತ್ರೆ ತೆಗೆದುಕೊಳ್ಳಿ" and due["language"] == "kn" and due["done_word"] == "ಆಯಿತು"


def test_translation_failure_keeps_the_original(client, family, elder, monkeypatch):
    from app.services import translate as tr

    def broken(text, source, target):
        raise tr.TranslationError("MyMemory: quota reached")
    monkeypatch.setattr(tr, "_mymemory", broken)
    res = client.post(f"/elders/{elder['id']}/voice/translate", headers=family["headers"],
                      json={"text": "Hello", "source": "en", "target": "ta"})
    assert res.status_code == 502 and "type the translation yourself" in res.json()["detail"]
    r = client.post(f"/elders/{elder['id']}/voice/reminders", headers=family["headers"], json={
        "label": "Hi", "message": "Hello Amma", "language": "ta", "times": ["09:00"]}).json()
    assert r["preview"] == "Hello Amma"  # still delivered, in the original words


def test_bhashini_for_indian_languages_mymemory_for_foreign(monkeypatch, fake_translation):
    from app.config import get_settings
    from app.services.translate import translate
    assert translate("Hi", "en", "kn").provider == "mymemory"  # no Bhashini key yet
    monkeypatch.setattr(get_settings(), "bhashini_inference_api_key", "test-key")
    assert translate("Hi", "en", "kn").text == "[bhashini-kn] Hi"
    assert translate("Hi", "en", "fr").provider == "mymemory"  # foreign language
    assert translate("Hi", "kn", "kn").provider == "same language"


def test_bhashini_error_falls_back_to_mymemory(monkeypatch, fake_translation):
    from app.config import get_settings
    from app.services import translate as tr
    monkeypatch.setattr(get_settings(), "bhashini_inference_api_key", "test-key")

    def down(*a):
        raise tr.TranslationError("Bhashini: HTTP 503")
    monkeypatch.setattr(tr, "_bhashini", down)
    assert tr.translate("Hi", "en", "te").text == "[te] Hi"


def test_mymemory_request_and_long_messages(monkeypatch):
    """The real MyMemory function, with the internet replaced by a fake server."""
    import httpx
    from app.config import get_settings
    from app.services import translate as tr
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json={"responseStatus": 200,
                                         "responseData": {"translatedText": "T" + str(len(seen))}})
    real_client = httpx.Client
    monkeypatch.setattr(tr.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(get_settings(), "translate_contact_email", "family@example.com")
    from tests.conftest import REAL_MYMEMORY as real
    long = "This is one sentence. " * 40  # about 880 characters
    out = real(long, "en", "kn")
    assert len(seen) >= 2 and out == " ".join(f"T{i}" for i in range(1, len(seen) + 1))
    assert all(p["langpair"] == "en|kn" and p["de"] == "family@example.com" for p in seen)
    assert all(len(p["q"].encode()) <= 500 for p in seen)


def test_times_written_any_common_way(client, family, elder):
    url = f"/elders/{elder['id']}/voice/reminders"
    base = {"label": "T", "message": "Hello"}
    cases = {"6:40pm": ["18:40"], "18:34pm": ["18:34"], "6:40 PM": ["18:40"], "8 am": ["08:00"], "8.30": ["08:30"],
             "12:15am": ["00:15"], "12 pm": ["12:00"], "21:00": ["21:00"]}
    for written, expected in cases.items():
        r = client.post(url, headers=family["headers"], json={**base, "times": [written]})
        assert r.status_code == 201, (written, r.text)
        assert r.json()["times"] == expected, written
    # what an older page sends for "6:40 pm, 7 am"
    r = client.post(url, headers=family["headers"], json={**base, "times": ["6:40", "pm", "7", "am"]})
    assert r.json()["times"] == ["07:00", "18:40"]
    for bad in ("25:00", "abc", "0pm"):
        r = client.post(url, headers=family["headers"], json={**base, "times": [bad]})
        assert r.status_code == 422 and "isn't a time" in r.text, bad


def test_prompt_carries_the_typed_words_for_phones_without_that_voice(client, family, elder):
    """If the phone can't speak the elder's language, it can read what the family typed instead."""
    r = client.post(f"/elders/{elder['id']}/voice/reminders", headers=family["headers"], json={
        "label": "BP tablet", "message": "take the bp tablet", "source_language": "en",
        "translated": "ಬಿಪಿ ಮಾತ್ರೆ ತೆಗೆದುಕೊಳ್ಳಿ",
        "times": ["21:13"], "delivery": "voice"}).json()
    client.post(f"/elders/{elder['id']}/voice/reminders/{r['id']}/test", headers=family["headers"])
    amma = login(client, "9876500002")
    [p] = client.get(f"/elders/{elder['id']}/voice/due", headers=amma["headers"]).json()
    assert p["message"] == "ಬಿಪಿ ಮಾತ್ರೆ ತೆಗೆದುಕೊಳ್ಳಿ"
    assert p["original"] == "take the bp tablet" and p["original_language"] == "en"
