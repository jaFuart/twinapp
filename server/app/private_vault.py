"""One-way, device-mediated upgrade. The API never receives a vault key."""
import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from .core import digest, fail
from .db import get_db
from .models import Identity, User
from .password_import import canonical_origin, remaining_slots
from .routes import allocate_identity
from .vault import (CardId, IdentityVault, Input, KeyId, PasswordBox, SecretBox, checked_box, conflict,
                    load_vault, locked_owner, require_key, store_vault, summary, vault_contents)

router = APIRouter(tags=["Шифрование на устройстве"])


class PrivatePatch(Input):
    version: int = Field(strict=True, ge=0)
    box: PasswordBox | None
    login_box: SecretBox | None
    fields_box: SecretBox | None
    uses_alias: bool = Field(strict=True, default=False)


class ProtectedEdit(PrivatePatch):
    card_version: int = Field(strict=True, ge=1)


class UpgradeItem(ProtectedEdit):
    id: CardId


class Upgrade(Input):
    key_id: KeyId
    items: list[UpgradeItem] = Field(max_length=100)


def checked_secret(box, key_id, ident, version):
    if box is None:
        return None
    require_key(key_id, box.key_id)
    if box.id != ident or box.version != version + 1:
        conflict()
    return box.model_dump()


def entries(db, owner):
    # All writers hold the user lock. Lock cards in stable order before inspecting vaults.
    cards = db.scalars(select(Identity).where(
        Identity.user_id == owner.id, Identity.state != "tombstoned"
    ).order_by(Identity.id).with_for_update()).all()
    vaults = {r.identity_id: r for r in db.scalars(select(IdentityVault).where(
        IdentityVault.identity_id.in_([c.id for c in cards])))}
    for card in cards:
        row = vaults.get(card.id)
        data, context = vault_contents(row, owner.id, card.id)
        yield card, row, data, context


def enforce_private(owner):
    require_key(owner.vault_key_id)
    if not owner.private_vault:
        fail(409, "UPGRADE_REQUIRED", "Откройте хранилище заново для переноса данных")


def profile(body, owner, ident, version, *, count=None):
    if body.version != version or (body.uses_alias and body.login_box):
        conflict()
    password = checked_box(body.box, owner.vault_key_id, ident, version, count=count) if body.box else None
    login = checked_secret(body.login_box, owner.vault_key_id, ident, version)
    fields = checked_secret(body.fields_box, owner.vault_key_id, ident, version)
    parts = [i["nonce"] for i in [password, login, fields] if i]
    if len(set(parts)) != len(parts):
        fail(422, "INVALID_BOX", "Повтор параметров шифрования")
    return {"username": "", "totp": None, "box": password, "login_box": login,
            "fields_box": fields, "uses_alias": body.uses_alias}


@router.post("/vault/private/prepare")
def prepare(body: Input, owner: User = Depends(locked_owner), db: Session = Depends(get_db)):
    require_key(owner.vault_key_id)
    items = []
    if not owner.private_vault:
        for card, row, data, _ in entries(db, owner):
            if row or card.note:
                items.append({**summary(row, data), "card_version": card.version, "id": card.id,
                              "address": card.address, "note": card.note, "legacy_totp": data["totp"]})
    return {"key_id": owner.vault_key_id, "ready": owner.private_vault, "items": items}


@router.post("/vault/private/upgrade")
def upgrade(body: Upgrade, owner: User = Depends(locked_owner), db: Session = Depends(get_db)):
    require_key(owner.vault_key_id, body.key_id)
    if owner.private_vault:
        return {"ready": True}
    requested = {r.id: r for r in body.items}
    if len(requested) != len(body.items):
        conflict()
    for card, row, old, context in entries(db, owner):
        if not (row or card.note):
            continue
        item = requested.pop(card.id, None)
        if not item or item.card_version != card.version:
            conflict()
        if bool(item.box) != bool(old["box"]) or ((old["totp"] or card.note) and not item.fields_box):
            conflict()
        if (old.get("login_box") or (old["username"] and old["username"] != card.address)) and not item.login_box:
            conflict()
        if (old["username"] == card.address or old.get("uses_alias")) and not (item.uses_alias or item.login_box):
            conflict()
        data = profile(item, owner, card.id, row.version if row else 0,
                       count=old["box"]["count"] if old["box"] else None)
        store_vault(db, card.id, row, data, context)
        if card.note:
            card.note = ""
            card.version += 1
    if requested:
        conflict()
    # An unexpired server-side export may contain a copy of the previous plain note.
    # Rotate that snapshot and any issued download link atomically with the upgrade.
    from .dataops import Export
    db.execute(delete(Export).where(Export.user_id == owner.id))
    # Retired aliases from older releases could still carry a plain note.
    db.execute(update(Identity).where(Identity.user_id == owner.id, Identity.state == "tombstoned",
                                      Identity.note != "").values(note=""))
    owner.private_vault = True
    db.commit()
    return {"ready": True}


@router.patch("/identities/{ident}/private-vault")
def save_private(ident: CardId, body: ProtectedEdit, owner: User = Depends(locked_owner), db: Session = Depends(get_db)):
    enforce_private(owner)
    row, old, context = load_vault(db, owner, ident, write=True, expected_card_version=body.card_version)
    data = profile(body, owner, ident, row.version if row else 0, count=None if old["box"] else 1)
    row = store_vault(db, ident, row, data, context)
    db.commit()
    return summary(row, data)


def roster(owner_id, rows):
    # Binds a client-side duplicate check to the version the user just saw.
    return digest("cards-v1:" + owner_id + ":" + json.dumps(
        sorted((c.id, c.version, v.version if v else 0) for c, v, *_ in rows), separators=(",", ":")))


@router.post("/vault/private/index")
def private_index(body: Input, owner: User = Depends(locked_owner), db: Session = Depends(get_db)):
    enforce_private(owner)
    records = list(entries(db, owner))
    return {"items": [{"id": c.id, "address": c.address, "label": c.label,
                       "origin": c.login_origin or c.extension_site or ("https://" + c.site_host if c.site_host else ""),
                       "login_box": data.get("login_box"), "uses_alias": data.get("uses_alias", False),
                       "box": data["box"], "version": row.version if row else 0}
                      for c, row, data, _ in records if row],
            "remaining": remaining_slots(db, owner), "snapshot": roster(owner.id, records)}


class ImportCredential(Input):
    row: int = Field(ge=1)
    name: str = Field(max_length=254)
    origin: str = Field(max_length=1024)
    login_box: SecretBox | None
    box: PasswordBox


class ImportPrivate(Input):
    snapshot: str = Field(max_length=128)
    rows: list[ImportCredential] = Field(min_length=1, max_length=100)


@router.post("/imports/chrome/private")
def import_private(body: ImportPrivate, owner: User = Depends(locked_owner), db: Session = Depends(get_db)):
    enforce_private(owner)
    records = list(entries(db, owner))
    if roster(owner.id, records) != body.snapshot:
        conflict()
    if len(body.rows) > remaining_slots(db, owner):
        fail(409, "QUOTA_EXCEEDED", "Проверьте оставшееся место перед импортом")
    result = []
    for source in body.rows:
        try:
            origin, host = canonical_origin(source.origin)
        except (ValueError, HTTPException):
            fail(422, "INVALID_ORIGIN", "Проверьте адрес сайта")
        label = source.name.strip()[:80] or host[:80]
        if any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in label):
            fail(422, "INVALID_LABEL", "Проверьте название карточки")
        ident = source.box.id
        data = profile(PrivatePatch(version=0, box=source.box, login_box=source.login_box, fields_box=None),
                       owner, ident, 0, count=1)
        contact = allocate_identity(db, owner, label, host, identity_id=ident)
        contact.login_origin = origin
        _, context = vault_contents(None, owner.id, ident)
        store_vault(db, ident, None, data, context)
        result.append({"row": source.row, "status": "created", "label": label, "origin": origin})
    db.flush()
    remaining = remaining_slots(db, owner)
    db.commit()
    return {"items": result, "remaining": remaining}
