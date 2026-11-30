"""Tests for the missed check-in ladder, using fixed clock times.

Elder timezone: Asia/Kolkata (UTC+5:30), deadline 10:00 IST = 04:30 UTC.
Escalation step: 30 minutes.
"""
from datetime import date, datetime, time

from sqlalchemy import select

from app.models import Alert, AlertEvent, AlertStatus, CheckIn, Elder, EmergencyContact
from app.services.escalation import run_escalation_cycle

DAY = date(2026, 12, 1)


def utc(h, m):
    return datetime(2026, 12, 1, h, m)


def make_elder(db):
    elder = Elder(name="Amma", phone="+919876500002", timezone="Asia/Kolkata",
                  checkin_deadline=time(10, 0), created_at=datetime(2026, 11, 1))
    elder.contacts = [
        EmergencyContact(name="Priya", phone="+919876500001", priority=1),
        EmergencyContact(name="Ravi", phone="+919876500003", priority=2, whatsapp_enabled=False),
    ]
    db.add(elder)
    db.commit()
    return elder


def get_alert(db, elder):
    return db.scalars(select(Alert).where(Alert.elder_id == elder.id)).first()


def recipients(db, alert):
    return [e.recipient for e in db.scalars(select(AlertEvent).where(AlertEvent.alert_id == alert.id, AlertEvent.success))]


def test_nothing_before_deadline(db):
    elder = make_elder(db)
    run_escalation_cycle(db, utc(4, 29))  # 09:59 IST
    assert get_alert(db, elder) is None


def test_full_ladder(db):
    elder = make_elder(db)

    run_escalation_cycle(db, utc(4, 31))  # 10:01 IST -> remind elder
    alert = get_alert(db, elder)
    assert alert.escalation_level == 0
    assert recipients(db, alert) == ["+919876500002"]

    run_escalation_cycle(db, utc(4, 45))  # nothing new within the step
    db.refresh(alert)
    assert alert.escalation_level == 0

    run_escalation_cycle(db, utc(5, 1))  # 10:31 -> contact 1
    db.refresh(alert)
    assert alert.escalation_level == 1
    assert recipients(db, alert)[-1] == "+919876500001"

    run_escalation_cycle(db, utc(5, 31))  # 11:01 -> contact 2
    db.refresh(alert)
    assert alert.escalation_level == 2
    assert recipients(db, alert)[-1] == "+919876500003"

    run_escalation_cycle(db, utc(8, 0))  # no more contacts -> no more messages
    db.refresh(alert)
    assert alert.escalation_level == 2
    assert len(recipients(db, alert)) == 3


def test_server_down_catches_up(db):
    elder = make_elder(db)
    run_escalation_cycle(db, utc(5, 40))  # first run already 70 min late
    alert = get_alert(db, elder)
    assert alert.escalation_level == 2
    assert recipients(db, alert) == ["+919876500002", "+919876500001", "+919876500003"]


def test_checked_in_means_no_alert(db):
    elder = make_elder(db)
    db.add(CheckIn(elder_id=elder.id, local_date=DAY, created_at=utc(3, 0)))
    db.commit()
    run_escalation_cycle(db, utc(6, 0))
    assert get_alert(db, elder) is None


def test_acknowledged_stops_escalation(db):
    elder = make_elder(db)
    run_escalation_cycle(db, utc(4, 31))
    alert = get_alert(db, elder)
    alert.status = AlertStatus.acknowledged
    db.commit()
    run_escalation_cycle(db, utc(6, 0))
    db.refresh(alert)
    assert alert.escalation_level == 0


def test_elder_added_after_deadline_not_alerted_that_day(db):
    elder = make_elder(db)
    elder.created_at = utc(6, 0)  # added at 11:30 IST
    db.commit()
    run_escalation_cycle(db, utc(7, 0))
    assert get_alert(db, elder) is None
    run_escalation_cycle(db, datetime(2026, 12, 2, 4, 31))  # next day it works
    assert get_alert(db, elder) is not None


def test_whatsapp_skipped_when_disabled(db):
    elder = make_elder(db)
    run_escalation_cycle(db, utc(5, 31))
    alert = get_alert(db, elder)
    ravi_events = db.scalars(select(AlertEvent).where(AlertEvent.alert_id == alert.id,
                                                      AlertEvent.recipient == "+919876500003")).all()
    assert ravi_events[0].channel == "sms"


def test_inactive_elder_skipped(db):
    elder = make_elder(db)
    elder.is_active = False
    db.commit()
    run_escalation_cycle(db, utc(6, 0))
    assert get_alert(db, elder) is None
