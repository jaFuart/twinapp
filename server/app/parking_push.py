"""FCM delivery of content-free wakeups. Run only in the isolated push worker."""
from dataclasses import dataclass
from datetime import timezone
from email.utils import parsedate_to_datetime
import http.client
import json
import logging
import os
import random
import re
import time
from types import SimpleNamespace

from google.auth.credentials import TokenState
from google.oauth2.service_account import Credentials
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from .core import now, open_seal
from .db import SessionLocal
from .models import Device, ParkingCard, ParkingGrant, ParkingPush, ParkingPushHealth, ParkingSignal, User
from .parking import DIALOG_TTL, push_project

logger = logging.getLogger("twin.parking.push")
OAUTH = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
FCM = "fcm.googleapis.com"
LEASE = 75
PACKAGE = "ru.ukrytie.mobile"


@dataclass(frozen=True)
class Result:
    state: str
    retry_after: int = 0


def post(host, path, body, headers):
    # Two fixed HTTPS origins, no credential-bearing redirects or inherited proxies.
    connection = http.client.HTTPSConnection(host, timeout=7)
    try:
        connection.request("POST", path, body=body, headers=headers)
        response = connection.getresponse()
        data = response.read(65537)
        if len(data) > 65536:
            raise OSError("FCM response exceeds limit")
        return SimpleNamespace(status=response.status, data=data, headers=dict(response.getheaders()))
    finally:
        connection.close()


def oauth_request(url, method="POST", body=None, headers=None, **_):
    if url != OAUTH or method != "POST":
        raise ValueError("Unexpected token endpoint")
    return post("oauth2.googleapis.com", "/token", body, headers or {})


def credentials(info, project):
    if (not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project)
            or info.get("type") != "service_account" or info.get("project_id") != project
            or info.get("token_uri") != OAUTH or info.get("universe_domain", "googleapis.com") != "googleapis.com"
            or not info.get("client_email", "").endswith("@" + project + ".iam.gserviceaccount.com")):
        raise ValueError("Unexpected FCM credentials")
    return Credentials.from_service_account_info(info, scopes=[SCOPE])


def retry_delay(headers):
    raw = next((str(v).strip() for k, v in headers.items() if k.lower() == "retry-after"), "")
    if raw.isdigit() and len(raw) < 12:
        return min(int(raw), DIALOG_TTL)
    try:
        date = parsedate_to_datetime(raw)
        return min(DIALOG_TTL, max(0, int((date if date.tzinfo else date.replace(tzinfo=timezone.utc)).timestamp()) - now()))
    except (ValueError, TypeError, OverflowError):
        return 0


def classify(response):
    try:
        data = json.loads(response.data)
    except (ValueError, TypeError):
        data = {}
    if response.status == 200 and isinstance(data, dict) and data.get("name"):
        return Result("accepted")
    error = data.get("error") if isinstance(data, dict) else None
    details = error.get("details") if isinstance(error, dict) else None
    if response.status == 404 and isinstance(details, list) and any(
        isinstance(detail, dict) and detail.get("@type") == "type.googleapis.com/google.firebase.fcm.v1.FcmError"
        and detail.get("errorCode") == "UNREGISTERED" for detail in details
    ):
        return Result("unregistered")
    if response.status in (400, 403, 404):
        return Result("rejected")
    return Result("retry", max(retry_delay(response.headers), 60 if response.status == 429 else 0))


class Firebase:
    def __init__(self, project, auth):
        self.project = project
        self.auth = auth

    def send(self, token, expires_at):
        for attempt in range(2):
            if attempt or self.auth.token_state is not TokenState.FRESH:
                self.auth.refresh(oauth_request)
            ttl = min(DIALOG_TTL, expires_at - now())
            if ttl < 1:
                return Result("expired")
            # No account, QR link, signal ID, guest token, coordinates, reason or reply.
            message = {"token": token, "data": {"kind": "parking.sync.v1"},
                       "android": {"priority": "HIGH", "ttl": f"{ttl}s", "collapse_key": "parking",
                                   "restricted_package_name": PACKAGE}}
            response = post(FCM, f"/v1/projects/{self.project}/messages:send",
                            json.dumps({"message": message}, separators=(",", ":")).encode(),
                            {"Content-Type": "application/json", "Authorization": "Bearer " + self.auth.token})
            if response.status != 401 or attempt:
                return classify(response)


def deliver_one(sender, sessions=SessionLocal):
    """Claim in a short transaction. Never hold a row lock during an external call."""
    with sessions.begin() as db:
        stamp = now()
        job = db.scalar(select(ParkingPush).where(ParkingPush.due_at <= stamp)
                        .order_by(ParkingPush.due_at, ParkingPush.signal_id, ParkingPush.device_id).limit(1)
                        .with_for_update(skip_locked=True))
        if job is None:
            return False
        binding = db.execute(select(ParkingGrant.push_token, ParkingGrant.push_digest, ParkingSignal.expires_at)
            .select_from(ParkingGrant).join(Device, Device.id == ParkingGrant.device_id)
            .join(User, User.id == Device.user_id).join(ParkingCard, ParkingCard.user_id == User.id)
            .join(ParkingSignal, ParkingSignal.user_id == User.id)
            .where(ParkingGrant.device_id == job.device_id, ParkingGrant.expires_at > stamp,
                   ParkingGrant.push_token.is_not(None), ParkingGrant.push_project == sender.project,
                   User.status == "active", ParkingCard.live.is_(True), ParkingSignal.id == job.signal_id,
                   ParkingSignal.answer.is_(None), ParkingSignal.closed.is_(False),
                   ParkingSignal.expires_at > stamp)).one_or_none()
        if binding is None:
            db.delete(job)
            return True
        device, signal = job.device_id, job.signal_id
        sealed, fingerprint, expires = binding
        job.attempts += 1
        attempt = job.attempts
        job.due_at = stamp + LEASE
    try:
        result = sender.send(open_seal(sealed, "parking:push:" + device), expires)
    except Exception:
        # Never log provider errors, OAuth bodies, registration tokens or user identifiers.
        result = Result("retry")
    with sessions.begin() as db:
        grant = db.get(ParkingGrant, device, with_for_update=True)
        job = db.get(ParkingPush, (device, signal), with_for_update=True)
        if job is None or grant is None or attempt != job.attempts:
            return True
        if fingerprint != grant.push_digest:
            job.due_at = now()
            return True
        if result.state == "unregistered":
            grant.push_token = grant.push_digest = grant.push_project = None
        elif result.state == "retry":
            wait = max(result.retry_after, min(300, 10 * 2 ** min(attempt - 1, 5))) + random.randint(0, 3)
            if now() + wait < expires:
                job.due_at = now() + wait
                logger.warning("Parking push deferred")
                return True
        elif result.state == "rejected":
            logger.warning("Parking push rejected, verify provider settings")
        db.delete(job)
    return True


def heartbeat(sender, sessions=SessionLocal):
    if sender.auth.token_state is not TokenState.FRESH:
        sender.auth.refresh(oauth_request)
    with sessions.begin() as db:
        db.merge(ParkingPushHealth(project=sender.project, last_seen_at=now()))


def main():
    try:
        with os.fdopen(int(os.environ.pop("UKRYTIE_FCM_FD")), "rb") as source:
            info = json.load(source)
        sender = Firebase(push_project(), credentials(info, push_project()))
        del info
        sender.auth.refresh(oauth_request)
    except Exception:
        raise SystemExit("Cannot authorize parking push worker. Check project, account and connectivity.") from None
    logging.basicConfig(level=logging.INFO)
    logger.info("Parking push worker ready")
    check_at = 0
    while True:
        try:
            if time.monotonic() >= check_at:
                try:
                    heartbeat(sender)
                except Exception:
                    logger.warning("Parking push readiness unavailable")
                check_at = time.monotonic() + 25
            if not deliver_one(sender):
                time.sleep(.5)
        except SQLAlchemyError:
            logger.error("Parking queue unavailable")
            time.sleep(4)


if __name__ == "__main__":
    main()
