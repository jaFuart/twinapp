"""Account-bound exports, deletion cooling-off period, purge and restore replay."""

import argparse
import hmac
import io
import json
import os
import secrets
import zipfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Header
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text, delete, exists, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from .auth import current_user, revoke_extensions, stepped_user
from .billing import DAY, Order, lock_account, subscription
from .core import LOCAL_DIR, PRODUCTION, digest, fail, now, open_seal, seal, uid
from .db import Base, SessionLocal, get_db
from .mail_models import MailReceipt, MailReference, MailReplyRequest, MailSpool
from .models import Delivery, ExtensionAccess, ExtensionPairing, Identity, Message, Reminder, SenderRule, Tombstone, User
from .phone_lab import export_lab_rows, local_enabled
from .sharing import revoke_owner_shares, sweep_shares
from . import android_login
from .models import Device, MobileLogin, ParkingCard, ParkingGrant, ParkingSignal
from .mobile_notifications import live_device

router = APIRouter(tags=["Данные аккаунта"])
CANCEL_WINDOW = 7 * DAY
DOWNLOAD_LIFETIME = 15 * 60


class Export(Base):
    __tablename__ = "account_exports"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    created_at: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[int] = mapped_column(BigInteger, index=True)
    token_digest: Mapped[str | None] = mapped_column(String(64))
    token_expires_at: Mapped[int] = mapped_column(BigInteger)


class ExportItem(Base):
    __tablename__ = "account_export_parts"
    export_id: Mapped[str] = mapped_column(ForeignKey("account_exports.id", ondelete="CASCADE"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)


def pick(row, fields: str):
    return {name: getattr(row, name) for name in fields.split()}


def export_rows(db: Session, user: User, at: int):
    email = open_seal(user.email, f"user:{user.id}:email")
    destination = open_seal(user.forwarding, f"user:{user.id}:forwarding") if user.forwarding else None
    yield "profile", {**pick(user, "id status created_at verified_at aliases_issued consent_version"),
                      "email": email, "forwarding": destination, "subscription": subscription(db, user.id)}
    card = db.get(ParkingCard, user.id)
    if card:
        yield "parking", pick(card, "live version")
    for row in db.scalars(select(Identity).where(Identity.user_id == user.id).order_by(Identity.id)):
        data = pick(row, "id label site_host extension_site login_origin note address state muted forwarding_enabled starred folder category screen_senders created_at")
        if row.state == "tombstoned":
            data["note"] = ""
        yield "identities", data
    from .workspace import rule_view, schedule_view
    for schedule in db.scalars(select(Reminder).where(Reminder.user_id == user.id)):
        yield "subscriptions", schedule_view(schedule)
    for rule in db.scalars(select(SenderRule).join(Identity).where(Identity.user_id == user.id)):
        yield "senders", {**rule_view(rule), "identity_id": rule.identity_id}
    if local_enabled():
        yield from export_lab_rows(db, user.id)
    for row in db.scalars(select(Message).where(Message.user_id == user.id,
            Message.expires_at > at, Message.state != "quarantine").order_by(Message.id)
            .execution_options(yield_per=25)):
        data = pick(row, "id identity_id conversation_id direction state read created_at expires_at")
        for field in ("sender", "subject", "body_text"):
            data[field] = open_seal(getattr(row, field), f"message:{row.id}:{field}")
        yield "messages", data
    for row in db.scalars(select(Delivery).where(Delivery.user_id == user.id).order_by(Delivery.id)):
        yield "deliveries", pick(row, "id message_id kind state created_at attempts")
    for row in db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.invoice)):
        yield "orders", pick(row, "id invoice plan_version_id amount_minor currency mode status created_at paid_at refund_requested_at")


def export_metadata(row: Export):
    return {"id": row.id, "status": "ready", "created_at": row.created_at, "expires_at": row.expires_at}


@router.post("/me/exports", status_code=201)
def create_export(user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    user = lock_account(db, user.id)
    if user.status != "active":
        fail(409, "ACCOUNT_SUSPENDED", "Экспорт доступен для активного аккаунта")
    at = now()
    row = db.scalar(select(Export).where(Export.user_id == user.id))
    if row and row.expires_at <= at:
        db.delete(row)
        db.flush()
        row = None
    token = secrets.token_urlsafe(32)
    until = at + DOWNLOAD_LIFETIME
    if row is None:
        row = Export(user_id=user.id, created_at=at, expires_at=at + DAY, token_expires_at=until)
        db.add(row)
        db.flush()
        for n, (kind, data) in enumerate(export_rows(db, user, at)):
            payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            db.add(ExportItem(export_id=row.id, seq=n, kind=kind, content=seal(payload, f"export:{row.id}:{n}")))
            if n % 32 == 31:
                db.flush()
    row.token_digest = digest("export:" + token)
    row.token_expires_at = min(until, row.expires_at)
    db.commit()
    return {**export_metadata(row), "download_token": token, "token_expires_at": row.token_expires_at}


def owned_export(db: Session, user_id: str, export_id: str) -> Export:
    row = db.scalar(select(Export).where(Export.id == export_id, Export.user_id == user_id,
                                         Export.expires_at > now()))
    if not row:
        fail(404, "NOT_FOUND", "Экспорт не найден или срок хранения истёк")
    return row


@router.get("/me/exports/{export_id}")
def get_export(export_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return export_metadata(owned_export(db, user.id, export_id))


class ZipOutput:
    """Unseekable ZIP output with at most one compressed row in memory."""
    def __init__(self):
        self.buffer = io.BytesIO()

    def write(self, data):
        return self.buffer.write(data)

    def flush(self):
        pass

    def take(self):
        data = self.buffer.getvalue()
        self.buffer = io.BytesIO()
        return data


def stream_zip(db: Session, row: Export):
    output = ZipOutput()
    with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        kinds = ["profile", "identities", "messages", "deliveries", "orders", "subscriptions", "senders"]
        if local_enabled():
            kinds.extend(("lab_phone_lines", "lab_phone_events"))
        for kind in kinds:
            with archive.open(kind + ".ndjson", "w") as member:
                parts = db.scalars(select(ExportItem).where(ExportItem.export_id == row.id,
                    ExportItem.kind == kind).order_by(ExportItem.seq).execution_options(yield_per=25))
                for part in parts:
                    value = open_seal(part.content, f"export:{row.id}:{part.seq}")
                    member.write(value.encode() + b"\n")
                    chunk = output.take()
                    if chunk:
                        yield chunk
            yield output.take()
    yield output.take()


@router.get("/me/exports/{export_id}/download")
def download_export(export_id: str, user: User = Depends(current_user), db: Session = Depends(get_db),
                    token: str = Header(alias="X-Download-Token", max_length=128)):
    row = owned_export(db, user.id, export_id)
    count = db.execute(update(Export).where(Export.id == row.id, Export.user_id == user.id,
        Export.token_digest == digest("export:" + token), Export.token_expires_at > now(),
        Export.expires_at > now()).values(token_digest=None)).rowcount
    if count != 1:
        fail(403, "TOKEN_INVALID", "Ссылка истекла или уже использована")
    db.commit()
    return StreamingResponse(stream_zip(db, row), media_type="application/zip", headers={
        "Content-Disposition": 'attachment; filename="twin-export.zip"', "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff"})


class DeleteAccount(BaseModel):
    confirmed: Literal[True]


def pause_parking(db, owner_id):
    db.execute(update(ParkingCard).where(ParkingCard.user_id == owner_id, ParkingCard.live.is_(True))
               .values(live=False, version=ParkingCard.version + 1))
    db.execute(delete(ParkingSignal).where(ParkingSignal.user_id == owner_id))
    db.execute(delete(ParkingGrant).where(ParkingGrant.device_id.in_(select(Device.id).where(Device.user_id == owner_id))))


@router.post("/me/deletion")
def request_deletion(payload: DeleteAccount, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    owner = lock_account(db, user.id)
    if owner.status not in {"active", "deletion_pending"}:
        fail(409, "ACCOUNT_SUSPENDED", "Состояние аккаунта не допускает эту операцию")
    if owner.status == "active":
        owner.status = "deletion_pending"
        owner.deletion_requested_at = now()
        revoke_extensions(db, owner.id)
        android_login.revoke(db, owner.id)
        revoke_owner_shares(db, owner.id)
        pause_parking(db, owner.id)
        write_ledger(owner.id, "pending", owner.deletion_requested_at)
        db.execute(delete(Export).where(Export.user_id == owner.id))
        db.execute(update(Delivery).where(Delivery.user_id == owner.id,
            Delivery.state.in_(["queued", "deferred"])).values(state="cancelled"))
        db.commit()
    return {"status": "deletion_pending", "purge_after": owner.deletion_requested_at + CANCEL_WINDOW}


@router.delete("/me/deletion")
def cancel_deletion(user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    owner = lock_account(db, user.id)
    if owner.status == "deletion_pending":
        if owner.deletion_requested_at + CANCEL_WINDOW <= now():
            fail(409, "WINDOW_EXPIRED", "Окно отмены удаления истекло")
        owner.status = "active"
        owner.deletion_requested_at = None
        write_ledger(owner.id, "cancelled", now())
        db.commit()
    return {"status": owner.status}


def ledger_dir() -> Path:
    configured = os.getenv("UKRYTIE_DELETION_LEDGER")
    if not configured and PRODUCTION:
        raise RuntimeError("Укажите отдельный том UKRYTIE_DELETION_LEDGER")
    path = Path(configured) if configured else LOCAL_DIR / "deletion-ledger"
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    return path


def ledger_mac(payload):
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return digest("deletion-ledger-v1:" + encoded)


def write_ledger(user_id: str, state: str, at: int, retired: list[str] | None = None):
    folder = ledger_dir()
    path = folder / (user_id + ".json")
    payload = {"schema": 1, "id": user_id, "state": state, "retired": retired or [], "at": at}
    payload["mac"] = ledger_mac(payload)
    temporary = path.with_suffix("." + uid())
    with temporary.open("x", encoding="utf-8") as file:
        json.dump(payload, file, separators=(",", ":"))
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)
    if os.name == "posix":
        fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def purge_owner(db: Session, user_id: str, retired: list[str]):
    for value in retired:
        if not db.get(Tombstone, value):
            db.add(Tombstone(digest=value))
    owned = select(Identity.id).where(Identity.user_id == user_id)
    db.execute(delete(MailReference).where(MailReference.identity_id.in_(owned)))
    spools = set(db.scalars(select(MailReceipt.spool_id).where(MailReceipt.user_id == user_id)))
    db.execute(delete(MailReceipt).where(MailReceipt.user_id == user_id))
    db.execute(delete(MailReplyRequest).where(MailReplyRequest.user_id == user_id))
    for spool in spools:
        db.execute(delete(MailSpool).where(MailSpool.id == spool,
            ~exists(select(MailReceipt.id).where(MailReceipt.spool_id == spool))))
    db.execute(delete(User).where(User.id == user_id))


def sweep():
    at = now()
    with SessionLocal.begin() as db:
        db.execute(delete(User).where(User.consent_version == "pending-invite", User.verified_at.is_(None),
                                      User.created_at < at - 3600))
        db.execute(delete(ExtensionPairing).where(ExtensionPairing.expires_at <= at))
        sweep_shares(db, at)
        db.execute(delete(ParkingSignal).where(ParkingSignal.expires_at <= at))
        db.execute(delete(MobileLogin).where(MobileLogin.expires_at <= at))
        db.execute(delete(ParkingGrant).where((ParkingGrant.expires_at <= at) | (
            ParkingGrant.expires_at.is_(None) &
            ParkingGrant.device_id.not_in(select(Device.id).where(*live_device(at))))))
        db.execute(delete(ExtensionAccess).where(ExtensionAccess.expires_at <= at))
        db.execute(delete(Export).where(Export.expires_at <= at))
        expired = select(Message.id).where(Message.expires_at <= at)
        db.execute(update(Delivery).where(Delivery.message_id.in_(expired),
            Delivery.state.in_(["queued", "deferred"])).values(state="retention_expired"))
        db.execute(update(Delivery).where(Delivery.message_id.in_(expired)).values(message_id=None))
        db.execute(delete(Message).where(Message.expires_at <= at))
        db.execute(update(Delivery).where(Delivery.created_at <= at - DAY,
            Delivery.state.not_in(["queued", "deferred", "submitting"]),
            Delivery.body_text.is_not(None)).values(subject=None, body_text=None))
        db.execute(delete(Delivery).where(Delivery.created_at <= at - 30 * DAY,
            Delivery.state.not_in(["queued", "deferred", "submitting"])))
        db.execute(delete(MailReference).where(MailReference.created_at <= at - 30 * DAY))
        db.execute(delete(MailReplyRequest).where(MailReplyRequest.created_at <= at - 30 * DAY))
        db.execute(delete(MailReceipt).where(MailReceipt.created_at <= at - 30 * DAY,
            ~exists(select(MailSpool.id).where(MailSpool.id == MailReceipt.spool_id))))
        due = list(db.scalars(select(User.id).where(User.status == "deletion_pending",
            User.deletion_requested_at <= at - CANCEL_WINDOW).limit(100)))
    for user_id in due:
        with SessionLocal.begin() as db:
            owner = db.scalar(select(User).where(User.id == user_id).with_for_update())
            if not owner or owner.status != "deletion_pending" or owner.deletion_requested_at > at - CANCEL_WINDOW:
                continue
            addresses = db.scalars(select(Identity.address).where(Identity.user_id == user_id, Identity.address.is_not(None)))
            retired = [digest(address) for address in addresses]
            write_ledger(user_id, "purged", at, retired)
            purge_owner(db, user_id, retired)


def replay_deletions():
    count = 0
    for path in ledger_dir().glob("*.json"):
        entry = json.loads(path.read_text(encoding="utf-8"))
        mac = entry.pop("mac", "")
        if (entry["schema"] != 1 or path.stem != entry["id"] or
                not hmac.compare_digest(mac, ledger_mac(entry))):
            raise RuntimeError("Нарушена целостность журнала удаления")
        with SessionLocal.begin() as db:
            user = db.get(User, entry["id"])
            if entry["state"] == "purged":
                purge_owner(db, entry["id"], entry["retired"])
            elif entry["state"] == "pending":
                if user:
                    user.status = "deletion_pending"
                    user.deletion_requested_at = entry["at"]
                    revoke_extensions(db, user.id)
                    android_login.revoke(db, user.id)
                    revoke_owner_shares(db, user.id)
                    pause_parking(db, user.id)
                    db.execute(delete(Export).where(Export.user_id == user.id))
                    db.execute(update(Delivery).where(Delivery.user_id == user.id,
                        Delivery.state.in_(["queued", "deferred"])).values(state="cancelled"))
            elif entry["state"] == "cancelled":
                if user and user.status == "deletion_pending":
                    user.status = "active"
                    user.deletion_requested_at = None
            else:
                raise RuntimeError("Неизвестный тип записи журнала удаления")
        count += 1
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Сроки хранения и восстановление удалений Твина")
    parser.add_argument("command", choices=["sweep", "replay-deletions"])
    args = parser.parse_args()
    if args.command == "sweep":
        sweep()
    else:
        print(f"Применено записей удаления: {replay_deletions()}")
