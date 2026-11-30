from tests.conftest import login


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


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
