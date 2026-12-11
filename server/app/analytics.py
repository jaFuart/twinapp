"""Content-free counters for the local pilot. The command returns aggregates only."""
import json
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import exists, func, select, text

from .admin import GrantRole
from .billing import DAY, Grant, Order
from .core import ALIAS_DOMAIN, PRODUCTION, now
from .db import SessionLocal
from .mail_models import MailReceipt, MailReplyRequest
from .models import Delivery, Identity, User


def utc(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).isoformat()


def report(db, at):
    if PRODUCTION or not ALIAS_DOMAIN.endswith(".test"):
        raise ValueError("Для отчёта о стендовых метриках требуется тестовая зона .test")
    start = at - 30 * DAY
    cohort = select(User.id.label("id"), User.verified_at.label("verified")).where(
        User.verified_at > start, User.verified_at <= at, User.status == "active",
        ~exists(select(GrantRole.role).where(GrantRole.user_id == User.id)),
    ).cte("cohort")
    verified = dict(db.execute(select(cohort.c.id, cohort.c.verified)).all())
    first_alias = dict(db.execute(select(Identity.user_id, func.min(Identity.created_at))
        .join(cohort, cohort.c.id == Identity.user_id)
        .where(Identity.created_at >= cohort.c.verified, Identity.created_at <= at)
        .group_by(Identity.user_id)).all())
    days = defaultdict(set)
    observed_week4 = set()
    activated = set()
    replied = set()

    def activity(owner, stamp):
        days[owner].add(stamp // DAY)
        if 21 * DAY <= stamp - verified[owner] < 28 * DAY:
            observed_week4.add(owner)

    # A receipt is an admission at SMTP DATA, before an asynchronous inbox write.
    accepted = select(MailReceipt.user_id, MailReceipt.created_at).join(cohort, cohort.c.id == MailReceipt.user_id).where(
        MailReceipt.useful.is_(True), MailReceipt.created_at >= cohort.c.verified, MailReceipt.created_at <= at)
    for owner, stamp in db.execute(accepted.execution_options(yield_per=500)):
        activity(owner, stamp)
        if owner in first_alias and first_alias[owner] <= stamp < verified[owner] + 7 * DAY:
            activated.add(owner)

    submitted = select(MailReplyRequest.user_id, MailReplyRequest.created_at).join(
        cohort, cohort.c.id == MailReplyRequest.user_id).where(
        MailReplyRequest.created_at >= cohort.c.verified, MailReplyRequest.created_at <= at)
    for owner, stamp in db.execute(submitted.execution_options(yield_per=500)):
        replied.add(owner)
        activity(owner, stamp)

    accepted_replies = db.scalar(select(func.count(func.distinct(Delivery.user_id)))
        .join(cohort, cohort.c.id == Delivery.user_id)
        .where(Delivery.kind == "reply", Delivery.state == "accepted_by_provider",
               Delivery.created_at >= cohort.c.verified, Delivery.created_at <= at))
    # A signed payment notification must have created a matching entitlement grant.
    paid = dict(db.execute(select(Order.user_id, func.count()).join(cohort, cohort.c.id == Order.user_id)
        .join(Grant, Grant.order_id == Order.id)
        .where(Order.mode == "test", Grant.mode == "test", Grant.user_id == Order.user_id,
               Order.status == "paid", Order.paid_at >= cohort.c.verified, Order.paid_at <= at)
        .group_by(Order.user_id)).all())
    week1_complete = {owner for owner, when in verified.items() if when + 7*DAY <= at}
    week4_complete = {owner for owner, when in verified.items() if when + 28*DAY <= at}
    return {
        "schema_version": 1, "as_of_utc": utc(at), "cohort_after_utc": utc(start),
        "source": "local_test", "verified_accounts": len(verified), "accounts_with_alias": len(first_alias),
        "test_email_activation_7d": {"eligible_accounts": len(week1_complete),
            "activated_eligible_accounts": len(week1_complete & activated), "activated_so_far": len(activated)},
        "test_reply": {"accounts_submitting_at_least_once": len(replied),
                       "accounts_with_visible_smtp_acceptance": accepted_replies},
        "test_repeat_usage": {"accounts_active_on_two_utc_days": sum(len(values) >= 2 for values in days.values()),
            "week4_eligible_accounts": len(week4_complete),
            "week4_active_accounts": len(observed_week4 & week4_complete)},
        "test_payment": {"accounts_with_confirmed_period": len(paid),
                         "accounts_with_second_confirmed_period": sum(count >= 2 for count in paid.values())},
        "live_email_activation": None, "live_paid_conversion": None, "live_renewal": None,
        "live_phone_activation": None, "unit_cost": None,
    }


def main():
    with SessionLocal() as db:
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        print(json.dumps(report(db, now()), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
