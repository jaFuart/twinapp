"""A local telephone simulator. Both ends of every conversation live in this database."""
import os
import secrets
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import ForeignKey, String, Text, delete, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .auth import Input, current_user
from .core import URL, fail, now, open_seal, seal
from .db import Base, get_db
from .models import Identity, User
from .routes import identity


def local_enabled():
    return (os.getenv("UKRYTIE_ENV", "development") == "development"
            and URL.hostname in {"localhost", "127.0.0.1", "::1"})


def require_local():
    if not local_enabled():
        fail(404, "NOT_FOUND", "Страница не найдена")


router = APIRouter(prefix="/identities/{ident}/phone-lab", tags=["Учебная телефония"],
                   dependencies=[Depends(require_local)])
HISTORY_LIMIT = 100
RING_SECONDS = 45
LIVE_CALL_STATES = ("ringing", "dialing", "connected")


class LabLine(Base):
    __tablename__ = "lab_phone_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    identity_id: Mapped[str] = mapped_column(ForeignKey("identities.id", ondelete="CASCADE"), unique=True)
    enabled: Mapped[bool] = mapped_column(default=True)
    version: Mapped[int] = mapped_column(default=1)


class LabEvent(Base):
    __tablename__ = "lab_phone_events"
    line_id: Mapped[int] = mapped_column(ForeignKey("lab_phone_lines.id", ondelete="CASCADE"), primary_key=True)
    seq: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))
    direction: Mapped[str] = mapped_column(String(8))
    state: Mapped[str] = mapped_column(String(16))
    body: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(default=now)
    answered_at: Mapped[int | None]
    ended_at: Mapped[int | None]


ActionKind = Literal["disable", "enable", "receive_sms", "send_sms", "receive_code",
                     "receive_call", "place_call", "answer", "miss", "cancel", "hang_up"]


class Action(Input):
    action: ActionKind
    version: int = Field(ge=1)
    text: str | None = Field(default=None, max_length=500)


def clear_phone_lab(db: Session, ident: str):
    db.execute(delete(LabLine).where(LabLine.identity_id == ident))


def find_line(db, user, ident):
    # All local reads/transitions use the identity lock, including the first allocation.
    contact = identity(db, user, ident, lock=True)
    if not contact.address or contact.state == "tombstoned":
        fail(404, "NOT_FOUND", "Контакт не найден")
    return db.scalar(select(LabLine).where(LabLine.identity_id == ident))


def live_call(db, line):
    return db.scalar(select(LabEvent).where(LabEvent.line_id == line.id,
                                            LabEvent.state.in_(LIVE_CALL_STATES)))


def finish(call, state, stamp):
    call.state = state
    call.ended_at = stamp


def expire_unanswered(db, line):
    call = live_call(db, line)
    if call and call.state != "connected" and now() >= call.created_at + RING_SECONDS:
        finish(call, "missed" if call.direction == "in" else "unanswered", call.created_at + RING_SECONDS)
        line.version += 1
        db.flush()


def line_view(line):
    number = str(line.id).zfill(8)
    return {"number": f"УЧ-{number[:-4]}-{number[-4:]}", "enabled": line.enabled, "version": line.version}


def event_view(event):
    return {"seq": event.seq, "kind": event.kind, "direction": event.direction, "state": event.state,
            "text": open_seal(event.body, f"lab-sms:{event.line_id}:{event.seq}") if event.body else None,
            "created_at": event.created_at, "answered_at": event.answered_at, "ended_at": event.ended_at}


def lab_state(db, line):
    if not line:
        return {"number": None, "enabled": False, "version": 0, "events": []}
    rows = db.scalars(select(LabEvent).where(LabEvent.line_id == line.id).order_by(LabEvent.seq.desc()))
    return {**line_view(line), "events": [event_view(event) for event in rows]}


def export_lab_rows(db: Session, owner_id: str):
    lines = (select(LabLine).join(Identity, Identity.id == LabLine.identity_id)
             .where(Identity.user_id == owner_id, Identity.state != "tombstoned").order_by(LabLine.id))
    for line in db.scalars(lines.execution_options(yield_per=25)):
        yield "lab_phone_lines", {"identity_id": line.identity_id, **line_view(line)}
    events = (select(LabEvent, LabLine.identity_id).join(LabLine, LabLine.id == LabEvent.line_id)
              .join(Identity, Identity.id == LabLine.identity_id)
              .where(Identity.user_id == owner_id, Identity.state != "tombstoned")
              .order_by(LabEvent.line_id, LabEvent.seq))
    for event, identity_id in db.execute(events.execution_options(yield_per=25)):
        yield "lab_phone_events", {"identity_id": identity_id, **event_view(event)}


@router.get("")
def read(ident: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    line = find_line(db, user, ident)
    if line:
        expire_unanswered(db, line)
    state = lab_state(db, line)
    db.commit()
    return state


@router.post("")
def allocate(ident: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    line = find_line(db, user, ident)
    if not line:
        line = LabLine(identity_id=ident)
        db.add(line)
        db.flush()
    else:
        expire_unanswered(db, line)
    state = lab_state(db, line)
    db.commit()
    return state


def add_event(db, line, kind, direction, state, text=None):
    entry = LabEvent(line_id=line.id, seq=line.version, kind=kind, direction=direction, state=state)
    if text is not None:
        entry.body = seal(text, f"lab-sms:{line.id}:{entry.seq}")
    db.add(entry)
    db.flush()
    # Keep a bounded history, including an ongoing call even during a long SMS exchange.
    closed = select(LabEvent.seq).where(LabEvent.line_id == line.id, LabEvent.state.not_in(LIVE_CALL_STATES))
    stale = list(db.scalars(closed.order_by(LabEvent.seq.desc()).offset(HISTORY_LIMIT)))
    if stale:
        db.execute(delete(LabEvent).where(LabEvent.line_id == line.id, LabEvent.seq.in_(stale)))


def update_call(db, line, action, call):
    if action in {"receive_call", "place_call"}:
        if call:
            fail(409, "CALL_BUSY", "Сначала завершите текущий звонок")
        incoming = action == "receive_call"
        add_event(db, line, "call", "in" if incoming else "out", "ringing" if incoming else "dialing")
        return
    if not call:
        fail(409, "NO_CALL", "Сейчас нет звонка")
    if action == "answer" and call.state in {"ringing", "dialing"}:
        call.state = "connected"
        call.answered_at = now()
    elif action == "miss" and call.state == "ringing":
        finish(call, "missed", now())
    elif action == "cancel" and call.state == "dialing":
        finish(call, "canceled", now())
    elif action == "hang_up" and call.state == "connected":
        finish(call, "completed", now())
    else:
        fail(409, "INVALID_CALL_STATE", "Это действие недоступно для текущего звонка")


@router.post("/actions")
def apply_action(ident: str, body: Action, user: User = Depends(current_user), db: Session = Depends(get_db)):
    line = find_line(db, user, ident)
    if not line:
        fail(409, "NO_NUMBER", "Сначала выпустите учебный номер")
    expire_unanswered(db, line)
    if body.version != line.version:
        db.commit()
        fail(409, "VERSION_CONFLICT", "История изменилась. Проверьте её и повторите действие")
    action = body.action
    if action in {"receive_sms", "send_sms"}:
        if not body.text or not body.text.strip():
            fail(422, "EMPTY_SMS", "Введите текст сообщения")
    elif body.text is not None:
        fail(422, "UNEXPECTED_TEXT", "Текст допустим только для SMS")
    if not line.enabled and action != "enable":
        fail(409, "NUMBER_DISABLED", "Сначала включите учебный номер")
    line.version += 1
    call = live_call(db, line)
    if action in {"disable", "enable"}:
        line.enabled = action == "enable"
        if not line.enabled and call:
            finish(call, {"ringing": "missed", "dialing": "canceled", "connected": "completed"}[call.state], now())
    elif action in {"receive_sms", "send_sms", "receive_code"}:
        if action == "receive_code":
            text = f"Код учебного магазина: {secrets.randbelow(1_000_000):06d}"
        else:
            text = body.text.strip()
        outgoing = action == "send_sms"
        add_event(db, line, "sms", "out" if outgoing else "in", "sent" if outgoing else "received", text)
    else:
        update_call(db, line, action, call)
    db.flush()
    state = lab_state(db, line)
    db.commit()
    return state

