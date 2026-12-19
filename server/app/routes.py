import base64
import json
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import Field
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer

from .auth import Input, current_user, stepped_user
from .billing import current_plan, lock_account
from .core import ALIAS_DOMAIN, digest, fail, hostname, normalize_email, now, open_seal, outbound_paused, seal, uid
from .db import get_db
from .models import AndroidAutofillBinding, Block, Delivery, Identity, Issuance, Message, Reminder, SenderRule, Tombstone, User
from .attachments import with_files
from .mail_models import MailReceipt
from .signup_mail_code import owner_verification_code


router = APIRouter()


class CreateIdentity(Input):
    label: str = Field(min_length=1, max_length=80)
    site_host: str | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=500)
    forwarding_enabled: bool = False


class UpdateIdentity(Input):
    version: int | None = Field(default=None, ge=1)
    label: str | None = Field(default=None, min_length=1, max_length=80)
    site_host: str | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=500)


class Settings(Input):
    version: int | None = Field(default=None, ge=1)
    state: Literal["active", "disabled"] | None = None
    forwarding_enabled: bool | None = None
    muted: bool | None = None
    screen_senders: bool | None = None


class Retire(Input):
    version: int | None = Field(default=None, ge=1)
    address: str = Field(max_length=254)


class Sender(Input):
    sender: str = Field(max_length=254)


class Reply(Input):
    reply_to_message_id: str = Field(max_length=36)
    body_text: str = Field(min_length=1, max_length=65536)
    personal_contact_disclosure_confirmed: bool = False


def clean_label(label):
    value = label.strip()
    if not value:
        fail(422, "INVALID_LABEL", "Введите название контакта")
    return value


def page(db, query, model, limit, cursor):
    if cursor:
        try:
            stamp, last_id = json.loads(base64.urlsafe_b64decode(cursor))
            if not isinstance(stamp, int) or not isinstance(last_id, str) or len(last_id) != 36:
                raise ValueError()
        except (ValueError, TypeError, UnicodeError):
            fail(400, "INVALID_CURSOR", "Не удалось открыть следующую страницу")
        query = query.where(or_(model.created_at < stamp, and_(model.created_at == stamp, model.id < last_id)))
    rows = list(db.scalars(query.order_by(model.created_at.desc(), model.id.desc()).limit(limit + 1)))
    more = None
    if len(rows) > limit:
        rows.pop()
        more = base64.urlsafe_b64encode(json.dumps([rows[-1].created_at, rows[-1].id]).encode()).decode()
    return rows, more


def identity_view(row, user):
    effective = not outbound_paused() and row.forwarding_enabled and bool(user.forwarding) and row.state == "active"
    return {"id": row.id, "label": row.label, "site_host": row.site_host, "login_origin": row.login_origin, "note": "" if row.state == "tombstoned" else row.note,
            "version": row.version, "created_at": row.created_at, "updated_at": row.updated_at,
            "email_alias": {"address": row.address, "state": row.state, "muted": row.muted,
                "screen_senders": row.screen_senders,
                "forwarding_enabled": row.forwarding_enabled, "forwarding_effective": effective},
            "organizer": {"star": row.starred, "folder": row.folder, "category": row.category,
                          "version": row.organizer_version},
            "phone_alias": None}


def identity(db, user, ident, lock=False):
    query = select(Identity).where(Identity.user_id == user.id, Identity.id == ident)
    result = db.scalar(query.with_for_update() if lock else query)
    if not result:
        fail(404, "NOT_FOUND", "Контакт не найден")
    return result


def check_version(row, version, request):
    header = request.headers.get("if-match", "").strip('"')
    expected = int(header) if header.isdecimal() and len(header) < 10 else version
    if row.version != expected:
        fail(409, "VERSION_CONFLICT", "Контакт уже изменился. Обновите данные", version=row.version)


def quota(db, user):
    plan = current_plan(db, user.id)
    used = user.aliases_issued if plan.id == "free-v1" else db.scalar(select(func.count()).select_from(Identity)
           .where(Identity.user_id == user.id, Identity.address.is_not(None)))
    return {"used": used, "limit": plan.aliases}


@router.get("/identities")
def identities(limit: int = Query(30, ge=1, le=100), cursor: str | None = Query(None, max_length=256),
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows, more = page(db, select(Identity).where(Identity.user_id == user.id, Identity.state != "tombstoned"), Identity, limit, cursor)
    return {"items": [identity_view(row, user) for row in rows], "quota": quota(db, user), "next_cursor": more}


@router.post("/identities", status_code=201)
def create_identity(body: CreateIdentity, user: User = Depends(current_user), db: Session = Depends(get_db),
                    key: str | None = Header(default=None, alias="Idempotency-Key", min_length=1, max_length=128)):
    user = lock_account(db, user.id)
    if user.status != "active":
        fail(403, "ACCOUNT_SUSPENDED", "Операции с аккаунтом приостановлены")
    if body.note and user.private_vault:
        fail(409, "PRIVATE_VAULT", "Добавьте заметку в разблокированном хранилище")
    signature = digest(body.model_dump_json())
    if key:
        previous = db.get(Issuance, (user.id, digest(key)))
        if previous:
            if previous.fingerprint != signature:
                fail(409, "IDEMPOTENCY_CONFLICT", "Этим ключом уже был создан другой контакт")
            return identity_view(identity(db, user, previous.identity_id), user)
    row = allocate_identity(db, user, clean_label(body.label), hostname(body.site_host),
                            body.note or "", body.forwarding_enabled)
    if key:
        db.add(Issuance(user_id=user.id, key=digest(key), fingerprint=signature, identity_id=row.id))
    db.commit()
    return identity_view(row, user)


def allocate_identity(db, user, label, site, note="", forwarding_enabled=False, *, identity_id=None):
    """Issue an address inside the caller's locked account transaction."""
    budget = quota(db, user)
    if budget["used"] >= budget["limit"]:
        fail(409, "QUOTA_EXCEEDED", "Достигнут лимит адресов вашего тарифа", **budget)
    for _ in range(8):
        local = base64.b32encode(secrets.token_bytes(10)).decode().lower()
        address = f"{local}@{ALIAS_DOMAIN}"
        try:
            with db.begin_nested():
                # Reserve the fingerprint forever, including concurrently retired aliases.
                db.add(Tombstone(digest=digest(address)))
                db.flush()
                row = Identity(id=identity_id, user_id=user.id, label=label, site_host=site, note=note,
                               address=address, forwarding_enabled=forwarding_enabled)
                db.add(row)
                db.flush()
            break
        except IntegrityError:
            if identity_id and db.get(Identity, identity_id) is not None:
                fail(409, "VERSION_CONFLICT", "Карточка изменилась. Обновите данные")
            if not db.get(Tombstone, digest(address)):
                raise
    else:
        fail(503, "ALIAS_UNAVAILABLE", "Не удалось выделить адрес. Повторите позже")
    user.aliases_issued += 1
    return row


@router.get("/identities/{ident}")
def get_identity(ident: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return identity_view(identity(db, user, ident), user)


@router.patch("/identities/{ident}")
def patch_identity(ident: str, body: UpdateIdentity, request: Request,
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    if "site_host" in body.model_fields_set or "note" in body.model_fields_set:
        user = lock_account(db, user.id)
        if user.status != "active":
            fail(403, "ACCOUNT_SUSPENDED", "Операции с аккаунтом приостановлены")
    if body.note and user.private_vault:
        fail(409, "PRIVATE_VAULT", "Добавьте заметку в разблокированном хранилище")
    row = identity(db, user, ident, lock=True)
    check_version(row, body.version, request)
    if row.state == "tombstoned":
        fail(404, "NOT_FOUND", "Маска не найдена")
    if body.label is not None:
        row.label = clean_label(body.label)
    if "site_host" in body.model_fields_set:
        site = hostname(body.site_host)
        if site != row.site_host:
            from .vault import IdentityVault, locked_owner
            if db.get(IdentityVault, ident) is not None:
                # A changed host changes the site eligible for the saved credentials.
                locked_owner(request, stepped_user(request, user), db)
            row.extension_site = None
            row.login_origin = None
            row.site_host = site
    if "note" in body.model_fields_set:
        row.note = body.note or ""
    row.version += 1
    db.commit()
    return identity_view(row, user)


@router.patch("/identities/{ident}/email-settings")
def settings(ident: str, body: Settings, request: Request,
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = identity(db, user, ident, lock=True)
    check_version(row, body.version, request)
    if row.state not in {"active", "disabled"}:
        fail(409, "ALIAS_UNAVAILABLE", "Нельзя изменить состояние этого адреса")
    if body.state == "active" and row.folder == "trash":
        fail(409, "RESTORE_FIRST", "Сначала верните маску из корзины")
    for name in ("state", "muted", "forwarding_enabled", "screen_senders"):
        if getattr(body, name) is not None:
            setattr(row, name, getattr(body, name))
    row.version += 1
    db.commit()
    return identity_view(row, user)


@router.delete("/identities/{ident}/email-alias")
def retire(ident: str, body: Retire, request: Request, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    from .phone_lab import clear_phone_lab
    from .sharing import revoke_identity_shares
    from .vault import IdentityVault

    row = identity(db, user, ident, lock=True)
    check_version(row, body.version, request)
    if row.address is None or body.address != row.address:
        fail(400, "CONFIRMATION_REQUIRED", "Введите удаляемый адрес целиком")
    row.address = None
    row.state = "tombstoned"
    row.forwarding_enabled = False
    row.version += 1
    db.execute(delete(Message).where(Message.identity_id == row.id, Message.user_id == user.id))
    db.execute(update(MailReceipt).where(MailReceipt.user_id == user.id, MailReceipt.identity_id == row.id).values(size=0))
    db.execute(delete(Block).where(Block.identity_id == row.id))
    db.execute(delete(SenderRule).where(SenderRule.identity_id == row.id))
    db.execute(update(Reminder).where(Reminder.identity_id == row.id, Reminder.user_id == user.id)
               .values(identity_id=None, version=Reminder.version + 1))
    row.note = ""
    db.execute(delete(IdentityVault).where(IdentityVault.identity_id == row.id))
    db.execute(delete(AndroidAutofillBinding).where(AndroidAutofillBinding.identity_id == row.id))
    clear_phone_lab(db, row.id)
    revoke_identity_shares(db, row.id)
    db.commit()
    return identity_view(row, user)


@router.get("/identities/{ident}/blocks")
def list_blocks(ident: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    identity(db, user, ident)
    rows = db.scalars(select(Block).where(Block.identity_id == ident).order_by(Block.created_at.desc()))
    return {"items": [{"id": b.id, "sender": open_seal(b.sender, f"block:{b.id}:sender")} for b in rows]}


@router.post("/identities/{ident}/blocks", status_code=201)
def block(ident: str, body: Sender, user: User = Depends(current_user), db: Session = Depends(get_db)):
    identity(db, user, ident, lock=True)
    sender = normalize_email(body.sender)
    signature = digest(sender)
    row = db.scalar(select(Block).where(Block.identity_id == ident, Block.sender_digest == signature))
    if not row:
        if db.scalar(select(func.count()).select_from(Block).where(Block.identity_id == ident)) >= 500:
            fail(409, "QUOTA_EXCEEDED", "Достигнут предел списка блокировок")
        key = uid()
        row = Block(id=key, identity_id=ident, sender_digest=signature, sender=seal(sender, f"block:{key}:sender"))
        db.execute(delete(SenderRule).where(SenderRule.identity_id == ident, SenderRule.sender_digest == signature))
        db.add(row)
        db.commit()
    return {"id": row.id, "sender": sender}


@router.delete("/identities/{ident}/blocks/{block_id}")
def unblock(ident: str, block_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    identity(db, user, ident)
    result = db.execute(delete(Block).where(Block.id == block_id, Block.identity_id == ident))
    if not result.rowcount:
        fail(404, "NOT_FOUND", "Правило не найдено")
    db.commit()
    return {"removed": True}


def get_message(db, user, ident):
    row = db.scalar(select(Message).where(Message.user_id == user.id, Message.id == ident, Message.expires_at > now()))
    if not row:
        fail(404, "NOT_FOUND", "Письмо не найдено или срок хранения истёк")
    return row


def message_view(row, include_body=True):
    result = {key: getattr(row, key) for key in ("id", "identity_id", "conversation_id", "read", "direction",
                                                "state", "created_at", "expires_at", "safe_reply")}
    if outbound_paused() or row.state == "request":
        result["safe_reply"] = False
    for field in (("sender", "subject", "body_text") if include_body else ("sender", "subject")):
        result[field] = open_seal(getattr(row, field), f"message:{row.id}:{field}")
    return result


@router.get("/messages")
def messages(identity_id: str | None = None, limit: int = Query(30, ge=1, le=100),
             cursor: str | None = Query(None, max_length=256), inbox_summary: bool = False,
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = select(Message).where(Message.user_id == user.id, Message.expires_at > now())
    if inbox_summary:
        query = query.options(defer(Message.body_text)).where(Message.direction == "in", Message.state == "inbox")
    if identity_id:
        identity(db, user, identity_id)
        query = query.where(Message.identity_id == identity_id)
    rows, more = page(db, query, Message, limit, cursor)
    items = [message_view(row, include_body=not inbox_summary) for row in rows]
    return {"items": items if inbox_summary else with_files(db, items), "next_cursor": more}


@router.get("/messages/{ident}")
def message(ident: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    result = message_view(get_message(db, user, ident))
    code = None
    if result["direction"] == "in" and result["state"] == "inbox":
        code = owner_verification_code(result["subject"], result["body_text"])
    return {**with_files(db, [result])[0], "verification_code": code}


@router.post("/messages/{ident}/read")
def read_message(ident: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = get_message(db, user, ident)
    row.read = True
    db.commit()
    return {"read": True}


@router.delete("/messages/{ident}")
def remove_message(ident: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = get_message(db, user, ident)
    db.delete(row)
    db.execute(update(MailReceipt).where(MailReceipt.id == ident, MailReceipt.user_id == user.id).values(size=0))
    db.commit()
    return {"removed": True}


@router.get("/conversations/{ident}/messages")
def thread(ident: str, limit: int = Query(30, ge=1, le=100), cursor: str | None = Query(None, max_length=256),
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    query = select(Message).where(Message.user_id == user.id, Message.conversation_id == ident, Message.expires_at > now())
    rows, more = page(db, query, Message, limit, cursor)
    if not rows and not cursor:
        fail(404, "NOT_FOUND", "Переписка не найдена")
    return {"items": with_files(db, [message_view(row) for row in rows]), "next_cursor": more}


@router.post("/conversations/{ident}/replies", status_code=202)
def reply(ident: str, body: Reply, user: User = Depends(current_user), db: Session = Depends(get_db),
          key: str = Header(alias="Idempotency-Key", min_length=1, max_length=128)):
    from .mail_service import queue_reply
    original = get_message(db, user, body.reply_to_message_id)
    if original.conversation_id != ident:
        fail(404, "NOT_FOUND", "Переписка не найдена")
    result = queue_reply(db, user.id, original.id, body.body_text, key, body.personal_contact_disclosure_confirmed)
    db.commit()
    return result


@router.get("/deliveries/{ident}")
def delivery_state(ident: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(Delivery).where(Delivery.id == ident, Delivery.user_id == user.id))
    if not row:
        fail(404, "NOT_FOUND", "Доставка не найдена")
    return {"id": row.id, "message_id": row.message_id, "state": row.state, "kind": row.kind, "created_at": row.created_at}
