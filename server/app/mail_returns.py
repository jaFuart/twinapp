"""Correlate one delivery-status notification without retaining its body or attachments."""
import hashlib
import re
from email import policy
from email.parser import BytesParser

from sqlalchemy import select

from .core import ALIAS_DOMAIN, now, open_seal
from .mail_service import DAY, SMTPRefusal, set_delivery_state
from .models import Delivery

RETURN_DOMAIN = "bounce." + ALIAS_DOMAIN
MAX_REPORT = 256 * 1024
ELIGIBLE = ("submitting", "unknown_after_submit", "accepted_by_provider")


def is_return(address):
    return address.lower().endswith("@" + RETURN_DOMAIN)


def return_hash(address):
    return hashlib.sha256(address.lower().encode("ascii")).hexdigest()


def find_delivery(db, address, lock=False):
    if not re.fullmatch(r"b-[a-f0-9]{32}", address.lower().partition("@")[0]) or not is_return(address):
        return None
    query = select(Delivery).where(Delivery.return_hash == return_hash(address),
                                   Delivery.created_at > now() - 7 * DAY,
                                   Delivery.state.in_(ELIGIBLE))
    if lock:
        query = query.with_for_update()
    return db.scalar(query)


def check_return(db, address, sender):
    if sender not in ("", "<>") or not find_delivery(db, address):
        raise SMTPRefusal("550 5.1.1 Unknown return address")


def permanent_failure(raw, recipient):
    if len(raw) > MAX_REPORT:
        return False
    try:
        # Only the machine-readable status can affect a delivery. Ignore quoted originals.
        report = BytesParser(policy=policy.default).parsebytes(raw)
        if (report.get_content_type() != "multipart/report" or report.defects
                or str(report.get_param("report-type")).lower() != "delivery-status"):
            return False
        parts = list(report.iter_parts())
        if len(parts) not in (2, 3) or parts[1].get_content_type() != "message/delivery-status":
            return False
        blocks = parts[1].get_payload()
        if not isinstance(blocks, list) or len(blocks) != 2 or not blocks[0].get("Reporting-MTA"):
            return False
        status = blocks[1]
        if status.defects or any(len(status.get_all(name, [])) != 1
                                 for name in ("Final-Recipient", "Action", "Status")):
            return False
        kind, _, addr = str(status["Final-Recipient"]).partition(";")
        return (kind.strip().lower() == "rfc822" and addr.strip().casefold() == recipient.casefold()
                and str(status["Action"]).strip().lower() == "failed"
                and bool(re.fullmatch(r"5\.[0-9]{1,3}\.[0-9]{1,3}", str(status["Status"]).strip())))
    except (ValueError, TypeError, RecursionError, IndexError, AttributeError):
        return False


def record_return(db, address, sender, raw):
    if sender not in ("", "<>"):
        return
    delivery = find_delivery(db, address, lock=True)
    if not delivery:
        return
    recipient = open_seal(delivery.recipient, f"delivery:{delivery.id}:recipient")
    if permanent_failure(raw, recipient):
        set_delivery_state(db, delivery, "bounced")
        db.commit()
