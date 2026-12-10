"""Phone notifications: the elder's browser asks for the key, then registers itself."""
from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas import PushSubscribeIn
from app.security import get_current_user
from app.services import push

router = APIRouter(prefix="/push", tags=["notifications"])


@router.get("/key")
def key(db: Session = Depends(get_db)):
    return {"public_key": push.public_key(db)}


@router.post("/subscribe", status_code=204)
def subscribe(body: PushSubscribeIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    push.save_subscription(db, user.id, body.endpoint, body.keys.p256dh, body.keys.auth)
    return Response(status_code=204)
