"""Telegram's approved three-day edition of the one-page campaign."""
from sqlalchemy import select

from app.models import SequenceStep, TrackingEvent
from app.onepage_campaign import CAMPAIGN, campaign_version, family_received, before_message


POSTS = {
    "W1": "Навигация", "W3": "Приглашение", "W4": "Уже купил",
    "W5": "Дневник питания", "W6": "Два типа людей", "W6N": "Два типа людей, без подписки",
    "W7": "Не надо всё и сразу!", "W8": "Не надо всё и сразу! С подпиской",
    "W9": "Второй живот в подарок", "W10": "Пирамида похудения", "W11": "12 действий",
}


def code(post):
    return "tpl_onepage_" + post.lower() + "_tg"


def prepared(session, *, enabled=False):
    version = campaign_version(session, "welcome_intensive")
    if not version:
        return False
    first = session.scalar(select(SequenceStep).where(
        SequenceStep.sequence_version_id == version.id).order_by(SequenceStep.position))
    return first.configuration.get("first_days") is True and (not enabled or first.configuration.get("campaign_live") is True)


def active(session):
    return prepared(session, enabled=True)


def build_graph():
    steps, edges = [], []

    def node(key, kind, label, content=None, delay=None, **config):
        steps.append(dict(step_key=key, position=len(steps) + 1, kind=kind, label=label,
                          content_code=content, delay_seconds=delay, next_step_key=None,
                          configuration={"campaign": CAMPAIGN, **config}, enabled=True))

    def edge(key, dest, branch="default"):
        edges.append(dict(from_step_key=key, to_step_key=dest, target_sequence_code=None,
                          branch_key=branch, label=branch, condition={}, priority=0, enabled=True))

    def delay(key, seconds, dest):
        node(key, "DELAY", f"+{seconds // 60} мин от первого входа", delay=seconds,
             anchor_step="run_started_at", **({"first_days": True, "campaign_live": False} if not steps else {}))
        edge(key, dest)

    def check(key, label, yes, no):
        node(key, "CONDITION", label, condition="first_days_" + key)
        edge(key, yes, "true")
        edge(key, no, "false")

    def message(post, dest, family, buttons=None):
        node(post, "MESSAGE", POSTS[post], code(post), family_id=family, post_code=post,
             link_preview=False, media_separate=True, buttons=buttons or [])
        edge(post, dest)

    delay("wait15", 900, "diary")
    check("diary", "Статья не открыта?", "W5", "wait3")
    message("W5", "wait3", "diary")
    delay("wait3", 10800, "types")
    check("types", "Статья всё ещё не открыта?", "types_prompt", "wait6")
    check("types_prompt", "Подтверждено отсутствие подписки?", "W6N", "W6")
    buttons = [{"text": "Дочитать статью", "url": "{{personal_intensive_url}}"},
               {"text": "К заданиям в канале", "url": "https://t.me/Fitness_Talks/260"}]
    for post in ("W6", "W6N"):
        message(post, "wait6", "two_types", buttons)
    delay("wait6", 21600, "tasks")
    check("tasks", "Нужны задания и не исчерпан лимит?", "tasks_prompt", "wait12")
    check("tasks_prompt", "Подтверждено отсутствие подписки?", "W8", "W7")
    for post in ("W7", "W8"):
        message(post, "wait12", "tasks")
    delay("wait12", 43200, "W9")
    message("W9", "wait24", "second_belly")
    delay("wait24", 86400, "W10")
    message("W10", "wait48", "pyramid", [{"text": "Узнать что в мастер-классе",
                                         "url": "{{personal_masterclass_url}}"}])
    delay("wait48", 172800, "W11")
    message("W11", "stop", "twelve_changes")
    node("stop", "STOP", "Конец согласованной части")
    return {"schema_version": 1, "sequence": {"code": "welcome_intensive", "status": "published",
            "name": "Главная цепочка в боте", "description": "Telegram · до 12 действий включительно"},
            "steps": steps, "edges": edges}


def evaluate(session, run, contact, step, sender):
    if step.step_key in {"types_prompt", "tasks_prompt"}:
        return run.context.get("campaign_subscribed") is False
    facts, subscribed = before_message(session, run, contact, step, sender)
    if step.step_key in {"diary", "types"}:
        needed = not facts["opened"]
        if not needed:
            family = "diary" if step.step_key == "diary" else "two_types"
            mark(session, run, contact, "campaign_skipped", family)
        return needed
    both_sent = all(family_received(session, contact, family) for family in ("diary", "two_types"))
    if facts.get("finished") and subscribed is True:
        mark(session, run, contact, "campaign_opportunity", "finished_subscribed")
        return False
    return not both_sent and facts["opened"] and not (facts.get("finished") and subscribed is None)


def mark(session, run, contact, kind, family):
    session.add(TrackingEvent(contact_id=contact.id, user_id=contact.user_id,
                telegram_user_id=contact.telegram_user_id, event_type=kind,
                deduplication_key=f"{run.id}:{kind}:{family}",
                metadata_json={"campaign": CAMPAIGN, "run_id": run.id, "family": family}))


def prepare(session, messages, photo_id, expected_version):
    """Stage approved messages and the inactive graph through the versioned editor."""
    import json
    from app.content_formatting import validate_telegram_html, content_is_runtime_ready
    from app.graph_authoring import GraphDraftIn, GraphPublishIn, load_source, save_draft, publish_draft
    from app.models import ContentItem
    from app.onepage_campaign import live

    sequence = "welcome_intensive"
    source = load_source(session, sequence)
    if source["published"]["version"] != expected_version or source["draft"] or live(session):
        raise ValueError("The live graph or draft changed")
    if set(messages) != set(POSTS) or not photo_id:
        raise ValueError("Incomplete approved set")
    for post, title in POSTS.items():
        item = messages[post]
        body = item["body"]
        validate_telegram_html(body)
        if not body.strip() or len(body) > 4096:
            raise ValueError(f"Invalid message {post}")
        current = session.scalar(select(ContentItem).where(ContentItem.code == code(post)))
        if current:
            if current.body_source != body or not content_is_runtime_ready(current):
                raise ValueError(f"Existing editorial revision: {post}")
            continue
        session.add(ContentItem(code=code(post), title=title, body_source=body,
                    purpose=f"Главная цепочка в боте. {title}.",
                    writer_brief="Использовать утверждённый текст и персональные ссылки. Правки согласовать.",
                    origin_system="obsidian_onepage_campaign", origin_block_id=str(item["id"]),
                    editorial_status="approved", status="published", source_format="telegram_html",
                    media_kind="photo" if post == "W9" else None,
                    telegram_file_id=photo_id if post == "W9" else None))
    session.flush()
    revision = {key: source["published"][key] for key in ("version", "sha256")}
    draft = save_draft(session, sequence, GraphDraftIn(source=json.dumps(build_graph(), ensure_ascii=False),
                       expected_published=revision, expected_draft=None))
    draft_revision = {key: draft["draft"][key] for key in ("version", "sha256")}
    return publish_draft(session, sequence, GraphPublishIn(
        expected_published=revision, expected_draft=draft_revision))["published"]["version"]
