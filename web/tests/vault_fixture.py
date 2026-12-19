"""Independent test client for the password envelope. Only synthetic local accounts."""
import base64
import hashlib
import json
import secrets
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def decode(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def new_vault():
    raw = secrets.token_bytes(32)
    return encode(raw), encode(hashlib.sha256(raw).digest())


def aad(box):
    return f"ukrytie:v2:{box['key_id']}:{box['id']}:{box['version']}:{box['count']}".encode()


def encrypt_box(key, ident, version, password):
    raw = decode(key)
    nonce = secrets.token_bytes(12)
    box = {"key_id": encode(hashlib.sha256(raw).digest()), "id": ident, "version": version,
           "count": 1, "nonce": encode(nonce)}
    payload = json.dumps([{"value": password, "set_at": int(time.time())}], ensure_ascii=False).encode()
    box["ciphertext"] = encode(AESGCM(raw).encrypt(nonce, payload, aad(box)))
    return box


def passwords(key, ident, vault_summary):
    box = vault_summary["box"]
    if box is None:
        return []
    assert box["id"] == ident and box["version"] == vault_summary["version"]
    raw = decode(key)
    assert box["key_id"] == encode(hashlib.sha256(raw).digest())
    plaintext = AESGCM(raw).decrypt(decode(box["nonce"]), decode(box["ciphertext"]), aad(box))
    history = json.loads(plaintext)
    assert len(history) == box["count"]
    return [entry["value"] for entry in history]


def encrypt_login(key, ident, version, login):
    raw = decode(key)
    nonce = secrets.token_bytes(12)
    key_id = encode(hashlib.sha256(raw).digest())
    context = f"twin:v3:login:{key_id}:{ident}:{version}".encode()
    return {"id": ident, "version": version, "key_id": key_id, "nonce": encode(nonce),
            "ciphertext": encode(AESGCM(raw).encrypt(nonce, login.encode(), context))}
