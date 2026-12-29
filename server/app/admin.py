"""Restricted operator API. Grants are provisioned by a local system operator."""
import argparse
import hmac
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import Field
from sqlalchemy import ForeignKey, String, delete, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .auth import DUMMY_HASH, Input, Login, Step, lookup_user, peer, rate, verify_factor
from .billing import Order, lock_account
from .core import PUBLIC_URL, digest, fail, normalize_email, now, password_matches, uid
from .db import Base, SessionLocal, get_db
from . import android_login
from .models import Delivery, Device, User


router = APIRouter(prefix="/admin", tags=["Служебный доступ"])
COOKIE = "ukrytie_admin"


class GrantRole(Base):
    __tablename__ = "operator_roles"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16), primary_key=True)


class Audit(Base):
    __tablename__ = "operator_audit"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    target_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    action: Mapped[str] = mapped_column(String(48))
    reason: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[int] = mapped_column(default=now)


class OperatorLogin(Login):
    code: str = Field(min_length=1, max_length=64)


class AbuseAction(Input):
    user_id: str = Field(max_length=36)
    action: Literal["suspend_outbound", "suspend_all", "restore"]
    reason: Literal["spam_report", "abnormal_volume", "operator_review", "appeal_approved"]


def roles(db, user_id):
    return set(db.scalars(select(GrantRole.role).where(GrantRole.user_id == user_id)))


def admin_user(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get(COOKIE, "")
    device = db.scalar(select(Device).where(Device.token_digest == digest("admin-session:" + token)))
    if not token or not device or device.created_at + 8*3600 <= now() or device.last_seen_at + 1800 <= now():
        fail(401, "ADMIN_AUTH_REQUIRED", "Войдите в служебный кабинет")
    if request.method not in {"HEAD","GET","OPTIONS"} and not hmac.compare_digest(
            request.headers.get("X-CSRF-Token", "").encode(), digest("admin-csrf:" + token).encode()):
        fail(403, "CSRF", "Обновите служебную сессию")
    user = db.get(User, device.user_id)
    granted = roles(db, device.user_id)
    if not granted or not user or not user.totp or user.status != "active":
        fail(403, "FORBIDDEN", "Доступ отозван")
    if now() - device.last_seen_at >= 60:
        device.last_seen_at = now()
        db.commit()
    request.state.admin_device, request.state.roles = device, granted
    return user


def require(request, *granted):
    if not request.state.roles.intersection(granted):
        fail(403, "FORBIDDEN", "Для этой операции нужна другая служебная роль")


@router.post("/auth/login")
def login(body: OperatorLogin, request: Request, response: Response, db: Session = Depends(get_db)):
    rate(db, "operator-login", peer(request), 10, 900)
    user = lookup_user(db, normalize_email(body.email), lock=True)
    valid = password_matches(body.password, user.password_hash if user else DUMMY_HASH)
    if not valid or not user or not user.totp or not user.verified_at or user.status != "active" or not roles(db, user.id):
        fail(403, "FORBIDDEN", "Проверьте учётные данные и доступ")
    verify_factor(db, user, body.code)
    token = secrets.token_urlsafe(32)
    db.add(Device(user_id=user.id, token_digest=digest("admin-session:"+token), device_name="Служебная сессия", step_up_at=now()))
    db.add(Audit(actor_id=user.id, action="login"))
    db.commit()
    response.set_cookie(COOKIE, token, max_age=8*3600, secure=PUBLIC_URL.startswith("https://"),
                        samesite="strict", httponly=True, path="/api/v1/admin")
    return {"csrf_token": digest("admin-csrf:" + token), "roles": sorted(roles(db, user.id))}


@router.post("/auth/step-up")
def step_up(body: Step, request: Request, operator: User = Depends(admin_user), db: Session = Depends(get_db)):
    rate(db, "operator-step", operator.id, 8, 900)
    owner = lock_account(db, operator.id)
    if not password_matches(body.password, owner.password_hash):
        fail(403, "FORBIDDEN", "Проверьте учётные данные")
    verify_factor(db, owner, body.code)
    request.state.admin_device.step_up_at = now()
    db.commit()
    return {"valid_for_seconds": 600}


@router.post("/auth/logout")
def logout(request: Request, response: Response, operator: User = Depends(admin_user), db: Session = Depends(get_db)):
    db.delete(request.state.admin_device)
    db.commit()
    response.delete_cookie(COOKIE, path="/api/v1/admin")
    return {"revoked": True}


@router.get("/me")
def me(request: Request, operator: User = Depends(admin_user)):
    return {"roles": sorted(request.state.roles), "csrf_token": digest("admin-csrf:" + request.cookies[COOKIE])}


@router.get("/audit")
def audit(request: Request, limit: int = Query(30, ge=1, le=100),
          operator: User = Depends(admin_user), db: Session = Depends(get_db)):
    require(request, "abuse")
    rows = db.execute(select(Audit.id, Audit.actor_id, Audit.target_id, Audit.action, Audit.reason,
                              Audit.created_at).order_by(Audit.created_at.desc(), Audit.id.desc()).limit(limit))
    return {"items": [dict(row._mapping) for row in rows]}


@router.get("/health")
def health(request: Request, operator: User = Depends(admin_user), db: Session = Depends(get_db)):
    require(request, "support", "abuse")
    totals = db.execute(select(Delivery.state, func.count()).group_by(Delivery.state)).all()
    return {"deliveries": dict(totals), "time": now()}


@router.get("/deliveries")
def deliveries(request: Request, limit: int = Query(30, ge=1, le=100),
               operator: User = Depends(admin_user), db: Session = Depends(get_db)):
    require(request, "support", "abuse")
    rows = db.execute(select(Delivery.id, Delivery.user_id, Delivery.kind, Delivery.state,
       Delivery.created_at, Delivery.attempts).order_by(Delivery.created_at.desc(), Delivery.id.desc()).limit(limit))
    return {"items": [dict(row._mapping) for row in rows]}


@router.get("/billing/orders")
def orders(request: Request, limit: int = Query(30, ge=1, le=100),
           operator: User = Depends(admin_user), db: Session = Depends(get_db)):
    require(request, "billing")
    rows = db.execute(select(Order.id, Order.invoice, Order.amount_minor, Order.currency, Order.mode, Order.status,
        Order.created_at, Order.refund_requested_at).order_by(Order.invoice.desc()).limit(limit))
    return {"items": [dict(row._mapping) for row in rows]}


@router.post("/abuse-actions")
def abuse(body: AbuseAction, request: Request, operator: User = Depends(admin_user), db: Session = Depends(get_db)):
    require(request, "abuse")
    if request.state.admin_device.step_up_at + 600 <= now():
        fail(403, "STEP_UP_REQUIRED", "Подтвердите служебную сессию")
    if body.user_id == operator.id:
        fail(403, "FORBIDDEN", "Действие над собственным аккаунтом недоступно")
    owner = lock_account(db, body.user_id)
    if owner.status not in {"active", "abuse_suspended"}:
        fail(409, "STATE_CONFLICT", "Конфликт с текущим состоянием аккаунта")
    owner.status = "abuse_suspended" if body.action == "suspend_all" else "active"
    if body.action == "suspend_all":
        android_login.revoke(db, owner.id)
    owner.outbound_suspended = body.action != "restore"
    db.add(Audit(actor_id=operator.id, target_id=owner.id, action=body.action, reason=body.reason))
    db.commit()
    return {"user_id": owner.id, "status": owner.status, "outbound_suspended": owner.outbound_suspended}


def main():
    parser = argparse.ArgumentParser(description="Служебные роли. Используется оператором напрямую на сервере.")
    parser.add_argument("action", choices=["grant","revoke"])
    parser.add_argument("user_id")
    parser.add_argument("role", choices=["support","abuse","billing"])
    args = parser.parse_args()
    with SessionLocal.begin() as db:
        owner = lock_account(db, args.user_id)
        if args.action == "grant":
            if not owner.totp or not owner.verified_at:
                parser.error("Сначала подтвердите почту и включите TOTP в кабинете оператора")
            if not db.get(GrantRole, (owner.id, args.role)):
                db.add(GrantRole(user_id=owner.id, role=args.role))
        else:
            db.execute(delete(GrantRole).where(GrantRole.user_id == owner.id, GrantRole.role == args.role))
        db.add(Audit(target_id=owner.id, action=args.action + "_" + args.role, reason="system_operator"))


if __name__ == "__main__":
    main()
