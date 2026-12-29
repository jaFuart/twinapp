"""Opt-in device keys. Only a fresh password + configured second factor can enroll one."""
import base64
import hmac
import secrets

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import delete, func, select

from .core import digest, fail, now
from .models import Device, MobileLogin, User

TRUST_LIFETIME = 90 * 86400
CHALLENGE_TTL = 90
MAX_DEVICES = 12


def decode(value):
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def public_key(encoded):
    key = serialization.load_der_public_key(decode(encoded))
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("Invalid Android key type")
    return key


def enroll(db, owner, device, encoded):
    if owner.status != "active":
        fail(403, "ACCOUNT_SUSPENDED", "Быстрый вход для этого аккаунта недоступен.")
    try:
        public_key(encoded)
    except (ValueError, UnsupportedAlgorithm):
        fail(400, "DEVICE_KEY_INVALID", "Телефон не смог подключить быстрый вход.")
    count = db.scalar(select(func.count()).select_from(MobileLogin).join(Device, Device.id == MobileLogin.device_id)
                      .where(Device.user_id == owner.id, MobileLogin.expires_at > now()))
    if count >= MAX_DEVICES:
        fail(409, "DEVICE_LOGIN_LIMIT", "Войдите без быстрого входа и отключите старый телефон в списке устройств.")
    credential = secrets.token_urlsafe(32)
    db.add(MobileLogin(device_id=device.id, credential_id=credential,
                       public_key=encoded, expires_at=now() + TRUST_LIFETIME))
    return credential


def revoke(db, owner_id):
    db.execute(delete(MobileLogin).where(MobileLogin.device_id.in_(select(Device.id).where(Device.user_id == owner_id))))


def expired():
    fail(401, "DEVICE_LOGIN_EXPIRED", "Быстрый вход отключён. Войдите по паролю.")


def locked(db, credential):
    owner_id = db.scalar(select(Device.user_id).join(MobileLogin, MobileLogin.device_id == Device.id)
                         .where(MobileLogin.credential_id == credential))
    if not owner_id:
        expired()
    owner = db.scalar(select(User).where(User.id == owner_id).with_for_update().execution_options(populate_existing=True))
    if not owner or owner.status != "active" or not owner.verified_at:
        expired()
    row = db.execute(select(Device, MobileLogin).join(MobileLogin, MobileLogin.device_id == Device.id)
        .where(MobileLogin.credential_id == credential, Device.user_id == owner_id, MobileLogin.expires_at > now())
        .with_for_update().execution_options(populate_existing=True)).one_or_none()
    if not row:
        expired()
    return row


def begin(db, credential):
    _, login = locked(db, credential)
    nonce = secrets.token_urlsafe(32)
    login.pending_digest = digest("android:nonce:" + nonce)
    login.pending_until = now() + CHALLENGE_TTL
    db.commit()
    return {"challenge": nonce}


def confirm(db, credential, nonce, signature):
    device, login = locked(db, credential)
    if (not login.pending_digest or not login.pending_until or login.pending_until <= now()
            or not hmac.compare_digest(login.pending_digest, digest("android:nonce:" + nonce))):
        fail(401, "DEVICE_CHALLENGE_EXPIRED", "Повторите быстрый вход. Время подтверждения истекло.")
    login.pending_digest = None
    login.pending_until = None
    message = ("twin:android-login:v1:" + credential + ":" + nonce).encode("ascii")
    try:
        public_key(login.public_key).verify(decode(signature), message, ec.ECDSA(hashes.SHA256()))
    except (ValueError, UnsupportedAlgorithm, InvalidSignature):
        db.commit()
        fail(401, "DEVICE_PROOF_INVALID", "Не удалось подтвердить вход на этом телефоне.")
    # Rotate the web session atomically. No step-up, autofill freshness or mail grant is inherited.
    device.created_at = device.last_seen_at = now()
    device.step_up_at = 0
    device.autofill_login_at = None
    device.notification_digest = device.notification_floor = None
    return device
