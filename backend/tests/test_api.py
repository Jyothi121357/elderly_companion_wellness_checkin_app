from tests.conftest import login


def test_health(client):
    health = client.get("/health").json()
    assert health["status"] == "ok" and health["demo_mode"] is True


def test_otp_login_and_me(client):
    data = login(client, "98765 43210", "Leo")
    assert data["user"]["phone"] == "+919876543210"
    me = client.get("/auth/me", headers=data["headers"]).json()
    assert me["name"] == "Leo" and me["role"] == "family"


def test_wrong_otp_rejected(client):
    client.post("/auth/request-otp", json={"phone": "9876543210"})
    res = client.post("/auth/verify-otp", json={"phone": "9876543210", "code": "abcd12"})
    assert res.status_code == 400


def test_invalid_phone(client):
    assert client.post("/auth/request-otp", json={"phone": "123"}).status_code == 422


def test_requires_auth(client):
    assert client.get("/elders").status_code == 401


def test_create_and_list_elder(client, family, elder):
    assert elder["phone"] == "+919876500002"
    assert [c["priority"] for c in elder["contacts"]] == [1, 2]
    assert elder["has_app"] is False
    listed = client.get("/elders", headers=family["headers"]).json()
    assert [e["id"] for e in listed] == [elder["id"]]


def test_other_family_cannot_see_elder(client, elder):
    stranger = login(client, "9000000009")
    assert client.get(f"/elders/{elder['id']}", headers=stranger["headers"]).status_code == 404


def test_elder_app_login_links_profile(client, elder):
    e = login(client, "9876500002")
    assert e["user"]["role"] == "elder"
    assert e["elder_id"] == elder["id"]


def test_elder_checkin_flow(client, family, elder):
    e = login(client, "9876500002")
    res = client.post(f"/elders/{elder['id']}/checkins", headers=e["headers"],
                      json={"mood": "good", "slept_well": True, "pain": False})
    assert res.status_code == 201, res.text
    status = client.get(f"/elders/{elder['id']}/status", headers=family["headers"]).json()
    assert status["checked_in_today"] is True
    assert status["last_checkin"]["mood"] == "good"
    history = client.get(f"/elders/{elder['id']}/checkins", headers=family["headers"]).json()
    assert len(history) == 1


def test_family_must_use_caregiver_method(client, family, elder):
    url = f"/elders/{elder['id']}/checkins"
    assert client.post(url, headers=family["headers"], json={"method": "app"}).status_code == 400
    assert client.post(url, headers=family["headers"], json={"method": "caregiver"}).status_code == 201


def test_elder_cannot_change_settings(client, elder):
    e = login(client, "9876500002")
    res = client.patch(f"/elders/{elder['id']}", headers=e["headers"], json={"checkin_deadline": "12:00"})
    assert res.status_code == 403


def test_update_settings_and_contacts(client, family, elder):
    eid = elder["id"]
    res = client.patch(f"/elders/{eid}", headers=family["headers"], json={"checkin_deadline": "09:30", "language": "kn"})
    assert res.json()["checkin_deadline"] == "09:30:00" and res.json()["language"] == "kn"
    assert client.patch(f"/elders/{eid}", headers=family["headers"], json={"timezone": "Mars/Base"}).status_code == 422
    c = client.post(f"/elders/{eid}/contacts", headers=family["headers"],
                    json={"name": "Neighbour", "phone": "9876500004", "priority": 3}).json()
    assert client.delete(f"/elders/{eid}/contacts/{c['id']}", headers=family["headers"]).status_code == 204
    assert len(client.get(f"/elders/{eid}/contacts", headers=family["headers"]).json()) == 2


def test_sos_notifies_all_contacts(client, family, elder):
    e = login(client, "9876500002")
    res = client.post(f"/elders/{elder['id']}/sos", headers=e["headers"],
                      json={"latitude": 12.92, "longitude": 77.50})
    assert res.status_code == 201
    alert = res.json()
    assert alert["type"] == "sos" and alert["status"] == "open"
    recipients = {ev["recipient"] for ev in alert["events"] if ev["success"]}
    assert recipients == {"+919876500001", "+919876500003"}
    assert "maps.google.com" in alert["message"]


def test_fall_only_from_elder_device(client, family, elder):
    url = f"/elders/{elder['id']}/fall"
    assert client.post(url, headers=family["headers"], json={}).status_code == 403
    e = login(client, "9876500002")
    assert client.post(url, headers=e["headers"], json={}).status_code == 201


def test_acknowledge_and_resolve(client, family, elder):
    e = login(client, "9876500002")
    alert = client.post(f"/elders/{elder['id']}/sos", headers=e["headers"], json={}).json()
    ack = client.post(f"/alerts/{alert['id']}/acknowledge", headers=family["headers"]).json()
    assert ack["status"] == "acknowledged"
    res = client.post(f"/alerts/{alert['id']}/resolve", headers=family["headers"], json={"note": "Called her, all fine"})
    assert res.json()["status"] == "resolved"
    assert client.post(f"/alerts/{alert['id']}/resolve", headers=family["headers"], json={}).status_code == 400


def test_ivr_webhook(client, family, elder):
    body = {"phone": "+919876500002", "digit": "1", "method": "ivr"}
    assert client.post("/webhooks/ivr/checkin", json=body).status_code == 401
    res = client.post("/webhooks/ivr/checkin", json=body, headers={"X-Webhook-Secret": "test-secret"})
    assert res.json()["checked_in"] is True
    status = client.get(f"/elders/{elder['id']}/status", headers=family["headers"]).json()
    assert status["checked_in_today"] is True and status["last_checkin"]["method"] == "ivr"


def test_mobile_must_be_exactly_10_digits(client):
    for bad in ["98765", "987654321012", "+919876543210", "5876543210", "98765abcde"]:
        assert client.post("/auth/request-otp", json={"phone": bad}).status_code == 422, bad
    ok = client.post("/auth/request-otp", json={"phone": "98765 43210"})
    assert ok.status_code == 200 and ok.json()["sent_to"] == "+919876543210"


def test_email_login(client):
    assert client.post("/auth/request-otp", json={"email": "not-an-email"}).status_code == 422
    assert client.post("/auth/request-otp", json={}).status_code == 422
    assert client.post("/auth/request-otp", json={"phone": "9876543210", "email": "a@b.com"}).status_code == 422

    res = client.post("/auth/request-otp", json={"email": " Priya@Example.com "})
    assert res.status_code == 200 and res.json()["sent_to"] == "priya@example.com"
    assert res.json()["delivered"] is True  # console mode "sends" by printing
    code = res.json()["dev_otp"]
    assert client.post("/auth/verify-otp", json={"email": "priya@example.com", "code": "000000x"}).status_code in (400, 422)
    res = client.post("/auth/verify-otp", json={"email": "priya@example.com", "code": code, "name": "Priya"})
    assert res.status_code == 200
    user = res.json()["user"]
    assert user["email"] == "priya@example.com" and user["phone"] is None and user["role"] == "family"


def test_elder_phone_must_be_indian_mobile(client, family):
    res = client.post("/elders", headers=family["headers"], json={"name": "Amma", "phone": "+1 202 555 0123"})
    assert res.status_code == 422


def test_people_details_and_edit_caregiver(client, family, elder):
    eid = elder["id"]
    res = client.patch(f"/elders/{eid}", headers=family["headers"], json={
        "address": "12, 3rd Cross, Jayanagar", "date_of_birth": "1950-04-12",
        "doctor_name": "Dr. Rao", "doctor_phone": "080 2345 6789", "notes": "Hard of hearing"})
    data = res.json()
    assert res.status_code == 200 and data["doctor_name"] == "Dr. Rao" and data["date_of_birth"] == "1950-04-12"
    cleared = client.patch(f"/elders/{eid}", headers=family["headers"], json={"notes": ""}).json()
    assert cleared["notes"] is None and cleared["doctor_name"] == "Dr. Rao"  # only notes cleared
    assert client.patch(f"/elders/{eid}", headers=family["headers"], json={"date_of_birth": "2999-01-01"}).status_code == 422

    contact = elder["contacts"][1]
    url = f"/elders/{eid}/contacts/{contact['id']}"
    res = client.patch(url, headers=family["headers"], json={"name": "Ravi Kumar", "email": "ravi@example.com", "priority": 3})
    assert res.json()["name"] == "Ravi Kumar" and res.json()["email"] == "ravi@example.com" and res.json()["priority"] == 3
    res = client.patch(url, headers=family["headers"], json={"email": ""})
    assert res.json()["email"] is None
    e = login(client, "9876500002")  # the elder can't edit caregivers
    assert client.patch(url, headers=e["headers"], json={"name": "X"}).status_code == 403
