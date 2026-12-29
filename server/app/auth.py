import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .core import (
    PUBLIC_URL, digest, fail, inbound_paused, normalize_email, now, open_seal,
    outbound_paused, password_hash, password_matches, seal, uid,
)
from .db import get_db
from .mail_templates import LINK_MINUTES, notice_payload
from . import android_login
from .models import Challenge, Delivery, Device, ExtensionAccess, ExtensionPairing, MobileLogin, ParkingGrant, RateWindow, Recovery, User


router = APIRouter()
COOKIE = "ukrytie_session"
SESSION_LIFETIME = 30 * 86400
SESSION_IDLE_TTL = 86400
DUMMY_HASH = password_hash(secrets.token_urlsafe(24))


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Input):
    email: str = Field(max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class PasswordLogin(Login):
    android_key: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{80,180}$", max_length=180, repr=False)


class DeviceLogin(Input):
    credential: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$", max_length=43, repr=False)


class DeviceProof(DeviceLogin):
    challenge: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$", max_length=43, repr=False)
    signature: str = Field(pattern=r"^[a-zA-Z0-9_-]{12,128}$", max_length=128, repr=False)


class Registration(Login):
    password: str = Field(min_length=12, max_length=1024)
    adult_consent: bool


class Email(Input):
    email: str = Field(max_length=320)


class Token(Input):
    token: str = Field(min_length=1, max_length=256)


class NewPassword(Token):
    password: str = Field(min_length=12, max_length=1024)


class AcceptInvitation(NewPassword):
    adult_consent: bool


class Step(Input):
    password: str = Field(min_length=1, max_length=1024)
    code: str | None = Field(default=None, max_length=64)


class ChangePassword(Step):
    new_password: str = Field(min_length=12, max_length=1024)


class Code(Input):
    code: str = Field(min_length=1, max_length=64)


class SecondFactor(Token, Code):
    pass


def rate(db: Session, scope: str, identity: str, maximum: int, seconds: int) -> None:
    current = now()
    start = current - current % seconds
    key = digest(f"rate:{scope}:{identity}:{start}")
    insert = sqlite_insert if db.bind.dialect.name == "sqlite" else pg_insert
    statement = insert(RateWindow).values(key=key, hits=1, until=start + seconds)
    statement = statement.on_conflict_do_update(index_elements=["key"], set_={"hits": RateWindow.hits + 1})
    hits = db.scalar(statement.returning(RateWindow.hits))
    db.execute(delete(RateWindow).where(RateWindow.until < current))
    db.commit()  # Count failed attempts even when the API rejects the following operation.
    if hits > maximum:
        fail(429, "RATE_LIMITED", "Слишком много попыток. Попробуйте позже", retry_after_seconds=start + seconds - current)


def peer(request: Request) -> str:
    return request.client.host if request.client else "local"


def lookup_user(db, email, lock=False):
    query = select(User).where(User.email_digest == digest(email))
    return db.scalar(query.with_for_update() if lock else query)


PILOT_SUFFIX = "@login.twin.invalid"


def external_mailbox(raw, error="INVALID_EMAIL"):
    from .mail_service import internal_contact

    address = normalize_email(raw)
    if address.endswith(PILOT_SUFFIX) or internal_contact(address):
        fail(422, error, "Укажите внешний почтовый ящик, на который придёт письмо с подтверждением")
    return address


def invitations_enabled():
    return os.getenv("UKRYTIE_PILOT_INVITES") == "1" and outbound_paused()


def require_outbound():
    if outbound_paused():
        fail(503, "OUTBOUND_PAUSED", "Отправка писем временно отключена. Вы можете войти по логину и паролю.")


def delivery(db, user, recipient, template, token=""):
    if outbound_paused() or recipient.endswith(PILOT_SUFFIX):
        return
    subject, body = notice_payload(template, token)
    ident = uid()
    db.add(Delivery(id=ident, user_id=user.id, kind="service",
                    recipient=seal(recipient, f"delivery:{ident}:recipient"),
                    subject=seal(subject, f"delivery:{ident}:subject"),
                    body_text=seal(body, f"delivery:{ident}:body_text")))


def challenge(db, user, kind, value=None, lifetime=1800):
    db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    db.execute(delete(Challenge).where(Challenge.user_id == user.id, Challenge.kind == kind))
    token = secrets.token_urlsafe(32)
    key = digest("challenge:" + token)
    db.add(Challenge(id=key, user_id=user.id, kind=kind, expires_at=now() + lifetime,
                     payload=seal(value, f"challenge:{key}") if value else None))
    return token


def consume(db, token, kind, owner=None):
    key = digest("challenge:" + token)
    owner_id = db.scalar(select(Challenge.user_id).where(Challenge.id == key, Challenge.kind == kind))
    if not owner_id or (owner and owner_id != owner):
        fail(400, "INVALID_TOKEN", "Ссылка истекла или уже использована")
    db.scalar(select(User.id).where(User.id == owner_id).with_for_update())
    row = db.scalar(select(Challenge).where(Challenge.id == key, Challenge.kind == kind).with_for_update())
    if not row or row.expires_at <= now() or (owner and row.user_id != owner):
        fail(400, "INVALID_TOKEN", "Ссылка истекла или уже использована")
    db.delete(row)
    return row


def mail_challenge(db, user, target, kind):
    token = challenge(db, user, kind, target, lifetime=LINK_MINUTES * 60)
    delivery(db, user, target, kind, token)


def secret_field(user, field):
    value = getattr(user, field)
    return open_seal(value, f"user:{user.id}:{field}") if value else None


def profile(user, request):
    return {"id": user.id, "email": secret_field(user, "email"), "verified": bool(user.verified_at),
            "status": user.status, "created_at": user.created_at, "mfa_enabled": bool(user.totp),
            "csrf_token": digest("csrf:" + request.cookies[COOKIE])}


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(COOKIE, "")
    device = db.scalar(select(Device).where(Device.token_digest == digest("session:" + token)))
    if not token or not device or device.created_at + SESSION_LIFETIME <= now() or device.last_seen_at + SESSION_IDLE_TTL <= now():
        fail(401, "AUTH_REQUIRED", "Войдите в аккаунт")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        csrf = request.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(csrf.encode(), digest("csrf:" + token).encode()):
            fail(403, "CSRF", "Обновите страницу и повторите действие")
    request.state.session = device
    if now() - device.last_seen_at > 60:
        device.last_seen_at = now()
        db.commit()
    user = db.get(User, device.user_id)
    if not user:
        fail(401, "AUTH_REQUIRED", "Войдите в аккаунт")
    recovery_paths = {"/me", "/me/deletion", "/auth/step-up", "/auth/logout", "/auth/logout-all"}
    if user.status != "active" and request.url.path.removeprefix("/api/v1") not in recovery_paths:
        fail(403, "ACCOUNT_SUSPENDED", "Операции с аккаунтом приостановлены")
    return user


def locked_session(request, user, db):
    """Revalidate a session after waiting for the account lock, before any write."""
    from .billing import lock_account

    owner = lock_account(db, user.id)
    if owner.status != "active":
        fail(403, "ACCOUNT_SUSPENDED", "Операции с аккаунтом приостановлены")
    stamp = now()
    device = db.scalar(select(Device).where(
        Device.id == request.state.session.id, Device.user_id == owner.id,
        Device.token_digest == digest("session:" + request.cookies.get(COOKIE, "")),
        Device.created_at > stamp - SESSION_LIFETIME, Device.last_seen_at > stamp - SESSION_IDLE_TTL,
    ).with_for_update().execution_options(populate_existing=True))
    if not device:
        fail(401, "AUTH_REQUIRED", "Войдите в аккаунт")
    request.state.session = device
    return owner, device


def stepped_user(request: Request, user: User = Depends(current_user)) -> User:
    if request.state.session.step_up_at + 600 <= now():
        fail(403, "STEP_UP_REQUIRED", "Подтвердите пароль для этого действия")
    return user


def new_session(db, user, request, response, android_key=None):
    ua = request.headers.get("user-agent", "").lower()
    clients = (("twin-android/", "Твин для Android"), ("twin-ios/", "Твин для iOS"),
               ("ukrytie-android/", "Твин для Android"), ("ukrytie-ios/", "Твин для iOS"),
               ("edg", "Edge"), ("firefox", "Firefox"),
               ("chrome", "Chrome"), ("safari", "Safari"))
    device_name = next((name for marker, name in clients if marker in ua), "Браузер")
    # A completed Android login is fresh authentication for the autofill picker only.
    device = Device(id=uid(), user_id=user.id, device_name=device_name,
                    autofill_login_at=now() if ua.startswith(("twin-android/", "ukrytie-android/")) else None)
    credential = None
    if android_key:
        if not ua.startswith("twin-android/"):
            fail(400, "DEVICE_KEY_INVALID", "Быстрый вход доступен в приложении для Android.")
        credential = android_login.enroll(db, user, device, android_key)
    db.add(device)
    return issue_session(db, device, response, credential)


def issue_session(db, device, response, credential=None):
    raw = secrets.token_urlsafe(32)
    device.token_digest = digest("session:" + raw)
    owner = device.user_id
    db.commit()
    response.set_cookie(COOKIE, raw, max_age=SESSION_LIFETIME, secure=PUBLIC_URL.startswith("https://"),
                        httponly=True, samesite="lax", path="/api/v1")
    result = {"csrf_token": digest("csrf:" + raw), "id": owner}
    if credential:
        result["android_credential"] = credential
    return result


def verify_factor(db, user, code):
    if not user.totp:
        return
    if not code:
        fail(403, "MFA_REQUIRED", "Введите код приложения или резервный код")
    if re.fullmatch(r"[0-9]{6}", code):
        step = match_step(secret_field(user, "totp"), code, user.totp_last_step)
        if step is not None:
            user.totp_last_step = step
            return
    recovery = db.scalar(select(Recovery).where(Recovery.user_id == user.id,
                          Recovery.code_digest == digest("recovery:" + code.upper())).with_for_update())
    if recovery:
        db.delete(recovery)
        return
    fail(403, "INVALID_MFA", "Проверьте код или дождитесь следующего")


def match_step(secret, code, last):
    key = base64.b32decode(secret)
    current = now() // 30
    for step in (current, current - 1, current + 1):
        mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
        start = mac[-1] & 15
        expected = (int.from_bytes(mac[start:start+4], "big") & 0x7fffffff) % 1000000
        if hmac.compare_digest(f"{expected:06d}", code) and step > last:
            return step
    return None


def recovery_codes(db, user):
    db.execute(delete(Recovery).where(Recovery.user_id == user.id))
    codes = [secrets.token_hex(8).upper() for _ in range(10)]
    db.add_all([Recovery(user_id=user.id, code_digest=digest("recovery:" + x)) for x in codes])
    return codes


@router.get("/auth/methods")
def methods():
    return {"email": not outbound_paused(), "invitation": invitations_enabled(),
            **({"inbound_paused": True} if inbound_paused() else {})}


@router.post("/auth/invitation")
def accept_invitation(body: AcceptInvitation, request: Request, db: Session = Depends(get_db)):
    if not invitations_enabled():
        fail(404, "NOT_FOUND", "Регистрация по приглашениям закрыта")
    rate(db, "invitation", peer(request), 12, 3600)
    if not body.adult_consent:
        fail(422, "CONSENT_REQUIRED", "Для участия в пилоте подтвердите совершеннолетие")
    ticket = consume(db, body.token, "pilot_invitation")
    user = db.get(User, ticket.user_id)
    login = secret_field(user, "email")
    if (user.verified_at or user.status != "active" or user.consent_version != "pending-invite"
            or not login.endswith(PILOT_SUFFIX)):
        fail(400, "INVALID_TOKEN", "Ссылка истекла или уже использована")
    user.password_hash = password_hash(body.password)
    user.consent_version = "pilot-v1"
    user.verified_at = now()
    db.commit()
    return {"login": login}


@router.post("/auth/register", status_code=202)
def register(body: Registration, request: Request, db: Session = Depends(get_db)):
    require_outbound()
    rate(db, "register", peer(request), 12, 3600)
    if not body.adult_consent:
        fail(422, "CONSENT_REQUIRED", "Для участия в пилоте подтвердите совершеннолетие")
    email = external_mailbox(body.email)
    target_hash = password_hash(body.password)
    if not lookup_user(db, email):
        ident = uid()
        user = User(id=ident, email=seal(email, f"user:{ident}:email"), email_digest=digest(email),
                    password_hash=target_hash)
        db.add(user)
        try:
            db.flush()
            mail_challenge(db, user, email, "verify")
            db.commit()
        except IntegrityError:
            db.rollback()
            if not lookup_user(db, email):
                raise
    return {"accepted": True}


@router.post("/auth/verify-email")
def verify_email(body: Token, db: Session = Depends(get_db)):
    ticket = consume(db, body.token, "verify")
    user = db.get(User, ticket.user_id)
    user.verified_at = now()
    db.commit()
    return {"verified": True}


@router.post("/auth/resend-verification", status_code=202)
def resend(body: Email, request: Request, db: Session = Depends(get_db)):
    require_outbound()
    rate(db, "resend-ip", peer(request), 12, 3600)
    email = normalize_email(body.email)
    rate(db, "resend", email, 1, 60)
    user = lookup_user(db, email, lock=True)
    if user and not user.verified_at and not email.endswith(PILOT_SUFFIX):
        mail_challenge(db, user, email, "verify")
        db.commit()
    return {"accepted": True}


@router.post("/auth/login")
def login(body: PasswordLogin, request: Request, response: Response, db: Session = Depends(get_db)):
    rate(db, "login-ip", peer(request), 40, 900)
    email = normalize_email(body.email)
    rate(db, "login", email, 12, 900)
    user = lookup_user(db, email, lock=True)
    valid = password_matches(body.password, user.password_hash if user else DUMMY_HASH)
    if not valid or not user:
        fail(401, "BAD_CREDENTIALS", "Проверьте почту и пароль")
    if not user.verified_at:
        fail(403, "EMAIL_NOT_VERIFIED", "Подтвердите почту по ссылке из письма")
    if user.totp:
        token = challenge(db, user, "login_mfa", body.android_key, lifetime=300)
        db.commit()
        return {"mfa_required": True, "token": token}
    return new_session(db, user, request, response, body.android_key)


@router.post("/auth/login/mfa")
def mfa_login(body: SecondFactor, request: Request, response: Response, db: Session = Depends(get_db)):
    rate(db, "mfa-login", peer(request), 10, 300)
    ticket = consume(db, body.token, "login_mfa")
    user = db.scalar(select(User).where(User.id == ticket.user_id).with_for_update())
    verify_factor(db, user, body.code)
    key = open_seal(ticket.payload, f"challenge:{ticket.id}") if ticket.payload else None
    return new_session(db, user, request, response, key)


@router.post("/auth/android/challenge")
def android_challenge(body: DeviceLogin, request: Request, db: Session = Depends(get_db)):
    rate(db, "android-start-ip", peer(request), 90, 300)
    rate(db, "android-start-device", body.credential, 15, 300)
    return android_login.begin(db, body.credential)


@router.post("/auth/android/resume")
def android_resume(body: DeviceProof, request: Request, response: Response, db: Session = Depends(get_db)):
    rate(db, "android-resume-ip", peer(request), 90, 300)
    rate(db, "android-resume-device", body.credential, 15, 300)
    device = android_login.confirm(db, body.credential, body.challenge, body.signature)
    return issue_session(db, device, response)


@router.post("/auth/password-reset/request", status_code=202)
def request_reset(body: Email, request: Request, db: Session = Depends(get_db)):
    require_outbound()
    rate(db, "reset-ip", peer(request), 12, 3600)
    email = normalize_email(body.email)
    rate(db, "reset", email, 3, 3600)
    user = lookup_user(db, email, lock=True)
    if user and user.verified_at and not email.endswith(PILOT_SUFFIX):
        mail_challenge(db, user, email, "reset")
        db.commit()
    return {"accepted": True}


def revoke_extensions(db: Session, owner_id: str):
    db.execute(delete(ExtensionAccess).where(ExtensionAccess.user_id == owner_id))
    db.execute(delete(ExtensionPairing).where(ExtensionPairing.user_id == owner_id))


def replace_password(db: Session, user: User, password: str):
    user.password_hash = password_hash(password)
    db.flush()
    revoke_extensions(db, user.id)
    db.execute(delete(Device).where(Device.user_id == user.id))
    db.execute(delete(Challenge).where(Challenge.user_id == user.id))
    delivery(db, user, secret_field(user, "email"), "password_changed")


@router.post("/auth/password-reset/confirm")
def confirm_reset(body: NewPassword, db: Session = Depends(get_db)):
    ticket = consume(db, body.token, "reset")
    user = db.scalar(select(User).where(User.id == ticket.user_id).with_for_update())
    replace_password(db, user, body.password)
    db.commit()
    return {"changed": True}


def verify_step(db, user, body: Step):
    # The caller locks the user until the verified factor is committed.
    if not password_matches(body.password, user.password_hash):
        fail(403, "BAD_CREDENTIALS", "Проверьте пароль")
    verify_factor(db, user, body.code)


@router.post("/me/password")
def change_password(body: ChangePassword, request: Request, response: Response,
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    owner_id, session_id = user.id, request.state.session.id
    rate(db, "step-up", owner_id, 12, 900)
    # The rate limiter commits. Confirm the session is still valid under the account lock.
    owner = db.scalar(select(User).where(User.id == owner_id, User.status == "active")
                      .with_for_update().execution_options(populate_existing=True))
    if not owner or not db.scalar(select(Device.id).where(
            Device.id == session_id, Device.user_id == owner_id,
            Device.created_at > now() - SESSION_LIFETIME, Device.last_seen_at > now() - SESSION_IDLE_TTL
    ).with_for_update()):
        fail(401, "AUTH_REQUIRED", "Войдите в аккаунт снова")
    if body.password == body.new_password:
        fail(422, "PASSWORD_UNCHANGED", "Новый пароль должен отличаться от текущего")
    verify_step(db, owner, body)
    replace_password(db, owner, body.new_password)
    return new_session(db, owner, request, response)


@router.post("/auth/step-up")
def step_up(body: Step, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rate(db, "step-up", user.id, 12, 900)
    user = db.scalar(select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True))
    verify_step(db, user, body)
    request.state.session.step_up_at = now()
    db.commit()
    return {"valid_for_seconds": 600}


@router.get("/me")
def me(request: Request, user: User = Depends(current_user)):
    from .phone_lab import local_enabled

    return {**profile(user, request), "features": {"phone_lab": local_enabled(), "private_vault": user.private_vault}}


@router.get("/me/sessions")
def sessions(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    stamp = now()
    signed_in = (Device.created_at > stamp-SESSION_LIFETIME) & (Device.last_seen_at > stamp-SESSION_IDLE_TTL)
    # A phone still receiving parking notifications must remain revocable after its login expires.
    trusted = MobileLogin.expires_at > stamp
    devices = db.execute(select(Device, signed_in, trusted).outerjoin(ParkingGrant, ParkingGrant.device_id == Device.id)
        .outerjoin(MobileLogin, MobileLogin.device_id == Device.id)
        .where(Device.user_id == user.id, signed_in | (ParkingGrant.expires_at > stamp) | trusted)
        .order_by(MobileLogin.expires_at.desc().nulls_last(), ParkingGrant.expires_at.desc().nulls_last(),
                  Device.last_seen_at.desc()).limit(100))
    return {"items": [{"id": d.id, "name": d.device_name + (" · быстрый вход" if remembered else
                                                              "" if active else " · только парковка"),
                       "current": d.id == request.state.session.id, "created_at": d.created_at,
                       "last_seen_at": d.last_seen_at} for d, active, remembered in devices]}


@router.delete("/me/sessions/{device_id}")
def revoke_device(device_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    result = db.execute(delete(Device).where(Device.id == device_id, Device.user_id == user.id))
    if not result.rowcount:
        fail(404, "NOT_FOUND", "Устройство не найдено")
    db.commit()
    return {"revoked": True}


@router.post("/auth/logout")
def logout(request: Request, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(request.state.session)
    db.commit()
    response.delete_cookie(COOKIE, path="/api/v1")
    return {"revoked": True}


@router.post("/auth/logout-all")
def logout_all(response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    revoke_extensions(db, user.id)
    db.execute(delete(Device).where(Device.user_id == user.id))
    db.execute(delete(Challenge).where(Challenge.user_id == user.id, Challenge.kind.in_(["login_mfa","mfa_setup","email_change","forwarding"])))
    db.commit()
    response.delete_cookie(COOKIE, path="/api/v1")
    return {"revoked": True}


@router.post("/me/mfa/setup")
def setup_mfa(user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    if user.totp:
        fail(409, "ALREADY_ENABLED", "Двухфакторная защита уже включена")
    secret = base64.b32encode(secrets.token_bytes(20)).decode()
    token = challenge(db, user, "mfa_setup", secret, 600)
    db.commit()
    return {"token": token, "secret": secret, "uri": "otpauth://totp/" + quote("Твин:" + secret_field(user, "email"), safe="") + "?secret=" + secret + "&issuer=" + quote("Твин")}


@router.post("/me/mfa/confirm")
def confirm_mfa(body: SecondFactor, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    ticket = consume(db, body.token, "mfa_setup", user.id)
    secret = open_seal(ticket.payload, f"challenge:{ticket.id}")
    step = match_step(secret, body.code, -1) if re.fullmatch(r"\d{6}", body.code, re.ASCII) else None
    if step is None:
        fail(400, "INVALID_MFA", "Проверьте код из приложения")
    user.totp = seal(secret, f"user:{user.id}:totp")
    android_login.revoke(db, user.id)
    user.totp_last_step = step
    # A previous password-only step-up cannot authorize changes after MFA enrolment.
    db.execute(update(Device).where(Device.user_id == user.id).values(step_up_at=0, autofill_login_at=None))
    codes = recovery_codes(db, user)
    db.commit()
    return {"recovery_codes": codes}


@router.delete("/me/mfa")
def disable_mfa(user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    android_login.revoke(db, user.id)
    user.totp = None
    user.totp_last_step = -1
    db.execute(delete(Recovery).where(Recovery.user_id == user.id))
    db.execute(delete(Challenge).where(Challenge.user_id == user.id, Challenge.kind == "login_mfa"))
    db.commit()
    return {"mfa_enabled": False}


@router.post("/me/mfa/recovery-codes")
def refresh_codes(user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    if not user.totp:
        fail(409, "MFA_REQUIRED", "Сначала включите двухфакторную защиту")
    codes = recovery_codes(db, user)
    db.commit()
    return {"recovery_codes": codes}


@router.get("/me/forwarding")
def forwarding(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ticket = db.scalar(select(Challenge).where(Challenge.user_id == user.id, Challenge.kind == "forwarding", Challenge.expires_at > now()))
    return {"address": secret_field(user, "forwarding"), "pending_address": open_seal(ticket.payload, f"challenge:{ticket.id}") if ticket else None,
            **({"outbound_paused": True} if outbound_paused() else {}),
            **({"inbound_paused": True} if inbound_paused() else {})}


@router.post("/me/forwarding", status_code=202)
def new_forwarding(body: Email, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_outbound()
    rate(db, "forwarding", user.id, 4, 3600)
    address = external_mailbox(body.email, "INVALID_RECIPIENT")
    mail_challenge(db, user, address, "forwarding")
    db.commit()
    return {"pending_address": address}


@router.post("/me/forwarding/confirm")
def confirm_forwarding(body: Token, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ticket = consume(db, body.token, "forwarding", user.id)
    address = open_seal(ticket.payload, f"challenge:{ticket.id}")
    old = secret_field(user, "forwarding")
    if old and old != address:
        delivery(db, user, old, "forwarding_changed")
    user.forwarding = seal(address, f"user:{user.id}:forwarding")
    db.commit()
    return {"address": address, "pending_address": None}


@router.delete("/me/forwarding")
def remove_forwarding(user: User = Depends(current_user), db: Session = Depends(get_db)):
    user.forwarding = None
    db.execute(delete(Challenge).where(Challenge.user_id == user.id, Challenge.kind == "forwarding"))
    db.commit()
    return {"address": None, "pending_address": None}


@router.post("/me/login-email-change", status_code=202)
def change_email(body: Email, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    require_outbound()
    email = external_mailbox(body.email)
    rate(db, "change-email", user.id, 3, 3600)
    if not lookup_user(db, email):
        mail_challenge(db, user, email, "email_change")
        db.commit()
    return {"accepted": True}


@router.post("/me/login-email-change/confirm")
def confirm_change(body: Token, request: Request, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    ticket = consume(db, body.token, "email_change", user.id)
    email = open_seal(ticket.payload, f"challenge:{ticket.id}")
    delivery(db, user, secret_field(user, "email"), "email_changed")
    user.email, user.email_digest = seal(email, f"user:{user.id}:email"), digest(email)
    android_login.revoke(db, user.id)
    revoke_extensions(db, user.id)
    db.execute(delete(Device).where(Device.user_id == user.id, Device.id != request.state.session.id))
    db.execute(delete(Challenge).where(Challenge.user_id == user.id, Challenge.kind.in_(["reset","login_mfa"])))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        fail(409, "EMAIL_UNAVAILABLE", "Не удалось использовать этот адрес")
    return {"changed": True}
