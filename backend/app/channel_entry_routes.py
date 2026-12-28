"""Channel-link administration and reporting."""
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPBasicCredentials
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import admin_identity, require_admin, security
from app.channel_entry_service import (DEFAULT_DESTINATION, MAX_DESTINATION, LinkIn, LinkUpdateIn,
    PLATFORMS, SOURCES, PermissionMode, create_link,
    ensure_threads_profile_alias, link_payload, platform_permission, resolve_entry, set_platform_permission, update_link)
from app.config import Settings, get_settings
from app.channel_entry_analytics import enrich_visits
from app.database import get_db
from app.models import MessengerAccount, TelegramTrackingEvent, TelegramTrackingLink, TelegramTrackingLinkAlias

router = APIRouter()


@router.get('/admin/channel-links', include_in_schema=False)
def constructor_page(request: Request, credentials: HTTPBasicCredentials | None = Depends(security)):
    filters = [(key, value) for key, value in request.query_params.multi_items() if key != "view"]
    target = "/admin/marketing?" + urlencode([("view", "links"), *filters])
    if not admin_identity(request, credentials):
        return RedirectResponse("/admin?" + urlencode({"next": target}, safe="/"), status_code=303)
    return RedirectResponse(target, status_code=307, headers={"Cache-Control": "no-store"})


@router.get('/admin/api/channel-links')
def list_channel_links(_: str = Depends(require_admin), db: Session = Depends(get_db)):
    for code in SOURCES:
        profile, _ = resolve_entry(db, code)
        if code == "th" and profile:
            ensure_threads_profile_alias(db, profile)
    rows = db.scalars(select(TelegramTrackingLink).where(
        TelegramTrackingLink.target_kind == 'channel_entry', TelegramTrackingLink.status == 'active',
        TelegramTrackingLink.is_active.is_(True)).order_by(TelegramTrackingLink.created_at.desc()))
    return {'platforms': PLATFORMS, 'permissions': {p: platform_permission(db, p) for p in PLATFORMS}, 'defaults': {'destination': DEFAULT_DESTINATION, 'max_destination': MAX_DESTINATION},
            'links': [link_payload(db, row, get_settings().telegram_test_bot_username) for row in rows]}


class PlatformPermissionIn(BaseModel):
    mode: PermissionMode
    expected_version: int = Field(ge=0)


@router.put('/admin/api/channel-links/permissions/{platform}')
def update_permission(platform: str, body: PlatformPermissionIn, admin: str = Depends(require_admin),
                      db: Session = Depends(get_db)):
    return set_platform_permission(db, platform, body.mode, body.expected_version, admin)


@router.post('/admin/api/channel-links')
def create_channel_link(body: LinkIn, admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    row = create_link(db, body, admin)
    return link_payload(db, row, get_settings().telegram_test_bot_username)


@router.put('/admin/api/channel-links/{link_id}')
def edit_channel_link(link_id: str, body: LinkUpdateIn, admin: str = Depends(require_admin), db: Session = Depends(get_db)):
    row = update_link(db, link_id, body, admin)
    return link_payload(db, row, get_settings().telegram_test_bot_username)


@router.get('/admin/api/channel-links/report')
def channel_link_report(date_from: date = Query(alias='from'), date_to: date = Query(alias='to'),
    platform: str = '', link_id: str = '', messenger: Literal['telegram', 'max'] | None = None,
    permission_mode: PermissionMode | None = None,
    permission_variant: Literal['ask', 'skip', 'not_applicable'] | None = None,
    configuration_version: int | None = Query(default=None, ge=1), configuration_link_id: str = '',
    include_owner: bool = False, _: str = Depends(require_admin),
    db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    if date_to < date_from or (date_to - date_from).days > 730:
        raise HTTPException(400, 'Выберите период до двух лет')
    tz = ZoneInfo('Europe/Moscow')
    start = datetime.combine(date_from, time.min, tzinfo=tz).astimezone(timezone.utc)
    end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz).astimezone(timezone.utc)
    query = select(TelegramTrackingEvent).where(TelegramTrackingEvent.event_type.like('channel_%'),
        TelegramTrackingEvent.occurred_at >= start, TelegramTrackingEvent.occurred_at < end)
    events = list(db.scalars(query.order_by(TelegramTrackingEvent.occurred_at, TelegramTrackingEvent.id).limit(30001)))
    truncated = len(events) > 30000
    events = events[:30000]
    visits = {}
    for event in events:
        meta = event.metadata_json or {}
        key = meta.get('visit')
        if not key:
            continue
        visit = visits.setdefault(key, {'id': key, 'at': event.occurred_at.isoformat(),
            'link_id': event.tracking_link_id, 'code': meta.get('code'), 'platform': meta.get('source'),
            'placement': meta.get('placement'), 'messenger': meta.get('messenger','telegram'), 'telegram_user_id': event.telegram_user_id,
            'user_id': str(event.user_id) if event.user_id else None, 'events': []})
        visit['events'].append({'kind': event.event_type, 'at': event.occurred_at.isoformat(), **meta, 'event_id': str(event.id)})
    # The period selects entries, not callbacks from visits opened on an earlier day.
    visits = {key: visit for key, visit in visits.items()
              if any(e['kind'] == 'channel_entry_open' for e in visit['events'])}
    telegram_owners = {value.strip() for value in settings.channel_links_owner_telegram_ids.split(",") if value.strip()}
    owner_identities = {('telegram', user_id) for user_id in telegram_owners}
    if telegram_owners:
        owner_users = select(MessengerAccount.user_id).where(
            MessengerAccount.platform == 'telegram', MessengerAccount.platform_user_id.in_(telegram_owners))
        owner_identities.update(db.execute(select(MessengerAccount.platform, MessengerAccount.platform_user_id)
            .where(MessengerAccount.user_id.in_(owner_users), MessengerAccount.platform_user_id.is_not(None))).tuples())
    used_links = {visit['link_id'] for visit in visits.values() if visit['link_id']}
    replacements = dict(db.execute(select(TelegramTrackingLink.id, TelegramTrackingLinkAlias.tracking_link_id)
        .join(TelegramTrackingLinkAlias, TelegramTrackingLinkAlias.token == TelegramTrackingLink.token)
        .where(TelegramTrackingLink.id.in_(used_links), TelegramTrackingLink.is_active.is_(False),
               TelegramTrackingLinkAlias.alias_kind == 'channel_entry', TelegramTrackingLinkAlias.status == 'active',
               TelegramTrackingLinkAlias.tracking_link_id != TelegramTrackingLink.id)).tuples().all()) if used_links else {}
    current_codes = dict(db.execute(select(TelegramTrackingLink.id, TelegramTrackingLink.token)
        .where(TelegramTrackingLink.id.in_(set(replacements.values())))).tuples().all()) if replacements else {}
    owner_visits = []
    public_visits = []
    for visit in visits.values():
        opened = next(e for e in visit['events'] if e['kind'] == 'channel_entry_open')
        visit['configuration_link_id'] = visit['link_id']
        visit['opening_id'] = opened['event_id']
        visit['entry_code'] = opened.get('entry_code') or visit['code']
        if visit['link_id'] in replacements:
            visit['link_id'] = replacements[visit['link_id']]
            visit['code'] = current_codes[visit['link_id']]
        visit['permission_mode'] = opened.get('permission_mode')
        visit['permission_variant'] = opened.get('permission_variant') or (
            'not_applicable' if visit['messenger'] == 'max' else 'ask' if opened.get('request_write_access') else 'skip')
        visit['configuration_version'] = opened.get('configuration_version')
        attribution = opened.get('raw_query') or {}
        visit['utm_campaign'] = attribution.get('utm_campaign')
        visit['utm_content'] = attribution.get('utm_content')
        is_owner = (visit['messenger'], visit['telegram_user_id']) in owner_identities
        (owner_visits if is_owner else public_visits).append(visit)
    truncated = enrich_visits(db, public_visits, start, end) or truncated
    if include_owner:
        truncated = enrich_visits(db, owner_visits, start, end) or truncated
    def matches(visit):
        return ((not platform or visit['platform'] == platform) and (not link_id or visit['link_id'] == link_id)
                and (messenger is None or visit['messenger'] == messenger)
                and (permission_mode is None or visit['permission_mode'] == permission_mode)
                and (permission_variant is None or visit['permission_variant'] == permission_variant)
                and (configuration_version is None or visit['configuration_version'] == configuration_version)
                and (not configuration_link_id or visit['configuration_link_id'] == configuration_link_id))
    selected = [v for v in public_visits if matches(v)]
    excluded = [v for v in owner_visits if matches(v)]
    groups = {}
    sources = {}
    for visit in selected:
        opened = next((e for e in visit['events'] if e['kind'] == 'channel_entry_open'), None)
        if not opened:
            continue
        key = (visit['link_id'] or visit['code'] or 'unknown', visit['platform'])
        group = groups.setdefault(key, {'link_id': visit['link_id'], 'code': visit['code'],
            'platform': visit['platform'], 'placement': visit['placement'], 'entries': 0,
            'people': set(), 'known': 0, 'permission_yes': 0, 'permission_no': 0,
            'permission_unknown': 0, 'channel_requested': 0, 'permission_not_requested': 0,
            'already_allowed': 0, 'server_allowed': 0, 'bot_starts': 0, 'subscriptions_observed': 0,
            'article_opened': 0, 'article_read': 0, 'homepage_opened': 0, 'new_contacts_allowed': 0})
        group['entries'] += 1
        group['people'].add((visit['messenger'],visit['telegram_user_id']))
        group['known'] += int(opened.get('known_contact') is True)
        visit['known_contact'] = opened.get('known_contact') is True
        group['new_contacts_allowed'] += int(not visit['known_contact'] and visit.get('permission_confirmed_at') is not None)
        result = next((e for e in visit['events'] if e['kind'] == 'channel_permission_result'), None)
        group['permission_yes'] += int(result is not None and result.get('client_granted') is True)
        group['permission_no'] += int(result is not None and result.get('client_granted') is False)
        already_allowed = opened.get('already_allowed') is True
        group['permission_unknown'] += int(
            opened['request_write_access'] and not already_allowed
            and (result is None or result.get('client_granted') is None)
        )
        group['permission_not_requested'] += int(not opened['request_write_access'])
        group['already_allowed'] += int(already_allowed)
        for field, metric in [('permission_confirmed_at','server_allowed'),('bot_start_at','bot_starts'),
            ('subscription_observed_at','subscriptions_observed'),('article_opened_at','article_opened'),('homepage_opened_at','homepage_opened')]:
            group[metric] += int(visit.get(field) is not None)
        group['article_read'] += int((visit.get('article_read_percent') or 0)>75)
        group['channel_requested'] += int(any(e['kind'] == 'channel_open_requested' for e in visit['events']))
    rows = []
    for group in groups.values():
        group['unique_people'] = len(group.pop('people'))
        rows.append(group)
        key = group['platform'] or 'unknown'
        source = sources.setdefault(key, {'platform': key, **{k: 0 for k in (
            'entries', 'known', 'permission_yes', 'permission_no', 'permission_unknown', 'channel_requested',
            'permission_not_requested', 'already_allowed', 'server_allowed', 'bot_starts', 'subscriptions_observed',
            'article_opened', 'article_read', 'homepage_opened', 'new_contacts_allowed')}})
        for k in source.keys() - {'platform'}:
            source[k] += group[k]
    for source in sources.values():
        source['unique_people'] = len({(v['messenger'],v['telegram_user_id']) for v in selected if (v['platform'] or 'unknown') == source['platform']})
    for visit in selected + (excluded if include_owner else []):
        visit['events'] = [{k: e[k] for k in ('kind','at','client_granted','server_granted','subscribed','automatic_message_sent') if k in e} for e in visit['events']]
    return {'links': rows, 'platforms': list(sources.values()), 'visits': selected[:500],
        'owner_visits_excluded': len(excluded), 'owner_visits': excluded[:500] if include_owner else [],
        'visits_truncated': len(selected)>500, 'homepage_reading_collection': 'section_observations',
        'truncated': truncated, 'timezone': 'Europe/Moscow',
        'note': 'Ответ Mini App — наблюдение клиента. Отсутствие ответа не доказывает отказ; запрос перехода не доказывает подписку.'}
