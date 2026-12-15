"""System autofill for authenticated Android clients on paired Wi-Fi servers."""
import unicodedata

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import Input, SESSION_IDLE_TTL, SESSION_LIFETIME, current_user
from .billing import lock_account
from .core import fail, now
from .db import get_db
from .extension import Site
from .extension_credentials import (
    LoginToSave, RegistrationPassword, SaveChoice, bound_app_contacts, credential_site, list_credentials,
    login_save_options, registration_plan, registration_preview, save_login, save_registration, selected_credentials,
    site_contacts,
)
from .models import AndroidAutofillBinding, Device, Identity, User
from .routes import identity


router = APIRouter(prefix="/mobile/autofill", tags=["Автозаполнение Android"])


class Card(Input):
    identity_id: str = Field(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", max_length=36)


class NativeTarget(Input):
    package_name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$", max_length=255)
    cert_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", max_length=64)


class AppCard(NativeTarget, Card):
    pass


class SiteCard(Site, Card):
    pass


class SiteLogin(Site, LoginToSave):
    pass


class AppLogin(NativeTarget, LoginToSave):
    pass


class SaveSiteLogin(Site, SaveChoice):
    pass


class NamedNativeTarget(NativeTarget):
    app_label: str | None = Field(default=None, min_length=1, max_length=80)


class SaveAppLogin(NamedNativeTarget, SaveChoice):
    pass


class MobileRegistration(RegistrationPassword):
    min_address_length: int = Field(default=0, ge=0, le=254)
    max_address_length: int = Field(default=254, ge=0, le=254)


class RegisterApp(NamedNativeTarget, MobileRegistration):
    pass


class RegisterSite(Site, MobileRegistration):
    pass


def autofill_owner(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    # Serialize native binding changes with disclosure and recheck revocable
    # account/session authorization after obtaining the locks.
    owner = lock_account(db, user.id)
    if owner.status != "active":
        fail(403, "ACCOUNT_SUSPENDED", "Операции с аккаунтом приостановлены")
    stamp = now()
    device = db.scalar(select(Device).where(
        Device.id == request.state.session.id, Device.user_id == owner.id,
        Device.created_at > stamp - SESSION_LIFETIME, Device.last_seen_at > stamp - SESSION_IDLE_TTL,
    ).with_for_update().execution_options(populate_existing=True))
    if not device:
        fail(401, "AUTH_REQUIRED", "Войдите в аккаунт")
    if max(device.step_up_at, device.autofill_login_at or 0) + 600 <= stamp:
        fail(403, "STEP_UP_REQUIRED", "Подтвердите пароль для этого действия")
    return owner


def matching_contacts(owner, target):
    if isinstance(target, Site):
        return site_contacts(owner, *credential_site(target.origin))
    return app_contacts(owner, target)


def app_contacts(owner, target):
    return bound_app_contacts(owner, target).where(Identity.state == "active", Identity.address.is_not(None))


def new_app_label(target):
    if target.app_label is None:
        return target.package_name[:80]
    label = target.app_label.strip()
    if not label or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in target.app_label):
        fail(422, "INVALID_LABEL", "Проверьте название приложения для новой карточки")
    return label


@router.post("/list")
def candidates(body: Site | NativeTarget, owner: User = Depends(autofill_owner), db: Session = Depends(get_db)):
    return list_credentials(db, owner, matching_contacts(owner, body))


@router.post("/fill")
def fill(body: SiteCard | AppCard, owner: User = Depends(autofill_owner), db: Session = Depends(get_db)):
    return selected_credentials(db, matching_contacts(owner, body), body.identity_id)


@router.post("/save-options")
def save_options(body: SiteLogin | AppLogin, owner: User = Depends(autofill_owner), db: Session = Depends(get_db)):
    return login_save_options(db, owner, matching_contacts(owner, body), body.login, include_address=True)


@router.post("/save")
def save(body: SaveSiteLogin | SaveAppLogin, owner: User = Depends(autofill_owner), db: Session = Depends(get_db)):
    if isinstance(body, Site):
        origin, host, demo = credential_site(body.origin)
        return save_login(db, owner, body, site_contacts(owner, origin, host, demo),
                          label=host[:80], host=host, origin=origin)
    if body.action != "create" and body.app_label is not None:
        fail(422, "INVALID_LABEL", "Название приложения доступно при создании карточки")
    return save_login(db, owner, body, app_contacts(owner, body), label=new_app_label(body), app_binding=body)


def mobile_registration_plan(db, owner, target):
    if isinstance(target, Site):
        origin, host, _ = credential_site(target.origin)
        return registration_plan(db, owner, origin, host, mobile=True), origin, host
    return registration_plan(db, owner, None, "", app_binding=target, mobile=True), None, ""


@router.post("/registration-status")
def registration_status(body: Site | NativeTarget, owner: User = Depends(autofill_owner), db: Session = Depends(get_db)):
    plan, _, _ = mobile_registration_plan(db, owner, body)
    return registration_preview(db, owner, plan)


@router.post("/registration")
def register(body: RegisterSite | RegisterApp, owner: User = Depends(autofill_owner), db: Session = Depends(get_db)):
    bounds = (body.min_address_length, body.max_address_length)
    if bounds[0] > bounds[1]:
        fail(422, "INVALID_ADDRESS_LENGTH", "Минимальная длина адреса превышает максимальную")
    plan, origin, host = mobile_registration_plan(db, owner, body)
    if origin is not None:
        return save_registration(db, owner, body, plan, label=host[:80], host=host, origin=origin, address_bounds=bounds)
    return save_registration(db, owner, body, plan, label=new_app_label(body), app_binding=body, address_bounds=bounds)


def owned_card(db, owner, ident):
    card = identity(db, owner, ident, lock=True)
    if card.state == "tombstoned":
        fail(404, "NOT_FOUND", "Карточка не найдена")
    return card


@router.post("/bindings")
def bindings(body: Card, owner: User = Depends(autofill_owner), db: Session = Depends(get_db)):
    card = owned_card(db, owner, body.identity_id)
    rows = db.scalars(select(AndroidAutofillBinding).where(AndroidAutofillBinding.identity_id == card.id)
                      .order_by(AndroidAutofillBinding.package_name, AndroidAutofillBinding.cert_sha256))
    return {"items": [{"package_name": row.package_name, "cert_sha256": row.cert_sha256} for row in rows]}


@router.post("/bind")
def bind(body: AppCard, owner: User = Depends(autofill_owner), db: Session = Depends(get_db)):
    card = owned_card(db, owner, body.identity_id)
    if card.state != "active":
        fail(409, "INACTIVE_IDENTITY", "Включите карточку перед привязкой приложения")
    if db.get(AndroidAutofillBinding, (card.id, body.package_name, body.cert_sha256)) is None:
        db.add(AndroidAutofillBinding(**body.model_dump()))
    db.commit()
    return {"bound": True}


@router.post("/unbind")
def unbind(body: AppCard, owner: User = Depends(autofill_owner), db: Session = Depends(get_db)):
    card = owned_card(db, owner, body.identity_id)
    row = db.get(AndroidAutofillBinding, (card.id, body.package_name, body.cert_sha256))
    if row:
        db.delete(row)
    db.commit()
    return {"bound": False}
