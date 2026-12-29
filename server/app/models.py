from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint, false, text
from sqlalchemy.orm import Mapped, mapped_column

from .core import now, uid
from .db import Base


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(Text)
    email_digest: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    vault_key_id: Mapped[str | None] = mapped_column(String(43))
    private_vault: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    private_login_used: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[int] = mapped_column(default=now)
    verified_at: Mapped[int | None]
    forwarding: Mapped[str | None] = mapped_column(Text)
    aliases_issued: Mapped[int] = mapped_column(default=0)
    inbox_sequence: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    status: Mapped[str] = mapped_column(String(24), default="active")
    outbound_suspended: Mapped[bool] = mapped_column(default=False, server_default=false())
    deletion_requested_at: Mapped[int | None]
    consent_version: Mapped[str] = mapped_column(String(48), default="pilot-v1")
    totp: Mapped[str | None] = mapped_column(Text)
    totp_last_step: Mapped[int] = mapped_column(default=-1)


class Device(Base):
    __tablename__ = "sessions"
    __table_args__ = (
        Index("ux_sessions_notification_token", "notification_digest", unique=True,
              sqlite_where=text("notification_digest IS NOT NULL"), postgresql_where=text("notification_digest IS NOT NULL")),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    notification_digest: Mapped[str | None] = mapped_column(String(64))
    notification_floor: Mapped[int | None] = mapped_column(BigInteger)
    device_name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[int] = mapped_column(default=now)
    last_seen_at: Mapped[int] = mapped_column(default=now)
    step_up_at: Mapped[int] = mapped_column(default=0)
    autofill_login_at: Mapped[int | None] = mapped_column()


class MobileLogin(Base):
    """Public verification key for explicitly remembered Android devices."""
    __tablename__ = "mobile_logins"
    device_id: Mapped[str] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True)
    credential_id: Mapped[str] = mapped_column(String(43), unique=True)
    public_key: Mapped[str] = mapped_column(String(180))
    expires_at: Mapped[int] = mapped_column(index=True)
    pending_digest: Mapped[str | None] = mapped_column(String(64))
    pending_until: Mapped[int | None] = mapped_column()


class ParkingCard(Base):
    __tablename__ = "parking_cards"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    code_digest: Mapped[str] = mapped_column(String(64), unique=True)
    code: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(default=1)
    live: Mapped[bool] = mapped_column(default=True)


class ParkingSignal(Base):
    __tablename__ = "parking_signals"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("parking_cards.user_id", ondelete="CASCADE"), index=True)
    guest_digest: Mapped[str] = mapped_column(String(64), unique=True)
    reason: Mapped[str] = mapped_column(String(12))
    answer: Mapped[int | None]
    closed: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[int] = mapped_column()
    expires_at: Mapped[int] = mapped_column(index=True)


class ParkingGrant(Base):
    """A device can outlive its login only for parking, until expiry or revocation."""
    __tablename__ = "parking_grants"
    device_id: Mapped[str] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[int | None] = mapped_column(index=True)
    push_digest: Mapped[str | None] = mapped_column(String(64), unique=True, index=True)
    push_token: Mapped[str | None] = mapped_column(Text)
    push_project: Mapped[str | None] = mapped_column(String(64))


class ParkingPush(Base):
    """One wake-up per registered device and signal. No message content is copied."""
    __tablename__ = "parking_push"
    device_id: Mapped[str] = mapped_column(ForeignKey("parking_grants.device_id", ondelete="CASCADE"), primary_key=True)
    signal_id: Mapped[str] = mapped_column(ForeignKey("parking_signals.id", ondelete="CASCADE"),
                                           primary_key=True, index=True)
    due_at: Mapped[int] = mapped_column(index=True)
    attempts: Mapped[int] = mapped_column(default=0)


class ParkingPushHealth(Base):
    __tablename__ = "parking_push_health"
    project: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_seen_at: Mapped[int] = mapped_column()


class Challenge(Base):
    __tablename__ = "challenges"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[int] = mapped_column(index=True)


class Recovery(Base):
    __tablename__ = "mfa_recovery"
    code_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class RateWindow(Base):
    __tablename__ = "rate_windows"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    hits: Mapped[int] = mapped_column(default=0)
    until: Mapped[int] = mapped_column(index=True)


class Identity(Base):
    __tablename__ = "identities"
    __table_args__ = (Index("ux_identity_extension_site", "user_id", "extension_site", unique=True),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(80))
    site_host: Mapped[str] = mapped_column(String(253), default="")
    extension_site: Mapped[str | None] = mapped_column(String(280))
    login_origin: Mapped[str | None] = mapped_column(String(280))
    note: Mapped[str] = mapped_column(String(500), default="")
    address: Mapped[str | None] = mapped_column(String(254), unique=True)
    state: Mapped[str] = mapped_column(String(24), default="active")
    muted: Mapped[bool] = mapped_column(Boolean, default=False)
    screen_senders: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    starred: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    folder: Mapped[str] = mapped_column(String(12), default="active", server_default="active")
    category: Mapped[str] = mapped_column(String(40), default="", server_default="")
    organizer_version: Mapped[int] = mapped_column(default=0, server_default="0")
    forwarding_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[int] = mapped_column(default=now)
    updated_at: Mapped[int] = mapped_column(default=now, onupdate=now)


class AndroidAutofillBinding(Base):
    __tablename__ = "android_autofill_bindings"
    identity_id: Mapped[str] = mapped_column(ForeignKey("identities.id", ondelete="CASCADE"), primary_key=True)
    package_name: Mapped[str] = mapped_column(String(255), primary_key=True)
    cert_sha256: Mapped[str] = mapped_column(String(64), primary_key=True)


class Tombstone(Base):
    __tablename__ = "alias_tombstones"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)


class ExtensionPairing(Base):
    __tablename__ = "extension_pairings"
    device_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    code_digest: Mapped[str] = mapped_column(String(64), unique=True)
    client_id: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[int] = mapped_column(index=True)


class ExtensionAccess(Base):
    __tablename__ = "extension_access"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    client_id: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[int] = mapped_column(default=now)
    last_used_at: Mapped[int] = mapped_column(default=now)
    expires_at: Mapped[int] = mapped_column(index=True)


class Issuance(Base):
    __tablename__ = "identity_requests"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    identity_id: Mapped[str] = mapped_column(ForeignKey("identities.id", ondelete="CASCADE"))


class Block(Base):
    __tablename__ = "sender_blocks"
    __table_args__ = (UniqueConstraint("identity_id", "sender_digest"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    identity_id: Mapped[str] = mapped_column(ForeignKey("identities.id", ondelete="CASCADE"), index=True)
    sender_digest: Mapped[str] = mapped_column(String(64))
    sender: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(default=now)


class SenderRule(Base):
    __tablename__ = "sender_rules"
    __table_args__ = (UniqueConstraint("identity_id", "sender_digest"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    identity_id: Mapped[str] = mapped_column(ForeignKey("identities.id", ondelete="CASCADE"), index=True)
    sender_digest: Mapped[str] = mapped_column(String(64))
    sender: Mapped[str] = mapped_column(Text)
    silent: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[int] = mapped_column(default=now)


class Reminder(Base):
    """Owner-entered subscription schedule, independent of Twin billing."""
    __tablename__ = "renewal_reminders"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    identity_id: Mapped[str | None] = mapped_column(ForeignKey("identities.id", ondelete="SET NULL"), index=True)
    version: Mapped[int] = mapped_column(default=1)
    details: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(default=now)


class Attachment(Base):
    __tablename__ = "mail_attachments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    message_id: Mapped[str] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(Text)
    mime: Mapped[str] = mapped_column(String(120))
    size: Mapped[int]
    content: Mapped[str] = mapped_column(Text, deferred=True)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ux_messages_inbox_sequence", "user_id", "inbox_sequence", unique=True,
              sqlite_where=text("inbox_sequence IS NOT NULL"), postgresql_where=text("inbox_sequence IS NOT NULL")),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    identity_id: Mapped[str] = mapped_column(ForeignKey("identities.id", ondelete="CASCADE"), index=True)
    conversation_id: Mapped[str] = mapped_column(String(36), index=True)
    sender: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    body_text: Mapped[str] = mapped_column(Text)
    direction: Mapped[str] = mapped_column(String(5), default="in")
    inbox_sequence: Mapped[int | None] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(String(32), default="inbox")
    safe_reply: Mapped[bool] = mapped_column(default=False)
    read: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[int] = mapped_column(default=now, index=True)
    expires_at: Mapped[int] = mapped_column(index=True)


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (Index("ux_delivery_return_hash", "return_hash", unique=True,
                            postgresql_where=text("return_hash IS NOT NULL"),
                            sqlite_where=text("return_hash IS NOT NULL")),)
    return_hash: Mapped[str | None] = mapped_column(String(64))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[str | None] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    recipient: Mapped[str] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(Text)
    body_text: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    created_at: Mapped[int] = mapped_column(default=now)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[int] = mapped_column(default=now)
