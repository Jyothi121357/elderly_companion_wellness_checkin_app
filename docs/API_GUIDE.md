# Try the API (demo walkthrough)

Start the server (`.\run.ps1`) and open http://127.0.0.1:8000/docs.

1. **Family logs in:** `POST /auth/request-otp` with `{"phone": "9876500001"}`. In dev mode the response contains `dev_otp`.
   Then `POST /auth/verify-otp` with the phone + code → copy `access_token`.
2. Click **Authorize** (top right) and paste the token.
3. **Add an elder:** `POST /elders`
   ```json
   {"name": "Amma", "phone": "9876500002", "relation": "daughter", "checkin_deadline": "10:00",
    "contacts": [{"name": "Priya", "phone": "9876500001", "priority": 1},
                 {"name": "Ravi",  "phone": "9876500003", "priority": 2}]}
   ```
4. **Demo a missed check-in:** `PATCH /elders/{id}` with a `checkin_deadline` 2 minutes from now (your local time) and wait. (Elders added after today's deadline aren't alerted until tomorrow, so set it in the future.) Once it passes, within a minute the terminal prints `[PUSH -> +91...]` reminders. For a faster demo, set `ESCALATION_STEP_MINUTES=1` in `.env` and restart, then watch contact 1 and contact 2 get alerted.
5. **Elder app:** log in with the elder's number (`9876500002`). The response has `elder_id`. `POST /elders/{id}/checkins` with `{"mood": "good", "slept_well": true, "pain": false}` → the open alert auto-resolves.
6. **SOS:** `POST /elders/{id}/sos` with `{"latitude": 12.92, "longitude": 77.50}` → all contacts alerted with a maps link.
7. **Family handles it:** `POST /alerts/{id}/acknowledge`, then `POST /alerts/{id}/resolve`.
8. **Feature-phone check-in:** `POST /webhooks/ivr/checkin` with header `X-Webhook-Secret` (from `.env`) and `{"phone": "9876500002", "digit": "1"}`.

Run the automated tests any time: `.\venv\Scripts\python.exe -m pytest -q`
