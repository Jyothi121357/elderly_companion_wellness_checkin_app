"""Medicine stock: count goes down when taken, refill by tablets or days, low / out-of-stock alerts."""
from sqlalchemy import select

from app.models import Alert, AlertEvent, MedicineLog
from tests.conftest import login


def add_med(client, family, elder, **fields):
    body = {"name": "Metformin", "dose": "500 mg", "times": ["00:00"], "category": "diabetes", **fields}
    res = client.post(f"/elders/{elder['id']}/medicines", headers=family["headers"], json=body)
    assert res.status_code == 201, res.text
    return res.json()


def stock_alerts(db):
    return [(a.rule, a.message) for a in db.scalars(select(Alert).where(Alert.rule.in_(["low_stock", "out_of_stock"])))]


def test_any_name_category_and_days_left(client, family, elder):
    med = add_med(client, family, elder, name="My own BP medicine", category="bp",
                  times=["08:00", "20:00"], tablets_per_dose=1, stock=20)
    assert med["name"] == "My own BP medicine" and med["category"] == "bp"
    assert med["days_left"] == 10 and med["low_stock"] is False  # 20 tablets / 2 a day
    no_stock = add_med(client, family, elder, name="Vitamin")
    assert no_stock["stock"] is None and no_stock["days_left"] is None
    bad = client.post(f"/elders/{elder['id']}/medicines", headers=family["headers"],
                      json={"name": "X", "times": ["08:00"], "category": "magic"})
    assert bad.status_code == 422


def test_taking_a_dose_reduces_stock(client, family, elder):
    med = add_med(client, family, elder, tablets_per_dose=0.5, stock=30)
    e = login(client, "9876500002")
    client.post(f"/elders/{elder['id']}/medicines/{med['id']}/take", headers=e["headers"], json={"scheduled_time": "00:00"})
    meds = client.get(f"/elders/{elder['id']}/medicines", headers=family["headers"]).json()
    assert meds[0]["stock"] == 29.5


def test_refill_by_tablets_or_days(client, family, elder):
    med = add_med(client, family, elder, times=["08:00", "20:00"], stock=10)  # 2 tablets a day
    url = f"/elders/{elder['id']}/medicines/{med['id']}/stock"
    res = client.post(url, headers=family["headers"], json={"tablets": 30})
    assert res.json()["stock"] == 40 and res.json()["days_left"] == 20
    e = login(client, "9876500002")  # the elder can record a purchase too
    res = client.post(url, headers=e["headers"], json={"days": 15})
    assert res.json()["stock"] == 70  # 15 days x 2 a day
    assert client.post(url, headers=family["headers"], json={}).status_code == 422
    assert client.post(url, headers=family["headers"], json={"tablets": 5, "days": 2}).status_code == 422


def test_low_and_out_of_stock_alert_once_then_reset_after_refill(client, family, elder, db):
    med = add_med(client, family, elder, stock=6)  # 1 a day -> 6 days left: no warning yet
    assert stock_alerts(db) == []
    e = login(client, "9876500002")
    take = f"/elders/{elder['id']}/medicines/{med['id']}/take"
    client.post(take, headers=e["headers"], json={"scheduled_time": "00:00"})  # 5 left -> warn
    alerts = stock_alerts(db)
    assert len(alerts) == 1 and alerts[0][0] == "low_stock" and "about 5 days" in alerts[0][1]
    # the first contact was emailed/messaged, with call + WhatsApp links
    event = db.scalars(select(AlertEvent)).first()
    assert event.recipient == "+919876500001" and "wa.me/919876500002" in event.message

    # run it down to zero: only one more alert ("run out"), no repeats
    patch = f"/elders/{elder['id']}/medicines/{med['id']}"
    client.patch(patch, headers=family["headers"], json={"stock": 0.5})
    db.expire_all()
    assert [r for r, _ in stock_alerts(db)] == ["low_stock"]  # already warned about low stock
    # tablets_per_dose 1 > 0.5 left -> taking it empties the strip
    db.query(MedicineLog).delete()  # let today's dose be taken again for the test
    db.commit()
    client.post(take, headers=e["headers"], json={"scheduled_time": "00:00"})
    db.expire_all()
    assert [r for r, _ in stock_alerts(db)] == ["low_stock", "out_of_stock"]

    # refill -> warnings reset; running low again warns again
    client.post(f"/elders/{elder['id']}/medicines/{med['id']}/stock", headers=family["headers"], json={"tablets": 30})
    client.patch(patch, headers=family["headers"], json={"stock": 3})
    db.expire_all()
    assert [r for r, _ in stock_alerts(db)] == ["low_stock", "out_of_stock", "low_stock"]


def test_adding_a_medicine_that_is_already_low_warns(client, family, elder, db):
    add_med(client, family, elder, stock=2)
    assert [r for r, _ in stock_alerts(db)] == ["low_stock"]


def test_alert_messages_include_call_and_whatsapp(client, family, elder):
    e = login(client, "9876500002")
    alert = client.post(f"/elders/{elder['id']}/sos", headers=e["headers"], json={}).json()
    assert "Call Amma: +919876500002" in alert["message"] and "https://wa.me/919876500002" in alert["message"]
