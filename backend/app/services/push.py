"""Phone notifications (Web Push) that wake the elder's phone when a spoken reminder is due.

The key pair that signs these notifications is made automatically the first time it's
needed and kept in the database, so there's nothing to set up. Notifications only reach
phones when the app runs on an https link (e.g. after deploying to Render); on a laptop
over http://127.0.0.1 they also work in Chrome for testing.
"""
import base64
import json
import logging

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from pywebpush import WebPushException, webpush
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import PushSubscription, ServerKey

logger = logging.getLogger("push")
_KEY_NAME = "vapid_private_pem"


def _vapid(db: Session) -> Vapid:
    row = db.get(ServerKey, _KEY_NAME)
    if row is None:
        v = Vapid()
        v.generate_keys()
        row = ServerKey(name=_KEY_NAME, value=v.private_pem().decode())
        db.add(row)
        db.commit()
    return Vapid.from_pem(row.value.encode())


def public_key(db: Session) -> str:
    """The key the browser needs to subscribe (base64url, as the Push API expects)."""
    raw = _vapid(db).public_key.public_bytes(serialization.Encoding.X962,
                                             serialization.PublicFormat.UncompressedPoint)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def save_subscription(db: Session, user_id: int, endpoint: str, p256dh: str, auth: str) -> None:
    sub = db.scalars(select(PushSubscription).where(PushSubscription.endpoint == endpoint)).first()
    if sub is None:
        sub = PushSubscription(endpoint=endpoint)
        db.add(sub)
    sub.user_id, sub.p256dh, sub.auth = user_id, p256dh, auth
    db.commit()


def send_to_user(db: Session, user_id: int | None, title: str, body: str, url: str = "/app/#/elder",
                 kind: str = "reminder") -> int:
    """Send a notification to every device of this user. Returns how many were delivered.
    kind "emergency" (SOS / fall) vibrates longer and doesn't replace reminder notifications."""
    if user_id is None:
        return 0
    subs = db.scalars(select(PushSubscription).where(PushSubscription.user_id == user_id)).all()
    if not subs:
        return 0
    vapid = _vapid(db)
    payload = json.dumps({"title": title, "body": body, "url": url, "kind": kind})
    sent = 0
    for sub in subs:
        try:
            webpush({"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                    payload, vapid_private_key=vapid,
                    vapid_claims={"sub": get_settings().push_contact}, ttl=600,
                    headers={"Urgency": "high"} if kind == "emergency" else None)
            sent += 1
        except WebPushException as exc:
            status = getattr(exc.response, "status_code", None)
            if status in (404, 410):  # the phone unsubscribed or the app was removed
                db.delete(sub)
            else:
                logger.warning("Push to user %s failed: %s", user_id, exc)
        except Exception:
            logger.exception("Push to user %s failed", user_id)
    db.flush()
    return sent
