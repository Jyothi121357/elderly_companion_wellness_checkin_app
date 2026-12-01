# Elderly Companion – Wellness Check-in App

A low-cost safety and wellbeing layer for elders in India, including those without a smartphone.

**Problem 1 – Emergencies go unnoticed.** Daily check-in → missed check-in escalation ladder → SOS and fall alerts.
**Problem 2 – Silent decline (loneliness, poor sleep, missed medicines).** Mood/sleep/pain tracking → pattern alerts → companion chat. *(next phases)*

## Project structure
```
elderly_companion_wellness_checkin_app/
├── backend/          FastAPI API + escalation engine   ← done (Phase 1, ~30%)
├── mobile_app/       Flutter elder + family app         (Phase 2)
├── web_dashboard/    Next.js family dashboard           (Phase 3)
└── docs/             Architecture, API, roadmap
```

## Quick start (Windows)
```powershell
cd backend
.\setup.ps1      # one time: venv, packages, .env, tests
.\run.ps1        # start the API
```
Open **http://127.0.0.1:8000** for the web app (login, elder screen, family dashboard).
Demo numbers: `9876500001` (family) and `9876500002` (elder). In dev mode the OTP is filled in for you.
You can log in with a 10-digit mobile number or an email address (the code is emailed through AWS SES when `NOTIFY_MODE=live`; see `backend/.env.example`).
Open **http://127.0.0.1:8000/docs** to try every API endpoint directly.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/API_GUIDE.md](docs/API_GUIDE.md) and [docs/ROADMAP.md](docs/ROADMAP.md).

> Private project – do not push to GitHub without the owner's approval.
