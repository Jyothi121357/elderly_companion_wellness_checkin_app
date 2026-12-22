# Elder Companion – Wellness Check-in App

A simple, low-cost web app that helps families look after elderly parents who live alone — using only the phones they already have.

**Live app:** https://elderly-companion-wellness-checkin.vercel.app/

## What it does
- **Daily check-in** – the elder taps one big **"I'm okay"** button each day. If it's missed, the elder is reminded first, then caregivers are alerted one by one, in the order the family chooses.
- **Spoken reminders** – family members type or record a reminder. Typed reminders are translated into the elder's language (25 languages) and read aloud. The phone rings like an alarm until the elder taps **Done**, and repeats if ignored.
- **Medicines** – dose times, "taken" tracking, missed doses and low-stock warnings.
- **SOS and fall alerts** – hold SOS for 3 seconds, or a detected fall that isn't cancelled in 30 seconds, alerts **every** family member at once with a red alarm screen and siren. The elder can cancel with **"I'm safe"**.
- **Easy setup** – the elder's phone is set up by scanning a one-time QR code. No passwords; family log in with an email code.
- **Family dashboard and weekly summary email** every Sunday evening.

## Tech
- **Backend:** Python 3.12, FastAPI, SQLAlchemy, PostgreSQL (Neon)
- **Frontend:** plain JavaScript single-page app, service worker for push notifications
- **Hosting:** Vercel, with cron-job.org calling `/cron/tick` every minute
- **Services:** Gmail SMTP (email), Web Push (VAPID), MyMemory (translation), browser text-to-speech
- **Tests:** 113 automated tests (pytest), run on SQLite and PostgreSQL

## Run it on your computer (Windows)
```powershell
cd backend
.\setup.ps1      # one time: virtual environment, packages, .env, tests
.\run.ps1        # start the app
```
Open **http://127.0.0.1:8000**. API docs are at **http://127.0.0.1:8000/docs**.
Settings go in `backend\.env` (copy from `backend\.env.example`). Never commit `.env`.

## Project structure
```
backend/
├── app/routers/    API endpoints (auth, elders, check-ins, medicines, reminders, alerts, setup, cron)
├── app/services/   escalation, medicines, wellbeing, spoken reminders, notifications, weekly summary
├── app/static/     the web app (HTML, CSS, JavaScript, service worker)
└── tests/          automated tests
docs/               architecture, API guide, roadmap
```

## Coming next
- Android app so alarms ring even when the phone is locked
- Bhashini for better Indian-language translation and speech
- SMS alerts for families without smartphones

## Team
Community Project, Dept. of CSE, Vemana Institute of Technology, Bengaluru (2026-27)
**Anuradha · Jayashre G · Jyothi H S** — Guide: **Dr. Rachitha M V**, Associate Professor

© Jyothi H S. All rights reserved.