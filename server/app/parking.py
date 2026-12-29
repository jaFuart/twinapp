"""A printed parking pass can receive signals. It cannot read anyone's conversation."""
import os
import re
import secrets
from typing import Annotated, Literal

import qrcode
from fastapi import APIRouter, Depends, Header, Path, Request
from pydantic import Field
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import Input, current_user, locked_session, peer, rate
from .billing import lock_account
from .core import PUBLIC_URL, digest, fail, now, open_seal, seal
from .db import get_db
from .mobile_notifications import live_device
from .models import Device, ParkingCard, ParkingGrant, ParkingPush, ParkingPushHealth, ParkingSignal, User

router = APIRouter(prefix="/parking", tags=["Парковка"])
DIALOG_TTL = 20 * 60
MAX_PENDING = 4
PARKING_IDLE = 90 * 86400
RENEW_INTERVAL = 7 * 86400
MAX_PHONES = 12
SignalId = Annotated[str, Path(pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$")]


class Check(Input):
    code: str = Field(pattern=r"^[a-zA-Z0-9_-]{32}$", max_length=32, repr=False)


class Ticket(Check):
    guest: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$", max_length=43, repr=False)


class Start(Ticket):
    reason: Literal["blocked", "lights", "window"]


class Answer(Input):
    answer: int = Field(strict=True, ge=0, le=1)


class Version(Input):
    version: int = Field(strict=True, ge=1)


class Switch(Version):
    live: bool = Field(strict=True)


class Subscribe(Input):
    previous_token: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{43}$", max_length=43, repr=False)
    persistent: bool = Field(default=False, strict=True)


class RegisterPush(Input):
    project: str = Field(pattern=r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$", max_length=30)
    token: str = Field(pattern=r"^[A-Za-z0-9:_.=-]+$", min_length=32, max_length=4096, repr=False)


def push_project():
    return os.getenv("UKRYTIE_FCM_PROJECT", "").strip()


def android_config():
    """Only public Android identifiers. Never share a service-account credential."""
    project = push_project()
    app_id = os.getenv("UKRYTIE_FCM_APP_ID", "").strip()
    api_key = os.getenv("UKRYTIE_FCM_API_KEY", "").strip()
    if (re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project)
            and re.fullmatch(r"1:[0-9]{5,20}:android:[a-f0-9]{8,64}", app_id)
            and re.fullmatch(r"AIza[A-Za-z0-9_-]{35}", api_key)):
        return {"project": project, "app_id": app_id, "api_key": api_key}
    return None


def card_key(code):
    return digest("parking:card:" + code)


def guest_key(body):
    return digest("parking:guest:" + body.code + ":" + body.guest)


def grant_key(token):
    return digest("parking:grant:" + token)


def issue(card):
    raw = secrets.token_urlsafe(24)
    card.code_digest = card_key(raw)
    card.code = seal(raw, "parking:" + card.user_id)


def pass_info(card):
    if not card:
        return {"card": None}
    code = open_seal(card.code, "parking:" + card.user_id)
    # Fragments stay out of request targets and HTTP access logs. Clients draw identical
    # modules (including the four-module quiet zone) without sending the URL to a QR site.
    url = PUBLIC_URL + "/park#" + code
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_Q, border=4, box_size=1)
    qr.add_data(url, optimize=0)
    qr.make(fit=True)
    matrix = ["".join("1" if bit else "0" for bit in row) for row in qr.get_matrix()]
    return {"card": {"url": url, "qr": matrix, "live": card.live, "version": card.version}}


def active_query(owner_id, stamp):
    return select(ParkingSignal).where(ParkingSignal.user_id == owner_id, ParkingSignal.closed.is_(False),
                                       ParkingSignal.expires_at > stamp)


def signals(db, owner_id, pending_only=False):
    stamp = now()
    card = db.get(ParkingCard, owner_id)
    query = active_query(owner_id, stamp)
    if pending_only:
        query = query.where(ParkingSignal.answer.is_(None))
    entries = []
    if card and card.live:
        for row in db.scalars(query.order_by(ParkingSignal.created_at.desc(), ParkingSignal.id)):
            entries.append({"id": row.id, "reason": row.reason, "answer": row.answer,
                            "created_at": row.created_at, "remaining": row.expires_at - stamp})
    return {"signals": entries, "version": card.version if card else 0, "live": bool(card and card.live)}


@router.get("/card")
def owner_card(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return pass_info(db.get(ParkingCard, user.id))


@router.post("/card")
def create_card(body: Input, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    locked_session(request, user, db)
    card = db.get(ParkingCard, user.id)
    if not card:
        card = ParkingCard(user_id=user.id)
        issue(card)
        db.add(card)
    db.commit()
    return pass_info(card)


def edited_card(db, user, request, body):
    locked_session(request, user, db)
    card = db.get(ParkingCard, user.id, with_for_update=True)
    if not card or body.version != card.version:
        fail(409, "PARKING_CHANGED", "Карточка изменилась. Обновите её и повторите действие.")
    return card


def close_all(db, user_id):
    db.execute(update(ParkingSignal).where(ParkingSignal.user_id == user_id, ParkingSignal.closed.is_(False))
               .values(closed=True))


@router.post("/card/switch")
def switch_card(body: Switch, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    card = edited_card(db, user, request, body)
    if card.live != body.live:
        card.live = body.live
        card.version += 1
        if not card.live:
            close_all(db, user.id)
    db.commit()
    return pass_info(card)


@router.post("/card/rotate")
def rotate_card(body: Version, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rate(db, "parking-rotate", user.id, 12, 3600)
    card = edited_card(db, user, request, body)
    close_all(db, user.id)
    issue(card)
    card.version += 1
    db.commit()
    return pass_info(card)


@router.get("/signals")
def owner_signals(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return signals(db, user.id)


def respond(db, owner_id, signal_id, answer):
    row = db.scalar(active_query(owner_id, now()).where(ParkingSignal.id == signal_id).with_for_update())
    if not row or row.expires_at <= now():
        fail(404, "PARKING_CLOSED", "Сигнал закрыт или истекло время ответа.")
    if answer is None:
        row.closed = True
    elif row.answer is None:
        row.answer = answer
    elif row.answer != answer:
        fail(409, "PARKING_ANSWERED", "На сигнал уже ответили.")
    db.commit()
    return {"ok": True}


@router.post("/signals/{signal_id}/reply")
def reply(signal_id: SignalId, body: Answer, request: Request, user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    locked_session(request, user, db)
    return respond(db, user.id, signal_id, body.answer)


@router.post("/signals/{signal_id}/close")
def close(signal_id: SignalId, body: Input, request: Request, user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    locked_session(request, user, db)
    return respond(db, user.id, signal_id, None)


def public_pass(body):
    return select(ParkingCard).join(User, User.id == ParkingCard.user_id).where(
        ParkingCard.code_digest == card_key(body.code), ParkingCard.live.is_(True), User.status == "active")


@router.post("/guest/check")
def check(body: Check, request: Request, db: Session = Depends(get_db)):
    rate(db, "parking-check", peer(request), 90, 60)
    return {"live": db.scalar(public_pass(body)) is not None}


def guest_view(row):
    stamp = now()
    if not row or row.closed or row.expires_at <= stamp:
        return {"state": "closed"}
    return {"state": "sent" if row.answer is None else "answered", "reason": row.reason,
            "answer": row.answer, "remaining": row.expires_at - stamp}


def guest_query(body):
    return (select(ParkingSignal).join(ParkingCard, ParkingCard.user_id == ParkingSignal.user_id)
            .join(User, User.id == ParkingCard.user_id)
            .where(ParkingCard.code_digest == card_key(body.code), ParkingCard.live.is_(True),
                   User.status == "active", ParkingSignal.guest_digest == guest_key(body)))


@router.post("/guest/send")
def send(body: Start, request: Request, db: Session = Depends(get_db)):
    rate(db, "parking-send", peer(request), 12, 60)
    # Serialize new signals with pause, rotation, account deletion and concurrent scans.
    owner = db.scalar(public_pass(body).with_only_columns(ParkingCard.user_id))
    if owner is None:
        fail(404, "PARKING_INACTIVE", "Связь по этому QR-коду недоступна.")
    lock_account(db, owner)
    if not db.scalar(public_pass(body).with_for_update(of=ParkingCard)):
        fail(404, "PARKING_INACTIVE", "Связь по этому QR-коду недоступна.")
    existing = db.scalar(guest_query(body))
    if existing:
        if existing.reason != body.reason:
            fail(409, "PARKING_DUPLICATE", "Дождитесь ответа на предыдущий сигнал.")
        return guest_view(existing)
    stamp = now()
    # Limit the pass even across different networks, including cancelled requests.
    recent = db.scalars(select(ParkingSignal).where(
        ParkingSignal.user_id == owner, ParkingSignal.expires_at > stamp)).all()
    if (sum(item.created_at > stamp - 60 for item in recent) >= 3 or len(recent) >= 12
            or sum(not item.closed and item.answer is None for item in recent) >= MAX_PENDING):
        fail(429, "PARKING_BUSY", "Уже отправлено несколько сигналов. Попробуйте позже.")
    row = ParkingSignal(user_id=owner, guest_digest=guest_key(body), reason=body.reason,
                        created_at=stamp, expires_at=stamp + DIALOG_TTL)
    db.add(row)
    project = push_project()
    if project:
        db.flush()
        phones = db.scalars(select(ParkingGrant.device_id).join(Device, ParkingGrant.device_id == Device.id)
            .where(Device.user_id == owner, ParkingGrant.expires_at > stamp, ParkingGrant.push_project == project,
                   ParkingGrant.push_digest.is_not(None)).with_for_update(of=ParkingGrant))
        for phone in phones:
            db.add(ParkingPush(device_id=phone, signal_id=row.id, due_at=stamp))
    db.commit()
    return guest_view(row)


@router.post("/guest/status")
def status(body: Ticket, db: Session = Depends(get_db)):
    return guest_view(db.scalar(guest_query(body)))


@router.post("/guest/close")
def finish(body: Ticket, db: Session = Depends(get_db)):
    row = db.scalar(guest_query(body).with_for_update(of=ParkingSignal))
    if row and not row.closed:
        row.closed = True
        db.commit()
    return {"state": "closed"}


@router.post("/notifications/subscribe")
def subscribe(body: Subscribe, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    owner, device = locked_session(request, user, db)
    if not db.get(ParkingCard, owner.id):
        fail(409, "PARKING_MISSING", "Сначала создайте карточку для парковки.")
    if body.previous_token:
        db.execute(delete(ParkingGrant).where(
            ParkingGrant.token_digest == grant_key(body.previous_token),
            ParkingGrant.device_id.in_(select(Device.id).where(Device.user_id == owner.id))))
    stamp = now()
    if body.persistent:
        count = db.scalar(select(func.count()).select_from(ParkingGrant).join(Device, Device.id == ParkingGrant.device_id)
            .where(Device.user_id == owner.id, Device.id != device.id, ParkingGrant.expires_at > stamp))
        if count >= MAX_PHONES:
            fail(409, "PARKING_DEVICES", "Отключите один из старых телефонов в списке устройств.")
    raw = secrets.token_urlsafe(32)
    grant = db.get(ParkingGrant, device.id)
    if grant is None:
        grant = ParkingGrant(device_id=device.id)
        db.add(grant)
    else:
        db.execute(delete(ParkingPush).where(ParkingPush.device_id == device.id))
        grant.push_project = grant.push_digest = grant.push_token = None
    grant.token_digest = grant_key(raw)
    grant.expires_at = stamp + PARKING_IDLE if body.persistent else None
    db.commit()
    return {"token": raw, "persistent": True, "project": push_project()} if body.persistent else {"token": raw}


def grant_query(key):
    stamp = now()
    return (select(Device.user_id).join(ParkingGrant, ParkingGrant.device_id == Device.id)
            .join(User, Device.user_id == User.id)
            .where(ParkingGrant.token_digest == key, User.status == "active",
                   or_(ParkingGrant.expires_at > stamp,
                       and_(ParkingGrant.expires_at.is_(None), *live_device(stamp)))))


def invalid_grant():
    fail(401, "PARKING_ACCESS_EXPIRED", "Войдите в Твин и включите уведомления о парковке.")


def grant_access(authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
    match = re.fullmatch(r"Bearer ([a-zA-Z0-9_-]{43})", authorization or "")
    if not match:
        invalid_grant()
    key = grant_key(match[1])
    owner = db.scalar(grant_query(key))
    if not owner:
        invalid_grant()
    return owner, key


@router.get("/notifications/events")
def events(access=Depends(grant_access), db: Session = Depends(get_db)):
    owner, key = access
    result = signals(db, owner, pending_only=True)
    grant = db.scalar(select(ParkingGrant).where(ParkingGrant.token_digest == key))
    if grant is None:
        invalid_grant()
    if grant.expires_at is not None:
        stamp = now()
        if grant.expires_at <= stamp:
            invalid_grant()
        result["persistent"] = True
        config = android_config()
        health = db.get(ParkingPushHealth, config["project"]) if config else None
        result["firebase"] = config
        result["ready"] = bool(health and health.last_seen_at > stamp - 90)
        result["push"] = bool(config and grant.push_digest and grant.push_project == config["project"])
        if grant.expires_at <= stamp + PARKING_IDLE - RENEW_INTERVAL:
            # Never refresh the login, autofill or mail session from this narrow capability.
            renewed = db.execute(update(ParkingGrant).where(ParkingGrant.token_digest == key,
                ParkingGrant.expires_at > stamp).values(expires_at=stamp + PARKING_IDLE))
            if not renewed.rowcount:
                invalid_grant()
            db.commit()
    return result


def locked_grant(db, access):
    owner, key = access
    lock_account(db, owner)
    if db.scalar(grant_query(key).with_for_update(of=Device)) != owner:
        invalid_grant()
    grant = db.scalar(select(ParkingGrant).where(ParkingGrant.token_digest == key).with_for_update())
    if grant is None or (grant.expires_at is not None and grant.expires_at <= now()):
        invalid_grant()
    return grant


@router.post("/notifications/push")
def register_push(body: RegisterPush, access=Depends(grant_access), db: Session = Depends(get_db)):
    if not android_config() or body.project != push_project():
        fail(409, "PARKING_PUSH_INACTIVE", "Push-уведомления для этого приложения пока недоступны.")
    rate(db, "parking-push", access[0], 60, 3600)
    grant = locked_grant(db, access)
    if grant.expires_at is None:
        fail(409, "PARKING_UPGRADE", "Включите сигналы заново в обновлённом приложении.")
    fingerprint = digest("parking:push:" + body.token)
    if grant.push_digest != fingerprint or grant.push_project != body.project:
        grant.push_token = seal(body.token, "parking:push:" + grant.device_id)
        grant.push_digest = fingerprint
        grant.push_project = body.project
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            # A token must not silently displace another phone's registration.
            fail(409, "PARKING_PUSH_RENEW", "Обновите регистрацию уведомлений на телефоне.")
    return {"ok": True}


@router.post("/notifications/{signal_id}/reply")
def notification_reply(signal_id: SignalId, body: Answer, access=Depends(grant_access), db: Session = Depends(get_db)):
    locked_grant(db, access)
    return respond(db, access[0], signal_id, body.answer)


@router.post("/notifications/unsubscribe")
def unsubscribe(body: Input, access=Depends(grant_access), db: Session = Depends(get_db)):
    db.execute(delete(ParkingGrant).where(ParkingGrant.token_digest == access[1]))
    db.commit()
    return {"ok": True}
