# Architecture

```
 Elder app (Flutter)  ─┐
 IVR / missed call  ───┼──►  FastAPI backend  ──►  PostgreSQL (SQLite in dev)
 Family app / web   ───┘          │
                                  ├── Escalation engine (every minute)
                                  └── Notifications: WhatsApp → SMS → voice call
```

## Backend layout (`backend/app`)
| File | Job |
|---|---|
| `config.py` | Settings from `.env` |
| `database.py` | DB engine + session |
| `models.py` | Tables: users, elders, care_links, emergency_contacts, checkins, alerts, alert_events, otp_codes |
| `schemas.py` | Request/response validation (phone normalisation, timezones, languages) |
| `security.py` | Phone OTP, JWT tokens, who-can-access-which-elder |
| `routers/auth.py` | `/auth/request-otp`, `/auth/verify-otp`, `/auth/me` |
| `routers/elders.py` | Elder profiles + emergency contacts |
| `routers/checkins.py` | Daily check-in, history, today's status |
| `routers/alerts.py` | SOS, fall, acknowledge, resolve |
| `routers/webhooks.py` | IVR "press 1" / missed-call check-ins for feature phones |
| `services/escalation.py` | The missed check-in ladder + emergency alerts |
| `services/notifications.py` | Channel fallback + audit log (console mode for dev) |
| `services/scheduler.py` | Runs the escalation engine every minute |

## Key rules
- **Times:** stored in UTC; each elder has a timezone, so "today" and "deadline" are their local ones.
- **Escalation ladder** (step = 30 min by default): deadline → remind elder → contact #1 → contact #2 → … Stops when the elder checks in (auto-resolved) or family taps *acknowledge*. If the server was down, it catches up on the next run.
- **SOS / fall:** every contact is notified at once, with a Google Maps link.
- **Roles:** family members create elders and manage settings. When the elder logs in with the registered phone number, their app links automatically. Family can only log a `caregiver` check-in ("I spoke to her").
- **Audit trail:** every notification attempt (channel, recipient, success) is saved in `alert_events`.

## Production checklist (later)
- PostgreSQL + Alembic migrations instead of `create_all`
- Real WhatsApp (Gupshup / Meta), SMS and IVR (Exotel / MSG91) providers in `notifications.py`
- Send OTP by SMS, rate-limit OTP requests
- Move the scheduler to Celery beat when running more than one server
- DPDP Act 2023: consent screens, data export/deletion, encryption at rest
