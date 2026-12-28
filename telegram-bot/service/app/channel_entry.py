"""Server observations for the existing Telegram channel-entry path."""
from datetime import UTC, datetime, timedelta
from sqlalchemy import select, or_
from app.models import TrackingEvent, CrmMessengerAccount

# Existing article CTAs in the channel continue a recent explicit channel entry.
CHANNEL_ARTICLE_START_ALIASES = frozenset({"BEF88", "BBBJR", "527c52b9-6c37-4fd8-95f5-eb213cd4dd14"})


def latest_entry(session, telegram_id, messenger="telegram", *, explicit_only=False):
    query = select(TrackingEvent).where(
        TrackingEvent.telegram_user_id == str(telegram_id),
        TrackingEvent.event_type == 'channel_entry_open',
        or_(TrackingEvent.metadata_json['messenger'].as_string() == messenger,
            TrackingEvent.metadata_json['messenger'].as_string().is_(None)) if messenger == 'telegram'
        else TrackingEvent.metadata_json['messenger'].as_string() == messenger,
    )
    if explicit_only:
        query = query.where(
            TrackingEvent.tracking_link_id.is_not(None),
            TrackingEvent.metadata_json['source'].as_string().is_not(None),
            TrackingEvent.occurred_at >= datetime.now(UTC) - timedelta(days=365),
        )
    return session.scalar(query.order_by(TrackingEvent.occurred_at.desc(), TrackingEvent.id.desc()).limit(1))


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
    entry = latest_entry(session, telegram_id, messenger, explicit_only=True)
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
    if link.target_kind != "channel_entry":
        return None, {}
    metadata = dict(entry.metadata_json or {})
    metadata["journey_context"] = {
        **(metadata.get("journey_context") or {}),
        "channel_entry": {
            "event_id": str(entry.id), "source": metadata.get("source"),
            "code": metadata.get("entry_code") or metadata.get("code") or link.token,
            "placement": metadata.get("placement") or link.placement,
            "destination": metadata.get("destination"), "opened_at": entry.occurred_at.isoformat(),
        },
    }
    return link, metadata
