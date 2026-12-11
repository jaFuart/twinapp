"""Owner-authorized, device-scoped notifications for newly delivered inbox mail."""
import base64
import hmac
import re
import secrets

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import Field, SecretStr, model_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .auth import Input, SESSION_IDLE_TTL, SESSION_LIFETIME, current_user
from .billing import lock_account
from .core import digest, fail, now
from .db import get_db
from .mail_service import mvalue
from .models import Device, Identity, Message, User
from .signup_mail_code import owner_verification_code

router = APIRouter(prefix="/mobile/notifications", tags=["Уведомления о почте"])
PAGE_SIZE = 30


class SubscriptionRequest(Input):
    previous_token: SecretStr | None = Field(default=None, max_length=128)
    previous_cursor: str | None = Field(default=None, pattern=r"^(0|[1-9][0-9]{0,18})$", max_length=19)

    @model_validator(mode="after")
    def paired(self):
        if (self.previous_token is None) != (self.previous_cursor is None):
            raise ValueError("Для переноса нужны прежний токен и позиция")
        return self


def token_digest(token):
    return digest("mobile-inbox-notifications:" + token)


def transfer_token(previous, cursor, device_id):
    # A phone can retry a successful transfer whose HTTP response was lost.
    keyed = digest(f"mobile-notification-transfer:{device_id}:{cursor}:{previous}")
    return base64.urlsafe_b64encode(bytes.fromhex(keyed)).decode("ascii").rstrip("=")


def credentials_error():
    fail(401, "NOTIFICATION_ACCESS_EXPIRED", "Доступ к уведомлениям завершён. Включите их после входа.")


def live_device(stamp):
    return (Device.created_at > stamp - SESSION_LIFETIME, Device.last_seen_at > stamp - SESSION_IDLE_TTL)


@router.post("/subscribe")
def subscribe(body: SubscriptionRequest, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    # Taking the delivery lock sets the cut between existing and newly committed mail.
    owner = lock_account(db, user.id)
    if owner.status != "active":
        fail(403, "ACCOUNT_SUSPENDED", "Операции с аккаунтом приостановлены")
    device = db.scalar(select(Device).where(Device.id == request.state.session.id, Device.user_id == owner.id,
                       *live_device(now())).with_for_update().execution_options(populate_existing=True))
    if not device:
        credentials_error()
    floor = cursor = owner.inbox_sequence
    resumed = False
    token = secrets.token_urlsafe(32)
    if body.previous_token is not None:
        previous = body.previous_token.get_secret_value()
        position = int(body.previous_cursor)
        transferred = transfer_token(previous, position, device.id)
        if (hmac.compare_digest(token_digest(transferred), device.notification_digest or "") and
                device.notification_floor is not None and device.notification_floor <= position <= cursor):
            db.commit()
            return {"token": transferred, "cursor": str(position), "resumed": True}
        old_digest = token_digest(previous)
        old = db.scalar(select(Device).where(Device.user_id == owner.id, Device.notification_digest == old_digest,
                        *live_device(now())).with_for_update().execution_options(populate_existing=True))
        if old is not None and old.notification_floor is not None and old.notification_floor <= position <= cursor:
            floor, cursor, resumed, token = old.notification_floor, position, True, transferred
            old.notification_digest = old.notification_floor = None
    device.notification_digest = token_digest(token)
    device.notification_floor = floor
    db.commit()
    return {"token": token, "cursor": str(cursor), "resumed": resumed}


def subscription(authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
    match = re.fullmatch(r"Bearer ([a-zA-Z0-9_-]{43})", authorization or "")
    if not match:
        credentials_error()
    result = db.execute(select(Device, User.inbox_sequence).join(User, User.id == Device.user_id).where(
        Device.notification_digest == token_digest(match[1]), Device.notification_floor.is_not(None),
        *live_device(now()), User.status == "active")).one_or_none()
    if result is None:
        credentials_error()
    return result


def eligible_messages(device, stamp):
    return select(Message, Identity.label).join(Identity, Identity.id == Message.identity_id).where(
        Message.user_id == device.user_id, Identity.user_id == device.user_id,
        Message.inbox_sequence > device.notification_floor, Message.state == "inbox", Message.direction == "in",
        Message.expires_at > stamp, Identity.state == "active", Identity.muted.is_(False))


@router.get("/events")
def events(cursor: str = Query(pattern=r"^(0|[1-9][0-9]{0,18})$", max_length=19),
           access=Depends(subscription), db: Session = Depends(get_db)):
    device, watermark = access
    position = int(cursor)
    if not device.notification_floor <= position <= watermark:
        fail(400, "INVALID_NOTIFICATION_CURSOR", "Позиция не принадлежит текущему периоду подписки")
    items = []
    if position == watermark:
        return {"items": items, "cursor": cursor, "has_more": False}
    stamp = now()
    rows = db.execute(eligible_messages(device, stamp).where(Message.inbox_sequence > position,
                      Message.inbox_sequence <= watermark).order_by(Message.inbox_sequence).limit(PAGE_SIZE + 1)).all()
    for msg, label in rows[:PAGE_SIZE]:
        subject = mvalue(msg, "subject")
        code = owner_verification_code(subject, mvalue(msg, "body_text"))
        items.append({"id": msg.id, "subject": subject, "identity_label": label,
                      "verification_code": code, "received_at": msg.created_at})
    more = len(rows) > PAGE_SIZE
    next_cursor = rows[PAGE_SIZE - 1][0].inbox_sequence if more else watermark
    return {"items": items, "cursor": str(next_cursor), "has_more": more}


@router.get("/code/{message_id}")
def notification_code(message_id: str, access=Depends(subscription), db: Session = Depends(get_db)):
    device, _ = access
    stamp = now()
    row = db.execute(eligible_messages(device, stamp).where(Message.id == message_id)).first()
    if row:
        msg, _ = row
        code = owner_verification_code(mvalue(msg, "subject"), mvalue(msg, "body_text"))
        if code is not None:
            return {"verification_code": code}
    fail(404, "NOTIFICATION_CODE_UNAVAILABLE", "Код из этого уведомления больше недоступен")


@router.post("/unsubscribe")
def unsubscribe(body: Input, access=Depends(subscription), db: Session = Depends(get_db)):
    device, _ = access
    # A late disable request must not revoke a subsequent subscription on this device.
    db.execute(update(Device).where(Device.id == device.id, Device.notification_digest == device.notification_digest)
               .values(notification_digest=None, notification_floor=None))
    db.commit()
    return {"removed": True}
