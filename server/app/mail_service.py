import base64
import json
from time import time_ns

from sqlalchemy import func, select, update

from .billing import current_plan, quota_period
from .core import ALIAS_DOMAIN, digest, fail, inbound_paused, now, open_seal, outbound_paused, seal, uid
from .mail_mime import MAX_MIME, canonical_address, parse_mime
from .mail_models import MailForwardMarker, MailHelpThrottle, MailReceipt, MailReference, MailReplyRequest, MailSpool
from .models import Block, Delivery, Identity, Message, SenderRule, User

DAY = 86400
HELP_ADDRESS = f"reply-help@notify.{ALIAS_DOMAIN}"


class SMTPRefusal(Exception):
    def __init__(self, response):
        self.response = response
        super().__init__(response)


def lock_user(db, user_id):
    # A real update also serializes quota reservations on SQLite.
    db.execute(update(User).where(User.id == user_id).values(status=User.status))
    return db.get(User, user_id, populate_existing=True)


def personal(db_user, field):
    value = getattr(db_user, field)
    return open_seal(value, f"user:{db_user.id}:{field}") if value else ""


def internal_contact(address):
    domain = (address or "").rpartition("@")[2].lower()
    return domain == ALIAS_DOMAIN or domain.endswith("." + ALIAS_DOMAIN)


def blocked(db, identity_id, sender):
    return bool(db.scalar(select(Block.id).where(
        Block.identity_id == identity_id, Block.sender_digest == digest(sender.casefold()))))


def rcpt_identity(db, address):
    if inbound_paused():
        raise SMTPRefusal("451 4.3.2 Temporarily unavailable")
    identity = db.scalar(select(Identity).join(User, Identity.user_id == User.id).where(
        Identity.address == address.lower(), Identity.state == "active",
        User.status == "active", User.verified_at.is_not(None)))
    if not identity:
        raise SMTPRefusal("550 5.1.1 Recipient unavailable")
    return identity


def accept_envelope(db, addresses, raw, envelope_from, peer="", helo="", scan_reason="", *, scan_file=None):
    """Returning success requires the commit of both encrypted MIME and all reservations."""
    if len(raw) > MAX_MIME:
        raise SMTPRefusal("552 5.3.4 Message too large")
    if not 1 <= len(addresses) <= 20:
        raise SMTPRefusal("452 4.5.3 Recipient limit exceeded")
    if HELP_ADDRESS in addresses:
        if set(addresses) != {HELP_ADDRESS}:
            raise SMTPRefusal("550 5.1.1 Separate transaction required")
        return handle_help(db, raw, envelope_from) if not scan_reason else None
    aliases = [rcpt_identity(db, addr) for addr in sorted(set(addresses))]
    # Do not keep account locks while waiting on remote scanners.
    parsed = parse_mime(raw)
    files_checked = False
    if parsed.files and not parsed.reason and not scan_reason:
        scan_reason = "attachment_requires_scan"
        if scan_file is not None:
            try:
                for _, _, blob in parsed.files:
                    verdict = scan_file(blob)
                    if verdict != "":
                        scan_reason = "attachment_rejected"
                        break
                else:
                    files_checked, scan_reason = True, ""
            except (OSError, ValueError):
                scan_reason = "scanner_unavailable"
    for user_id in sorted({item.user_id for item in aliases}):
        lock_user(db, user_id)
    # Recheck recipients after getting all owner locks and before reserving quotas.
    aliases = [rcpt_identity(db, addr) for addr in sorted(set(addresses))]
    envelope_sender = canonical_address(envelope_from)
    aligned = bool(envelope_sender and parsed.sender and
                   envelope_sender.rpartition("@")[2] == parsed.sender.rpartition("@")[2])
    received_ns = time_ns()
    stamp, spool_id = received_ns // 1_000_000_000, uid()
    for identity in aliases:
        plan = current_plan(db, identity.user_id)
        recent = db.scalar(select(func.count()).select_from(MailReceipt).where(
            MailReceipt.identity_id == identity.id, MailReceipt.created_at > stamp - 600))
        if recent >= 30:
            raise SMTPRefusal("452 4.2.2 Recipient temporarily over limit")
        useful = not parsed.reason and not scan_reason and not blocked(db, identity.id, parsed.sender)
        start, end = quota_period(db, identity.user_id, at=stamp)
        month = db.scalar(select(func.count()).select_from(MailReceipt).where(
            MailReceipt.user_id == identity.user_id, MailReceipt.useful == useful,
            MailReceipt.created_at >= start, MailReceipt.created_at < end))
        usage = db.scalar(select(func.coalesce(func.sum(MailReceipt.size), 0)).where(
            MailReceipt.user_id == identity.user_id, MailReceipt.expires_at > stamp))
        if month >= plan.incoming or usage + len(raw) > plan.storage_mib * 1024**2:
            raise SMTPRefusal("452 4.2.2 Recipient temporarily over limit")
        ttl = plan.retention_days if useful else 7
        db.add(MailReceipt(id=uid(), spool_id=spool_id, user_id=identity.user_id,
                           identity_id=identity.id, size=len(raw), useful=useful,
                           created_at=stamp, received_ns=received_ns, envelope_from_aligned=aligned,
                           expires_at=stamp + ttl * DAY))
        db.flush()
    envelope = json.dumps({"mail_from": envelope_from, "rcpt_to": sorted(set(addresses)),
                           "peer": str(peer), "helo": str(helo), "scan_reason": scan_reason, "files_checked": files_checked})
    db.add(MailSpool(id=spool_id, created_at=stamp,
                     encrypted_mime=seal(base64.b64encode(raw).decode("ascii"), f"spool:{spool_id}:mime"),
                     encrypted_envelope=seal(envelope, f"spool:{spool_id}:envelope")))
    db.commit()
    return spool_id


def handle_help(db, raw, envelope_from):
    # Discard the accidental reply body. Its sender is never an authorization credential.
    parsed = parse_mime(raw)
    if not envelope_from or not parsed.forward or not parsed.references or outbound_paused():
        return
    for ref in reversed(parsed.references):
        marker = db.get(MailForwardMarker, digest(ref))
        if not marker:
            continue
        forward = db.get(Delivery, marker.delivery_id)
        if not forward or forward.kind != "forward" or forward.state != "accepted_by_provider":
            continue
        user = lock_user(db, forward.user_id)
        if not user or user.status != "active" or not user.verified_at:
            return
        destination = personal(user, "forwarding")
        previous = open_seal(forward.recipient, f"delivery:{forward.id}:recipient")
        if not destination or destination != previous:
            return
        throttle = db.get(MailHelpThrottle, user.id)
        if throttle and throttle.last_sent_at > now() - DAY:
            return
        if throttle:
            throttle.last_sent_at = now()
        else:
            db.add(MailHelpThrottle(user_id=user.id, last_sent_at=now()))
        new_delivery(db, user.id, None, "help", destination)
        db.commit()
        return


def mvalue(message, field):
    return open_seal(getattr(message, field), f"message:{message.id}:{field}")


def message_record(owner_id, identity_id, conversation_id, sender, subject, body, **kwargs):
    mid = kwargs.pop("id", None) or uid()
    return Message(id=mid, user_id=owner_id, identity_id=identity_id, conversation_id=conversation_id,
                   sender=seal(sender, f"message:{mid}:sender"), subject=seal(subject, f"message:{mid}:subject"),
                   body_text=seal(body, f"message:{mid}:body_text"), **kwargs)


def set_delivery_state(db, delivery, state):
    delivery.state = state
    if delivery.kind == "reply":
        item = db.get(Message, delivery.message_id)
        if item:
            item.state = state


def new_delivery(db, user_id, message_id, kind, recipient):
    did = uid()
    delivery = Delivery(id=did, user_id=user_id, message_id=message_id, kind=kind,
                        recipient=seal(recipient, f"delivery:{did}:recipient"),
                        state="queued", created_at=now(), attempts=0, next_attempt_at=now())
    db.add(delivery)
    return delivery


def materialize(db, spool_id):
    row = db.scalar(select(MailSpool).where(MailSpool.id == spool_id).with_for_update())
    if not row:
        return False
    raw = base64.b64decode(open_seal(row.encrypted_mime, f"spool:{row.id}:mime"))
    envelope = json.loads(open_seal(row.encrypted_envelope, f"spool:{row.id}:envelope"))
    parsed = parse_mime(raw)
    receipts = db.scalars(select(MailReceipt).where(MailReceipt.spool_id == row.id)
                         .order_by(MailReceipt.user_id, MailReceipt.id)).all()
    for receipt in receipts:
        user = lock_user(db, receipt.user_id)
        identity = db.get(Identity, receipt.identity_id, populate_existing=True)
        if (not user or not identity or user.status != "active" or identity.state == "tombstoned"
                or db.get(Message, receipt.id)):
            continue
        reason = envelope.get("scan_reason") or parsed.reason or ("user_blocked" if blocked(db, identity.id, parsed.sender) else "")
        if parsed.files and envelope.get("files_checked") is not True:
            reason = "attachment_requires_scan"
        private_sender = parsed.sender.casefold() in {
            personal(user, "email").casefold(), personal(user, "forwarding").casefold()}
        sender_key = digest(parsed.sender.casefold())
        rule = db.scalar(select(SenderRule).where(
            SenderRule.identity_id == identity.id, SenderRule.sender_digest == sender_key))
        pending = identity.screen_senders and not rule and not reason
        if pending:
            receipt.envelope_from_aligned = False
        silent = bool(rule and rule.silent)
        conversation = None
        for ref in reversed(parsed.references):
            conversation = db.scalar(select(MailReference.conversation_id).where(
                MailReference.identity_id == identity.id, MailReference.sender_digest == sender_key,
                MailReference.wire_digest == digest(ref)).limit(1))
            if conversation:
                break
        conversation = conversation or uid()
        item = message_record(user.id, identity.id, conversation, parsed.sender, parsed.subject, parsed.body,
                              id=receipt.id, direction="in", state="quarantine" if reason else "request" if pending else "inbox",
                              read=False, safe_reply=parsed.can_reply and not reason and not private_sender
                              and not internal_contact(parsed.sender),
                              created_at=receipt.created_at, expires_at=receipt.expires_at)
        if not reason and not pending and not silent and identity.state == "active" and not identity.muted:
            # The owner lock orders deliveries, including workers processing older SMTP spools.
            user.inbox_sequence += 1
            item.inbox_sequence = user.inbox_sequence
        db.add(item)
        db.flush()
        if parsed.files and not reason:
            from .attachments import persist
            persist(db, item, parsed.files)
        if parsed.wire_id and parsed.sender and not reason and not pending:
            db.add(MailReference(id=uid(), identity_id=identity.id, sender_digest=sender_key,
                                 wire_digest=digest(parsed.wire_id), conversation_id=conversation, created_at=now()))
        destination = personal(user, "forwarding")
        if (identity.state == "active" and identity.forwarding_enabled and parsed.forward and not reason and not pending and not silent
                and destination and not private_sender and not internal_contact(destination)
                and not internal_contact(parsed.sender) and not outbound_paused()):
            new_delivery(db, user.id, item.id, "forward", destination)
    db.delete(row)
    db.commit()
    return True


def _reply_result(db, request):
    delivery = db.get(Delivery, request.delivery_id)
    message = db.get(Message, request.message_id)
    if not delivery or not message:
        fail(410, "reply_expired", "Сведения об ответе удалены.")
    return {"message_id": message.id, "delivery_id": delivery.id, "state": delivery.state,
            "alias_address": mvalue(message, "sender"),
            "recipient": open_seal(delivery.recipient, f"delivery:{delivery.id}:recipient")}


def queue_reply(db, user_id, message_id, body, key, confirm_private=False):
    body = body.strip().replace("\r\n", "\n")
    if not body or len(body.encode("utf-8")) > 64 * 1024:
        fail(422, "invalid_body", "Введите текст ответа до 64 КиБ.")
    if not key or len(key) > 160:
        fail(422, "invalid_key", "Нужен ключ повторной отправки.")
    owner = lock_user(db, user_id)
    if not owner or owner.status != "active" or not owner.verified_at or owner.outbound_suspended:
        fail(403, "account_unavailable", "Отправка для аккаунта недоступна.")
    hash_key = digest(key)
    fingerprint = digest(json.dumps([message_id, body, bool(confirm_private)], ensure_ascii=False))
    previous = db.scalar(select(MailReplyRequest).where(
        MailReplyRequest.user_id == user_id, MailReplyRequest.key_digest == hash_key))
    if previous:
        if previous.fingerprint != fingerprint:
            fail(409, "key_conflict", "Этот ключ уже использован для другого ответа.")
        return _reply_result(db, previous)
    source = db.scalar(select(Message).where(Message.id == message_id, Message.user_id == user_id))
    if not source or source.expires_at <= now():
        fail(404, "not_found", "Письмо не найдено.")
    identity = db.get(Identity, source.identity_id)
    recipient = canonical_address(mvalue(source, "sender"))
    if (outbound_paused() or source.direction != "in" or source.state != "inbox" or not source.safe_reply
            or not identity or identity.state != "active" or not recipient or internal_contact(recipient)
            or blocked(db, identity.id, recipient)):
        fail(409, "reply_unavailable", "Ответ на это письмо сейчас недоступен.")
    personal_addresses = [personal(owner, k).casefold() for k in ("email", "forwarding")]
    if any(v and v in body.casefold() for v in personal_addresses) and not confirm_private:
        fail(409, "private_contact", "В тексте указан ваш личный адрес. Подтвердите отправку.")
    stamp = now()
    plan = current_plan(db, user_id)
    start, end = quota_period(db, user_id, at=stamp)
    midnight = stamp - stamp % DAY
    for since, until, limit in ((start, end, plan.replies), (midnight, stamp + 1, plan.replies_per_day),
                                (stamp - 3600, stamp + 1, plan.replies_per_hour)):
        count = db.scalar(select(func.count()).select_from(MailReplyRequest).where(
            MailReplyRequest.user_id == user_id, MailReplyRequest.created_at >= since,
            MailReplyRequest.created_at < until))
        if count >= limit:
            fail(429, "reply_quota", "Достигнут лимит ответов тарифа.")
    subject = mvalue(source, "subject")
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"
    message = message_record(user_id, identity.id, source.conversation_id, identity.address, subject[:200], body,
                             direction="out", state="queued", read=True, safe_reply=False, created_at=stamp,
                             expires_at=stamp + plan.retention_days * DAY)
    db.add(message)
    db.flush()
    delivery = new_delivery(db, user_id, message.id, "reply", recipient)
    request = MailReplyRequest(id=uid(), user_id=user_id, key_digest=hash_key, fingerprint=fingerprint,
                               source_id=source.id, message_id=message.id, delivery_id=delivery.id, created_at=stamp)
    db.add(request)
    db.commit()
    return _reply_result(db, request)
