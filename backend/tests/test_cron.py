"""/cron/tick: the every-minute checks called from outside, for hosts like Vercel."""
import pytest

from app.config import get_settings
from app.services import scheduler


@pytest.fixture()
def ticks(monkeypatch):
    calls = []
    monkeypatch.setattr("app.routers.cron.run_all_cycles", lambda: calls.append(1))
    return calls


def test_tick_needs_the_secret(client, ticks, monkeypatch):
    monkeypatch.setattr(get_settings(), "cron_secret", "")
    assert client.get("/cron/tick?key=x").status_code == 503  # not set up on the server
    monkeypatch.setattr(get_settings(), "cron_secret", "s3cret-value")
    assert client.get("/cron/tick").status_code == 401
    assert client.get("/cron/tick?key=wrong").status_code == 401
    assert client.get("/cron/tick", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert ticks == []


def test_tick_runs_the_checks(client, ticks, monkeypatch):
    monkeypatch.setattr(get_settings(), "cron_secret", "s3cret-value")
    res = client.get("/cron/tick?key=s3cret-value")
    assert res.status_code == 200 and res.json()["ok"] is True
    assert client.post("/cron/tick", headers={"Authorization": "Bearer s3cret-value"}).status_code == 200
    assert len(ticks) == 2


def test_tick_really_runs_every_cycle(client, monkeypatch, db):
    from tests.conftest import TestingSession
    monkeypatch.setattr(get_settings(), "cron_secret", "s3cret-value")
    monkeypatch.setattr(scheduler, "SessionLocal", TestingSession)
    ran = []
    for name in ("run_escalation_cycle", "run_medicine_cycle", "run_wellbeing_cycle", "run_voice_cycle"):
        monkeypatch.setattr(scheduler, name, lambda db, _n=name: ran.append(_n))
    assert client.get("/cron/tick?key=s3cret-value").status_code == 200
    assert len(ran) == 4


def test_built_in_clock_stays_off_on_vercel(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    scheduler.start_scheduler()
    assert scheduler._scheduler is None
