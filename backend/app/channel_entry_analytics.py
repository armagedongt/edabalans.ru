"""Chronology after a verified entry; observations are not causal attribution."""
from datetime import datetime, timezone
from bisect import bisect_left
from collections import defaultdict
from urllib.parse import urlsplit
from sqlalchemy import or_, select
from app.public_homepage_analytics_routes import SECTION_IDS, SECTION_NAMES
from app.models import CourseEvent, MessengerAccount, Payment, TelegramTrackingEvent
from app.payment_metrics import CONFIRMED_PAYMENT_STATUSES


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def enrich_visits(db, visits, start, end):
    ids = {v['telegram_user_id'] for v in visits}
    accounts = {(a.platform, a.platform_user_id): a for a in db.scalars(select(MessengerAccount).where(
        MessengerAccount.platform.in_(('telegram','max')), MessengerAccount.platform_user_id.in_(ids)))} if ids else {}
    user_ids = {a.user_id for a in accounts.values()}
    raw = list(db.scalars(select(TelegramTrackingEvent).where(
        or_(TelegramTrackingEvent.telegram_user_id.in_(ids), TelegramTrackingEvent.user_id.in_(user_ids)),
        TelegramTrackingEvent.occurred_at >= start, TelegramTrackingEvent.occurred_at < end,
    ).order_by(TelegramTrackingEvent.occurred_at).limit(30001))) if ids else []
    course = list(db.scalars(select(CourseEvent).where(CourseEvent.user_id.in_(user_ids),
        CourseEvent.course_code == 'intensive', CourseEvent.event_type.like('intensive_onepage_%'), CourseEvent.occurred_at >= start, CourseEvent.occurred_at < end,
    ).order_by(CourseEvent.occurred_at).limit(30001))) if user_ids else []
    payments = list(db.execute(select(Payment.user_id, Payment.paid_at).where(
        Payment.user_id.in_(user_ids), Payment.payment_status.in_(CONFIRMED_PAYMENT_STATUSES),
        Payment.paid_at >= start, Payment.paid_at < end, Payment.paid_at_is_estimated.is_(False),
        Payment.amount > 0).order_by(Payment.paid_at).limit(30001))) if user_ids else []
    paid_by_user = defaultdict(list)
    for uid, paid_at in payments[:30000]:
        paid_by_user[str(uid)].append(utc(paid_at))
    truncated = len(raw) > 30000 or len(course) > 30000 or len(payments) > 30000
    raw, course = raw[:30000], course[:30000]
    for visit in visits:
        account = accounts.get((visit.get('messenger','telegram'), visit['telegram_user_id']))
        if account:
            visit['user_id'] = str(account.user_id)
    # A payment can appear in the chronology only once, even across messengers.
    by_account = defaultdict(list)
    for visit in visits:
        if visit["user_id"]:
            by_account[visit["user_id"]].append(visit)
    for user_id, history in by_account.items():
        history.sort(key=lambda item: (utc(datetime.fromisoformat(item["at"])), item.get("id", "")))
        paid = paid_by_user[user_id]
        bounds = [utc(datetime.fromisoformat(item["at"])) for item in history] + [end]
        for index, visit in enumerate(history):
            first = bisect_left(paid, bounds[index])
            last = bisect_left(paid, bounds[index + 1])
            visit["observed_payments"] = [t.isoformat() for t in paid[first:last]]
    by_person = {}
    for visit in visits:
        by_person.setdefault((visit.get('messenger','telegram'),visit['telegram_user_id']), []).append(visit)
    events_by_tg, events_by_user, reading_by_user = defaultdict(list), defaultdict(list), defaultdict(list)
    for event in raw:
        events_by_tg[((event.metadata_json or {}).get('messenger','telegram'),event.telegram_user_id)].append(event)
        if event.user_id:
            events_by_user[str(event.user_id)].append(event)
    for event in course:
        reading_by_user[str(event.user_id)].append(event)
    for person_visits in by_person.values():
        person_visits.sort(key=lambda v: v['at'])
        user_id = person_visits[0]['user_id']
        actor = sorted({e.id: e for e in events_by_tg[(person_visits[0].get('messenger','telegram'),person_visits[0]['telegram_user_id'])] + events_by_user[user_id]}.values(), key=lambda e: utc(e.occurred_at))
        actor_times = [utc(e.occurred_at) for e in actor]
        actor_reading = reading_by_user[user_id]
        reading_times = [utc(e.occurred_at) for e in actor_reading]
        for index, visit in enumerate(person_visits):
            lower = utc(datetime.fromisoformat(visit['at']))
            upper = utc(datetime.fromisoformat(person_visits[index+1]['at'])) if index+1 < len(person_visits) else end
            matching = actor[bisect_left(actor_times, lower):bisect_left(actor_times, upper)]
            reading = actor_reading[bisect_left(reading_times, lower):bisect_left(reading_times, upper)]
            messenger = visit.get('messenger','telegram')
            own = [e for e in matching if (e.metadata_json or {}).get('messenger','telegram') == messenger]
            start_event = next((e for e in own if e.event_type.startswith(('start_', 'max_start_')) or e.event_type == 'max_first_touch'), None)
            if start_event:
                start_meta = start_event.metadata_json or {}
                visit['channel_post'] = start_meta.get('channel_post')
                opening_id = visit.get('opening_id')
                visit['source_confirmed'] = bool(opening_id and
                    (start_meta.get('channel_entry') or {}).get('event_id') == opening_id)
            joined = next((e for e in own if e.event_type == 'channel_membership'
                           and (e.metadata_json or {}).get('subscribed') is True), None)
            granted = next((e for e in own if e.event_type == 'channel_write_allowed'), None)
            delivered = next((e for e in own if e.event_type == 'temporary_intensive_entry'
                             and (e.metadata_json or {}).get('delivery_status') == 'sent'), None)
            site = next((e for e in matching if e.event_type == 'browser_page'
                         and urlsplit((e.metadata_json or {}).get('page_url', '')).path in ('', '/')), None)
            percentages = [e.details['viewed_percent'] for e in reading
                if e.event_type in ('intensive_onepage_progress','intensive_onepage_heading','intensive_onepage_reading_start')
                and type((e.details or {}).get('viewed_percent')) is int]
            observations = [e for e in matching if e.event_type == 'homepage_observation']
            seen = {e.metadata_json.get('section_id') for e in observations if e.metadata_json.get('action') == 'section_seen'}
            ordered = [sid for sid in SECTION_IDS if sid in seen]
            depths = [e.metadata_json['scroll_percent'] for e in observations if type(e.metadata_json.get('scroll_percent')) is int]
            farthest = ordered[-1] if ordered else None
            if not site and observations:
                site = observations[0]
            visit.update(bot_start_at=start_event.occurred_at.isoformat() if start_event else None,
                subscription_observed_at=joined.occurred_at.isoformat() if joined else None,
                permission_confirmed_at=granted.occurred_at.isoformat() if granted else None,
                article_message_at=delivered.occurred_at.isoformat() if delivered else None,
                automatic_message_sent=(bool(delivered and (delivered.deduplication_key or "").startswith("temporary_entry:permission:")) if granted else None),
                article_opened_at=reading[0].occurred_at.isoformat() if reading else None,
                article_read_percent=max(percentages) if percentages else None,
                homepage_opened_at=site.occurred_at.isoformat() if site else None,
                homepage_read_percent=max(depths) if depths else None,
                homepage_seen_sections=[{"id": sid, "name": SECTION_NAMES[sid]} for sid in ordered],
                homepage_farthest_section={"id": farthest, "name": SECTION_NAMES[farthest]} if farthest else None)
            if start_event and joined:
                visit['order'] = 'channel_then_bot' if utc(joined.occurred_at) < utc(start_event.occurred_at) else 'bot_then_channel'
            else:
                visit['order'] = 'channel_only' if joined else 'bot_only' if start_event else 'not_observed'
    return truncated
