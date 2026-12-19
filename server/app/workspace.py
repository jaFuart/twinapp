"""Personal organization, sender decisions and external subscription reminders."""
from datetime import date
from uuid import UUID
import json
import re
from typing import Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .auth import Input, current_user, locked_session
from .core import digest, fail, normalize_email, now, open_seal, seal, uid
from .db import get_db
from .models import Block, Identity, Message, Reminder, SenderRule, User
from .routes import get_message, identity, identity_view, message_view

router = APIRouter(tags=["Личный кабинет"])


def writable(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return locked_session(request, user, db)[0]


def active_card(db, user, ident):
    row = identity(db, user, ident, lock=True)
    if row.state == "tombstoned":
        fail(404, "NOT_FOUND", "Маска не найдена")
    return row


class OrganizerPatch(Input):
    version: int = Field(strict=True, ge=0)
    star: bool | None = Field(default=None, strict=True)
    folder: Literal["active", "ignored", "trash"] | None = None
    category: Literal["Покупки", "Подписки", "Общение", "Поездки", "Работа", "Доставка", "Без категории"] | None = None
    importing: bool = False


@router.post("/identities/{ident}/organizer")
@router.patch("/identities/{ident}/organizer")
def organize(ident: str, body: OrganizerPatch, owner: User = Depends(writable), db: Session = Depends(get_db)):
    row = active_card(db, owner, ident)
    if body.importing and row.organizer_version:
        # Only the first browser with legacy choices may initialize this record.
        return identity_view(row, owner)
    if row.organizer_version != body.version:
        fail(409, "VERSION_CONFLICT", "Маска изменена на другом устройстве. Проверьте её и повторите действие.")
    if body.star is not None:
        row.starred = body.star
    if body.category is not None:
        row.category = body.category
    if body.folder:
        # Never disable a reactivated address based on stale local preferences.
        if body.folder == "trash" and row.state == "active":
            if not body.importing:
                row.state = "disabled"
                row.version += 1
                row.folder = "trash"
        else:
            row.folder = body.folder
    row.organizer_version += 1
    db.commit()
    return identity_view(row, owner)


class Rule(Input):
    sender: str = Field(max_length=254)
    silent: bool = Field(default=False, strict=True)


def rule_view(row):
    return {"id": row.id, "sender": open_seal(row.sender, f"rule:{row.id}:sender"), "silent": row.silent}


def allow_sender(db, card, sender, silent):
    signature = digest(sender.casefold())
    if db.scalar(select(Block.id).where(Block.identity_id == card.id, Block.sender_digest == signature)):
        fail(409, "SENDER_BLOCKED", "Сначала снимите блокировку этого адреса")
    row = db.scalar(select(SenderRule).where(SenderRule.identity_id == card.id, SenderRule.sender_digest == signature))
    if row is None:
        if db.scalar(select(func.count()).select_from(SenderRule).where(SenderRule.identity_id == card.id)) >= 500:
            fail(409, "QUOTA_EXCEEDED", "Достигнут предел списка отправителей")
        key = uid()
        row = SenderRule(id=key, identity_id=card.id, sender_digest=signature,
                         sender=seal(sender, f"rule:{key}:sender"))
        db.add(row)
    row.silent = silent
    return row


@router.get("/identities/{ident}/senders")
def senders(ident: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    identity(db, user, ident)
    rows = db.scalars(select(SenderRule).where(SenderRule.identity_id == ident).order_by(SenderRule.created_at.desc()))
    return {"items": [rule_view(row) for row in rows]}


@router.post("/identities/{ident}/senders")
def save_sender(ident: str, body: Rule, owner: User = Depends(writable), db: Session = Depends(get_db)):
    card = active_card(db, owner, ident)
    row = allow_sender(db, card, normalize_email(body.sender), body.silent)
    db.commit()
    return rule_view(row)


@router.delete("/identities/{ident}/senders/{rule_id}")
def reset_sender(ident: str, rule_id: str, owner: User = Depends(writable), db: Session = Depends(get_db)):
    active_card(db, owner, ident)
    if not db.execute(delete(SenderRule).where(SenderRule.identity_id == ident, SenderRule.id == rule_id)).rowcount:
        fail(404, "NOT_FOUND", "Правило не найдено")
    db.commit()
    return {"removed": True}


class Decision(Input):
    action: Literal["once", "allow", "silent", "block"]


@router.post("/messages/{ident}/decision")
def decide(ident: str, body: Decision, owner: User = Depends(writable), db: Session = Depends(get_db)):
    card = active_card(db, owner, get_message(db, owner, ident).identity_id)
    row = db.scalar(select(Message).where(Message.id == ident, Message.user_id == owner.id,
                    Message.expires_at > now()).with_for_update().execution_options(populate_existing=True))
    if not row or row.state != "request" or row.direction != "in":
        fail(409, "NOT_REQUEST", "Решение доступно только для новых запросов")
    sender = open_seal(row.sender, f"message:{row.id}:sender")
    signature = digest(sender.casefold())
    blocked = db.scalar(select(Block.id).where(Block.identity_id == card.id, Block.sender_digest == signature))
    if body.action == "block":
        if not blocked:
            if db.scalar(select(func.count()).select_from(Block).where(Block.identity_id == card.id)) >= 500:
                fail(409, "QUOTA_EXCEEDED", "Достигнут предел списка блокировок")
            key = uid()
            db.add(Block(id=key, identity_id=card.id, sender_digest=signature,
                         sender=seal(sender, f"block:{key}:sender")))
        db.execute(delete(SenderRule).where(SenderRule.identity_id == card.id, SenderRule.sender_digest == signature))
        row.state, row.safe_reply = "quarantine", False
    else:
        if blocked:
            fail(409, "SENDER_BLOCKED", "Сначала снимите блокировку этого адреса")
        if body.action != "once":
            allow_sender(db, card, sender, body.action == "silent")
        # No retroactive notification, auto-forward or verification code issued to a waiting login.
        row.state = "inbox"
    db.commit()
    from .attachments import with_files
    return with_files(db, [message_view(row)])[0]


class Schedule(Input):
    identity_id: str | None = Field(default=None, max_length=36)
    name: str = Field(min_length=1, max_length=80)
    amount_minor: int = Field(strict=True, ge=1, le=999999999)
    first_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    interval: Literal["week", "month", "quarter", "year", "once"]
    notice_days: int = Field(default=3, ge=0, le=30, strict=True)
    card_name: str = Field(default="", max_length=40)
    last4: str = Field(default="", pattern=r"^([0-9]{4})?$")
    active: bool = Field(default=True, strict=True)

    @field_validator("card_name")
    @classmethod
    def clean_card_name(cls, value):
        value = value.strip()
        if (re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", value)
                or sum(ch.isdigit() for ch in value) > 2):
            raise ValueError("Use a nickname only, never a card number or security code")
        return value

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value or re.search(r"[\x00-\x1f\x7f\ud800-\udfff]|(?:[0-9][ -]*){12}", value):
            raise ValueError("Invalid service name")
        return value

    @field_validator("first_date")
    @classmethod
    def valid_date(cls, value):
        if not 2000 <= date.fromisoformat(value).year <= 2199:
            raise ValueError("Invalid date")
        return value


class Revision(Input):
    version: int = Field(strict=True, ge=1)


class ReviseSchedule(Schedule, Revision):
    pass


def schedule_view(row):
    payload = open_seal(row.details, f"reminder:{row.user_id}:{row.id}")
    return {**json.loads(payload), "identity_id": row.identity_id, "id": row.id, "version": row.version}


def write_schedule(db, owner, row, body):
    if body.identity_id is not None:
        active_card(db, owner, body.identity_id)
    row.identity_id = body.identity_id
    row.details = seal(body.model_dump_json(exclude={"identity_id", "version"}), f"reminder:{owner.id}:{row.id}")
    db.add(row)
    db.commit()
    return schedule_view(row)


def checked_schedule(db, owner, ident, version):
    row = db.scalar(select(Reminder).where(Reminder.user_id == owner.id, Reminder.id == ident).with_for_update())
    if not row:
        fail(404, "NOT_FOUND", "Подписка не найдена")
    if row.version != version:
        fail(409, "VERSION_CONFLICT", "Подписка уже изменилась. Обновите список.")
    return row


@router.get("/me/reminders")
def schedules(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Reminder).where(Reminder.user_id == user.id).order_by(Reminder.created_at))
    return {"items": [schedule_view(row) for row in rows]}


@router.post("/me/reminders", status_code=201)
def add_schedule(body: Schedule, owner: User = Depends(writable), db: Session = Depends(get_db),
                 key: str | None = Header(default=None, alias="Idempotency-Key", min_length=1, max_length=128)):
    ident = uid()
    if key:
        ident = str(UUID(hex=digest(f"reminder-v1:{owner.id}:{key}")[:32], version=4))
        previous = db.get(Reminder, ident)
        if previous:
            if previous.user_id == owner.id and schedule_view(previous) == {**body.model_dump(), "id": ident, "version": 1}:
                return schedule_view(previous)
            fail(409, "IDEMPOTENCY_CONFLICT", "Эта подписка уже сохранена. Обновите календарь.")
    if db.scalar(select(func.count()).select_from(Reminder).where(Reminder.user_id == owner.id)) >= 200:
        fail(409, "QUOTA_EXCEEDED", "В календаре может быть до 200 подписок")
    return write_schedule(db, owner, Reminder(id=ident, user_id=owner.id), body)


@router.patch("/me/reminders/{ident}")
def edit_schedule(ident: str, body: ReviseSchedule, owner: User = Depends(writable), db: Session = Depends(get_db)):
    row = checked_schedule(db, owner, ident, body.version)
    row.version += 1
    return write_schedule(db, owner, row, body)


@router.delete("/me/reminders/{ident}")
def delete_schedule(ident: str, body: Revision, owner: User = Depends(writable), db: Session = Depends(get_db)):
    db.delete(checked_schedule(db, owner, ident, body.version))
    db.commit()
    return {"removed": True}


@router.get("/me/activity")
def activity(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Supplement paged mail with owner-scoped events. Never expose simulated traffic publicly."""
    from .phone_lab import LabEvent, LabLine, event_view, line_view, local_enabled
    items = []
    if local_enabled():
        query = (select(LabEvent, LabLine).join(LabLine, LabLine.id == LabEvent.line_id)
                 .join(Identity, Identity.id == LabLine.identity_id)
                 .where(Identity.user_id == user.id, Identity.state != "tombstoned")
                 .order_by(LabEvent.created_at.desc(), LabEvent.seq.desc(), LabEvent.line_id.desc()).limit(5000))
        for event, line in db.execute(query):
            items.append({**event_view(event), "identity_id": line.identity_id,
                          "id": f"lab-{line.id}-{event.seq}", "number": line_view(line)["number"], "lab": True})
    return {"items": items}
