"""Server observations for the existing Telegram channel-entry path."""
from datetime import UTC, datetime, timedelta
from sqlalchemy import select, or_
from app.models import TrackingEvent, CrmMessengerAccount

# Existing article CTAs in the channel continue a recent paid channel entry.
CHANNEL_ARTICLE_START_ALIASES = frozenset({"BEF88", "BBBJR", "527c52b9-6c37-4fd8-95f5-eb213cd4dd14"})


def latest_entry(session, telegram_id, messenger="telegram"):
    return session.scalar(select(TrackingEvent).where(
        TrackingEvent.telegram_user_id == str(telegram_id),
        TrackingEvent.event_type == 'channel_entry_open',
        or_(TrackingEvent.metadata_json['messenger'].as_string() == messenger,
            TrackingEvent.metadata_json['messenger'].as_string().is_(None)) if messenger == 'telegram'
        else TrackingEvent.metadata_json['messenger'].as_string() == messenger,
    ).order_by(TrackingEvent.occurred_at.desc(), TrackingEvent.id.desc()))


def server_observation(session, *, telegram_id, kind, key, contact=None, details=None):
    entry = latest_entry(session, telegram_id)
    metadata = dict(entry.metadata_json or {}) if entry else {}
    metadata.update(details or {})
    metadata['attribution_basis'] = 'last_observed_miniapp' if entry else 'unattributed'
    account = session.scalar(select(CrmMessengerAccount).where(
        CrmMessengerAccount.platform == 'telegram',
        CrmMessengerAccount.platform_user_id == str(telegram_id)))
    session.add(TrackingEvent(tracking_link_id=entry.tracking_link_id if entry else None,
        contact_id=contact.id if contact else None,
        user_id=contact.user_id if contact else (account.user_id if account else None),
        telegram_user_id=str(telegram_id), event_type=kind, deduplication_key=key,
        metadata_json=metadata))
    if kind == 'channel_membership' and account:
        account.subscription_status = 'subscribed' if metadata['subscribed'] else 'not_subscribed'
        account.subscription_checked_at = datetime.now(UTC)
    return metadata


def pending_entry(session, telegram_id, messenger="telegram", *, channel_article_cta=False):
    entry = latest_entry(session, telegram_id, messenger)
    if not entry or not entry.tracking_link_id:
        return None, {}
    from app.models import TrackingLink, TrackingLinkAlias
    link = session.get(TrackingLink, entry.tracking_link_id)
    if link and not link.is_active:
        link = session.scalar(select(TrackingLink).join(TrackingLinkAlias).where(
            TrackingLinkAlias.token == link.token, TrackingLinkAlias.alias_kind == 'channel_entry',
            TrackingLinkAlias.status == 'active', TrackingLink.target_kind == 'channel_entry',
            TrackingLink.is_active.is_(True), TrackingLink.status == 'active'))
    if not link or link.status != 'active' or not link.is_active:
        return None, {}
    if channel_article_cta:
        opened_at = entry.occurred_at
        if opened_at.tzinfo is None:
            opened_at = opened_at.replace(tzinfo=UTC)
        if (entry.metadata_json or {}).get('source') != 'yandex' or link.target_kind != 'channel_entry' or opened_at < datetime.now(UTC) - timedelta(days=7):
            return None, {}
    return link, dict(entry.metadata_json or {})
