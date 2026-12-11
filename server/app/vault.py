"""Owner-only credentials for a website identity."""
import base64
import binascii
import hmac
import json
import re
import time
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, Session, mapped_column

from .auth import Input, stepped_user
from .core import fail, now, open_seal, seal
from .db import Base, get_db
from .models import User
from .routes import identity


router = APIRouter(prefix="/identities/{ident}/vault", tags=["Данные для входа"])
INVALID_TEXT = re.compile(r"[\x00\ud800-\udfff]")


class IdentityVault(Base):
    __tablename__ = "identity_vaults"
    identity_id: Mapped[str] = mapped_column(ForeignKey("identities.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int]
    contents: Mapped[str] = mapped_column(Text)


class VaultPatch(Input):
    version: int = Field(ge=0)
    username: str | None = Field(default=None, max_length=254)
    password: str | None = Field(default=None, max_length=1024)
    totp_secret: str | None = Field(default=None, max_length=2048)


class Reveal(Input):
    field: Literal["password", "history", "code"]


def invalid_totp():
    fail(422, "INVALID_TOTP", "Проверьте ключ Base32 или ссылку otpauth://totp, которую выдал сайт")


def totp_settings(value: str) -> dict:
    value = value.strip()
    algorithm, digits, period = "sha1", 6, 30
    if "://" in value:
        try:
            uri = urlsplit(value)
            if uri.scheme != "otpauth" or uri.netloc != "totp" or uri.fragment:
                invalid_totp()
            fields = parse_qs(uri.query, keep_blank_values=True, max_num_fields=16)
            if any(len(values) != 1 for values in fields.values()) or "secret" not in fields:
                invalid_totp()
            value = fields["secret"][0]
            algorithm = fields.get("algorithm", ["SHA1"])[0].lower()
            digits = int(fields.get("digits", ["6"])[0])
            period = int(fields.get("period", ["30"])[0])
        except ValueError:
            invalid_totp()
    if algorithm not in {"sha1", "sha256", "sha512"} or digits not in {6, 8} or not 1 <= period <= 300:
        invalid_totp()
    value = re.sub(r"\s+", "", value).upper()
    if not re.fullmatch(r"[A-Z2-7]+={0,6}", value):
        invalid_totp()
    key = value.rstrip("=")
    key += "=" * (-len(key) % 8)
    try:
        raw = base64.b32decode(key)
    except (ValueError, binascii.Error):
        invalid_totp()
    if not 10 <= len(raw) <= 128:
        invalid_totp()
    return {"key": base64.b32encode(raw).decode(), "algorithm": algorithm, "digits": digits, "period": period}


def current_code(settings: dict, at: int) -> dict:
    counter, seconds = divmod(at, settings["period"])
    digest = hmac.digest(base64.b32decode(settings["key"]), counter.to_bytes(8, "big"), settings["algorithm"])
    offset = digest[-1] & 15
    number = int.from_bytes(digest[offset:offset + 4], "big") & 0x7fffffff
    digits = settings["digits"]
    return {"code": str(number % 10**digits).zfill(digits), "valid_for": settings["period"] - seconds}


def vault_contents(row, user_id, ident):
    context = f"identity-vault:v1:{user_id}:{ident}"
    data = json.loads(open_seal(row.contents, context)) if row else {"username": "", "passwords": [], "totp": None}
    return data, context


def password_history(history, value):
    if not value:
        return []
    if history and history[0]["value"] == value:
        return history
    return [{"value": value, "set_at": now()}, *history[:4]]


def store_vault(db, ident, row, data, context):
    if row is None:
        row = IdentityVault(identity_id=ident, version=0)
        db.add(row)
    row.contents = seal(json.dumps(data, ensure_ascii=False), context)
    row.version += 1
    return row


def load_vault(db, user, ident, write=False):
    contact = identity(db, user, ident, lock=write)
    if contact.state == "tombstoned":
        fail(404, "NOT_FOUND", "Контакт не найден")
    row = db.get(IdentityVault, ident)
    data, context = vault_contents(row, user.id, contact.id)
    return row, data, context


def summary(row, data):
    return {"version": row.version if row else 0, "username": data["username"],
            "password_count": len(data["passwords"]), "has_totp": data["totp"] is not None}


@router.get("")
def view(ident: str, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    row, data, _ = load_vault(db, user, ident)
    return summary(row, data)


@router.patch("")
def save(ident: str, body: VaultPatch, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    row, data, context = load_vault(db, user, ident, write=True)
    if body.version != (row.version if row else 0):
        fail(409, "VERSION_CONFLICT", "Данные изменились в другой вкладке. Загрузите текущую версию")
    updated = dict(data)
    if "username" in body.model_fields_set:
        updated["username"] = (body.username or "").strip()
    if "totp_secret" in body.model_fields_set:
        updated["totp"] = totp_settings(body.totp_secret) if body.totp_secret else None
    if "password" in body.model_fields_set:
        updated["passwords"] = password_history(data["passwords"], body.password)
    if data != updated:
        row = store_vault(db, ident, row, updated, context)
        db.commit()
    return summary(row, updated)


@router.post("/reveal")
def reveal(ident: str, body: Reveal, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    _, data, _ = load_vault(db, user, ident)
    if body.field == "history":
        return {"items": data["passwords"]}
    if body.field == "password" and data["passwords"]:
        return {"password": data["passwords"][0]["value"]}
    if body.field == "code" and data["totp"]:
        at_ms = time.time_ns() // 1_000_000
        at, fraction_ms = divmod(at_ms, 1000)
        code = current_code(data["totp"], at)
        return {**code, "valid_for_ms": code["valid_for"] * 1000 - fraction_ms}
    fail(404, "EMPTY_FIELD", "Сначала сохраните данные сайта")

