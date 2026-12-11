"""Prepare a temporary account and deliver a real message into its inbox for XCTest."""
import hashlib
import ipaddress
import json
import os
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path
import secrets
import sys

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding

from certificate import ensure
from app.core import digest, now, password_hash, seal, uid
from app.db import SessionLocal
from app.mail_service import accept_envelope, materialize
from app.models import User
from app.routes import allocate_identity


def seed(state, ip):
    if os.environ["UKRYTIE_DATABASE_URL"] != f"sqlite:///{state}/test.sqlite3":
        raise ValueError("Expected the disposable database")
    ensure(ipaddress.IPv4Address(ip), state)
    leaf = x509.load_pem_x509_certificate((state / "server.crt").read_bytes())
    fingerprint = hashlib.sha256(leaf.public_bytes(Encoding.DER)).hexdigest()
    email = "simulator@example.test"
    password = secrets.token_urlsafe(24)
    ident = uid()
    with SessionLocal.begin() as db:
        user = User(id=ident, email=seal(email, f"user:{ident}:email"), email_digest=digest(email),
                    password_hash=password_hash(password), verified_at=now())
        db.add(user)
        db.flush()
        card = allocate_identity(db, user, "Почтовая проверка", "shop.example.test")
        card_id, address = card.id, card.address
    verification_code = "001234"
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = "shop@example.test", address, "Подтвердите почту"
    message.set_content("Код подтверждения: " + verification_code)
    with SessionLocal() as db:
        spool = accept_envelope(db, [address], message.as_bytes(policy=SMTP), "shop@example.test")
    with SessionLocal() as db:
        assert materialize(db, spool)
    fixture = {"pairing": os.environ["UKRYTIE_PUBLIC_URL"] + "#" + fingerprint, "email": email,
               "password": password, "cardID": card_id, "code": verification_code}
    path = Path(__file__).resolve().parents[1] / "UkrytieTests" / "GeneratedTestGateway.json"
    path.write_text(json.dumps(fixture), encoding="utf-8")


if __name__ == "__main__":
    seed(Path(sys.argv[1]), sys.argv[2])
