"""Issue a short-lived sign-up link from the private server console."""
import secrets

from .auth import PILOT_SUFFIX, challenge, invitations_enabled
from .core import PUBLIC_URL, digest, password_hash, seal, uid
from .db import SessionLocal
from .models import User


def issue(db):
    if not invitations_enabled():
        raise RuntimeError("Приглашения доступны только в закрытом режиме без отправки писем.")
    login = secrets.token_hex(6) + PILOT_SUFFIX
    ident = uid()
    user = User(id=ident, email=seal(login, f"user:{ident}:email"), email_digest=digest(login),
                password_hash=password_hash(secrets.token_urlsafe(48)), consent_version="pending-invite")
    db.add(user)
    db.flush()
    token = challenge(db, user, "pilot_invitation", lifetime=3600)
    return f"{PUBLIC_URL}/?action=invitation#token={token}"


if __name__ == "__main__":
    with SessionLocal.begin() as session:
        link = issue(session)
    print(link)
