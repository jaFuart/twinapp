"""Runs the local mail spool, durable outbox and bounded retention sweep."""
import logging
import os
import time
from email import policy
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError

from .core import ALIAS_DOMAIN, PUBLIC_URL, digest, now, open_seal, uid
from .db import SessionLocal
from .mail_mime import canonical_address
from .mail_models import MailForwardMarker, MailReference, MailReplyRequest, MailSpool
from .mail_returns import return_hash
from .mail_service import DAY, blocked, internal_contact, materialize, mvalue, outbound_paused, personal, set_delivery_state
from .mail_submission import smtp_submit
from .mail_templates import NOTICES, add_notice, apply_service_body
from .models import Delivery, Identity, Message, SenderRule, User

logger = logging.getLogger("ukrytie.worker")
NOTIFY_DOMAIN = f"notify.{ALIAS_DOMAIN}"
BOUNCE_DOMAIN = f"bounce.{ALIAS_DOMAIN}"


def build_payload(db, delivery):
    user = db.get(User, delivery.user_id)
    if not user or user.status != "active" or outbound_paused():
        return None
    recipient = canonical_address(open_seal(delivery.recipient, f"delivery:{delivery.id}:recipient"))
    if not recipient or internal_contact(recipient):
        return None
    message = EmailMessage(policy=policy.SMTP)
    message["To"] = recipient
    wire_id = f"<{digest('wire:' + delivery.id)[:40]}@{ALIAS_DOMAIN}>"
    message["Message-ID"] = wire_id
    message["Date"] = formatdate(delivery.created_at, localtime=False, usegmt=True)
    if delivery.kind == "help":
        if now() - delivery.created_at > DAY or personal(user, "forwarding") != recipient or not user.verified_at:
            return None
        message["From"] = Address("Твин", "service", NOTIFY_DOMAIN)
        message["Auto-Submitted"] = "auto-replied"
        notice = NOTICES["help"]
        subject = notice.subject
        add_notice(message, notice, notice.link())
    elif delivery.kind == "service":
        if not delivery.subject or not delivery.body_text or now() - delivery.created_at > DAY:
            return None
        message["From"] = Address("Твин", "service", NOTIFY_DOMAIN)
        message["Auto-Submitted"] = "auto-generated"
        subject = open_seal(delivery.subject, f"delivery:{delivery.id}:subject")
        body = open_seal(delivery.body_text, f"delivery:{delivery.id}:body_text")
        if not apply_service_body(message, subject, body):
            return None
    else:
        item = db.get(Message, delivery.message_id)
        if not item or item.user_id != user.id or item.expires_at <= now() or not user.verified_at:
            return None
        identity = db.get(Identity, item.identity_id)
        if not identity or identity.state != "active" or identity.user_id != user.id:
            return None
        subject = mvalue(item, "subject")
        body = mvalue(item, "body_text")
        if delivery.kind == "reply":
            reservation = db.scalar(select(MailReplyRequest).where(
                MailReplyRequest.delivery_id == delivery.id, MailReplyRequest.user_id == user.id))
            source = db.get(Message, reservation.source_id) if reservation else None
            if (user.outbound_suspended or not source or source.identity_id != identity.id or source.user_id != user.id
                    or source.state != "inbox" or source.expires_at <= now() or not source.safe_reply
                    or mvalue(source, "sender") != recipient or blocked(db, identity.id, recipient)):
                return None
            message["From"] = identity.address
            message["Reply-To"] = identity.address
            # A user-authored body has separate disclosure confirmation, generated headers do not.
            if any(v and v.casefold() in subject.casefold() for v in
                   (personal(user, "email"), personal(user, "forwarding"))):
                subject = "Ответ на письмо"
        elif delivery.kind == "forward":
            sender = mvalue(item, "sender")
            silent = db.scalar(select(SenderRule.silent).where(
                SenderRule.identity_id == identity.id, SenderRule.sender_digest == digest(sender.casefold())))
            if (item.state != "inbox" or not identity.forwarding_enabled or personal(user, "forwarding") != recipient
                    or silent or blocked(db, identity.id, sender)):
                return None
            message["From"] = Address("Почта через Твин", "forward", NOTIFY_DOMAIN)
            message["Reply-To"] = f"reply-help@{NOTIFY_DOMAIN}"
            message["X-Twin-Loop"] = "1"
            message["Auto-Submitted"] = "auto-generated"
            body = (f"Ответить безопасно в кабинете: {PUBLIC_URL.rstrip('/')}/?conversation={item.conversation_id}\n"
                    f"Отправитель: {mvalue(item, 'sender')}\nВаш псевдоним: {identity.address}\n\n{body}")
        else:
            return None
        message.set_content(body, charset="utf-8")
    message["Subject"] = " ".join(subject.split())[:200]
    envelope_from = f"b-{digest('bounce:' + delivery.id)[:32]}@{BOUNCE_DOMAIN}"
    return envelope_from, recipient, message


def submit_one(sessions=SessionLocal, submit=smtp_submit):
    with sessions() as db:
        stamp = now()
        # A previous process may have crashed after DATA. Reconciliation is required.
        expired = db.scalars(select(Delivery).where(
            Delivery.state == "submitting", Delivery.next_attempt_at <= stamp).limit(100)
            .with_for_update(skip_locked=True)).all()
        for item in expired:
            set_delivery_state(db, item, "unknown_after_submit")
        job = db.scalar(select(Delivery).where(
            Delivery.state.in_(["queued", "deferred"]), Delivery.next_attempt_at <= stamp)
            .order_by(Delivery.created_at, Delivery.id).limit(1).with_for_update(skip_locked=True))
        if not job or outbound_paused():
            db.commit()
            return False
        payload = build_payload(db, job)
        if not payload or stamp - job.created_at > 5 * DAY:
            set_delivery_state(db, job, "cancelled" if not payload else "failed")
            db.commit()
            return True
        if os.getenv("UKRYTIE_DIRECT_MAIL") == "1":
            job.return_hash = return_hash(payload[0])
        job.attempts += 1
        job.next_attempt_at = stamp + 120
        set_delivery_state(db, job, "submitting")
        job_id = job.id
        db.commit()
    state, invalid_recipient = submit(payload)
    with sessions() as db:
        job = db.get(Delivery, job_id, with_for_update=True)
        if not job or job.state != "submitting":
            return True
        if state == "deferred":
            job.next_attempt_at = now() + min(3600, 15 * 2 ** min(job.attempts, 8))
        if invalid_recipient and job.kind == "forward":
            user = db.get(User, job.user_id)
            if user and personal(user, "forwarding") == payload[1]:
                db.execute(update(Identity).where(Identity.user_id == user.id)
                           .values(forwarding_enabled=False, version=Identity.version + 1))
        if state == "accepted_by_provider" and job.kind == "reply":
            item = db.get(Message, job.message_id)
            if item:
                db.add(MailReference(id=uid(), identity_id=item.identity_id, sender_digest=digest(payload[1].casefold()),
                                     wire_digest=digest(str(payload[2]["Message-ID"])),
                                     conversation_id=item.conversation_id, created_at=now()))
        if state == "accepted_by_provider" and job.kind == "forward":
            db.add(MailForwardMarker(wire_digest=digest(str(payload[2]["Message-ID"])), delivery_id=job.id))
        set_delivery_state(db, job, state)
        db.commit()
    return True


def cycle(sessions=SessionLocal, submit=smtp_submit):
    changed = False
    with sessions() as db:
        first_id = db.scalar(select(MailSpool.id).order_by(MailSpool.created_at, MailSpool.id)
                             .limit(1).with_for_update(skip_locked=True))
        if first_id:
            changed = materialize(db, first_id)
    return submit_one(sessions, submit) or changed


def main():
    from .dataops import sweep

    due = 0
    while True:
        try:
            if time.monotonic() >= due:
                sweep()
                due = time.monotonic() + 60
            if not cycle():
                time.sleep(1)
        except SQLAlchemyError:
            logger.error("Временная ошибка базы данных. Повтор через пять секунд.")
            time.sleep(5)


if __name__ == "__main__":
    main()
