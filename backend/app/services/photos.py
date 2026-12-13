"""AI pictures for the login page, made by Pollinations.ai on the server.

The login page asks the server for a fresh picture about once a minute. The server makes at most one
picture per LOGIN_PHOTO_SECONDS for everyone (however many people have the page open), saves it, and
keeps only the last few. With POLLINATIONS_KEY set (free at enter.pollinations.ai) the pictures come
without the Pollinations mark; the key never leaves the server.
"""
import logging
import random
from datetime import datetime, timedelta
from urllib.parse import quote

import httpx
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import LoginPhoto, ServerKey, utcnow

logger = logging.getLogger("photos")

SCENES = [
    "a 75-year-old Indian grandmother with grey hair and a simple cotton saree, smiling while looking at her phone at home",
    "a 78-year-old Indian grandfather with white hair and glasses drinking tea on a sunny balcony with potted plants",
    "an Indian couple in their late 70s with grey hair sitting together on a sofa at home, laughing softly",
    "a 75-year-old Indian grandmother with grey hair on a video call with her adult daughter on a tablet, both smiling",
    "an 80-year-old Indian grandfather with white hair reading the newspaper on a veranda in the morning",
    "a 75-year-old Indian grandmother with grey hair watering tulsi and flower pots in her courtyard",
    "a 76-year-old Indian woman with grey hair sharing a meal with her adult son at the dining table, happy",
    "a 78-year-old Indian grandfather with white hair and a walking stick on a slow morning walk in a green park",
]
STYLE = ("senior citizen, visible wrinkles, photorealistic portrait photo, sharp focus, high detail, "
         "soft natural light, warm and dignified, no text, no watermark, no logos")
KEEP = 5  # pictures kept in the database
LOCK = "login_photo_lock"
LOCK_SECONDS = 90  # a stuck attempt stops blocking new ones after this long
MAX_BYTES = 3_000_000


def latest(db: Session) -> LoginPhoto | None:
    return db.scalars(select(LoginPhoto).order_by(LoginPhoto.id.desc())).first()


def _take_lock(db: Session) -> bool:
    """Only one server instance makes a picture at a time (compare-and-set on a small row)."""
    now = utcnow()
    row = db.get(ServerKey, LOCK)
    if row is None:
        db.add(ServerKey(name=LOCK, value=now.isoformat()))
        try:
            db.commit()
            return True
        except IntegrityError:
            db.rollback()
            return False
    held_since = datetime.fromisoformat(row.value)
    if now - held_since < timedelta(seconds=LOCK_SECONDS):
        return False
    got = db.execute(update(ServerKey).where(ServerKey.name == LOCK, ServerKey.value == row.value)
                     .values(value=now.isoformat())).rowcount == 1
    db.commit()
    return got


def _release_lock(db: Session) -> None:
    db.execute(update(ServerKey).where(ServerKey.name == LOCK).values(value=datetime(2000, 1, 1).isoformat()))
    db.commit()


def picture_request(scene: str) -> tuple[str, dict]:
    """(url, headers) for one new picture."""
    prompt = quote(f"{scene}, {STYLE}", safe="")
    seed = random.randrange(1_000_000_000)
    key = get_settings().pollinations_key.strip()
    if key:  # your own key: no Pollinations mark, sent in a header (never in the address)
        return (f"https://gen.pollinations.ai/image/{prompt}?width=768&height=576&seed={seed}&safe=true",
                {"Authorization": f"Bearer {key}"})
    return (f"https://image.pollinations.ai/prompt/{prompt}?width=768&height=576&seed={seed}&model=flux&safe=true",
            {})


def fetch_picture(scene: str) -> tuple[bytes, str]:
    url, headers = picture_request(scene)
    with httpx.Client(timeout=50, follow_redirects=True) as client:
        resp = client.get(url, headers=headers)
    content_type = resp.headers.get("content-type", "").split(";")[0].strip()
    if resp.status_code != 200 or not content_type.startswith("image/"):
        raise RuntimeError(f"Pollinations answered {resp.status_code} ({content_type or 'no type'})")
    if len(resp.content) > MAX_BYTES:
        raise RuntimeError("picture too large")
    return resp.content, content_type


def refresh(db: Session) -> LoginPhoto | None:
    """Make a new picture if the newest one is old enough and nobody else is making one.
    Returns the newest picture either way (None if there has never been one)."""
    newest = latest(db)
    gap = timedelta(seconds=get_settings().login_photo_seconds)
    if newest is not None and utcnow() - newest.created_at < gap:
        return newest
    if not _take_lock(db):
        return newest
    try:
        count = db.query(LoginPhoto).count()
        scene = SCENES[(count + random.randrange(len(SCENES))) % len(SCENES)]
        image, content_type = fetch_picture(scene)
        photo = LoginPhoto(image=image, content_type=content_type, scene=scene)
        db.add(photo)
        db.commit()
        keep = select(LoginPhoto.id).order_by(LoginPhoto.id.desc()).limit(KEEP).scalar_subquery()
        db.execute(delete(LoginPhoto).where(LoginPhoto.id.not_in(keep)))
        db.commit()
        return photo
    except Exception as exc:
        db.rollback()
        logger.warning("Couldn't make a login picture: %s", exc)
        return newest
    finally:
        _release_lock(db)
