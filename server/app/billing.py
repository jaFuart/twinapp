"""Versioned email plans and one-time Robokassa checkout for the local pilot."""

import hashlib
import hmac
import logging
import os
import re
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Literal
from urllib.parse import parse_qsl, urlencode

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import BigInteger, ForeignKey, Integer, String, UniqueConstraint, func, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column
from starlette.concurrency import run_in_threadpool

from .auth import current_user, stepped_user
from .core import fail, now, uid
from .db import Base, get_db
from .mail_models import MailReceipt, MailReplyRequest
from .models import Identity, User

router = APIRouter(tags=["Тарифы и заказы"])
logger = logging.getLogger("ukrytie.billing")
DAY = 86400
PERIOD = 30 * DAY


@dataclass(frozen=True)
class Plan:
    id: str
    name: str
    price_minor: int
    aliases: int
    incoming: int
    replies: int
    replies_per_day: int
    replies_per_hour: int
    retention_days: int
    storage_mib: int
    currency: str = "RUB"
    period_days: int = 30


FREE = Plan("free-v1", "Free", 0, 3, 500, 20, 3, 3, 7, 50)
PLUS = Plan("plus-v1", "Plus", 29900, 50, 5000, 200, 20, 20, 30, 250)


class Order(Base):
    __tablename__ = "billing_orders"
    __table_args__ = (UniqueConstraint("user_id", "open_slot"),)

    # Robokassa expects a positive numeric invoice in the store's namespace.
    invoice: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(36), unique=True, default=uid)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    plan_version_id: Mapped[str] = mapped_column(String(32))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    period_seconds: Mapped[int] = mapped_column(Integer)
    consent_version: Mapped[str] = mapped_column(String(32))
    merchant: Mapped[str] = mapped_column(String(64))
    mode: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(32), default="pending")
    open_slot: Mapped[int | None] = mapped_column(Integer, default=1)
    created_at: Mapped[int] = mapped_column(BigInteger, default=now)
    paid_at: Mapped[int | None] = mapped_column(BigInteger)
    refund_requested_at: Mapped[int | None] = mapped_column(BigInteger)


class CheckoutRequest(Base):
    __tablename__ = "checkout_requests"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    order_id: Mapped[str] = mapped_column(ForeignKey("billing_orders.id"))


class Grant(Base):
    __tablename__ = "email_entitlement_grants"
    order_id: Mapped[str] = mapped_column(ForeignKey("billing_orders.id"), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    mode: Mapped[str] = mapped_column(String(8))
    valid_from: Mapped[int] = mapped_column(BigInteger)
    valid_until: Mapped[int] = mapped_column(BigInteger)


@dataclass(frozen=True, repr=False)
class Provider:
    merchant: str
    password1: str
    password2: str
    mode: str = "test"


def provider() -> Provider | None:
    # Live acceptance, fiscalization and automated refunds require seller onboarding.
    if os.getenv("UKRYTIE_ENV", "development") == "production" or os.getenv("ROBOKASSA_MODE", "off") != "test":
        return None
    merchant = os.getenv("ROBOKASSA_MERCHANT", "")
    p1, p2 = (os.getenv(f"ROBOKASSA_TEST_PASSWORD{i}", "") for i in (1, 2))
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", merchant) or not p1 or not p2:
        return None
    return Provider(merchant, p1, p2)


def payment_mode() -> str:
    configured = provider()
    return configured.mode if configured else "unavailable"


def grant_mode() -> str:
    # Mail workers need no payment credentials to honor a confirmed local test period.
    if os.getenv("UKRYTIE_ENV", "development") == "production" or os.getenv("ROBOKASSA_MODE") == "live":
        return "unavailable"
    return "test"


def active_grant(db: Session, user_id: str, at: int) -> Grant | None:
    return db.scalar(select(Grant).where(
        Grant.user_id == user_id, Grant.mode == grant_mode(),
        Grant.valid_from <= at, Grant.valid_until > at,
    ))


def current_plan(db: Session, user_id: str, at: int | None = None) -> Plan:
    return PLUS if active_grant(db, user_id, now() if at is None else at) else FREE


def quota_period(db: Session, user_id: str, at: int | None = None) -> tuple[int, int]:
    at = now() if at is None else at
    grant = active_grant(db, user_id, at)
    if grant:
        return grant.valid_from, grant.valid_until
    user = db.get(User, user_id)
    if not user:
        fail(404, "NOT_FOUND", "Аккаунт не найден")
    latest = db.scalar(select(func.max(Grant.valid_until)).where(
        Grant.user_id == user_id, Grant.mode == grant_mode(), Grant.valid_until <= at,
    ))
    anchor = latest or user.verified_at or user.created_at
    start = anchor + max(0, (at - anchor) // PERIOD) * PERIOD
    return start, start + PERIOD


def lock_account(db: Session, user_id: str) -> User:
    if db.get_bind().dialect.name == "sqlite":
        db.execute(update(User).where(User.id == user_id).values(status=User.status))
    user = db.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))
    if not user:
        fail(404, "NOT_FOUND", "Аккаунт не найден")
    return user


def subscription(db: Session, user_id: str) -> dict:
    grant = active_grant(db, user_id, now())
    plan = PLUS if grant else FREE
    # The paid-through date includes contiguous prepaid periods.
    end = grant.valid_until if grant else None
    if grant:
        later = db.scalars(select(Grant).where(Grant.user_id == user_id,
            Grant.mode == grant_mode(), Grant.valid_from >= end).order_by(Grant.valid_from))
        for item in later:
            if item.valid_from != end:
                break
            end = item.valid_until
    return {"plan_id": plan.id, "name": plan.name, "status": "active" if grant else "free",
            "period_end": end, "auto_renew": False, "payment_mode": payment_mode()}


@router.get("/plans")
def plans():
    mode = payment_mode()
    return {"plans": [asdict(FREE), asdict(PLUS)], "payment_mode": mode,
            "checkout_available": mode != "unavailable", "renewal_mode": "manual"}


@router.get("/me/subscription")
def my_subscription(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return subscription(db, user.id)


@router.get("/me/entitlements")
def entitlements(user: User = Depends(current_user), db: Session = Depends(get_db)):
    at = now()
    start, end = quota_period(db, user.id, at)
    return {"plan": asdict(current_plan(db, user.id, at)), "window_start": start,
            "window_end": end, "auto_renew": False, "phone_available": False}


@router.get("/me/usage")
def usage(user: User = Depends(current_user), db: Session = Depends(get_db)):
    at = now()
    plan = current_plan(db, user.id, at)
    start, end = quota_period(db, user.id, at)
    incoming = db.scalar(select(func.count()).select_from(MailReceipt).where(
        MailReceipt.user_id == user.id, MailReceipt.useful.is_(True),
        MailReceipt.created_at >= start, MailReceipt.created_at < end))
    replies = db.scalar(select(func.count()).select_from(MailReplyRequest).where(
        MailReplyRequest.user_id == user.id, MailReplyRequest.created_at >= start,
        MailReplyRequest.created_at < end))
    retained = db.scalar(select(func.coalesce(func.sum(MailReceipt.size), 0)).where(
        MailReceipt.user_id == user.id, MailReceipt.expires_at > at))
    aliases = db.scalar(select(func.count()).select_from(Identity).where(
        Identity.user_id == user.id, Identity.address.is_not(None)))
    return {"window_start": start, "window_end": end, "incoming": incoming,
            "replies": replies, "retained_bytes": retained, "aliases": aliases,
            "aliases_issued": user.aliases_issued, "limits": asdict(plan)}


class Checkout(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_version_id: Literal["plus-v1"]
    renewal_mode: Literal["manual"]
    consent_version: Literal["manual-v1"]


def custom(order: Order) -> dict[str, str]:
    return {"Shp_currency": order.currency, "Shp_mode": order.mode, "Shp_order": order.id}


def signature(fields: list[str], extra: dict[str, str]) -> str:
    parts = fields + [f"{k}={extra[k]}" for k in sorted(extra)]
    return hashlib.sha256(":".join(parts).encode()).hexdigest()


def order_view(order: Order, cfg: Provider | None) -> dict:
    url = None
    if order.status == "pending" and cfg and order.merchant == cfg.merchant and order.mode == cfg.mode:
        amount = f"{order.amount_minor // 100}.{order.amount_minor % 100:02d}"
        extras = custom(order)
        params = {"MerchantLogin": cfg.merchant, "OutSum": amount, "InvId": str(order.invoice),
                  "Description": "Укрытие Plus, 30 дней", "Culture": "ru", "IsTest": "1",
                  "SignatureValue": signature([cfg.merchant, amount, str(order.invoice), cfg.password1], extras),
                  **extras}
        url = "https://auth.robokassa.ru/Merchant/Index.aspx?" + urlencode(params)
    return {"id": order.id, "invoice": order.invoice, "status": order.status,
            "plan_version_id": order.plan_version_id, "amount_minor": order.amount_minor,
            "currency": order.currency, "payment_mode": order.mode, "created_at": order.created_at,
            "paid_at": order.paid_at, "refund_requested_at": order.refund_requested_at,
            "checkout_url": url}


@router.post("/checkout", status_code=201)
def checkout(payload: Checkout, user: User = Depends(current_user), db: Session = Depends(get_db),
             key: str = Header(alias="Idempotency-Key", min_length=1, max_length=128)):
    cfg = provider()
    if not cfg:
        fail(503, "PROVIDER_UNAVAILABLE", "Оплата пока недоступна")
    owner = lock_account(db, user.id)
    if not owner.verified_at or owner.status != "active":
        fail(403, "EMAIL_NOT_VERIFIED", "Для покупки нужен подтверждённый активный аккаунт")
    fingerprint = hashlib.sha256(payload.model_dump_json().encode()).hexdigest()
    replay = db.get(CheckoutRequest, (owner.id, key))
    if replay:
        if replay.fingerprint != fingerprint:
            fail(409, "IDEMPOTENCY_CONFLICT", "Этому ключу уже соответствует другой заказ")
        return order_view(db.scalar(select(Order).where(Order.id == replay.order_id)), cfg)
    order = db.scalar(select(Order).where(Order.user_id == owner.id, Order.open_slot == 1))
    if order and (order.merchant != cfg.merchant or order.mode != cfg.mode):
        fail(409, "PAYMENT_PENDING", "Предыдущий заказ ожидает сверки")
    if not order:
        order = Order(user_id=owner.id, plan_version_id=PLUS.id, amount_minor=PLUS.price_minor,
                      currency=PLUS.currency, period_seconds=PERIOD, consent_version=payload.consent_version,
                      merchant=cfg.merchant, mode=cfg.mode)
        db.add(order)
        db.flush()
    db.add(CheckoutRequest(user_id=owner.id, key=key, fingerprint=fingerprint, order_id=order.id))
    db.commit()
    return order_view(order, cfg)


@router.get("/orders/{order_id}")
def get_order(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    order = db.scalar(select(Order).where(Order.user_id == user.id, Order.id == order_id))
    if not order:
        fail(404, "NOT_FOUND", "Заказ не найден")
    return order_view(order, provider())


@router.get("/me/orders")
def my_orders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.invoice.desc()).limit(30))
    return {"items": [order_view(row, provider()) for row in rows]}


def reject_payment(status, code, message):
    # Keep provider payloads, unverified invoice numbers and secrets out of logs.
    logger.warning("robokassa.result_rejected code=%s", code)
    fail(status, code, message)


def confirm_result(db: Session, merchant: str, form: dict[str, str]) -> str:
    cfg = provider()
    if not cfg or cfg.merchant != merchant:
        reject_payment(404, "NOT_FOUND", "Магазин не найден")
    invoice = form.get("InvId", "")
    amount = form.get("OutSum", "")
    received = form.get("SignatureValue", "")
    extras = {k: v for k, v in form.items() if k.lower().startswith("shp_")}
    if not re.fullmatch(r"[1-9][0-9]{0,9}", invoice) or not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,6})?", amount):
        reject_payment(400, "INVALID_PAYMENT", "Неверные параметры платежа")
    expected = signature([amount, invoice, cfg.password2], extras)
    if not re.fullmatch(r"[a-fA-F0-9]{64}", received) or not hmac.compare_digest(received.lower(), expected):
        reject_payment(403, "INVALID_SIGNATURE", "Подпись уведомления не подтверждена")
    initial = db.get(Order, int(invoice))
    if not initial:
        reject_payment(404, "NOT_FOUND", "Заказ не найден")
    # Checkout, pending deletion and callbacks serialize on the same owner.
    if initial.user_id:
        owner = lock_account(db, initial.user_id)
    else:
        owner = None
    order = db.scalar(select(Order).where(Order.invoice == int(invoice)).with_for_update()
                      .execution_options(populate_existing=True))
    if (extras != custom(order) or order.mode != cfg.mode or order.merchant != merchant
            or form.get("MerchantLogin", merchant) != merchant
            or Decimal(amount) * 100 != order.amount_minor or order.currency != "RUB"):
        reject_payment(409, "PAYMENT_MISMATCH", "Уведомление не соответствует заказу")
    if "IsTest" in form and form["IsTest"] != "1":
        reject_payment(409, "PAYMENT_MISMATCH", "Режим магазина не соответствует заказу")
    if order.status == "pending":
        at = now()
        order.paid_at = at
        order.open_slot = None
        if owner and owner.status == "active":
            last_end = db.scalar(select(func.max(Grant.valid_until)).where(
                Grant.user_id == owner.id, Grant.mode == cfg.mode))
            start = max(at, last_end or at)
            db.add(Grant(user_id=owner.id, order_id=order.id, mode=cfg.mode,
                         valid_from=start, valid_until=start + order.period_seconds))
            order.status = "paid"
        else:
            order.status = "payment_review"
        db.commit()
    return f"OK{invoice}"


@router.post("/webhooks/payments/robokassa/{merchant}", response_class=PlainTextResponse)
async def result_url(merchant: str, request: Request, db: Session = Depends(get_db)):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/x-www-form-urlencoded":
        fail(415, "INVALID_PAYMENT", "Требуется форма ResultURL")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 16384:
            fail(413, "INVALID_PAYMENT", "Уведомление превышает лимит")
        data.extend(chunk)
    try:
        pairs = parse_qsl(data.decode(), strict_parsing=True, keep_blank_values=True, max_num_fields=40)
    except (ValueError, UnicodeError):
        fail(400, "INVALID_PAYMENT", "Неверный формат уведомления")
    form = dict(pairs)
    if len(pairs) != len(form):
        fail(400, "INVALID_PAYMENT", "Обнаружен повтор параметра")
    return await run_in_threadpool(confirm_result, db, merchant, form)


@router.post("/orders/{order_id}/refund-request")
def request_refund(order_id: str, user: User = Depends(stepped_user), db: Session = Depends(get_db)):
    lock_account(db, user.id)
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id))
    if not order:
        fail(404, "NOT_FOUND", "Заказ не найден")
    if order.status != "paid":
        fail(409, "PAYMENT_PENDING", "Запрос доступен после подтверждения оплаты")
    if order.refund_requested_at is None:
        order.refund_requested_at = now()
        db.commit()
    return {"order_id": order.id, "refund_status": "requested", "requested_at": order.refund_requested_at}


@router.post("/me/subscription/cancel")
def cancel(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return subscription(db, user.id)
