"""Preview password metadata and import explicitly selected credentials."""
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import Input, stepped_user
from .billing import lock_account
from .core import fail, hostname
from .db import get_db
from .extension_credentials import DEMO_ORIGIN
from .models import Identity, User
from .phone_lab import local_enabled
from .routes import allocate_identity, quota
from .vault import INVALID_TEXT, IdentityVault, PasswordBox, checked_box, require_key, store_vault, vault_contents


router = APIRouter(prefix="/imports/chrome", tags=["Импорт паролей"])
MAX_BATCH = 100


class PreviewRow(Input):
    row: int = Field(ge=1)
    name: str = ""
    origin: str
    username: str


class ImportRow(PreviewRow):
    box: PasswordBox


class PreviewBatch(Input):
    rows: list[PreviewRow] = Field(min_length=1, max_length=MAX_BATCH)


class ImportBatch(Input):
    rows: list[ImportRow] = Field(min_length=1, max_length=MAX_BATCH)


def canonical_origin(raw: str) -> tuple[str, str]:
    # Accept an origin, never an exported URL containing a path, credentials or a token.
    if not raw or len(raw) > 1024 or any(c in raw for c in "\\?#") or any(ord(c) < 33 or c.isspace() for c in raw):
        raise ValueError()
    parsed = urlsplit(raw)
    if (parsed.scheme not in {"https", "http"} or parsed.path not in {"", "/"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None or parsed.netloc.endswith(":")
            or "[" in parsed.netloc or "]" in parsed.netloc):
        raise ValueError()
    port = parsed.port
    if port == 0:
        raise ValueError()
    host = hostname(parsed.hostname)
    standard = 443 if parsed.scheme == "https" else 80
    authority = host if port in {None, standard} else f"{host}:{port}"
    return f"{parsed.scheme}://{authority}", host


def existing_logins(db: Session, owner: User, lock: bool) -> set[tuple[str, str]]:
    query = (select(Identity, IdentityVault)
             .join(IdentityVault, IdentityVault.identity_id == Identity.id)
             .where(Identity.user_id == owner.id, Identity.state != "tombstoned"))
    if lock:
        query = query.order_by(Identity.id).with_for_update()
    existing = set()
    for contact, vault in db.execute(query):
        binding = contact.login_origin or contact.extension_site
        if not binding and not contact.site_host:
            continue
        origins = [binding or "https://" + contact.site_host]
        if not binding and local_enabled() and contact.site_host == urlsplit(DEMO_ORIGIN).hostname:
            origins.append(DEMO_ORIGIN)
        # Preview only compares login metadata, even before migration is confirmed.
        data, _ = vault_contents(vault, owner.id, contact.id, migrating=not lock)
        for origin in origins:
            existing.add((origin, data["username"]))
            if not data["username"] and contact.address:
                existing.add((origin, contact.address))
    return existing


def create_card(db: Session, owner: User, source: ImportRow, label: str, origin: str, host: str):
    box = checked_box(source.box, owner.vault_key_id, source.box.id, 0, count=1)
    contact = allocate_identity(db, owner, label, host, identity_id=source.box.id)
    contact.login_origin = origin
    data, context = vault_contents(None, owner.id, contact.id)
    data["username"] = source.username
    data["box"] = box
    store_vault(db, contact.id, None, data, context)


def remaining_slots(db: Session, owner: User) -> int:
    budget = quota(db, owner)
    return max(0, budget["limit"] - budget["used"])


def process_rows(db, owner, rows, commit):
    if commit:
        owner = lock_account(db, owner.id)
        if owner.status != "active":
            fail(403, "ACCOUNT_SUSPENDED", "Операции с аккаунтом приостановлены")
        for source in rows:
            require_key(owner.vault_key_id, source.box.key_id)
    if owner.private_vault:
        fail(409, "PRIVATE_VAULT", "Обновите кабинет для импорта в зашифрованное хранилище")
    remaining = remaining_slots(db, owner)
    existing = existing_logins(db, owner, commit)
    seen = set()
    items = []
    for source in rows:
        label = source.name.strip()[:80]
        item = {"row": source.row, "status": "invalid", "origin": "", "label": "", "username": ""}
        items.append(item)
        try:
            origin, host = canonical_origin(source.origin)
        except (ValueError, HTTPException):
            item["reason"] = "Нужен веб-сайт с доменным именем и протоколом HTTP или HTTPS."
            continue
        item["origin"] = origin
        if len(source.username) > 254 or INVALID_TEXT.search(source.username) or INVALID_TEXT.search(label):
            item["reason"] = "Проверьте название и логин (до 254 символов)."
            continue
        item.update(label=label or host, username=source.username)
        key = (origin, source.username)
        if key in seen:
            item["status"] = "duplicate_file"
        elif key in existing:
            item["status"] = "duplicate_existing"
        elif not commit:
            item["status"] = "new"
        elif remaining == 0:
            item["status"] = "quota"
        else:
            try:
                create_card(db, owner, source, item["label"], origin, host)
            except HTTPException as error:
                if error.detail.get("code") != "QUOTA_EXCEEDED":
                    raise
                # The paid period can expire between the preview and an individual allocation.
                remaining = 0
                item["status"] = "quota"
            else:
                remaining -= 1
                item["status"] = "created"
        seen.add(key)
    if commit:
        db.commit()
    return {"items": items, "remaining": remaining}


@router.post("/preview")
def preview(body: PreviewBatch, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    return process_rows(db, user, body.rows, commit=False)


@router.post("/commit")
def commit_import(body: ImportBatch, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    return process_rows(db, user, body.rows, commit=True)
