from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = uuid_pk()
    display_name: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    data_origin: Mapped[str] = mapped_column(
        String(32), default="native", server_default=text("'native'"), nullable=False
    )
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    merged_into_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    access_review_status: Mapped[str] = mapped_column(
        String(32), default="not_required", server_default=text("'not_required'"), nullable=False
    )
    access_review_note: Mapped[str | None] = mapped_column(Text)
    access_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tilda_access_status: Mapped[str] = mapped_column(
        String(32), default="not_checked", server_default=text("'not_checked'"), nullable=False
    )


class UserEmail(Base):
    __tablename__ = "user_emails"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    email_original: Mapped[str] = mapped_column(String(320), nullable=False)
    email_normalized: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(32), default="legacy_unverified", nullable=False
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class UserPhone(Base):
    __tablename__ = "user_phones"
    __table_args__ = (
        UniqueConstraint("user_id", "phone_normalized", name="uq_user_phone"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    phone_original: Mapped[str] = mapped_column(String(64), nullable=False)
    phone_normalized: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MessengerAccount(Base):
    __tablename__ = "messenger_accounts"
    __table_args__ = (
        UniqueConstraint("platform", "platform_user_id", name="uq_messenger_identity"),
        Index(
            "uq_messenger_accounts_preferred",
            "user_id",
            unique=True,
            postgresql_where=text("is_preferred"),
            sqlite_where=text("is_preferred = 1"),
        ),
        Index(
            "uq_messenger_accounts_deliverable_platform",
            "user_id",
            "platform",
            unique=True,
            postgresql_where=text("is_deliverable"),
            sqlite_where=text("is_deliverable = 1"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    platform_user_id: Mapped[str | None] = mapped_column(String(128))
    username: Mapped[str | None] = mapped_column(String(255))
    first_name: Mapped[str | None] = mapped_column(String(255))
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    linked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    subscription_status: Mapped[str] = mapped_column(
        String(32), default="unknown", server_default=text("'unknown'"), nullable=False
    )
    subscription_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    main_scenario_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    is_deliverable: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    is_preferred: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MessengerLinkToken(Base):
    __tablename__ = "messenger_link_tokens"
    __table_args__ = (
        Index("ix_messenger_link_active", "user_id", "platform", "purpose", "expires_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    account_onboarding_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("account_onboardings.id", ondelete="CASCADE"), index=True
    )
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    purpose: Mapped[str] = mapped_column(String(64), nullable=False)
    intent_payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TelegramLoginAttempt(Base):
    __tablename__ = "telegram_login_attempts"

    id: Mapped[uuid.UUID] = uuid_pk()
    nonce_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    telegram_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    username: Mapped[str | None] = mapped_column(String(255))
    first_name: Mapped[str | None] = mapped_column(String(255))
    verification_code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AccountCredential(Base):
    __tablename__ = "account_credentials"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    password_ciphertext: Mapped[str | None] = mapped_column(Text)
    password_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    issued_via: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AccountSession(Base):
    __tablename__ = "account_sessions"
    __table_args__ = (
        Index("ix_account_sessions_active", "user_id", "expires_at", "revoked_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    browser_grant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("payment_browser_grants.id", ondelete="SET NULL"), unique=True
    )
    password_version: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PaymentBrowserGrant(Base):
    __tablename__ = "payment_browser_grants"
    __table_args__ = (
        Index("ix_payment_browser_grants_expires", "expires_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    payment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payments.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AccountOnboarding(Base):
    __tablename__ = "account_onboardings"
    __table_args__ = (
        Index("ix_account_onboardings_email_due", "email_status", "next_email_attempt_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    payment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("payments.id", ondelete="CASCADE"), unique=True
    )
    claim_bundle_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_mode: Mapped[str] = mapped_column(
        String(32), default="messenger_claim", server_default=text("'messenger_claim'"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(32), default="ready", server_default=text("'ready'"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    claimed_platform: Mapped[str | None] = mapped_column(String(32))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_status: Mapped[str] = mapped_column(
        String(32), default="pending", server_default=text("'pending'"), nullable=False
    )
    email_attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_email_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Product(TimestampMixin, Base):
    __tablename__ = "products"

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)


class ProductAlias(Base):
    __tablename__ = "product_aliases"
    __table_args__ = (
        UniqueConstraint("source", "raw_name_exact", name="uq_product_alias_source_name"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_name_exact: Mapped[str] = mapped_column(Text, nullable=False)
    active_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Resource(TimestampMixin, Base):
    __tablename__ = "resources"

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)


class ProductAccessRule(Base):
    __tablename__ = "product_access_rules"
    __table_args__ = (
        UniqueConstraint(
            "product_id", "resource_id", "effective_from", name="uq_product_access_rule"
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), index=True
    )
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PricingVersion(TimestampMixin, Base):
    __tablename__ = "pricing_versions"

    id: Mapped[uuid.UUID] = uuid_pk()
    version_number: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    activated_by: Mapped[str | None] = mapped_column(String(255))
    note: Mapped[str | None] = mapped_column(Text)


class PriceEntry(Base):
    __tablename__ = "price_entries"
    __table_args__ = (
        UniqueConstraint("version_id", "code", name="uq_price_entry_version_code"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("pricing_versions.id", ondelete="CASCADE"), index=True
    )
    code: Mapped[str] = mapped_column(String(120), nullable=False)
    section: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    product_code: Mapped[str | None] = mapped_column(String(80))
    stage_code: Mapped[str | None] = mapped_column(String(40))
    resource_codes: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    item_count: Mapped[int | None] = mapped_column(Integer)
    regular_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    compare_at_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    sale_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="RUB", nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ImportBatch(Base):
    __tablename__ = "import_batches"

    id: Mapped[uuid.UUID] = uuid_pk()
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="running", nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[dict | None] = mapped_column(JSON)


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("source", "external_order_id", name="uq_payment_source_order"),
        UniqueConstraint("source", "external_payment_id", name="uq_payment_source_payment"),
        Index("ix_payments_user_paid_at", "user_id", "paid_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"), index=True
    )
    pricing_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("pricing_versions.id", ondelete="SET NULL"), index=True
    )
    price_entry_code: Mapped[str | None] = mapped_column(String(120))
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="SET NULL")
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    external_order_id: Mapped[str | None] = mapped_column(String(255))
    external_payment_id: Mapped[str | None] = mapped_column(String(255))
    external_request_id: Mapped[str | None] = mapped_column(String(255))
    email_at_purchase: Mapped[str | None] = mapped_column(String(320))
    product_name_raw: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    amount_is_estimated: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    currency: Mapped[str] = mapped_column(String(3), default="RUB", nullable=False)
    payment_status: Mapped[str] = mapped_column(String(32), nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(32), default="not_required", server_default=text("'not_required'"), nullable=False
    )
    payment_system: Mapped[str | None] = mapped_column(String(64))
    source_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at_is_estimated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    external_form_id: Mapped[str | None] = mapped_column(String(255))
    form_name_raw: Mapped[str | None] = mapped_column(String(255))
    referer_raw: Mapped[str | None] = mapped_column(Text)
    landing_url: Mapped[str | None] = mapped_column(Text)
    raw_payload: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class OwnerPaymentNotification(Base):
    __tablename__ = "owner_payment_notifications"
    __table_args__ = (
        UniqueConstraint("payment_id", "event_kind", name="uq_owner_payment_notification_event"),
        Index("ix_owner_payment_notifications_due", "status", "next_attempt_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    payment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("payments.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    message_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_message_id: Mapped[str | None] = mapped_column(String(128))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RecurringSubscription(TimestampMixin, Base):
    __tablename__ = "recurring_subscriptions"
    __table_args__ = (
        Index("ix_recurring_subscriptions_user_status", "user_id", "status"),
        Index("ix_recurring_subscriptions_due", "status", "next_charge_at"),
        Index("ix_recurring_subscriptions_email", "email_normalized"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    product_code: Mapped[str] = mapped_column(String(80), nullable=False)
    price_entry_code: Mapped[str] = mapped_column(String(120), nullable=False)
    pricing_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("pricing_versions.id", ondelete="SET NULL"), index=True
    )
    email_normalized: Mapped[str] = mapped_column(String(320), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="RUB", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    parent_invoice_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    pending_invoice_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    successful_payments: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_charge_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    charge_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_status_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_check_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancellation_source: Mapped[str | None] = mapped_column(String(64))
    last_error: Mapped[str | None] = mapped_column(Text)
    failure_notification_status: Mapped[str | None] = mapped_column(String(32))
    failure_notification_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_notification_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    terms_accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    terms_ip: Mapped[str | None] = mapped_column(String(64))
    terms_user_agent: Mapped[str | None] = mapped_column(String(500))


class UserAccess(Base):
    __tablename__ = "user_accesses"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "resource_id", "source_payment_id", name="uq_access_payment_resource"
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), index=True
    )
    source_payment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("payments.id", ondelete="SET NULL")
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AttributionEvent(Base):
    __tablename__ = "attribution_events"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="SET NULL")
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_raw: Mapped[str | None] = mapped_column(Text)
    utm_source: Mapped[str | None] = mapped_column(String(255))
    utm_medium: Mapped[str | None] = mapped_column(String(255))
    utm_campaign: Mapped[str | None] = mapped_column(String(255))
    utm_content: Mapped[str | None] = mapped_column(String(255))
    utm_term: Mapped[str | None] = mapped_column(String(255))
    ref_code: Mapped[str | None] = mapped_column(String(255))
    landing_url: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TelegramTrackingLink(Base):
    """Read model for the Telegram service link catalog in the shared database."""

    __tablename__ = "tg_tracking_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, default=lambda: uuid.uuid4().hex)
    target_sequence_code: Mapped[str] = mapped_column(String(100), default="prepurchase_masterclass", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    route_kind: Mapped[str] = mapped_column(String(32), default="root", nullable=False)
    target_step_key: Mapped[str | None] = mapped_column(String(120))
    created_by: Mapped[str | None] = mapped_column(String(320))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    platform: Mapped[str] = mapped_column(String(80), nullable=False)
    placement: Mapped[str] = mapped_column(String(255), nullable=False)
    campaign: Mapped[str | None] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    target_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TelegramTrackingLinkAlias(Base):
    """Existing bot alias table, shared with the channel constructor."""
    __tablename__ = "tg_tracking_link_aliases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tracking_link_id: Mapped[str] = mapped_column(ForeignKey("tg_tracking_links.id", ondelete="CASCADE"))
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    alias_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    telegram_invite_url: Mapped[str | None] = mapped_column(Text)
    telegram_chat_id: Mapped[str | None] = mapped_column(String(64))
    creates_join_request: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(320))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TelegramTrackingSession(Base):
    """Existing seven-day advertising journey; no new session or identity."""
    __tablename__ = "tg_tracking_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    start_token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    tracking_link_id: Mapped[str] = mapped_column(ForeignKey("tg_tracking_links.id"))
    alias_id: Mapped[str] = mapped_column(ForeignKey("tg_tracking_link_aliases.id"))
    raw_query: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    resolved_tag_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TelegramTrackingEvent(Base):
    """Read model for raw acquisition and bot journey events."""

    __tablename__ = "tg_tracking_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tracking_link_id: Mapped[str | None] = mapped_column(
        ForeignKey("tg_tracking_links.id", ondelete="SET NULL"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    telegram_user_id: Mapped[str | None] = mapped_column(String(64), index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    deduplication_key: Mapped[str | None] = mapped_column(String(255), unique=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MarketingDailyReport(Base):
    """Daily marketing snapshot used by Telegram delivery and later analysis."""

    __tablename__ = "marketing_daily_reports"

    id: Mapped[uuid.UUID] = uuid_pk()
    report_date: Mapped[str] = mapped_column(String(10), unique=True, nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    telegram_messages: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    delivery_status: Mapped[str] = mapped_column(
        String(32), default="pending", server_default=text("'pending'"), nullable=False
    )
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_error: Mapped[str | None] = mapped_column(Text)


class Tag(Base):
    __tablename__ = "tags"

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    merged_into_tag_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tags.id", ondelete="SET NULL")
    )
    audit_action: Mapped[str | None] = mapped_column(String(64))
    audit_reason: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class UserTag(Base):
    __tablename__ = "user_tags"
    __table_args__ = (UniqueConstraint("user_id", "tag_id", name="uq_user_tag"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    tag_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tags.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(64), default="manual", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ClientNote(Base):
    __tablename__ = "client_notes"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    author: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class LegacyImportRecord(Base):
    __tablename__ = "legacy_import_records"
    __table_args__ = (
        UniqueConstraint("source", "row_hash", name="uq_legacy_source_row_hash"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    import_batch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("import_batches.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    source_row_number: Mapped[int] = mapped_column(nullable=False)
    row_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    external_record_id: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    payment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("payments.id", ondelete="SET NULL")
    )
    reason: Mapped[str | None] = mapped_column(Text)
    raw_payload: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class UserMergeEvent(Base):
    __tablename__ = "user_merge_events"

    id: Mapped[uuid.UUID] = uuid_pk()
    from_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    to_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class DqsState(TimestampMixin, Base):
    __tablename__ = "dqs_states"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )
    start_date: Mapped[str | None] = mapped_column(String(10))
    days: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    source: Mapped[str] = mapped_column(String(64), default="app", nullable=False)


class StrengthState(TimestampMixin, Base):
    __tablename__ = "strength_states"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )
    workout_types: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    hidden_exercises: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    workouts: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    source: Mapped[str] = mapped_column(String(64), default="app", nullable=False)


class MasterclassEvent(Base):
    __tablename__ = "masterclass_events"
    __table_args__ = (
        UniqueConstraint("user_id", "event_key", name="uq_masterclass_user_event_key"),
        Index("ix_masterclass_event_user_type", "user_id", "event_type"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    event_key: Mapped[str] = mapped_column(String(160), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    placement: Mapped[str | None] = mapped_column(String(80))
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MasterclassDayProgress(Base):
    __tablename__ = "masterclass_day_progress"
    __table_args__ = (
        UniqueConstraint("user_id", "day_number", name="uq_masterclass_day_progress"),
        Index("ix_masterclass_day_user_number", "user_id", "day_number"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    day_number: Mapped[int] = mapped_column(Integer, nullable=False)
    first_opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    timezone_name: Mapped[str] = mapped_column(
        String(64),
        default="Europe/Moscow",
        server_default=text("'Europe/Moscow'"),
        nullable=False,
    )
    task_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    structure_revision_no: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1"), nullable=False
    )
    required_step_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    required_check_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    checkmarks: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MasterclassStepProgress(Base):
    __tablename__ = "masterclass_step_progress"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "step_id", name="uq_masterclass_step_progress_step"
        ),
        Index("ix_masterclass_step_user_day", "user_id", "day_number"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    day_number: Mapped[int] = mapped_column(Integer, nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    # Nullable in metadata for isolated legacy fixtures; production migration
    # backfills every row and enforces NOT NULL before the new code is released.
    step_id: Mapped[str | None] = mapped_column(String(160))
    step_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CourseEvent(Base):
    __tablename__ = "course_events"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "course_code", "event_key", name="uq_course_user_event_key"
        ),
        Index("ix_course_event_user_type", "user_id", "course_code", "event_type"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    course_code: Mapped[str] = mapped_column(String(80), nullable=False)
    event_key: Mapped[str] = mapped_column(String(160), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    placement: Mapped[str | None] = mapped_column(String(80))
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CourseStageProgress(Base):
    __tablename__ = "course_stage_progress"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "course_code", "stage_number", name="uq_course_stage_progress"
        ),
        Index(
            "ix_course_stage_user_number", "user_id", "course_code", "stage_number"
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    course_code: Mapped[str] = mapped_column(String(80), nullable=False)
    stage_number: Mapped[int] = mapped_column(Integer, nullable=False)
    first_opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    timezone_name: Mapped[str] = mapped_column(
        String(64), default="Europe/Moscow", server_default=text("'Europe/Moscow'"), nullable=False
    )
    task_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    structure_revision_no: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1"), nullable=False
    )
    required_step_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    required_check_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    checkmarks: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class CourseStepProgress(Base):
    __tablename__ = "course_step_progress"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "course_code",
            "stage_number",
            "step_index",
            name="uq_course_step_progress",
        ),
        Index(
            "ix_course_step_user_stage", "user_id", "course_code", "stage_number"
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    course_code: Mapped[str] = mapped_column(String(80), nullable=False)
    stage_number: Mapped[int] = mapped_column(Integer, nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    step_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class QuestionnaireRun(TimestampMixin, Base):
    __tablename__ = "questionnaire_runs"
    __table_args__ = (UniqueConstraint("user_id", "kind", name="uq_questionnaire_user_kind"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class QuestionnaireAnswer(Base):
    __tablename__ = "questionnaire_answers"
    __table_args__ = (UniqueConstraint("run_id", "question_code", name="uq_questionnaire_run_question"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("questionnaire_runs.id", ondelete="CASCADE"), index=True)
    question_code: Mapped[str] = mapped_column(String(80), nullable=False)
    answer_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class OfferStage(TimestampMixin, Base):
    __tablename__ = "offer_stages"

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    duration_hours: Mapped[int | None] = mapped_column(Integer)
    pricing: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)


class UserOffer(Base):
    __tablename__ = "user_offers"
    __table_args__ = (UniqueConstraint("user_id", "stage_code", name="uq_user_offer_stage"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    stage_code: Mapped[str] = mapped_column(String(40), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    trigger_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("masterclass_events.id", ondelete="SET NULL"))
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class OfferCheckout(Base):
    __tablename__ = "offer_checkouts"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    checkout_kind: Mapped[str] = mapped_column(String(32), default="member_offer", nullable=False)
    pricing_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("pricing_versions.id", ondelete="SET NULL"), index=True
    )
    price_entry_code: Mapped[str | None] = mapped_column(String(120))
    offer_code: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    items: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    payment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PersonalAccessLink(Base):
    __tablename__ = "personal_access_links"

    id: Mapped[uuid.UUID] = uuid_pk()
    # A paid offer may be prepared before its recipient has an account.  The
    # payment confirmation later binds the offer to the existing or newly
    # created user with this email.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    target_email_original: Mapped[str] = mapped_column(String(320), nullable=False)
    target_email_normalized: Mapped[str] = mapped_column(String(320), index=True, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    resource_codes: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    unlock_modes: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    start_modes: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    standard_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    final_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="RUB", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    checkout_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("offer_checkouts.id", ondelete="SET NULL"), unique=True
    )
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    telegram_text: Mapped[str] = mapped_column(Text, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class UserCoursePolicy(Base):
    __tablename__ = "user_course_policies"
    __table_args__ = (
        UniqueConstraint("user_id", "resource_id", name="uq_user_course_policy"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), index=True
    )
    unlock_mode: Mapped[str] = mapped_column(
        String(32), default="paced", server_default=text("'paced'"), nullable=False
    )
    start_mode: Mapped[str] = mapped_column(
        String(32), default="auto", server_default=text("'auto'"), nullable=False
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    course_policy_version: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class UserApplicationPolicy(Base):
    __tablename__ = "user_application_policies"
    __table_args__ = (
        UniqueConstraint("user_id", "app_code", name="uq_user_application_policy"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    app_code: Mapped[str] = mapped_column(String(80), nullable=False)
    start_mode: Mapped[str] = mapped_column(
        String(32), default="auto", server_default=text("'auto'"), nullable=False
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class UserLegalAcceptance(Base):
    __tablename__ = "user_legal_acceptances"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "document_code",
            "document_version",
            name="uq_user_legal_acceptance_version",
        ),
        Index("ix_user_legal_acceptances_user", "user_id", "accepted_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    document_code: Mapped[str] = mapped_column(String(64), nullable=False)
    document_version: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MasterclassNotification(Base):
    __tablename__ = "masterclass_notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "deduplication_key", name="uq_masterclass_notification_dedup"),
        Index("ix_masterclass_notification_due", "status", "due_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("masterclass_events.id", ondelete="SET NULL"))
    notification_kind: Mapped[str] = mapped_column(String(80), nullable=False)
    content_code: Mapped[str | None] = mapped_column(String(120))
    deduplication_key: Mapped[str] = mapped_column(String(180), nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC) + timedelta(hours=24),
        nullable=False,
    )
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MasterclassTestProfile(Base):
    __tablename__ = "masterclass_test_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    day_interval_seconds: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    notification_delay_seconds: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class StrengthExercise(TimestampMixin, Base):
    __tablename__ = "strength_exercises"

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class MetabolismState(TimestampMixin, Base):
    __tablename__ = "metabolism_states"
    __table_args__ = (CheckConstraint("active_variant IN (1, 2, 3)", name="ck_metabolism_active_variant"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True
    )
    variants: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    active_variant: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    formula_version: Mapped[str] = mapped_column(
        String(32), default="metabolism_v3", nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    source: Mapped[str] = mapped_column(String(64), default="app", nullable=False)


class AdminAppEdit(Base):
    __tablename__ = "admin_app_edits"

    id: Mapped[uuid.UUID] = uuid_pk()
    admin_username: Mapped[str] = mapped_column(String(255), nullable=False)
    target_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    app_code: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ManagedDocumentVersion(Base):
    __tablename__ = "managed_document_versions"
    __table_args__ = (
        UniqueConstraint(
            "document_type", "document_key", "version_no",
            name="uq_managed_document_version",
        ),
        Index(
            "uq_managed_document_active",
            "document_type", "document_key",
            unique=True,
            postgresql_where=text("is_active"),
            sqlite_where=text("is_active = 1"),
        ),
        Index(
            "ix_managed_document_lookup",
            "document_type", "document_key", "version_no",
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    document_type: Mapped[str] = mapped_column(String(64), nullable=False)
    document_key: Mapped[str] = mapped_column(String(160), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ContentSource(TimestampMixin, Base):
    __tablename__ = "content_sources"
    __table_args__ = (
        UniqueConstraint("platform", "account_key", name="uq_content_source_account"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    account_key: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ContentItem(TimestampMixin, Base):
    __tablename__ = "content_items"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uq_content_item_external"),
        Index("ix_content_items_published_at", "published_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_sources.id", ondelete="RESTRICT"), index=True
    )
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    author_name: Mapped[str | None] = mapped_column(String(255))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), default="published", nullable=False)
    latest_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("content_item_versions.id", ondelete="SET NULL", use_alter=True)
    )
    source_tags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    ending_text: Mapped[str | None] = mapped_column(Text)
    ending_kind: Mapped[str | None] = mapped_column(String(32))
    cta_text: Mapped[str | None] = mapped_column(Text)
    cta_url: Mapped[str | None] = mapped_column(Text)
    recommendations_status: Mapped[str] = mapped_column(
        String(32), default="review", nullable=False
    )
    review_status: Mapped[str] = mapped_column(
        String(32), default="pending", nullable=False
    )
    catalog_key: Mapped[str | None] = mapped_column(String(255), unique=True)
    manifestation_kind: Mapped[str] = mapped_column(
        String(32), default="post", nullable=False
    )
    editorial_status: Mapped[str] = mapped_column(
        String(32), default="active", nullable=False
    )
    purpose: Mapped[str] = mapped_column(
        String(64), default="ordinary_content", nullable=False
    )
    sales_level: Mapped[str] = mapped_column(
        String(32), default="none", nullable=False
    )
    meanings: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    topics: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    primary_function: Mapped[str | None] = mapped_column(String(80))
    variant_label: Mapped[str] = mapped_column(Text, default="", nullable=False)
    editorial_note: Mapped[str] = mapped_column(
        Text, default="", server_default=text("''"), nullable=False
    )
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ContentItemVersion(Base):
    __tablename__ = "content_item_versions"
    __table_args__ = (
        UniqueConstraint("item_id", "version_no", name="uq_content_item_version_no"),
        UniqueConstraint("item_id", "content_hash", name="uq_content_item_version_hash"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_items.id", ondelete="CASCADE"), index=True
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    text_content: Mapped[str] = mapped_column(Text, nullable=False)
    blocks: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    parser_version: Mapped[str] = mapped_column(String(64), nullable=False)
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    editorial_metadata: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ContentFamily(TimestampMixin, Base):
    __tablename__ = "content_families"

    id: Mapped[uuid.UUID] = uuid_pk()
    family_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)


class ContentFamilyMembership(Base):
    __tablename__ = "content_family_memberships"

    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_items.id", ondelete="CASCADE"), primary_key=True
    )
    family_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_families.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ContentEditorialCollection(Base):
    __tablename__ = "content_editorial_collections"

    id: Mapped[uuid.UUID] = uuid_pk()
    key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("content_editorial_collections.id", ondelete="RESTRICT")
    )


class ContentEditorialMembership(Base):
    __tablename__ = "content_editorial_memberships"
    __table_args__ = (
        CheckConstraint("(family_id IS NULL) <> (item_id IS NULL)", name="ck_editorial_member_target"),
        UniqueConstraint("collection_id", "family_id", name="uq_editorial_member_family"),
        UniqueConstraint("collection_id", "item_id", name="uq_editorial_member_item"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_editorial_collections.id", ondelete="CASCADE"), nullable=False
    )
    family_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("content_families.id", ondelete="CASCADE"))
    item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("content_items.id", ondelete="CASCADE"))
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ContentEditorialPreference(Base):
    __tablename__ = "content_editorial_preferences"
    __table_args__ = (
        CheckConstraint("(family_id IS NULL) <> (item_id IS NULL)", name="ck_editorial_preference_target"),
        UniqueConstraint("family_id", "destination", name="uq_editorial_preference_family"),
        UniqueConstraint("item_id", "destination", name="uq_editorial_preference_item"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    family_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("content_families.id", ondelete="CASCADE"))
    item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("content_items.id", ondelete="CASCADE"))
    destination: Mapped[str] = mapped_column(String(32), nullable=False)
    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_item_versions.id", ondelete="RESTRICT"), nullable=False
    )
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ContentFamilyCandidate(Base):
    __tablename__ = "content_family_candidates"
    __table_args__ = (
        UniqueConstraint("left_item_id", "right_item_id", name="uq_content_family_candidate_pair"),
        Index("ix_content_family_candidate_status", "status"),
    )

    pair_key: Mapped[str] = mapped_column(String(511), primary_key=True)
    left_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_items.id", ondelete="CASCADE"), index=True
    )
    right_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_items.id", ondelete="CASCADE"), index=True
    )
    method: Mapped[str] = mapped_column(String(64), nullable=False)
    shared_tokens: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ContentMedia(Base):
    __tablename__ = "content_media"
    __table_args__ = (
        UniqueConstraint("version_id", "position", name="uq_content_media_position"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_items.id", ondelete="CASCADE"), index=True
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_item_versions.id", ondelete="CASCADE"), index=True
    )
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    preview_url: Mapped[str | None] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ContentLink(Base):
    __tablename__ = "content_links"

    id: Mapped[uuid.UUID] = uuid_pk()
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_items.id", ondelete="CASCADE"), index=True
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_item_versions.id", ondelete="CASCADE"), index=True
    )
    visible_text: Mapped[str | None] = mapped_column(Text)
    wrapped_url: Mapped[str] = mapped_column(Text, nullable=False)
    target_url: Mapped[str] = mapped_column(Text, nullable=False)
    domain: Mapped[str | None] = mapped_column(String(255))
    link_type: Mapped[str] = mapped_column(String(32), default="other", nullable=False)
    is_cta: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ignored_for_generation: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)


class ContentMetricSnapshot(Base):
    __tablename__ = "content_metric_snapshots"
    __table_args__ = (
        Index("ix_content_metric_item_captured", "item_id", "captured_at"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_items.id", ondelete="CASCADE"), index=True
    )
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    metric_source: Mapped[str] = mapped_column(String(32), nullable=False)
    views: Mapped[int | None] = mapped_column(Integer)
    rating: Mapped[int | None] = mapped_column(Integer)
    pluses: Mapped[int | None] = mapped_column(Integer)
    minuses: Mapped[int | None] = mapped_column(Integer)
    saves: Mapped[int | None] = mapped_column(Integer)
    comments_reported: Mapped[int | None] = mapped_column(Integer)
    emotions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    details_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ContentComment(Base):
    __tablename__ = "content_comments"
    __table_args__ = (
        UniqueConstraint("item_id", "external_id", name="uq_content_comment_external"),
        Index("ix_content_comment_item_parent", "item_id", "parent_external_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("content_items.id", ondelete="CASCADE"), index=True
    )
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_external_id: Mapped[str | None] = mapped_column(String(128))
    depth: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    author_name: Mapped[str | None] = mapped_column(String(255))
    author_external_id: Mapped[str | None] = mapped_column(String(255))
    is_owner_comment: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    text_content: Mapped[str] = mapped_column(Text, nullable=False)
    permalink: Mapped[str | None] = mapped_column(Text)
    rating: Mapped[int | None] = mapped_column(Integer)
    pluses: Mapped[int | None] = mapped_column(Integer)
    minuses: Mapped[int | None] = mapped_column(Integer)
    emotions: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ContentImportRun(Base):
    __tablename__ = "content_import_runs"

    id: Mapped[uuid.UUID] = uuid_pk()
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("content_sources.id", ondelete="SET NULL"), index=True
    )
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="running", nullable=False)
    parser_version: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class KnowledgeResource(TimestampMixin, Base):
    __tablename__ = "knowledge_resources"
    __table_args__ = (
        Index("ix_knowledge_resources_contour_kind", "contour", "resource_kind"),
        Index("ix_knowledge_resources_state", "state"),
        Index("ix_knowledge_resources_access", "access_level"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    resource_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    contour: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_kind: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    storage_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    canonical_uri: Mapped[str] = mapped_column(Text, nullable=False)
    owner_module: Mapped[str] = mapped_column(String(128), nullable=False)
    access_level: Mapped[str] = mapped_column(String(32), nullable=False)
    person_reference: Mapped[str | None] = mapped_column(Text)
    source_author: Mapped[str | None] = mapped_column(Text)
    source_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    latest_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("knowledge_resource_versions.id", ondelete="SET NULL", use_alter=True)
    )
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class KnowledgeResourceVersion(Base):
    __tablename__ = "knowledge_resource_versions"
    __table_args__ = (
        UniqueConstraint("resource_id", "version_no", name="uq_knowledge_resource_version_no"),
        UniqueConstraint("resource_id", "content_hash", name="uq_knowledge_resource_version_hash"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_resources.id", ondelete="CASCADE"), index=True
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    text_content: Mapped[str] = mapped_column(Text, nullable=False)
    provenance: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class KnowledgeRelation(Base):
    __tablename__ = "knowledge_relations"
    __table_args__ = (
        UniqueConstraint(
            "source_resource_id", "target_resource_id", "relation_type",
            name="uq_knowledge_relation",
        ),
        Index("ix_knowledge_relations_target", "target_resource_id", "relation_type"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    source_resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_resources.id", ondelete="CASCADE"), index=True
    )
    target_resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("knowledge_resources.id", ondelete="CASCADE"), index=True
    )
    relation_type: Mapped[str] = mapped_column(String(48), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class KnowledgeReviewItem(TimestampMixin, Base):
    __tablename__ = "knowledge_review_items"
    __table_args__ = (
        Index("ix_knowledge_review_status_kind", "status", "review_kind"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    review_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    review_kind: Mapped[str] = mapped_column(String(48), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    resource_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    details_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    decision_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KnowledgeUsageEvent(Base):
    __tablename__ = "knowledge_usage_events"
    __table_args__ = (
        Index("ix_knowledge_usage_resource_created", "resource_id", "created_at"),
        Index("ix_knowledge_usage_task", "task_key"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    resource_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("knowledge_resources.id", ondelete="SET NULL"), index=True
    )
    source_uri: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    task_key: Mapped[str] = mapped_column(String(255), nullable=False)
    destination: Mapped[str] = mapped_column(Text, nullable=False)
    usage_kind: Mapped[str] = mapped_column(String(48), nullable=False)
    excerpt_reference: Mapped[str | None] = mapped_column(Text)
    output_uri: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class PublicVideoView(TimestampMixin, Base):
    """Aggregated, anonymous viewing state for one public video session."""

    __tablename__ = "public_video_views"
    __table_args__ = (
        Index("ix_public_video_views_video_created", "video_id", "created_at"),
        Index("ix_public_video_views_viewer", "viewer_key"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    session_id: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    viewer_key: Mapped[str] = mapped_column(String(64), nullable=False)
    video_id: Mapped[str] = mapped_column(String(120), nullable=False)
    page_path: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="engaged", nullable=False)
    last_event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    last_position_sec: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_position_sec: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    inline_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mini_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    watched_buckets: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    event_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    engaged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PublicHomepageEvent(Base):
    """One anonymous first-party reach signal for the public masterclass homepage."""

    __tablename__ = "public_homepage_events"
    __table_args__ = (
        UniqueConstraint(
            "session_id", "page_id", "event_type", "section_id",
            name="uq_public_homepage_events_session_event",
        ),
        Index("ix_public_homepage_events_page_section_created", "page_id", "section_id", "created_at"),
        Index("ix_public_homepage_events_viewer", "viewer_key"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    viewer_key: Mapped[str] = mapped_column(String(64), nullable=False)
    page_id: Mapped[str] = mapped_column(String(120), nullable=False)
    page_path: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    section_id: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MasterclassDiscussionPost(Base):
    __tablename__ = "masterclass_discussion_posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    day_number: Mapped[int] = mapped_column(Integer, index=True)
    author_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    client_nonce: Mapped[str] = mapped_column(String(64), unique=True)
    source_label: Mapped[str | None] = mapped_column(String(100))
    body: Mapped[str] = mapped_column(Text, default="")
    photo: Mapped[bool] = mapped_column(Boolean, default=False)
    voice: Mapped[bool] = mapped_column(Boolean, default=False)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    reply_to_id: Mapped[int | None] = mapped_column(ForeignKey("masterclass_discussion_posts.id", ondelete="SET NULL"))
    featured: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MasterclassDiscussionRead(Base):
    __tablename__ = "masterclass_discussion_reads"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    post_id: Mapped[int] = mapped_column(
        ForeignKey("masterclass_discussion_posts.id", ondelete="CASCADE"), primary_key=True
    )


class MasterclassDiscussionProfile(Base):
    __tablename__ = "masterclass_discussion_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(80), default="")
    about: Mapped[str] = mapped_column(String(500), default="")
    visible: Mapped[bool] = mapped_column(Boolean, default=False)
    photo_key: Mapped[uuid.UUID | None] = mapped_column()


class MasterclassDiscussionSubscription(Base):
    __tablename__ = "masterclass_discussion_subscriptions"

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    endpoint_hash: Mapped[str] = mapped_column(String(64), unique=True)
    subscription: Mapped[dict] = mapped_column(JSON)
    replies: Mapped[bool] = mapped_column(Boolean)
    new_posts: Mapped[bool] = mapped_column(Boolean)


class MasterclassDiscussionPush(Base):
    __tablename__ = "masterclass_discussion_pushes"

    id: Mapped[uuid.UUID] = uuid_pk()
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("masterclass_discussion_subscriptions.id", ondelete="CASCADE"), index=True
    )
    dedupe: Mapped[str] = mapped_column(String(180), unique=True)
    payload: Mapped[dict] = mapped_column(JSON)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    processed: Mapped[bool] = mapped_column(Boolean, default=False)


class ReadingPosition(Base):
    __tablename__ = "reading_positions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    target: Mapped[str] = mapped_column(String(180), primary_key=True)
    position: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    version: Mapped[int] = mapped_column(Integer)
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
