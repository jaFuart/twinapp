"""Durable mail inputs, quota reservations and message-reference indexes."""
from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class MailSpool(Base):
    __tablename__ = "mail_spool"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    encrypted_mime: Mapped[str] = mapped_column(Text)
    encrypted_envelope: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(Integer, index=True)


class MailReceipt(Base):
    """This reservation survives inbox deletion for the rest of the quota window."""
    __tablename__ = "mail_receipts"
    __table_args__ = (
        UniqueConstraint("spool_id", "identity_id"),
        Index("ix_mail_receipts_user_time", "user_id", "created_at"),
        Index("ix_mail_receipts_identity_time", "identity_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    spool_id: Mapped[str] = mapped_column(String(36), index=True)
    identity_id: Mapped[str] = mapped_column(String(36))
    user_id: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[int] = mapped_column(Integer)
    received_ns: Mapped[int | None] = mapped_column(BigInteger)
    envelope_from_aligned: Mapped[bool | None] = mapped_column(Boolean)
    expires_at: Mapped[int] = mapped_column(Integer)
    size: Mapped[int] = mapped_column(Integer)
    useful: Mapped[bool] = mapped_column(Boolean)


class MailReference(Base):
    __tablename__ = "mail_references"
    __table_args__ = (Index("ix_mail_ref_lookup", "identity_id", "sender_digest", "wire_digest"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    identity_id: Mapped[str] = mapped_column(String(36))
    sender_digest: Mapped[str] = mapped_column(String(80))
    wire_digest: Mapped[str] = mapped_column(String(80))
    conversation_id: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[int] = mapped_column(Integer)


class MailReplyRequest(Base):
    __tablename__ = "mail_reply_requests"
    __table_args__ = (UniqueConstraint("user_id", "key_digest"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    key_digest: Mapped[str] = mapped_column(String(80))
    fingerprint: Mapped[str] = mapped_column(String(80))
    source_id: Mapped[str] = mapped_column(String(36))
    message_id: Mapped[str] = mapped_column(String(36))
    delivery_id: Mapped[str] = mapped_column(String(36), unique=True)
    created_at: Mapped[int] = mapped_column(Integer)


class MailForwardMarker(Base):
    __tablename__ = "mail_forward_markers"
    wire_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    delivery_id: Mapped[str] = mapped_column(ForeignKey("deliveries.id", ondelete="CASCADE"), unique=True)


class MailHelpThrottle(Base):
    __tablename__ = "mail_help_throttles"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    last_sent_at: Mapped[int] = mapped_column(Integer)
