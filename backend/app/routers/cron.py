"""/cron/tick: runs the every-minute checks once. For hosts with no always-running server (Vercel).

Point a free scheduler such as cron-job.org at it every minute:
    https://<your-app>/cron/tick?key=<CRON_SECRET>
(or send the header "Authorization: Bearer <CRON_SECRET>", which is what Vercel Cron sends).
"""
import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Header, HTTPException, Query

from app.config import get_settings
from app.services.scheduler import run_all_cycles

router = APIRouter(prefix="/cron", tags=["system"])


def _allowed(secret: str, given: str | None) -> bool:
    return bool(given) and hmac.compare_digest(secret.encode(), given.encode())


@router.api_route("/tick", methods=["GET", "POST"])
def tick(key: str | None = Query(default=None), authorization: str | None = Header(default=None)):
    secret = get_settings().cron_secret
    if not secret:
        raise HTTPException(status_code=503, detail="CRON_SECRET is not set on the server")
    bearer = authorization[7:] if authorization and authorization.startswith("Bearer ") else None
    if not (_allowed(secret, key) or _allowed(secret, bearer)):
        raise HTTPException(status_code=401, detail="Wrong or missing key")
    run_all_cycles()
    return {"ok": True, "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
