"""Login page pictures (no login needed): the newest AI picture, and a request to make a fresh one."""
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import LoginPhoto
from app.services import photos

router = APIRouter(prefix="/login-photo", tags=["login page"])


class PhotoInfo(BaseModel):
    id: int | None = None  # None: there's no picture yet


@router.post("/refresh", response_model=PhotoInfo)
def refresh(db: Session = Depends(get_db)):
    """Make a new picture if the newest is over a minute old (at most one a minute for everyone)."""
    photo = photos.refresh(db)
    return PhotoInfo(id=photo.id if photo else None)


@router.get("/latest", response_model=PhotoInfo)
def latest(db: Session = Depends(get_db)):
    photo = photos.latest(db)
    return PhotoInfo(id=photo.id if photo else None)


@router.get("/{photo_id}")
def picture(photo_id: int, db: Session = Depends(get_db)):
    photo = db.get(LoginPhoto, photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="No such picture")
    # A picture never changes, so browsers may keep it for a day
    return Response(photo.image, media_type=photo.content_type,
                    headers={"Cache-Control": "public, max-age=86400, immutable"})
