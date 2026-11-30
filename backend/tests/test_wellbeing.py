"""Tests for medicines (API, reminders, missed doses) and the nightly wellbeing rules.

Elder timezone: Asia/Kolkata (UTC+5:30). Times below are UTC; comments show IST.
"""
from datetime import date, datetime, time

from sqlalchemy import select

from app.models import (Alert, AlertEvent, CheckIn, Elder, EmergencyContact, Medicine, MedicineLog,
                        MedicineLogStatus, Mood)
from app.services.medicines import run_medicine_cycle, todays_doses
from app.services.wellbeing import run_wellbeing_cycle
from tests.conftest import login

NIGHT = datetime(2026, 12, 3, 16, 0)  # 21:30 IST on 3 Dec


def make_elder(db):
    elder = Elder(name="Amma", phone="+919876500002", timezone="Asia/Kolkata",
                  checkin_deadline=time(10, 0), created_at=datetime(2026, 11, 1))
    elder.contacts = [
        EmergencyContact(name="Priya", phone="+919876500001", priority=1),
        EmergencyContact(name="Ravi", phone="+919876500003", priority=2),
    ]
    db.add(elder)
    db.commit()
    return elder


def add_checkin(db, elder, day, **fields):
    db.add(CheckIn(elder_id=elder.id, local_date=day, created_at=datetime(day.year, day.month, day.day, 3, 0), **fields))
    db.commit()


def log_statuses(db):
    return {log.scheduled_time: log.status.value for log in db.scalars(select(MedicineLog))}


def alert_rules(db):
    return sorted(a.rule for a in db.scalars(select(Alert)))


# ---------- Medicine API ----------
def test_medicine_api(client, family, elder):
    e = login(client, "9876500002")
    url = f"/elders/{elder['id']}/medicines"

    # only family can add medicines
    assert client.post(url, headers=e["headers"], json={"name": "X", "times": ["08:00"]}).status_code == 403
    assert client.post(url, headers=family["headers"], json={"name": "X", "times": []}).status_code == 422

    res = client.post(url, headers=family["headers"], json={
        "name": "BP tablet", "dose": "1 tablet", "times": ["20:00", "00:00", "20:00"], "instructions": "after food"})
    assert res.status_code == 201, res.text
    med = res.json()
    assert med["times"] == ["00:00", "20:00"]  # sorted, duplicates removed

    today = client.get(f"{url}/today", headers=e["headers"]).json()
    assert today[0]["scheduled_time"] == "00:00:00" and today[0]["status"] == "due"

    take = f"{url}/{med['id']}/take"
    res = client.post(take, headers=e["headers"], json={"scheduled_time": "00:00"})
    assert res.status_code == 200 and res.json()["status"] == "taken"
    assert client.post(take, headers=e["headers"], json={"scheduled_time": "00:00"}).status_code == 409
    assert client.post(take, headers=e["headers"], json={"scheduled_time": "09:00"}).status_code == 400

    res = client.patch(f"{url}/{med['id']}", headers=family["headers"], json={"times": ["09:00"]})
    assert res.json()["times"] == ["09:00"]
    assert client.delete(f"{url}/{med['id']}", headers=family["headers"]).status_code == 204
    assert client.get(url, headers=family["headers"]).json() == []


# ---------- Reminders & missed doses ----------
def test_reminder_then_missed(db):
    elder = make_elder(db)
    db.add(Medicine(elder_id=elder.id, name="BP tablet", dose="1 tablet", times="08:00,20:00",
                    created_at=datetime(2026, 11, 1)))
    db.commit()

    run_medicine_cycle(db, datetime(2026, 12, 1, 2, 29))  # 07:59 - too early
    assert log_statuses(db) == {}

    run_medicine_cycle(db, datetime(2026, 12, 1, 2, 31))  # 08:01 - reminder
    assert log_statuses(db) == {time(8, 0): "reminded"}
    assert [d.status for d in todays_doses(db, elder, datetime(2026, 12, 1, 2, 31))] == ["due", "upcoming"]

    run_medicine_cycle(db, datetime(2026, 12, 1, 2, 40))  # no second reminder
    assert len(db.scalars(select(MedicineLog)).all()) == 1

    run_medicine_cycle(db, datetime(2026, 12, 1, 3, 31))  # 09:01 - an hour late, missed
    assert log_statuses(db) == {time(8, 0): "missed"}

    run_medicine_cycle(db, datetime(2026, 12, 1, 17, 0))  # 22:30 - server was off at 20:00, catches up
    assert log_statuses(db) == {time(8, 0): "missed", time(20, 0): "missed"}


def test_medicine_added_after_dose_time_is_not_missed(db):
    elder = make_elder(db)
    db.add(Medicine(elder_id=elder.id, name="BP", times="08:00", created_at=datetime(2026, 12, 1, 6, 0)))  # added 11:30
    db.commit()
    run_medicine_cycle(db, datetime(2026, 12, 1, 8, 0))
    assert log_statuses(db) == {}


# ---------- Wellbeing rules ----------
def test_low_mood_alerts_first_contact_once(db):
    elder = make_elder(db)
    for d in (1, 2, 3):
        add_checkin(db, elder, date(2026, 12, d), mood=Mood.low)

    run_wellbeing_cycle(db, datetime(2026, 12, 3, 15, 0))  # 20:30 - before the 21:00 check
    assert alert_rules(db) == []

    run_wellbeing_cycle(db, NIGHT)
    assert alert_rules(db) == ["low_mood"]
    assert [e.recipient for e in db.scalars(select(AlertEvent))] == ["+919876500001"]

    run_wellbeing_cycle(db, NIGHT)  # same night: no duplicate
    add_checkin(db, elder, date(2026, 12, 4), mood=Mood.low)
    run_wellbeing_cycle(db, datetime(2026, 12, 4, 16, 0))  # next night: still in cooldown
    assert alert_rules(db) == ["low_mood"]


def test_two_low_days_are_not_enough(db):
    elder = make_elder(db)
    add_checkin(db, elder, date(2026, 12, 1), mood=Mood.good)
    add_checkin(db, elder, date(2026, 12, 2), mood=Mood.low)
    add_checkin(db, elder, date(2026, 12, 3), mood=Mood.low)
    run_wellbeing_cycle(db, NIGHT)
    assert alert_rules(db) == []


def test_later_checkin_replaces_earlier_one(db):
    elder = make_elder(db)
    for d in (1, 2, 3):
        add_checkin(db, elder, date(2026, 12, d), mood=Mood.low)
    db.add(CheckIn(elder_id=elder.id, local_date=date(2026, 12, 3), created_at=datetime(2026, 12, 3, 10, 0), mood=Mood.good))
    db.commit()
    run_wellbeing_cycle(db, NIGHT)
    assert alert_rules(db) == []


def test_missed_medicine_poor_sleep_and_pain(db):
    elder = make_elder(db)
    med = Medicine(elder_id=elder.id, name="BP", times="08:00", created_at=datetime(2026, 11, 1))
    db.add(med)
    db.flush()
    for d in (1, 2):
        db.add(MedicineLog(medicine_id=med.id, elder_id=elder.id, local_date=date(2026, 12, d),
                           scheduled_time=time(8, 0), status=MedicineLogStatus.missed))
    add_checkin(db, elder, date(2026, 11, 30), slept_well=False)
    for d in (1, 2, 3):
        add_checkin(db, elder, date(2026, 12, d), slept_well=False, pain=True)

    run_wellbeing_cycle(db, NIGHT)
    assert alert_rules(db) == ["missed_medicine", "poor_sleep", "repeated_pain"]