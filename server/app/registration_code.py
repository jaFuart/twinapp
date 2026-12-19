"""Read a registration email code for one short-lived, explicitly bound signup."""
import hmac
import re
import secrets
from time import time_ns

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import digest, fail
from .db import get_db
from .extension import extension_session
from .extension_credentials import Fill, Selection, authorized_site
from .mail_models import MailReceipt, MailSpool
from .mail_service import blocked, mvalue
from .models import Challenge, Identity, Message
from .signup_mail_code import registration_code
from .vault import IdentityVault, vault_contents


router = APIRouter(prefix="/extension/credentials/registration-code", tags=["Подтверждение регистрации по почте"])
LIFETIME = 600
SECOND = 1_000_000_000
TICKET = re.compile(r"([0-9a-f-]{36})\.(\d{1,20})\.(\d{1,12})\.([0-9a-f]{64})\.[0-9a-f]{16}\.[0-9a-f]{64}", re.ASCII)

class CodeRequest(Selection):
    ticket: str = Field(min_length=1, max_length=256)


def bound_card(db, owner_id, ident, origin):
    row = db.execute(select(Identity, IdentityVault)
                     .join(IdentityVault, IdentityVault.identity_id == Identity.id)
                     .where(Identity.id == ident, Identity.user_id == owner_id, Identity.state == "active",
                            Identity.extension_site == origin, Identity.login_origin == origin,
                            Identity.address.is_not(None)).with_for_update()).one_or_none()
    if row:
        contact, vault = row
        data, _ = vault_contents(vault, owner_id, contact.id)
        if (contact.address == data["username"] or data.get("uses_alias")) and data["box"]:
            return contact, vault
    fail(409, "REGISTRATION_CODE_UNAVAILABLE", "Карточка регистрации для этого сайта больше недоступна")


def signature(owner, installation, origin, payload):
    return digest("\n".join(("registration-email-v1", owner.id, installation.id, origin, owner.password_hash,
                             owner.totp or "", payload)))


def challenge_id(identity_id):
    return digest("registration-email-card:" + identity_id)


@router.post("/start")
def start(body: Fill, credentials=Depends(extension_session), db: Session = Depends(get_db)):
    origin, _, _ = authorized_site(body, credentials)
    owner, installation = credentials
    contact, vault = bound_card(db, owner.id, body.identity_id, origin)
    started = time_ns()
    expires = min(started // SECOND + LIFETIME, installation.expires_at)
    payload = f"{contact.id}.{started}.{vault.version}.{digest(contact.address)}.{secrets.token_hex(8)}"
    mac = signature(owner, installation, origin, payload)
    db.merge(Challenge(id=challenge_id(contact.id), user_id=owner.id, kind="registration_email",
                       payload=digest(mac), expires_at=expires))
    db.commit()
    return {"ticket": payload + "." + mac, "address": contact.address, "expires_at": expires}


def code_for_delivery(db, owner, contact, host, demo, started, stamp):
    # SMTP intake and start() hold the same owner lock. Queue delays or a forged Date header
    # cannot move an old receipt into this registration window.
    rows = db.execute(select(Message, MailSpool.id).select_from(MailReceipt)
                      .outerjoin(Message, Message.id == MailReceipt.id)
                      .outerjoin(MailSpool, MailSpool.id == MailReceipt.spool_id)
                      .where(MailReceipt.user_id == owner.id, MailReceipt.identity_id == contact.id,
                             MailReceipt.useful.is_(True), MailReceipt.envelope_from_aligned.is_(True),
                             MailReceipt.created_at >= started // SECOND, MailReceipt.received_ns > started,
                             MailReceipt.received_ns <= stamp, MailReceipt.expires_at > stamp // SECOND)
                      .order_by(MailReceipt.received_ns.desc()))
    for message, pending in rows:
        if message is None:
            return {"state": "waiting" if pending else "unavailable"}
        if (message.direction != "in" or message.state != "inbox" or message.user_id != owner.id
                or message.identity_id != contact.id or message.expires_at <= stamp // SECOND):
            continue
        sender = mvalue(message, "sender").casefold()
        matches_site = sender == "orders@shop.test" if demo else sender.rpartition("@")[2] == host
        if not matches_site or blocked(db, contact.id, sender):
            continue
        result = registration_code(mvalue(message, "subject"), mvalue(message, "body_text"))
        if result is not None:
            return result
    return {"state": "waiting"}


@router.post("")
def lookup(body: CodeRequest, credentials=Depends(extension_session), db: Session = Depends(get_db)):
    origin, host, demo = authorized_site(body, credentials)
    owner, installation = credentials
    match = TICKET.fullmatch(body.ticket)
    payload, _, mac = body.ticket.rpartition(".")
    stamp = time_ns()
    if (not match or not hmac.compare_digest(signature(owner, installation, origin, payload), mac)
            or not int(match[2]) <= stamp < (int(match[2]) // SECOND + LIFETIME) * SECOND):
        fail(410, "REGISTRATION_CODE_EXPIRED", "Предложение подтверждения регистрации истекло")
    contact, vault = bound_card(db, owner.id, match[1], origin)
    latest = db.get(Challenge, challenge_id(contact.id))
    if not latest or not hmac.compare_digest(latest.payload, digest(mac)):
        fail(410, "REGISTRATION_CODE_EXPIRED", "Предложение подтверждения регистрации истекло")
    if vault.version != int(match[3]) or not hmac.compare_digest(digest(contact.address), match[4]):
        fail(409, "REGISTRATION_CODE_UNAVAILABLE", "Данные карточки изменились после начала регистрации")
    result = code_for_delivery(db, owner, contact, host, demo, int(match[2]), stamp)
    db.commit()
    return result
