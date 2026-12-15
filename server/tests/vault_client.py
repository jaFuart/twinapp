"""Independent client-side AES-GCM implementation for API contract tests."""
import base64
import hashlib
import json
import secrets
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def encode(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def decode(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


KEY = secrets.token_bytes(32)
KEY_ID = encode(hashlib.sha256(KEY).digest())


def enable(owner):
    result = owner.post("/api/v1/vault/key", json={"key_id": KEY_ID, "items": []})
    result.raise_for_status()
    assert result.json() == {"key_id": KEY_ID}


def aad(envelope):
    return "ukrytie:v2:{key_id}:{id}:{version}:{count}".format(**envelope).encode()


def encrypt(ident, version, entries):
    nonce = secrets.token_bytes(12)
    envelope = {"key_id": KEY_ID, "id": ident, "version": version, "count": len(entries), "nonce": encode(nonce)}
    raw = json.dumps(entries, ensure_ascii=False, separators=(",", ":")).encode()
    envelope["ciphertext"] = encode(AESGCM(KEY).encrypt(nonce, raw, aad(envelope)))
    return envelope


def box(ident, version, password, history=None):
    entry = {"value": password, "set_at": int(time.time())}
    return encrypt(ident, version, [entry, *(history or [])[:4]])


def decrypt(box):
    raw = AESGCM(KEY).decrypt(decode(box["nonce"]), decode(box["ciphertext"]), aad(box))
    return json.loads(raw)
