"""User-confirmed credential access for a single installation and site."""
import hmac
import re
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from .auth import Input, Step, rate, verify_step
from .core import digest, fail, now
from .db import get_db
from .extension import Site, alias_candidates, canonical_site, extension_session
from .models import AndroidAutofillBinding, Identity
from .phone_lab import local_enabled
from .routes import allocate_identity, quota
from .vault import INVALID_TEXT, IdentityVault, PasswordBox, SecretBox, checked_box, require_key, store_vault, vault_contents


router = APIRouter(prefix="/extension/credentials", tags=["Подстановка данных для входа"])
LIFETIME = 600
DEMO_ORIGIN = "http://shop.localhost:8091"


class Unlock(Step, Site):
    pass


class Selection(Site):
    grant: str = Field(default="", max_length=128)


class Fill(Selection):
    identity_id: str = Field(min_length=1, max_length=36)


class LoginToSave(Input):
    login: str | None = Field(default=None, min_length=1, max_length=254)
    local_match: bool = Field(default=False, strict=True)


class SaveChoice(LoginToSave):
    login_box: SecretBox | None = None
    snapshot: str | None = Field(default=None, max_length=128)
    box: PasswordBox
    action: Literal["create", "update"]
    identity_id: str | None = Field(default=None, min_length=1, max_length=36)
    version: int | None = Field(default=None, ge=0)


class SaveOptions(Selection, LoginToSave):
    pass


class SaveCredential(Selection, SaveChoice):
    pass


class RegistrationPassword(Input):
    box: PasswordBox
    expected_id: str | None = Field(default=None, min_length=1, max_length=36)


class RegisterCredential(Selection, RegistrationPassword):
    pass


def credential_site(raw):
    origin, host = canonical_site(raw)
    demo = origin == DEMO_ORIGIN and local_enabled()
    if not origin.startswith("https://") and not demo:
        fail(422, "HTTPS_REQUIRED", "Для подстановки пароля нужен сайт с HTTPS")
    return origin, host, demo


def signature(owner, installation, origin, expiry):
    # A change in MFA configuration or password invalidates outstanding grants.
    return digest("\n".join(("login-fill-v1", installation.id, owner.id, origin,
                             str(expiry), owner.password_hash, owner.totp or "")))


@router.post("/unlock")
def unlock(body: Unlock, request: Request, credentials=Depends(extension_session), db: Session = Depends(get_db)):
    origin, _, _ = credential_site(body.origin)
    owner, _ = credentials
    rate(db, "step-up", owner.id, 12, 900)
    # rate() commits failed-attempt counters. Reacquire both locks and recheck
    # the bearer after that commit, before checking a password or consuming MFA.
    db.expire_all()
    owner, installation = extension_session(db, request.headers["authorization"])
    verify_step(db, owner, body)
    expiry = min(now() + LIFETIME, installation.expires_at)
    grant = f"{expiry}.{signature(owner, installation, origin, expiry)}"
    db.commit()
    return {"grant": grant, "expires_at": expiry, "key_id": owner.vault_key_id}


def authorized_site(body, credentials):
    origin, host, demo = credential_site(body.origin)
    owner, installation = credentials
    token = re.fullmatch(r"([0-9]{1,12})\.([0-9a-f]{64})", body.grant)
    if not token or int(token[1]) <= now() or not hmac.compare_digest(
            signature(owner, installation, origin, int(token[1])), token[2]):
        fail(403, "GRANT_REQUIRED", "Разблокируйте подстановку для этого сайта")
    return origin, host, demo


def site_contacts(owner, origin, host, demo):
    match = Identity.extension_site == origin
    if origin == "https://" + host or demo:
        # A dashboard card stores only a hostname. Never infer a different port
        # or protocol for a card already explicitly associated with an origin.
        match = or_(match, and_(Identity.extension_site.is_(None), Identity.site_host == host))
    match = or_(Identity.login_origin == origin, and_(Identity.login_origin.is_(None), match))
    return select(Identity).where(Identity.user_id == owner.id, Identity.state == "active",
                                  Identity.address.is_not(None), match)


def matching_cards(body, credentials):
    return site_contacts(credentials[0], *authorized_site(body, credentials))


def with_vaults(contacts):
    return contacts.add_columns(IdentityVault).join(IdentityVault, IdentityVault.identity_id == Identity.id)


@router.post("/list")
def cards(body: Selection, credentials=Depends(extension_session), db: Session = Depends(get_db)):
    return list_credentials(db, credentials[0], matching_cards(body, credentials))


def login_view(data, contact):
    if data.get("login_box"):
        return {"login": "", "login_box": data["login_box"]}
    return {"login": data["username"] or contact.address}


def list_credentials(db, owner, contacts):
    if not owner.vault_key_id:
        return {"key_id": None, "items": []}
    query = with_vaults(contacts).order_by(Identity.label, Identity.id)
    items = []
    for contact, vault in db.execute(query):
        data, _ = vault_contents(vault, contact.user_id, contact.id)
        if data["box"]:
            items.append({"id": contact.id, "label": contact.label, **login_view(data, contact),
                          "address": contact.address})
    db.commit()
    return {"items": items, "key_id": owner.vault_key_id}


@router.post("/fill")
def fill(body: Fill, credentials=Depends(extension_session), db: Session = Depends(get_db)):
    return selected_credentials(db, matching_cards(body, credentials), body.identity_id)


def selected_credentials(db, contacts, identity_id):
    query = with_vaults(contacts).where(Identity.id == identity_id).with_for_update()
    selected = db.execute(query).one_or_none()
    if selected:
        contact, vault = selected
        data, _ = vault_contents(vault, contact.user_id, contact.id)
        if data["box"]:
            result = {**login_view(data, contact), "address": contact.address,
                      "box": data["box"]}
            db.commit()
            return result
    fail(404, "CREDENTIAL_UNAVAILABLE", "У карточки больше нет доступных данных для входа на этот сайт")


def bound_app_contacts(owner, target):
    return select(Identity).join(AndroidAutofillBinding, AndroidAutofillBinding.identity_id == Identity.id).where(
        Identity.user_id == owner.id, AndroidAutofillBinding.package_name == target.package_name,
        AndroidAutofillBinding.cert_sha256 == target.cert_sha256)


def registration_plan(db, owner, origin, host, *, app_binding=None, mobile=False):
    if app_binding is None:
        matches = alias_candidates(db, owner, origin, host)
    else:
        matches = db.scalars(bound_app_contacts(owner, app_binding).order_by(Identity.id)
                             .limit(2).with_for_update()).all()
    if not matches:
        return {"state": "new"}, None
    if len(matches) > 1:
        return {"state": "unavailable", "reason": "ambiguous"}, None
    contact = matches[0]
    if contact.state != "active" or not contact.address:
        return {"state": "unavailable", "reason": "inactive"}, None
    vault = db.get(IdentityVault, contact.id)
    data, context = vault_contents(vault, owner.id, contact.id)
    if (contact.login_origin not in (None, origin) or data["username"] not in ("", contact.address)
            or data.get("login_box") or (data["box"] and not data["username"] and not data.get("uses_alias"))):
        return {"state": "unavailable", "reason": "different_login"}, None
    if mobile and not data["box"]:
        # A new password on a shared card would become available to another target.
        others = select(AndroidAutofillBinding.identity_id).where(AndroidAutofillBinding.identity_id == contact.id)
        if app_binding is not None:
            if contact.site_host or contact.extension_site:
                return {"state": "unavailable", "reason": "different_login"}, None
            others = others.where(or_(AndroidAutofillBinding.package_name != app_binding.package_name,
                                      AndroidAutofillBinding.cert_sha256 != app_binding.cert_sha256))
        if db.scalar(others.limit(1)) is not None:
            return {"state": "unavailable", "reason": "different_login"}, None
    state = "saved" if data["box"] else "empty"
    return {"state": state, "id": contact.id, "address": contact.address}, (contact, vault, data, context)


@router.post("/registration-status")
def registration_status(body: Selection, credentials=Depends(extension_session), db: Session = Depends(get_db)):
    owner, _ = credentials
    origin, host, _ = authorized_site(body, credentials)
    return registration_preview(db, owner, registration_plan(db, owner, origin, host))


def registration_preview(db, owner, plan):
    result, existing = plan
    if result["state"] == "new":
        budget = quota(db, owner)
        if budget["used"] >= budget["limit"]:
            result = {"state": "unavailable", "reason": "quota"}
    result["key_id"] = owner.vault_key_id
    result["version"] = existing[1].version if existing and existing[1] else 0
    if result["state"] == "saved":
        result["box"] = existing[2]["box"]
    db.commit()
    return result


@router.post("/registration")
def register_credential(body: RegisterCredential, credentials=Depends(extension_session), db: Session = Depends(get_db)):
    owner, _ = credentials
    origin, host, _ = authorized_site(body, credentials)
    return save_registration(db, owner, body, registration_plan(db, owner, origin, host),
                             label=host[:80], host=host, origin=origin)


def save_registration(db, owner, body, registration, *, label, host="", origin=None, app_binding=None,
                      address_bounds=None):
    """Commit the alias, target binding and password together while holding the account lock."""
    require_key(owner.vault_key_id, body.box.key_id)
    plan, existing = registration
    if plan["state"] == "unavailable":
        fail(409, "REGISTRATION_UNAVAILABLE", "Этот адрес недоступен для регистрации", reason=plan["reason"])
    if body.expected_id is not None and body.expected_id != plan.get("id"):
        fail(409, "REGISTRATION_CHANGED", "Карточка изменилась. Проверьте адрес ещё раз")
    if existing is None:
        contact = allocate_identity(db, owner, label, host, identity_id=body.box.id)
        if app_binding is not None:
            db.add(AndroidAutofillBinding(identity_id=contact.id, package_name=app_binding.package_name,
                                          cert_sha256=app_binding.cert_sha256))
        vault = None
        data, context = vault_contents(None, owner.id, contact.id)
        status = "created"
    else:
        contact, vault, data, context = existing
        if plan["state"] == "saved":
            if data["box"] != body.box.model_dump():
                fail(409, "REGISTRATION_CHANGED", "У этого адреса уже есть пароль. Проверьте карточку")
            status = "unchanged"
        elif body.expected_id != contact.id:
            fail(409, "REGISTRATION_CHANGED", "Адрес изменился. Проверьте его ещё раз")
        else:
            status = "saved"
    if address_bounds is not None and not address_bounds[0] <= len(contact.address) <= address_bounds[1]:
        db.rollback()
        fail(422, "ADDRESS_LENGTH_UNSUPPORTED", "Длина адреса Твина не подходит для поля регистрации")
    if origin is not None and (contact.extension_site != origin or contact.login_origin != origin):
        contact.extension_site = contact.login_origin = origin
        if existing:
            contact.version += 1
    if status != "unchanged":
        if owner.private_vault:
            data["username"] = ""
            data["uses_alias"] = True
        else:
            data["username"] = contact.address
        data["box"] = checked_box(body.box, owner.vault_key_id, contact.id, vault.version if vault else 0, count=1)
        store_vault(db, contact.id, vault, data, context)
    db.commit()
    return {"id": contact.id, "address": contact.address, "status": status}


def matching_logins(db, contacts, login, lock=False):
    if login is not None and INVALID_TEXT.search(login):
        fail(422, "INVALID_LOGIN", "Проверьте символы логина")
    # Dashboard writes lock the contact before reading its vault. Read vaults in a
    # separate statement after acquiring the same locks so a waiting save sees the latest version.
    contacts = contacts.order_by(Identity.id)
    records = db.scalars(contacts.with_for_update() if lock else contacts).all()
    if not records:
        return []
    vaults = {row.identity_id: row for row in db.scalars(
        select(IdentityVault).where(IdentityVault.identity_id.in_([contact.id for contact in records])))}
    matches = []
    for contact in records:
        vault = vaults.get(contact.id)
        data, context = vault_contents(vault, contact.user_id, contact.id)
        if login is None or (not data.get("login_box") and (data["username"] or contact.address) == login):
            matches.append((contact, vault, data, context))
    return matches


@router.post("/save-options")
def save_options(body: SaveOptions, credentials=Depends(extension_session), db: Session = Depends(get_db)):
    owner, _ = credentials
    contacts = site_contacts(owner, *authorized_site(body, credentials))
    return login_save_options(db, owner, contacts, body.login, local=body.local_match)


def validate_match_mode(owner, login, local):
    if owner.private_vault and not local:
        fail(409, "PRIVATE_VAULT", "Обновите расширение или приложение Твина")
    if local != (login is None):
        fail(422, "INVALID_LOGIN", "Проверьте режим сохранения")


def login_save_options(db, owner, contacts, login, *, include_address=False, local=False):
    from .private_vault import roster
    validate_match_mode(owner, login, local)
    items = []
    matches = matching_logins(db, contacts, login)
    for contact, row, data, _ in matches:
        item = {"id": contact.id, "label": contact.label, "version": row.version if row else 0, "box": data["box"]}
        if local:
            item.update(login_view(data, contact))
        if include_address or local:
            item["address"] = contact.address
        items.append(item)
    items.sort(key=lambda item: (item["label"], item["id"]))
    budget = quota(db, owner)
    db.commit()
    extras = {"snapshot": roster(owner.id, matches)} if local else {}
    return {"items": items, "can_create": (local or not items) and budget["used"] < budget["limit"],
            "key_id": owner.vault_key_id, **extras}


@router.post("/save")
def save_credential(body: SaveCredential, credentials=Depends(extension_session), db: Session = Depends(get_db)):
    owner, _ = credentials
    origin, host, demo = authorized_site(body, credentials)
    contacts = site_contacts(owner, origin, host, demo)
    return save_login(db, owner, body, contacts, label=host[:80], host=host, origin=origin)


def save_login(db, owner, body, contacts, *, label, host="", origin=None, app_binding=None):
    """Save under the caller's account lock using only cards eligible for this target."""
    validate_match_mode(owner, body.login, body.local_match)
    updating = body.action == "update"
    if updating:
        if body.identity_id is None or body.version is None:
            fail(422, "INVALID_SELECTION", "Выберите карточку и её текущую версию")
        contacts = contacts.where(Identity.id == body.identity_id)
    elif body.identity_id is not None or body.version is not None:
        fail(422, "INVALID_SELECTION", "Для создания карточки выберите новый логин")

    require_key(owner.vault_key_id, body.box.key_id)
    matches = matching_logins(db, contacts, body.login, lock=True)
    if body.local_match and not updating:
        from .private_vault import roster
        # The device compared all scoped logins. A concurrent change invalidates the selection.
        if not body.snapshot or roster(owner.id, matches) != body.snapshot:
            fail(409, "VERSION_CONFLICT", "Список карточек изменился. Проверьте его заново")
        matches = []
    if matches:
        contact, row, data, context = matches[0]
        if len(matches) == 1 and data["box"] == body.box.model_dump():
            db.commit()
            return {"status": "unchanged", "id": contact.id}
        if not updating:
            fail(409, "CREDENTIAL_EXISTS", "Для этого логина уже есть карточка. Выберите её для обновления")
        if body.version != (row.version if row else 0):
            fail(409, "VERSION_CONFLICT", "Данные карточки изменились. Проверьте её перед обновлением")
        if origin is not None and not contact.login_origin and not contact.extension_site:
            contact.login_origin = origin
            contact.version += 1
        status = "updated"
    elif updating:
        fail(404, "CREDENTIAL_UNAVAILABLE", "Карточка для этого входа больше недоступна")
    else:
        contact = allocate_identity(db, owner, label, host, identity_id=body.box.id)
        contact.login_origin = origin
        if app_binding is not None:
            db.add(AndroidAutofillBinding(identity_id=contact.id, package_name=app_binding.package_name,
                                          cert_sha256=app_binding.cert_sha256))
        row = None
        data, context = vault_contents(row, owner.id, contact.id)
        status = "created"

    if body.local_match:
        from .private_vault import checked_secret
        if not updating:
            if not body.login_box or body.login_box.nonce == body.box.nonce:
                fail(422, "INVALID_LOGIN", "Нужен зашифрованный логин")
            data["login_box"] = checked_secret(body.login_box, owner.vault_key_id, contact.id, 0)
            # The extension and Android can store a protected login before web migration.
            owner.private_login_used = True
        elif body.login_box is not None:
            fail(422, "INVALID_LOGIN", "Логин меняется в карточке")
    else:
        data["username"] = body.login
    data["box"] = checked_box(body.box, owner.vault_key_id, contact.id, row.version if row else 0,
                              count=None if data["box"] else 1)
    store_vault(db, contact.id, row, data, context)
    db.commit()
    return {"status": status, "id": contact.id}
