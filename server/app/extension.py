"""Link a Chromium installation to its owner and provision email-only site aliases."""
import os
import re
import secrets
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.orm import Session

from .auth import Input, current_user, peer, rate
from .billing import lock_account
from .core import PRODUCTION, PUBLIC_URL, digest, fail, hostname, now
from .db import get_db
from .models import Device, ExtensionAccess, ExtensionPairing, Identity, User
from .routes import allocate_identity


router = APIRouter()
CLIENT_ID = os.getenv("UKRYTIE_EXTENSION_ID", "honjpchgkgnglpodnnkeibokcmeooiag")
if not re.fullmatch(r"[a-p]{32}", CLIENT_ID):
    raise RuntimeError("UKRYTIE_EXTENSION_ID должен содержать идентификатор Chromium")
EXTENSION_ORIGIN = "chrome-extension://" + CLIENT_ID
PAIR_SECONDS = 300
TOKEN_SECONDS = 90 * 86400
CLIENT_NAME = "Укрытие для Chromium"
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class Empty(Input):
    pass


class Approval(Input):
    code: str = Field(min_length=8, max_length=32)


class Exchange(Input):
    device_secret: str = Field(min_length=32, max_length=128)


class Site(Input):
    origin: str = Field(min_length=8, max_length=310)


def canonical_site(raw: str) -> tuple[str, str]:
    # The background worker passes URL.origin. No paths, history, form values or credentials.
    if not raw.isascii() or any(ch.isspace() or ch in "\\?#" for ch in raw) or raw.endswith("."):
        fail(422, "INVALID_SITE", "Нужен адрес origin сайта")
    try:
        parts = urlsplit(raw)
        host = parts.hostname or ""
        port = parts.port
    except ValueError:
        fail(422, "INVALID_SITE", "Некорректный адрес сайта")
    if (parts.scheme not in {"https", "http"} or not host or parts.username is not None
            or parts.password is not None or parts.path not in {"", "/"} or host.endswith(".")):
        fail(422, "INVALID_SITE", "Нужен origin сайта без пути и параметров")
    loopback = host in {"localhost", "127.0.0.1", "::1"}
    dev_host = loopback or host.endswith((".localhost", ".test"))
    if parts.scheme != "https" and (PRODUCTION or not dev_host):
        fail(422, "HTTPS_REQUIRED", "Для подстановки адреса нужен сайт с HTTPS")
    if not (loopback and not PRODUCTION):
        host = hostname(host)
    authority = "[::1]" if host == "::1" else host
    if port == 0:
        fail(422, "INVALID_SITE", "Некорректный порт")
    if port is not None and port != (443 if parts.scheme == "https" else 80):
        authority += f":{port}"
    origin = f"{parts.scheme}://{authority}"
    if origin == PUBLIC_URL:
        fail(422, "OWN_SITE", "На странице самого кабинета подстановка отключена")
    return origin, host


def active_owner(db, owner_id):
    user = lock_account(db, owner_id)
    if user.status != "active" or not user.verified_at:
        fail(403, "ACCOUNT_SUSPENDED", "Расширение доступно для подтверждённого активного аккаунта")
    return user


def extension_session(db: Session = Depends(get_db), authorization: str = Header(default="", max_length=256)):
    # Lock owner before credential, the same order used for revocation, reset and deletion.
    m = re.fullmatch(r"Bearer (ukext_[A-Za-z0-9_-]{43})", authorization)
    signature = digest("extension-token:" + m[1]) if m else ""
    lookup = select(ExtensionAccess).where(ExtensionAccess.token_digest == signature,
                                            ExtensionAccess.client_id == CLIENT_ID)
    owner_id = db.scalar(lookup.with_only_columns(ExtensionAccess.user_id))
    if not owner_id:
        fail(401, "EXTENSION_AUTH_REQUIRED", "Подключите расширение к аккаунту")
    user = active_owner(db, owner_id)
    session = db.scalar(lookup.with_for_update())
    if not session or session.expires_at <= now():
        fail(401, "EXTENSION_AUTH_REQUIRED", "Подключите расширение к аккаунту")
    if session.last_used_at < now() - 60:
        session.last_used_at = now()
    return user, session


@router.post("/extension/pair/start", status_code=201)
def start(body: Empty, request: Request, db: Session = Depends(get_db)):
    rate(db, "extension-pair-start", peer(request), 40, 300)
    code = "-".join("".join(secrets.choice(CODE_ALPHABET) for _ in range(6)) for _ in range(2))
    secret = secrets.token_urlsafe(32)
    db.add(ExtensionPairing(device_digest=digest("extension-device:" + secret),
                            code_digest=digest("extension-code:" + code), client_id=CLIENT_ID,
                            expires_at=now() + PAIR_SECONDS))
    db.commit()
    return {"device_secret": secret, "user_code": code, "expires_in": PAIR_SECONDS, "interval": 2}


@router.post("/me/extensions/approve")
def approve(body: Approval, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rate(db, "extension-pair-approve", user.id, 30, 300)
    active_owner(db, user.id)
    if not db.scalar(select(Device.id).where(Device.user_id == user.id, Device.id == request.state.session.id).with_for_update()):
        fail(401, "AUTH_REQUIRED", "Войдите в аккаунт заново")
    row = db.scalar(select(ExtensionPairing).where(
        ExtensionPairing.code_digest == digest("extension-code:" + body.code.strip().upper()),
        ExtensionPairing.client_id == CLIENT_ID).with_for_update())
    if not row or row.expires_at <= now() or row.user_id is not None:
        fail(410, "PAIR_EXPIRED", "Подключение истекло или уже подтверждено")
    row.user_id = user.id
    db.commit()
    return {"linked": True}


@router.post("/extension/pair/exchange")
def exchange(body: Exchange, db: Session = Depends(get_db)):
    secret_digest = digest("extension-device:" + body.device_secret)
    query = select(ExtensionPairing).where(ExtensionPairing.device_digest == secret_digest,
                                           ExtensionPairing.client_id == CLIENT_ID)
    row = db.scalar(query)
    if not row or row.expires_at <= now():
        fail(410, "PAIR_EXPIRED", "Начните подключение заново")
    if not row.user_id:
        return JSONResponse({"status": "pending"}, status_code=202)
    user = active_owner(db, row.user_id)
    row = db.scalar(query.with_for_update().execution_options(populate_existing=True))
    if not row or row.expires_at <= now() or row.user_id != user.id:
        fail(410, "PAIR_EXPIRED", "Начните подключение заново")
    count = db.scalar(select(func.count()).select_from(ExtensionAccess).where(
        ExtensionAccess.user_id == user.id, ExtensionAccess.expires_at > now()))
    if count >= 12:
        fail(409, "TOO_MANY_EXTENSIONS", "Отключите старое расширение в настройках кабинета")
    token = "ukext_" + secrets.token_urlsafe(32)
    db.add(ExtensionAccess(user_id=user.id, token_digest=digest("extension-token:" + token),
                           client_id=CLIENT_ID, expires_at=now() + TOKEN_SECONDS))
    db.delete(row)
    db.commit()
    return {"status": "linked", "token": token}


@router.get("/me/extensions")
def list_installations(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(ExtensionAccess).where(ExtensionAccess.user_id == user.id,
        ExtensionAccess.expires_at > now()).order_by(ExtensionAccess.created_at.desc(), ExtensionAccess.id))
    return {"items": [{"id": row.id, "name": CLIENT_NAME, "created_at": row.created_at,
                        "last_used_at": row.last_used_at} for row in rows]}


@router.delete("/me/extensions/{installation}")
def revoke(installation: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    lock_account(db, user.id)
    removed = db.execute(delete(ExtensionAccess).where(ExtensionAccess.id == installation,
                                                       ExtensionAccess.user_id == user.id))
    if not removed.rowcount:
        fail(404, "NOT_FOUND", "Подключение не найдено")
    db.commit()
    return {"revoked": True}


@router.post("/extension/disconnect")
def disconnect(body: Empty, credentials=Depends(extension_session), db: Session = Depends(get_db)):
    _, session = credentials
    db.delete(session)
    db.commit()
    return {"revoked": True}


def alias_candidates(db, owner, origin, host):
    """Prefer a bound address, otherwise return enough candidates to detect ambiguity."""
    query = select(Identity).where(Identity.user_id == owner.id)
    row = db.scalar(query.where(Identity.extension_site == origin).with_for_update())
    if row is not None:
        return [row]
    candidate = Identity.login_origin == origin
    if origin == "https://" + host:
        candidate = or_(candidate, and_(Identity.login_origin.is_(None), Identity.site_host == host))
    return list(db.scalars(query.where(candidate, Identity.extension_site.is_(None))
                           .order_by(Identity.id).limit(2).with_for_update()))


def site_alias(db, owner, raw, create):
    origin, host = canonical_site(raw)
    matches = alias_candidates(db, owner, origin, host)
    if len(matches) > 1:
        if create:
            fail(409, "SITE_AMBIGUOUS", "Для сайта есть несколько контактов. Проверьте карточки в кабинете.")
        return {"site_host": host, "state": "ambiguous", "address": None}
    if not matches and not create:
        return {"site_host": host, "state": "absent", "address": None}
    row = matches[0] if matches else allocate_identity(db, owner, host[:80], host)
    row.extension_site = origin
    state = "deleted" if not row.address or row.state == "tombstoned" else row.state
    if state != "active" and create:
        fail(409, "SITE_UNAVAILABLE", "У сайта уже есть отключённый или удалённый адрес", state=state)
    return {"site_host": host, "state": state, "address": row.address if state == "active" else None}


@router.post("/extension/site/lookup")
def lookup(body: Site, credentials=Depends(extension_session), db: Session = Depends(get_db)):
    user, _ = credentials
    result = site_alias(db, user, body.origin, create=False)
    db.commit()
    return result


@router.post("/extension/site/create")
def create(body: Site, credentials=Depends(extension_session), db: Session = Depends(get_db)):
    user, _ = credentials
    result = site_alias(db, user, body.origin, create=True)
    db.commit()
    return result

