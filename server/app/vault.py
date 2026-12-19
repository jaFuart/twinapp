"""Owner-only credentials for a website identity."""
import base64
import binascii
import hmac
import json
import re
import time
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit

from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, Depends, Request
from pydantic import Field, field_validator
from sqlalchemy import ForeignKey, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .auth import Input, locked_session, stepped_user
from .core import fail, now, open_seal, seal
from .db import Base, get_db
from .models import Identity, User
from .routes import identity


router = APIRouter(tags=["Данные для входа"])
CARD = "/identities/{ident}/vault"
INVALID_TEXT = re.compile(r"[\x00\ud800-\udfff]")
CardId = Annotated[str, Field(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")]
# SHA-256, unpadded canonical base64url (last two bits are zero).
KeyId = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{42}[AEIMQUYcgkosw048]$")]


class IdentityVault(Base):
    __tablename__ = "identity_vaults"
    identity_id: Mapped[str] = mapped_column(ForeignKey("identities.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int]
    contents: Mapped[str] = mapped_column(Text)


class SecretBox(Input):
    """Opaque field group, authenticated with domain-separated AAD on device."""
    key_id: KeyId
    id: CardId
    version: int = Field(strict=True, ge=1, le=2147483647)
    nonce: str = Field(pattern=r"^[A-Za-z0-9_-]{16}$")
    ciphertext: str = Field(min_length=23, max_length=49152, pattern=r"^[A-Za-z0-9_-]+$")

    @field_validator("ciphertext")
    @classmethod
    def canonical_ciphertext(cls, value):
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        if base64.urlsafe_b64encode(raw).rstrip(b"=") != value.encode():
            raise ValueError("Noncanonical ciphertext")
        return value


class PasswordBox(SecretBox):
    count: int = Field(strict=True, ge=1, le=5)


class MigratedHistory(Input):
    id: CardId
    version: int = Field(strict=True, ge=1)
    box: PasswordBox


class SetupKey(Input):
    key_id: KeyId
    items: list[MigratedHistory] = Field(max_length=100)


class VaultPatch(Input):
    version: int = Field(strict=True, ge=0)
    username: str | None = Field(default=None, max_length=254)
    box: PasswordBox | None = None
    totp_secret: str | None = Field(default=None, max_length=2048)


class Reveal(Input):
    field: Literal["code"]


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


def require_key(key_id, expected=None):
    if not key_id:
        fail(409, "VAULT_KEY_REQUIRED", "Сначала настройте ключ хранилища в личном кабинете")
    if expected is not None and key_id != expected:
        fail(409, "VAULT_KEY_MISMATCH", "Ключ не соответствует хранилищу этого аккаунта")


def conflict():
    fail(409, "VERSION_CONFLICT", "Данные изменились. Загрузите текущую версию")


def checked_box(box: PasswordBox, key_id, ident, version, *, count=None):
    require_key(key_id, box.key_id)
    if box.id != ident or box.version != version + 1:
        conflict()
    if count is not None and box.count != count:
        fail(422, "INVALID_HISTORY", "Проверьте количество записей истории паролей")
    return box.model_dump()


def vault_contents(row, user_id, ident, *, migrating=False):
    context = f"identity-vault:v1:{user_id}:{ident}"
    if not row:
        return {"username": "", "totp": None, "box": None}, context
    try:
        data = json.loads(open_seal(row.contents, context))
        if not isinstance(data, dict) or not isinstance(data["username"], str) or "totp" not in data:
            raise ValueError()
        if data.setdefault("box", None) is not None:
            stored = PasswordBox.model_validate(data["box"])
            if stored.id != ident or stored.version != row.version or "passwords" in data:
                raise ValueError()
        for name in ("login_box", "fields_box"):
            if data.get(name):
                part = SecretBox.model_validate(data[name])
                if part.id != ident or part.version > row.version:
                    raise ValueError()
        legacy = data.get("passwords", [])
        if not isinstance(legacy, list) or len(legacy) > 5 or any(
            not isinstance(entry, dict) or not isinstance(entry["value"], str) or not isinstance(entry["set_at"], int)
            for entry in legacy
        ):
            raise ValueError()
    except (KeyError, InvalidTag, ValueError, TypeError):
        fail(409, "VAULT_DAMAGED", "Не удалось проверить сохранённые данные карточки")
    if not migrating and data.pop("passwords", None):
        fail(409, "VAULT_KEY_REQUIRED", "Перенесите прежние пароли в личном кабинете")
    return data, context


def store_vault(db, ident, row, data, context):
    if "passwords" in data:
        raise ValueError("Only client-encrypted password histories may be stored")
    if row is None:
        row = IdentityVault(identity_id=ident, version=0)
        db.add(row)
    row.contents = seal(json.dumps(data, ensure_ascii=False), context)
    row.version += 1
    return row


def locked_owner(request: Request, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    owner, device = locked_session(request, user, db)
    if device.step_up_at + 600 <= now():
        fail(403, "STEP_UP_REQUIRED", "Подтвердите пароль для этого действия")
    return owner


def legacy_records(db, user):
    # Hold the same account and card locks on setup as on password writes.
    query = (select(IdentityVault).join(Identity, IdentityVault.identity_id == Identity.id)
             .where(Identity.user_id == user.id).order_by(Identity.id).with_for_update())
    for row in db.scalars(query):
        data, context = vault_contents(row, user.id, row.identity_id, migrating=True)
        if data["box"]:
            conflict()
        if data.get("passwords"):
            yield row, data, context


@router.get("/vault/key")
def key_status(owner: User = Depends(locked_owner), db: Session = Depends(get_db)):
    count = 0 if owner.vault_key_id else sum(1 for _ in legacy_records(db, owner))
    return {"key_id": owner.vault_key_id, "legacy_count": count}


@router.post("/vault/key/legacy")
def migration_input(body: Input, owner: User = Depends(locked_owner), db: Session = Depends(get_db)):
    if owner.vault_key_id:
        conflict()
    return {"legacy": [
        {"id": row.identity_id, "version": row.version, "passwords": data["passwords"]}
        for row, data, _ in legacy_records(db, owner)
    ]}


@router.post("/vault/key")
def setup_key(body: SetupKey, owner: User = Depends(locked_owner), db: Session = Depends(get_db)):
    if owner.vault_key_id:
        if owner.vault_key_id != body.key_id:
            conflict()
        # A lost response may cause a retry. Never replay rows over a newer edit.
        return {"key_id": owner.vault_key_id}
    items = {item.id: item for item in body.items}
    if len(items) != len(body.items):
        conflict()
    for row, data, context in legacy_records(db, owner):
        item = items.pop(row.identity_id, None)
        if not item or row.version != item.version:
            conflict()
        count = len(data.pop("passwords"))
        data["box"] = checked_box(item.box, body.key_id, row.identity_id, row.version, count=count)
        store_vault(db, row.identity_id, row, data, context)
    if items:
        conflict()
    owner.vault_key_id = body.key_id
    db.commit()
    return {"key_id": owner.vault_key_id}


def load_vault(db, user, ident, write=False, *, expected_card_version=None):
    contact = identity(db, user, ident, lock=write)
    if contact.state == "tombstoned":
        fail(404, "NOT_FOUND", "Контакт не найден")
    if expected_card_version is not None and contact.version != expected_card_version:
        fail(409, "VERSION_CONFLICT", "Маска изменилась. Откройте её заново и проверьте сайт перед сохранением.")
    row = db.get(IdentityVault, ident)
    data, context = vault_contents(row, user.id, contact.id)
    return row, data, context


def summary(row, data):
    fields = {k: data[k] for k in ("login_box", "fields_box", "uses_alias") if data.get(k)}
    return {**fields, "version": row.version if row else 0, "username": data["username"],
            "box": data["box"], "password_count": data["box"]["count"] if data["box"] else 0,
            "has_totp": data["totp"] is not None}


@router.get(CARD)
def view(ident: str, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    row, data, _ = load_vault(db, user, ident)
    return summary(row, data)


@router.patch(CARD)
def save(ident: str, body: VaultPatch, user: User = Depends(locked_owner), db: Session = Depends(get_db)):
    row, data, context = load_vault(db, user, ident, write=True)
    if user.private_vault or data.get("login_box") or data.get("fields_box"):
        fail(409, "PRIVATE_VAULT", "Обновите приложение для работы с зашифрованными полями")
    if body.version != (row.version if row else 0):
        conflict()
    updated = dict(data)
    if "username" in body.model_fields_set:
        updated["username"] = (body.username or "").strip()
    if "totp_secret" in body.model_fields_set:
        updated["totp"] = totp_settings(body.totp_secret) if body.totp_secret else None
    if "box" in body.model_fields_set:
        updated["box"] = body.box.model_dump() if body.box else None
    if data != updated:
        if updated["box"]:
            if body.box is None:
                conflict()
            checked_box(body.box, user.vault_key_id, ident, body.version, count=None if data["box"] else 1)
        row = store_vault(db, ident, row, updated, context)
        db.commit()
    return summary(row, updated)


@router.post(CARD + "/reveal")
def reveal(ident: str, body: Reveal, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    _, data, _ = load_vault(db, user, ident)
    if data["totp"]:
        at_ms = time.time_ns() // 1_000_000
        at, fraction_ms = divmod(at_ms, 1000)
        code = current_code(data["totp"], at)
        return {**code, "valid_for_ms": code["valid_for"] * 1000 - fraction_ms}
    fail(404, "EMPTY_FIELD", "Сначала сохраните данные сайта")

