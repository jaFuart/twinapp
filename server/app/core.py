import base64
import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from fastapi import HTTPException


LOCAL_DIR = Path(os.getenv("UKRYTIE_DATA_DIR", Path(__file__).resolve().parents[1] / ".local"))
PUBLIC_URL = os.getenv("UKRYTIE_PUBLIC_URL", "http://localhost:5173").rstrip("/")
ALIAS_DOMAIN = os.getenv("UKRYTIE_ALIAS_DOMAIN", "alias.twin.test").lower()
PRODUCTION = os.getenv("UKRYTIE_ENV", "development") == "production"
URL = urlsplit(PUBLIC_URL)
if URL.path or URL.query or URL.fragment or URL.username or not URL.hostname:
    raise RuntimeError("UKRYTIE_PUBLIC_URL должен содержать только origin приложения")
if URL.scheme != "https" and (PRODUCTION or URL.hostname not in {"127.0.0.1", "localhost", "::1"}):
    raise RuntimeError("Для внешнего адреса кабинета требуется HTTPS")


def fail(status: int, code: str, message: str, **details):
    raise HTTPException(status, detail={"code": code, "message": message, "details": details})


def inbound_paused() -> bool:
    return os.getenv("UKRYTIE_PAUSE_INBOUND", "0") == "1"


def outbound_paused() -> bool:
    return os.getenv("UKRYTIE_PAUSE_OUTBOUND", "0") == "1"


def now() -> int:
    return int(time.time())


def uid() -> str:
    return str(uuid.uuid4())


def _master_key() -> bytes:
    configured = os.getenv("UKRYTIE_MASTER_KEY")
    if configured:
        key = base64.b64decode(configured, altchars=b"-_", validate=True)
    elif PRODUCTION:
        raise RuntimeError("Для production требуется UKRYTIE_MASTER_KEY")
    else:
        LOCAL_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = LOCAL_DIR / "dev.key"
        if not path.exists():
            tmp = path.with_suffix("." + uid())
            fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(secrets.token_bytes(32))
                try:
                    if os.name == "nt":
                        os.rename(tmp, path)
                    else:
                        os.link(tmp, path)
                except FileExistsError:
                    pass
            finally:
                tmp.unlink(missing_ok=True)
        key = path.read_bytes()
    if len(key) != 32:
        raise RuntimeError("Нужен 32-байтовый мастер-ключ")
    return key


MASTER = _master_key()
LOOKUP_KEY = hmac.digest(MASTER, b"ukrytie/lookup/v1", "sha256")
WRAP_KEY = hmac.digest(MASTER, b"ukrytie/envelope/v1", "sha256")


def digest(value: str) -> str:
    return hmac.new(LOOKUP_KEY, value.encode(), hashlib.sha256).hexdigest()


def seal(value: str, aad: str) -> str:
    data_key = AESGCM.generate_key(bit_length=256)
    wrap_nonce, data_nonce = secrets.token_bytes(12), secrets.token_bytes(12)
    context = aad.encode()
    wrapped = AESGCM(WRAP_KEY).encrypt(wrap_nonce, data_key, b"wrap:" + context)
    data = AESGCM(data_key).encrypt(data_nonce, value.encode(), context)
    return "v1." + base64.urlsafe_b64encode(wrap_nonce + wrapped + data_nonce + data).decode()


def open_seal(value: str, aad: str) -> str:
    version, payload = value.split(".", 1)
    if version != "v1":
        raise ValueError("Неизвестная версия ключа")
    raw = base64.urlsafe_b64decode(payload)
    context = aad.encode()
    key = AESGCM(WRAP_KEY).decrypt(raw[:12], raw[12:60], b"wrap:" + context)
    return AESGCM(key).decrypt(raw[60:72], raw[72:], context).decode()


def password_hash(password: str) -> str:
    kdf = Argon2id(salt=secrets.token_bytes(16), length=32, iterations=3, lanes=1, memory_cost=19456)
    return kdf.derive_phc_encoded(password.encode())


def password_matches(password: str, encoded: str) -> bool:
    try:
        Argon2id.verify_phc_encoded(password.encode(), encoded)
        return True
    except (InvalidKey, ValueError):
        return False


def hostname(value: str | None) -> str:
    if not value:
        return ""
    candidate = value.strip().rstrip(".").lower()
    if "://" in candidate:
        try:
            parsed = urlsplit(candidate)
        except ValueError:
            fail(422, "INVALID_HOST", "Укажите корректный адрес сайта")
        if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password or not parsed.hostname:
            fail(422, "INVALID_HOST", "Укажите домен сайта")
        candidate = parsed.hostname
    try:
        candidate = candidate.encode("idna").decode("ascii")
        ipaddress.ip_address(candidate)
    except UnicodeError:
        fail(422, "INVALID_HOST", "Укажите корректный домен")
    except ValueError:
        pass
    else:
        fail(422, "INVALID_HOST", "Укажите доменное имя сайта")
    labels = candidate.split(".")
    if (len(candidate) > 253 or len(labels) < 2 or labels[-1].isdigit()
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in labels)):
        fail(422, "INVALID_HOST", "Укажите домен сайта, например shop.ru")
    return candidate


def normalize_email(value: str) -> str:
    value = value.strip().lower()
    local, sep, domain = value.rpartition("@")
    if (not sep or len(value) > 254 or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}", local)
            or local.startswith(".") or local.endswith(".") or ".." in local
            or any(ch.isspace() or ch in "/:@?#\\" for ch in domain)):
        fail(422, "INVALID_EMAIL", "Проверьте адрес электронной почты")
    if not domain:
        fail(422, "INVALID_EMAIL", "Укажите домен почты")
    return local + "@" + hostname(domain)
