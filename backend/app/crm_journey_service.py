"""Read-only projections over the shared event journal and bot delivery receipts."""
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import and_, func, inspect, or_, select, text

from app.models import AttributionEvent, ContentItem, CourseEvent, TelegramTrackingEvent, User

Event = TelegramTrackingEvent
START = ("start_first", "start_repeat", "start_maintenance", "start_unknown", "start_expired_session")
SENT = ("campaign_direct_sent", "campaign_family_sent")
MAIN = "welcome_intensive"
ENTRY = {"W1": "Навигация", "W2": "Кружок", "W3": "Приглашение к статье"}
STEPS = {"W5": "Дневник питания", "W6": "Два типа людей", "W6N": "Два типа людей",
         "W7": "Не надо всё и сразу!", "W8": "Не надо всё и сразу!",
         "W9": "Второй живот в подарок", "W10": "Пирамида похудения", "W11": "12 действий"}
SLOTS = {"W6N": "W6", "W8": "W7"}
SKIPPED = {"diary": "W5", "two_types": "W6", "finished_subscribed": "W7"}


def utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def safe_url(value):
    if not value or not isinstance(value, str) or "{{" in value or "}}" in value:
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
            return None
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    except ValueError:
        return None


def source_data(event):
    data = event.metadata_json or {}
    raw = data.get("raw_query") or {}
    source = str(raw.get("utm_source") or "")
    platform = {"telegram": "tg", "tg": "tg", "max": "max"}.get(source.lower())
    if event.event_type in START:
        platform = "max" if data.get("messenger") == "max" else "tg"
    medium = raw.get("utm_medium")
    content = str(raw.get("utm_content") or "")
    number = data.get("channel_post") or (content if medium == "ch" else None)
    code = content if medium == "bot" else None
    if event.event_type in START:
        entry = data.get("channel_entry") or {}
        source = entry.get("source") or source
    referrer = data.get("referrer_host") or ""
    if not source and event.event_type in START:
        source = "MAX" if platform == "max" else "Telegram"
    if not source and referrer:
        source = "Google" if "google." in referrer else "Яндекс" if "yandex." in referrer else referrer
    return platform, source or None, str(number) if number else None, code


def page_data(event):
    data = event.metadata_json or {}
    return {"target_url": safe_url(data.get("page_url")), "page_title": data.get("page_title") or None,
            "active_seconds": data.get("active_seconds"), "depth_percent": data.get("depth_percent")}


def visible_event():
    raw = Event.metadata_json["raw_query"]
    return ~and_(func.coalesce(raw["utm_source"].as_string(), "") == "codex",
                 func.coalesce(raw["utm_medium"].as_string(), "") == "qa")


def session_details(db, rows):
    pairs = {(e.metadata_json.get("browser_id"), e.metadata_json.get("session_id"))
             for e in rows if e.metadata_json.get("session_id") and e.metadata_json.get("browser_id")}
    result = {}
    if not pairs:
        return result
    query = select(Event).where(visible_event(), Event.event_type.in_(("browser_page", "browser_action")),
        Event.metadata_json["session_id"].as_string().in_({key[1] for key in pairs}))
    for event in db.scalars(query.order_by(Event.occurred_at, Event.id)):
        data = event.metadata_json
        pair = (data.get("browser_id"), data.get("session_id"))
        if pair not in pairs:
            continue
        result.setdefault((pair, event.user_id), []).append(event)
    return result


def _first_visits(db, rows):
    """For legacy rows, use earlier confirmed page visits rather than the mutable visitor state."""
    browsers = {event.metadata_json.get("browser_id") for event, _ in rows
                if event.event_type == "browser_page" and not event.user_id
                and "returning" not in event.metadata_json}
    browsers.discard(None)
    if not browsers:
        return {}
    browser = Event.metadata_json["browser_id"].as_string()
    return {key: utc(stamp) for key, stamp in db.execute(
        select(browser, func.min(Event.occurred_at)).where(
            visible_event(), Event.event_type == "browser_page", browser.in_(browsers)).group_by(browser))}


def feed_items(db, feed, user_id, platform, since, until, q, cursor, limit):
    raw = Event.metadata_json["raw_query"]
    medium = raw["utm_medium"].as_string()
    source = raw["utm_source"].as_string()
    page = Event.event_type == "browser_page"
    start = and_(Event.event_type.in_(START), or_(
        Event.metadata_json["messenger"].as_string().is_(None),
        Event.metadata_json["messenger"].as_string() != "max",
        Event.metadata_json["max_delivery_status"].as_string() == "sent"))
    channel = Event.metadata_json["channel_post"].as_string().is_not(None)
    scope = {"site": page, "bot": or_(start, and_(page, medium == "bot")),
             "channel": or_(and_(start, channel), and_(page, medium == "ch"))}
    from app.client_board_routes import telegram_owner_ids
    owners = telegram_owner_ids(db)
    query = select(Event, User.display_name).outerjoin(User, User.id == Event.user_id).where(
        scope[feed], visible_event(), or_(Event.user_id.is_(None), Event.user_id.not_in(owners))
    )
    if user_id:
        query = query.where(Event.user_id == user_id)
    if platform:
        allowed = ("tg", "telegram") if platform == "tg" else ("max",)
        max_start = Event.metadata_json["messenger"].as_string() == "max"
        query = query.where(or_(and_(page, source.in_(allowed)), and_(start,
            max_start if platform == "max" else or_(~max_start, Event.metadata_json["messenger"].as_string().is_(None)))))
    if since:
        query = query.where(Event.occurred_at >= utc(since))
    if until:
        query = query.where(Event.occurred_at < utc(until))
    if q.strip():
        term = q.strip()
        columns = [User.display_name, source, raw["utm_content"].as_string(), raw["utm_campaign"].as_string(),
                   Event.metadata_json["channel_entry"]["source"].as_string(),
                   Event.metadata_json["channel_entry"]["code"].as_string(),
                   Event.metadata_json["channel_post"].as_string(), Event.metadata_json["page_title"].as_string(),
                   Event.metadata_json["page_url"].as_string()]
        query = query.where(or_(*(column.icontains(term, autoescape=True) for column in columns)))
    post_stats = []
    if feed == "channel" and not user_id:
        number = Event.metadata_json["channel_post"].as_string()
        messenger = func.coalesce(Event.metadata_json["messenger"].as_string(), "telegram")
        counts = query.where(start).with_only_columns(
            messenger, number, func.count(), func.count(func.distinct(Event.user_id)),
            maintain_column_froms=True,
        ).group_by(messenger, number).order_by(func.count().desc(), messenger, number)
        post_stats = [{"platform": "max" if app == "max" else "tg", "post_number": post,
                       "starts": total, "people": people}
                      for app, post, total, people in db.execute(counts)]
    if cursor:
        stamp, identifier = cursor.split("|")
        time = utc(datetime.fromisoformat(stamp))
        query = query.where(or_(Event.occurred_at < time, and_(Event.occurred_at == time, Event.id < identifier)))
    rows = db.execute(query.order_by(Event.occurred_at.desc(), Event.id.desc()).limit(limit + 1)).all()
    sessions = session_details(db, [row[0] for row in rows[:limit]])
    first_visits = _first_visits(db, rows[:limit])
    users = {e.user_id for e, _ in rows if e.user_id}
    origins = {}
    if users:
        for uid, value in db.execute(select(AttributionEvent.user_id,
                func.coalesce(AttributionEvent.utm_source, AttributionEvent.source_raw)).where(
                AttributionEvent.user_id.in_(users)).order_by(AttributionEvent.occurred_at.asc().nullslast(),
                AttributionEvent.created_at)):
            if value:
                origins.setdefault(uid, value)
    numbers = {source_data(e)[2] for e, _ in rows if source_data(e)[2]}
    titles = {}
    if numbers:
        for item in db.scalars(select(ContentItem).where(ContentItem.external_id.in_(numbers))):
            if item.canonical_url.startswith("https://t.me/Fitness_Talks/"):
                titles[("tg", item.external_id)] = item.title
    items = []
    for event, name in rows[:limit]:
        data = event.metadata_json or {}
        raw = data.get("raw_query") or {}
        messenger, origin, number, code = source_data(event)
        is_start = event.event_type in START
        entry = data.get("channel_entry") or {}
        external = origin if is_start and origin and origin.lower() not in ("tg", "telegram", "max") else None
        details = page_data(event)
        key = ((data.get("browser_id"), data.get("session_id")), event.user_id)
        trail = sessions.get(key, [])
        pages = [page_data(e) for e in trail if e.event_type == "browser_page"]
        clicks = sum(e.event_type == "browser_action" and
                     (feed != "site" or e.metadata_json.get("visit_id") == data.get("visit_id"))
                     for e in trail) if trail else None
        if feed != "site" and pages:
            measured = [p["active_seconds"] for p in pages if p["active_seconds"] is not None]
            details["active_seconds"] = sum(measured) if measured else None
        if is_start:
            details["target_url"] = ("https://max.ru/id230409966750_bot" if messenger == "max"
                                     else "https://t.me/Fitness_Talks_bot")
        first = first_visits.get(data.get("browser_id"))
        returning = data.get("returning", first is not None and first < utc(event.occurred_at))
        items.append({"id": event.id, "event_type": event.event_type, "occurred_at": utc(event.occurred_at),
                      "user_id": str(event.user_id) if event.user_id else None, "user_name": name,
                      "visitor_status": "known" if event.user_id else "returning" if returning else "anonymous",
                      "platform": messenger, "source": origin, "source_hint": data.get("referrer_host") or None,
                      "lead_source": origins.get(event.user_id), "post_code": code, "post_number": number,
                      "external_source": external, "entry_code": entry.get("code") if is_start else None,
                      "post_title": titles.get((messenger, number)) or ENTRY.get(code) or STEPS.get(code),
                      "utm_campaign": raw.get("utm_campaign"), "utm_content": raw.get("utm_content"),
                      "direction": "in" if is_start else "page" if feed == "site" else "out",
                      "pages": pages, "click_count": clicks, **details})
    last = rows[limit - 1][0] if len(rows) > limit else None
    return {"items": items, "post_stats": post_stats,
            "next_cursor": f"{utc(last.occurred_at).isoformat()}|{last.id}" if last else None}


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.urls.append(dict(attrs).get("href"))


def destinations(body, config):
    parser = Links()
    parser.feed(body or "")
    urls = parser.urls + [button.get("url") for button in config.get("buttons", [])]
    result = []
    for value in urls:
        if not value:
            continue
        if "personal_intensive_url" in value:
            value = "https://похудение-это-есть.рф/intensive"
        elif "personal_masterclass_url" in value:
            value = "https://похудение-это-есть.рф/"
        url = safe_url(value)
        if url and url not in result:
            result.append(url)
    return result


def _configuration(value):
    if isinstance(value, str):
        import json
        return json.loads(value)
    return value or {}


def _step(code, name, stage, receipt=None, skipped=False, urls=(), clicks=()):
    conditional = code in ("W5", "W6", "W6N", "W7", "W8")
    status = "pending"
    if receipt:
        status = "reminder" if conditional else "sent"
    elif skipped:
        status = "skipped"
    return {"code": code, "title": name, "stage": stage, "conditional": conditional,
            "skip_confirmed": skipped, "status": status, "occurred_at": utc(receipt) if receipt else None,
            "reason": "Условия выполнены" if skipped else None,
            "links": [{"url": url, "clicked": True if url in clicks else None} for url in urls]}


def _run_rows(db, uid):
    if not inspect(db.connection()).has_table("tg_sequence_runs"):
        return []
    return db.execute(text("""
        SELECT r.id, r.started_at, r.sequence_version_id, v.version_no, v.status AS version_status, s.code, s.name, b.code AS bot_code
        FROM tg_sequence_runs r
        JOIN tg_contacts c ON c.id = r.contact_id
        JOIN tg_bot_instances b ON b.id = c.bot_instance_id
        JOIN tg_sequence_versions v ON v.id = r.sequence_version_id
        JOIN tg_sequences s ON s.id = v.sequence_id
        WHERE c.user_id = :uid ORDER BY r.started_at DESC
    """), {"uid": uid.hex if db.get_bind().dialect.name == "sqlite" else str(uid)}).mappings().all()


def _graph(db, run):
    return db.execute(text("""
        SELECT s.step_key, s.label, s.configuration, c.body_source, d.status, d.sent_at, d.error_message
        FROM tg_sequence_steps s
        LEFT JOIN tg_content_items c ON c.id = s.content_item_id
        LEFT JOIN tg_step_deliveries d ON d.run_id = :run AND d.step_key = s.step_key
        WHERE s.sequence_version_id = :version AND s.enabled
            AND s.kind IN ('MESSAGE','PHOTO','VIDEO','VIDEO_NOTE','VOICE')
        ORDER BY s.position
    """), {"run": run["id"], "version": run["sequence_version_id"]}).mappings().all()


def _date(value):
    return datetime.fromisoformat(value) if isinstance(value, str) else value


def funnels(db, user_id):
    events = list(db.scalars(select(Event).where(Event.user_id == user_id,
        Event.event_type.in_(START + SENT + ("browser_page", "campaign_skipped", "campaign_opportunity")))
        .order_by(Event.occurred_at, Event.id)))
    reading = set(db.scalars(select(CourseEvent.event_type).where(CourseEvent.user_id == user_id,
        CourseEvent.course_code == "intensive",
        CourseEvent.event_type.in_(("intensive_onepage_open", "intensive_onepage_end")))))
    opened = "intensive_onepage_open" in reading or bool(db.scalar(select(AttributionEvent.id).where(
        AttributionEvent.user_id == user_id, AttributionEvent.event_type == "intensive_personal_link_open").limit(1)))
    direct = {}
    history = []
    clicks = {}
    for event in events:
        data = event.metadata_json or {}
        code = data.get("post_code")
        if (event.event_type in START and event.event_type != "start_first") or (event.event_type == "campaign_direct_sent" and
                (code == "W4" or code in direct)):
            history.append({"code": code, "kind": event.event_type, "occurred_at": utc(event.occurred_at),
                            "title": "Уже купил" if code == "W4" else ENTRY.get(code) or "Вход в бот"})
        if event.event_type == "campaign_direct_sent" and code in ENTRY:
            direct.setdefault(code, event.occurred_at)
        if event.event_type == "browser_page":
            code = source_data(event)[3]
            if code:
                clicks.setdefault(code, set()).add(safe_url(data.get("page_url")))
    result = []
    for run in _run_rows(db, user_id):
        graph = _graph(db, run)
        is_main = run["code"] == MAIN and any(row["step_key"] == "W5" for row in graph)
        steps = {}
        if is_main:
            contents = dict(db.execute(text("""
                SELECT code, body_source FROM tg_content_items
                WHERE code IN ('tpl_onepage_w1_tg','tpl_onepage_w3_tg')
            """)).all())
            for code, title in ENTRY.items():
                body = contents.get("tpl_onepage_" + code.lower() + "_tg")
                urls = destinations(body, {})
                if code == "W1":
                    channel = "https://max.ru/id230409966750_biz" if run["bot_code"] == "max" else "https://t.me/Fitness_Talks"
                    if run["bot_code"] == "max":
                        urls = [channel if url.startswith("https://t.me/Fitness_Talks") else url for url in urls]
                    urls = list(dict.fromkeys([*urls, channel]))
                steps[code] = _step(code, title, "entry", direct.get(code), urls=urls,
                                    clicks=clicks.get(code, ()))
        skipped = {SKIPPED.get(e.metadata_json.get("family")) for e in events
                   if e.event_type in ("campaign_skipped", "campaign_opportunity")
                   and e.metadata_json.get("run_id") == run["id"]}
        for row in graph:
            config = _configuration(row["configuration"])
            code = config.get("post_code") or row["step_key"]
            slot = SLOTS.get(code, code) if is_main else code
            if slot in steps and steps[slot]["status"] != "pending":
                continue
            stage = "day1" if slot in ("W5", "W6", "W7", "W9") else "day2" if slot == "W10" else "day3" if slot == "W11" else "other"
            receipt = _date(row["sent_at"]) if row["status"] == "sent" else None
            item = _step(code, row["label"], stage, receipt, slot in skipped,
                         destinations(row["body_source"], config), clicks.get(code, ()))
            if row["status"] in ("failed", "error"):
                item.update(status="error", reason="Ошибка доставки")
            steps[slot] = item
        items = list(steps.values())
        if is_main:
            items.extend(_step(None, "Свободное место", "other") | {"status": "empty"}
                         for _ in range(max(0, 20 - len(items))))
        result.append({"id": run["id"], "code": run["code"], "title": run["name"],
                       "version": run["version_no"], "archived": run["version_status"] == "archived",
                       "platform": "max" if run["bot_code"] == "max" else "tg",
                       "steps": items, "history": history if is_main else [],
                       "opened": True if is_main and opened else None,
                       "finished": True if is_main and "intensive_onepage_end" in reading else None})
    return result
