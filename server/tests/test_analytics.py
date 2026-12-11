import json

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.admin import GrantRole
from app.analytics import report
from app.billing import DAY, Grant, Order
from app.core import digest, uid
from app.db import Base
from app.mail_models import MailReceipt, MailReplyRequest
from app.models import Delivery, Identity, User


def test_cohort_boundaries_test_money_and_content_minimization():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    at = 1800000000
    with Session(engine, expire_on_commit=False) as db:
        def account(age):
            user = User(id=uid(), email="PRIVATE_EMAIL", email_digest=digest(uid()), password_hash="unused",
                        created_at=at-age*DAY, verified_at=at-age*DAY)
            db.add(user)
            db.flush()
            identity = Identity(user_id=user.id, address=uid()+"@test.test", label="PRIVATE_LABEL", created_at=user.verified_at)
            db.add(identity)
            db.flush()
            return user, identity

        mature, identity = account(29)
        recent, new_identity = account(2)
        later, late_identity = account(12)
        staff, staff_identity = account(28)
        old, old_identity = account(31)
        db.add(GrantRole(user_id=staff.id, role="support"))

        def received(user, alias, delay, useful=True):
            db.add(MailReceipt(id=uid(), user_id=user.id, identity_id=alias.id, spool_id=uid(),
                   created_at=user.verified_at+delay*DAY, expires_at=at+DAY, size=1, useful=useful))

        received(mature, identity, 0)
        received(mature, identity, 21)
        received(recent, new_identity, 1)
        received(later, late_identity, 3, useful=False)
        received(later, late_identity, 7)  # Exactly the right-open activation boundary.
        received(staff, staff_identity, 0)
        received(old, old_identity, 0)
        for _ in range(2):
            delivery = Delivery(id=uid(), user_id=mature.id, kind="reply", recipient="PRIVATE_RECIPIENT",
                                state="accepted_by_provider", created_at=mature.verified_at+DAY)
            db.add(delivery)
            db.add(MailReplyRequest(id=uid(), user_id=mature.id, key_digest=digest(uid()), fingerprint=digest(uid()),
                   source_id=uid(), message_id=uid(), delivery_id=delivery.id, created_at=mature.verified_at+DAY))
        for user, mode, state in ((mature,"test","paid"),(mature,"test","paid"),(later,"test","pending"),
                                  (recent,"live","paid"),(staff,"test","paid")):
            order = Order(id=uid(), user_id=user.id, open_slot=None, plan_version_id="plus-v1", amount_minor=29900,
                          currency="RUB", period_seconds=30*DAY, consent_version="manual-v1", merchant="test",
                          mode=mode, status=state, created_at=at-80, paid_at=at-40 if state=="paid" else None)
            db.add(order)
            db.flush()
            # SQLAlchemy applies a client-side default when None is passed to the constructor.
            order.open_slot = None
            db.add(Grant(order_id=order.id, user_id=user.id, mode=mode, valid_from=at, valid_until=at+30*DAY))
        db.commit()
        statements = []
        @event.listens_for(engine, "before_cursor_execute")
        def record_sql(conn, cursor, statement, params, context, many):
            statements.append(statement)

        summary = report(db, at)
        assert summary["verified_accounts"] == 3
        assert summary["accounts_with_alias"] == 3
        assert summary["test_email_activation_7d"] == {"eligible_accounts":2, "activated_eligible_accounts":1, "activated_so_far":2}
        assert summary["test_reply"] == {"accounts_submitting_at_least_once":1, "accounts_with_visible_smtp_acceptance":1}
        assert summary["test_repeat_usage"] == {"accounts_active_on_two_utc_days":1, "week4_eligible_accounts":1, "week4_active_accounts":1}
        assert summary["test_payment"] == {"accounts_with_confirmed_period":1, "accounts_with_second_confirmed_period":1}
        assert all(summary[key] is None for key in ("live_paid_conversion","live_email_activation","live_phone_activation","unit_cost"))
        output = json.dumps(summary)
        assert all(value not in output for value in (mature.id, recent.id, staff.id, "PRIVATE", "@"))
        sql = " ".join(statements).lower()
        assert not any(field in sql for field in ("users.email", "identities.address", "identities.label", "site_host",
            "messages.subject", "body_text", "deliveries.recipient", "mail_spool", "password_hash"))
        assert all(statement.lstrip().upper().startswith("WITH") for statement in statements)
    engine.dispose()
