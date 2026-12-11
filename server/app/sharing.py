"""Time-limited, field-selected snapshots of a contact."""
import json
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import BigInteger, ForeignKey, String, Text, delete, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .auth import Input, current_user, peer, rate
from .billing import lock_account
from .core import PUBLIC_URL, digest, fail, now, open_seal, seal, uid
from .db import Base, get_db
from .models import Identity, User
from .routes import identity

router = APIRouter(tags=["Обмен контактом"])
ShareField = Literal["label", "email", "site"]
MAX_ACTIVE = 5


class ContactShare(Base):
    __tablename__ = "contact_shares"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    identity_id: Mapped[str] = mapped_column(ForeignKey("identities.id", ondelete="CASCADE"), index=True)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    field_names: Mapped[str] = mapped_column(String(32))
    snapshot: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[int] = mapped_column(BigInteger, index=True)


class NewShare(Input):
    fields: list[ShareField] = Field(min_length=1, max_length=3)
    hours: Literal[1, 24, 168]


class OpenShare(Input):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$", min_length=43, max_length=43)


def revoke_identity_shares(db: Session, identity_id: str):
    return db.execute(delete(ContactShare).where(ContactShare.identity_id == identity_id)).rowcount


def revoke_owner_shares(db: Session, user_id: str):
    contacts = select(Identity.id).where(Identity.user_id == user_id)
    return db.execute(delete(ContactShare).where(ContactShare.identity_id.in_(contacts))).rowcount


def sweep_shares(db: Session, at: int):
    return db.execute(delete(ContactShare).where(ContactShare.expires_at <= at)).rowcount


def describe(row: ContactShare):
    return {"id": row.id, "fields": row.field_names.split(","), "created_at": row.created_at,
            "expires_at": row.expires_at}


@router.get("/identities/{ident}/shares")
def list_shares(ident: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    contact = identity(db, user, ident)
    rows = db.scalars(select(ContactShare).where(
        ContactShare.identity_id == contact.id, ContactShare.expires_at > now()
    ).order_by(ContactShare.created_at.desc(), ContactShare.id))
    return {"items": [describe(row) for row in rows]}


@router.post("/identities/{ident}/shares", status_code=201)
def create_share(ident: str, body: NewShare, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rate(db, "share-create", user.id, 30, 3600)
    owner = lock_account(db, user.id)
    contact = identity(db, owner, ident, lock=True)
    if owner.status != "active" or contact.state != "active":
        fail(409, "SHARE_DISABLED", "Для создания ссылки нужен действующий контакт")
    available = {"label": contact.label, "email": contact.address, "site": contact.site_host}
    fields = [key for key in available if key in body.fields]
    if len(fields) != len(body.fields) or not all(available[key] for key in fields):
        fail(422, "SHARE_FIELDS", "Выберите заполненные поля контакта")
    at = now()
    count = db.scalar(select(func.count()).select_from(ContactShare).where(
        ContactShare.identity_id == ident, ContactShare.expires_at > at))
    if count >= MAX_ACTIVE:
        fail(409, "SHARE_LIMIT", "У контакта уже пять ссылок. Отзовите одну, чтобы создать новую")
    token = secrets.token_urlsafe(32)
    share_id = uid()
    snapshot = json.dumps({key: available[key] for key in fields}, ensure_ascii=False)
    row = ContactShare(id=share_id, identity_id=ident, field_names=",".join(fields),
                       token_digest=digest("contact-share:" + token),
                       snapshot=seal(snapshot, f"share:{share_id}:snapshot"), created_at=at,
                       expires_at=at + body.hours * 3600)
    db.add(row)
    db.commit()
    return {**describe(row), "url": f"{PUBLIC_URL}/?share=contact#token={token}"}


@router.delete("/identities/{ident}/shares/{share_id}")
def revoke_share(ident: str, share_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    contact = identity(db, user, ident, lock=True)
    removed = db.execute(delete(ContactShare).where(ContactShare.id == share_id,
                                                     ContactShare.identity_id == contact.id))
    if not removed.rowcount:
        fail(404, "NOT_FOUND", "Ссылка не найдена")
    db.commit()
    return {"revoked": True}


@router.post("/shared/resolve")
def resolve_share(body: OpenShare, request: Request, db: Session = Depends(get_db)):
    rate(db, "share-resolve", peer(request), 120, 60)
    row = db.scalar(select(ContactShare).join(Identity, Identity.id == ContactShare.identity_id)
                    .join(User, Identity.user_id == User.id).where(
        ContactShare.token_digest == digest("contact-share:" + body.token),
        ContactShare.expires_at > now(), Identity.state == "active", User.status == "active"))
    if row is None:
        fail(404, "SHARE_UNAVAILABLE", "Ссылка недоступна")
    fields = json.loads(open_seal(row.snapshot, f"share:{row.id}:snapshot"))
    return {"fields": fields, "expires_at": row.expires_at}
