from __future__ import annotations

from collections import defaultdict, deque
import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BotRoute, ContentItem, Sequence, SequenceEdge, SequenceStep, SequenceVersion
from app.masterclass_triggers import TRIGGERS
from app.content_formatting import is_placeholder_text
from app.content_authoring import authoring_payload, content_usages
from app.public_menu import COMMAND_CONTENT


SYSTEM_COMPONENTS: dict[str, dict[str, str]] = {
    "telegram.start": {
        "name": "Вход пользователя в Telegram",
        "description": "Принимает /start или специальную ссылку и запускает настроенный маршрут.",
        "source_ref": "telegram-bot/service/app/main.py:process_update",
    },
    "crm.identity.resolve": {
        "name": "Связать Telegram с клиентом CRM",
        "description": "Находит или создаёт клиента и связывает Telegram ID с единым user_id.",
        "source_ref": "telegram-bot/service/app/main.py:_upsert_contact",
    },
    "attribution.resolve": {
        "name": "Определить источник",
        "description": "Разбирает токен ссылки и при первом посещении сохраняет источник и назначает связанные теги. Повторный /start источник не перезаписывает.",
        "source_ref": "telegram-bot/service/app/main.py:process_update",
    },
    "maintenance.gate": {
        "name": "Ограничить работу на время ремонта",
        "description": "Разрешает полную логику только двум аккаунтам владельца; остальных сохраняет в лист ожидания и останавливает до запуска цепочек.",
        "source_ref": "telegram-bot/service/app/maintenance.py",
    },
    "subscription.check": {
        "name": "Проверить подписку",
        "description": "Системная операция проверки текущего статуса подписки.",
        "source_ref": "telegram-bot/service/app/engine.py:advance_run",
    },
    "purchase.lifecycle": {
        "name": "Событие владения мастер-классом",
        "description": "Привязка покупателя или активный ACCESS_MASTERCLASS один раз останавливают все сообщения до покупки.",
        "source_ref": "telegram-bot/service/app/customer_lifecycle.py",
    },
}

TELEGRAM_MODULES_PATH = Path(__file__).with_name("telegram-global-modules.json")


def load_global_modules(path: Path = TELEGRAM_MODULES_PATH) -> tuple[dict[str, Any], ...]:
    """Load the generated Telegram projection; the TOML registry remains canonical."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Cannot read generated Telegram modules from {path}") from exc
    if payload.get("schema_version") != 1 or not isinstance(payload.get("modules"), list):
        raise RuntimeError(f"Generated Telegram modules have an unsupported schema: {path}")
    required = {"code", "name", "status", "module_id", "card", "order"}
    modules = payload["modules"]
    if any(not isinstance(module, dict) or set(module) != required for module in modules):
        raise RuntimeError(f"Generated Telegram modules have an invalid entry: {path}")
    if any(
        not all(isinstance(module[key], str) and module[key] for key in required - {"order"})
        or not isinstance(module["order"], int)
        for module in modules
    ):
        raise RuntimeError(f"Generated Telegram modules have invalid values: {path}")
    codes = [module["code"] for module in modules]
    orders = [module["order"] for module in modules]
    if len(codes) != len(set(codes)) or len(orders) != len(set(orders)):
        raise RuntimeError(f"Generated Telegram modules contain duplicates: {path}")
    if modules != sorted(modules, key=lambda item: (item["order"], item["code"])):
        raise RuntimeError(f"Generated Telegram modules are not deterministic: {path}")
    return tuple(modules)


TELEGRAM_MODULES = load_global_modules()

# Исполнитель start_router проходит правила строго сверху вниз. Текстовая проекция
# админки обязана показывать те же условия и выходы; тесты проверяют соответствие.
START_ROUTER_RULES: tuple[tuple[str, bool, str], ...] = (
    ("has_masterclass", True, "masterclass_owned"),
    ("is_first_visit", True, "launch_welcome"),
    ("day_four_sent", True, "intensive_complete"),
    ("has_active_welcome_run", True, "intensive_waiting"),
    ("welcome_ever_started", False, "launch_welcome"),
    ("__default__", True, "legacy_update"),
)


def module_overview_graph(_: Session) -> dict[str, Any]:
    nodes = [{
        "id": f"module:{module['code']}", "kind": "module", "label": module["name"],
        "subtitle": module["status"], "module_code": module["code"],
        "details": {"Код": module["code"], "Статус": module["status"], "Канон": module["card"]},
    } for module in TELEGRAM_MODULES]
    nodes.append({
        "id": "event:masterclass_owned", "kind": "event", "label": "Покупатель определён",
        "subtitle": "M-link или ACCESS_MASTERCLASS", "module_code": "postpurchase_masterclass",
        "details": {"Действие": "Единоразово остановить presale-run и поставить post-purchase события"},
    })
    edges = [
        {"id": "modules:start-welcome", "source": "module:start_attribution", "target": "module:welcome_intensive", "label": "Запустить Welcome", "branch": "default"},
        {"id": "modules:welcome-prepurchase", "source": "module:welcome_intensive", "target": "module:prepurchase_nurture", "label": "Завершён без покупки", "branch": "false"},
        {"id": "modules:event-stop-welcome", "source": "event:masterclass_owned", "target": "module:welcome_intensive", "label": "Остановить активный run", "branch": "stop"},
        {"id": "modules:event-stop-prepurchase", "source": "event:masterclass_owned", "target": "module:prepurchase_nurture", "label": "Остановить активный run", "branch": "stop"},
        {"id": "modules:event-postpurchase", "source": "event:masterclass_owned", "target": "module:postpurchase_masterclass", "label": "Поставить нужные сообщения", "branch": "event"},
        {"id": "modules:postpurchase-postmasterclass", "source": "module:postpurchase_masterclass", "target": "module:postmasterclass_nurture", "label": "После 7-го дня; пока отключено", "branch": "default"},
    ]
    return {"level": "overview", "title": "Глобальные модули Telegram-бота", "description": "Каждый модуль раскрывается в автоматически построенную текстовую последовательность входов, условий и выходов.", "nodes": nodes, "edges": edges, "issues": []}


def start_attribution_graph(session: Session) -> dict[str, Any]:
    usage_map = content_usages(session)

    def node(node_id: str, kind: str, label: str, subtitle: str, position: int, content_code: str | None = None, **details: Any) -> dict[str, Any]:
        result = {"id": node_id, "kind": kind, "label": label, "subtitle": subtitle, "position": position, "details": details}
        if content_code:
            item = session.scalar(select(ContentItem).where(ContentItem.code == content_code))
            if item:
                result["content"] = authoring_payload(item, usage_map.get(item.code, []))
        return result

    nodes = [
        node("entry_rule", "entry", "Создать/импортировать правило", "Админка ссылок", 1, Канон="LEAD_ENTRY_OWNER_REQUIREMENTS.md"),
        node("entry_link", "entry", "Открыта bot/go/legacy/invite ссылка", "Обычный вход", 2, Источники="t.me, go., LeadTeh UUID, channel invite"),
        node("entry_buyer", "entry", "Специальная ссылка покупателя", "Одноразовый CRM token", 3, Статус="M-link реализован; test-only"),
        node("telegram_start", "entry", "Нажата кнопка Start", "Telegram /start", 4, Исполнение="app/main.py:process_update"),
        node("identity", "technical", "Найти contact и CRM user", "Идентификация", 5, Хранение="tg_contacts / messenger_accounts"),
        node("attribution", "technical", "Распознать источник и first-touch", "Сохранить до заглушки; не перезаписывать повторным Start", 6, Хранение="tg_tracking_* / attribution_events / user_tags"),
        node("purchase_fact", "technical", "Тихо определить наличие мастер-класса", "Платёж или активное право ACCESS_MASTERCLASS", 7, Исполнение="app/start_router.py"),
        node("maintenance_gate", "condition", "Разрешён полный доступ во время ремонта?", "Только два Telegram ID владельца", 8, Исполнение="app/maintenance.py"),
        node("maintenance_notice", "message", "Сообщить о ремонте и сохранить в лист ожидания", "Нажмите, чтобы изменить текст", 9, "tpl_maintenance_notice", Хранение="tg_contacts.status / tg_tracking_events"),
        node("exit_maintenance", "module_exit", "Стоп до окончания ремонта", "Источник и покупка определены; Welcome ещё не начат", 10, Результат="maintenance_waitlist"),
        node("has_masterclass", "condition", "По сохранённому результату мастер-класс куплен?", "Решение после maintenance gate", 11, Исполнение="app/start_router.py"),
        node("send_buyer", "message", "Отправить пост: мастер-класс куплен", "Нажмите, чтобы изменить текст", 12, "tpl_start_masterclass_owned", Контент="tg_content_items"),
        node("exit_buyer", "module_exit", "Стоп", "Остановить Welcome/pre-purchase; нового не запускать", 13, Результат="Существующие post-purchase процессы не меняются"),
        node("first_visit", "condition", "Первое полноценное посещение бота?", "main_scenario_seen_at; заглушка его не выставляет", 14, Хранение="messenger_accounts"),
        node("day_four_sent", "condition", "Четвёртый материал отправлен?", "Успешная доставка обязательного шага", 15, Хранение="tg_step_deliveries"),
        node("send_complete", "message", "Отправить оглавление завершённого интенсива", "Только после Дня 4; нажмите, чтобы изменить текст", 16, "tpl_intensive_entry_delivered", Контент="tg_content_items"),
        node("exit_complete", "module_exit", "Стоп", "Интенсив не перезапускать", 17, Результат="Текущие другие цепочки не меняются"),
        node("welcome_run_active", "condition", "Есть active/waiting Welcome run?", "Только welcome_intensive", 18, Хранение="tg_sequence_runs"),
        node("send_waiting", "message", "Сообщить, что посты идут по расписанию", "Показать фактическое время следующего материала", 19, "tpl_intensive_entry_continue", Источник_времени="tg_sequence_runs.next_action_at"),
        node("exit_waiting", "module_exit", "Стоп", "Welcome run продолжает расписание", 20, Запрещено="Не менять current_step_key и next_action_at"),
        node("welcome_ever_started", "condition", "Новый Welcome когда-либо запускался?", "Run текущей версии; старый LeadTeh не считается", 21, Хранение="tg_sequence_runs / tg_sequence_versions"),
        node("exit_welcome", "module_exit", "Перейти в Welcome", "Кружок → персональный вход в интенсив → расписание", 22, Следующий_модуль="welcome_intensive"),
        node("send_legacy", "message", "Показать старому участнику обновлённый интенсив", "Все четыре части открыты; отдельный run не создаётся", 23, "tpl_intensive_entry_legacy_update", Контент="tg_content_items"),
        node("exit_legacy", "module_exit", "Стоп", "Старый участник получил актуальные ссылки", 24, Результат="Открытый интенсив и программа мастер-класса"),
    ]
    edges = [
        {"id": "e01", "source": "entry_rule", "target": "entry_link", "label": "Опубликовать", "branch": "default"},
        {"id": "e02", "source": "entry_link", "target": "telegram_start", "label": "Открыть бот", "branch": "default"},
        {"id": "e03", "source": "telegram_start", "target": "identity", "label": "Update", "branch": "default"},
        {"id": "e04", "source": "entry_buyer", "target": "identity", "label": "Связать с CRM", "branch": "default"},
        {"id": "e05", "source": "identity", "target": "attribution", "label": "Далее", "branch": "default"},
        {"id": "e05a", "source": "attribution", "target": "purchase_fact", "label": "Источник сохранён", "branch": "default"},
        {"id": "e05d", "source": "purchase_fact", "target": "maintenance_gate", "label": "Факт определён", "branch": "default"},
        {"id": "e05e", "source": "maintenance_gate", "target": "has_masterclass", "label": "Да", "branch": "true"},
        {"id": "e05b", "source": "maintenance_gate", "target": "maintenance_notice", "label": "Нет", "branch": "false"},
        {"id": "e05c", "source": "maintenance_notice", "target": "exit_maintenance", "label": "Сохранено и отправлено", "branch": "default"},
        {"id": "e07", "source": "has_masterclass", "target": "send_buyer", "label": "Да", "branch": "true"},
        {"id": "e08", "source": "send_buyer", "target": "exit_buyer", "label": "Отправлено", "branch": "default"},
        {"id": "e09", "source": "has_masterclass", "target": "first_visit", "label": "Нет", "branch": "false"},
        {"id": "e10", "source": "first_visit", "target": "exit_welcome", "label": "Да", "branch": "true"},
        {"id": "e11", "source": "first_visit", "target": "day_four_sent", "label": "Нет", "branch": "false"},
        {"id": "e12", "source": "day_four_sent", "target": "send_complete", "label": "Да", "branch": "true"},
        {"id": "e13", "source": "send_complete", "target": "exit_complete", "label": "Отправлено", "branch": "default"},
        {"id": "e14", "source": "day_four_sent", "target": "welcome_run_active", "label": "Нет", "branch": "false"},
        {"id": "e15", "source": "welcome_run_active", "target": "send_waiting", "label": "Да", "branch": "true"},
        {"id": "e16", "source": "send_waiting", "target": "exit_waiting", "label": "Отправлено", "branch": "default"},
        {"id": "e17", "source": "welcome_run_active", "target": "welcome_ever_started", "label": "Нет", "branch": "false"},
        {"id": "e18", "source": "welcome_ever_started", "target": "exit_welcome", "label": "Нет", "branch": "false"},
        {"id": "e19", "source": "welcome_ever_started", "target": "send_legacy", "label": "Да", "branch": "true"},
        {"id": "e20", "source": "send_legacy", "target": "exit_legacy", "label": "Отправлено", "branch": "default"},
    ]
    from app.config import get_settings
    from app.temporary_entry import CONTENT_CODE, CIRCLE_CODE, NAVIGATION_CODE, NAVIGATION_TAG_NAME, REPEAT_OFFER_CODE, ENTRY_RULES, POOL_NAME, navigation_content
    active_navigation = navigation_content(session, "telegram")
    navigation_code = active_navigation.code if active_navigation else NAVIGATION_CODE
    enabled = get_settings().temporary_intensive_entry_enabled
    from app.first_days import active, code
    first_days = enabled and active(session)
    if first_days:
        navigation_code = code("W1")
    nodes.extend([
        node("temporary_gate", "condition", "Временный вход включён?", "TEMPORARY_INTENSIVE_ENTRY_ENABLED", 25, Включён=enabled),
        node("temporary_silent", "module_exit", "Не отправлять приглашение", "Блокировка или стоп-метка", 26),
        node("temporary_pool", "action", "Отметить временную группу", POOL_NAME, 27, Хранение="user_tags; общий user_id"),
        node("temporary_navigation_seen", "condition", "Навигация уже получена?", NAVIGATION_TAG_NAME + "; учитывать прежние доставки", 28),
        node("temporary_navigation", "message", "Отправить навигацию", "Персональные ссылки; preview выключен", 28, navigation_code),
        node("temporary_pin", "action", "Закрепить навигацию", "Telegram: pin_message; MAX: без закрепления", 29),
        node("temporary_circle_seen", "condition", "Приветственный кружок уже получен?", "Успешная доставка семьи entry_circle", 30),
        node("temporary_circle", "message", "Старый приветственный кружок", "Исходный video_note, не конвертация обычного ролика", 30, CIRCLE_CODE),
        node("temporary_article", "message", "Приглашение к статье" if first_days else "Отправить текст статьи и кнопку",
             "Первый Start запускает граф до 12 действий" if first_days else "Читать прямо сейчас; персональная ссылка",
             30, code("W3") if first_days else CONTENT_CODE),
        node("temporary_video_seen", "condition", "Анонс уже успешно отправлялся?", "Общий user_id; доставка статьи или прежнего видео, не заглушки", 30),
        node("temporary_repeat_article", "message", "Только приглашение" if first_days else "Анонс с припиской о Мастер-классе, без кнопки",
             "Без повторного запуска" if first_days else "Текст статьи; приписка из отдельного слота",
             31, code("W3") if first_days else REPEAT_OFFER_CODE),
        node("temporary_exit", "module_exit", "Не запускать старые рассылки", "Пауза Welcome, продающих цепочек и broadcast", 29),
    ])
    next(edge for edge in edges if edge["id"] == "e05a")["target"] = "temporary_gate"
    edges.append({"id": "temporary_off", "source": "temporary_gate", "target": "purchase_fact", "label": "Нет", "branch": "false"})
    labels = {"blocked": "Контакт заблокирован или остановлен?", "has_masterclass": "Мастер-класс куплен или доступен?", "stop_presale": "Есть стоп-метка до покупки?"}
    targets = {"silent": "temporary_silent", "normal": "purchase_fact"}
    previous = "temporary_gate"
    for index, (fact, decision) in enumerate(ENTRY_RULES):
        node_id = f"temporary_{fact}"
        nodes.append(node(node_id, "condition", labels[fact], "app/temporary_entry.py: ENTRY_RULES", 30 + index))
        edges.append({"id": f"temporary_rule_{index}", "source": previous, "target": node_id, "label": "Да" if index == 0 else "Нет", "branch": "true" if index == 0 else "false"})
        edges.append({"id": f"temporary_yes_{index}", "source": node_id, "target": targets[decision], "label": "Да", "branch": "true"})
        previous = node_id
    edges.extend([
        {"id": "temporary_eligible", "source": previous, "target": "temporary_pool", "label": "Нет", "branch": "false"},
        {"id": "temporary_send", "source": "temporary_pool", "target": "temporary_navigation_seen", "label": "Сохранено", "branch": "default"},
        {"id": "temporary_nav_first", "source": "temporary_navigation_seen", "target": "temporary_navigation", "label": "Нет", "branch": "false"},
        {"id": "temporary_nav_skip", "source": "temporary_navigation_seen", "target": "temporary_video_seen", "label": "Да", "branch": "true"},
        {"id": "temporary_pin_nav", "source": "temporary_navigation", "target": "temporary_pin", "label": "Отправлено", "branch": "default"},
        {"id": "temporary_video", "source": "temporary_pin", "target": "temporary_video_seen", "label": "Далее", "branch": "default"},
        {"id": "temporary_video_first", "source": "temporary_video_seen", "target": "temporary_circle_seen", "label": "Нет", "branch": "false"},
        {"id": "temporary_video_repeat", "source": "temporary_video_seen", "target": "temporary_repeat_article", "label": "Да", "branch": "true"},
        {"id": "temporary_circle_skip", "source": "temporary_circle_seen", "target": "temporary_article", "label": "Да", "branch": "true"},
        {"id": "temporary_circle_send", "source": "temporary_circle_seen", "target": "temporary_circle", "label": "Нет", "branch": "false"},
        {"id": "temporary_circle_done", "source": "temporary_circle", "target": "temporary_article", "label": "Отправлено", "branch": "default"},
        {"id": "temporary_repeat_stop", "source": "temporary_repeat_article", "target": "temporary_exit", "label": "Отправлено", "branch": "default"},
        {"id": "temporary_stop", "source": "temporary_article", "target": "temporary_exit", "label": "Отправлено", "branch": "default"},
    ])
    from app.temporary_entry import FOLLOWUP_CODE
    if first_days:
        nodes.append(node("first_days_owned", "message", "Ссылка на статью и кабинет", "Уже купил", 32, code("W4")))
        nodes.append(node("first_days_start", "module_exit", "Главная цепочка в боте",
                          "Первый явный Start → welcome_intensive; повторный вход не запускает граф", 33))
        next(edge for edge in edges if edge["id"] == "temporary_yes_1")["target"] = "first_days_owned"
        next(edge for edge in edges if edge["id"] == "temporary_stop")["target"] = "first_days_start"
        edges.append({"id": "first_days_buyer_exit", "source": "first_days_owned", "target": "exit_buyer",
                      "label": "Без рассылки", "branch": "default"})
    followup = session.scalar(select(SequenceVersion).join(Sequence).where(
        Sequence.code == FOLLOWUP_CODE, SequenceVersion.status == "published"))
    if followup:
        nodes.append(node("permission_grant", "entry", "Telegram подтвердил разрешение писать", "Серверное событие; не клиентский ответ", len(nodes)+1))
        actual = sequence_graph(session, FOLLOWUP_CODE)
        for projected in actual["nodes"]:
            nodes.append({**projected, "id": "permission:" + projected["id"]})
        edges.append({"id":"permission_start","source":"permission_grant","target":"permission:wait","label":"Сохранить ожидание","branch":"default"})
        for projected in actual["edges"]:
            edges.append({**projected,"id":"permission:"+projected["id"],"source":"permission:"+projected["source"],"target":"permission:"+projected["target"]})
    for command, row in COMMAND_CONTENT.items():
        nodes.append(node(f"menu_{command[1:]}", "message", command, row[3], len(nodes) + 1, navigation_code if row[0] == NAVIGATION_CODE else row[0]))
    nodes.append(node("menu_guide", "entry", "/guide", "Тот же сценарий, что /start", len(nodes) + 1))
    edges.append({"id": "menu_guide_start", "source": "menu_guide", "target": "telegram_start", "label": "Общий Start", "branch": "default"})
    return {"level": "module", "module_code": "start_attribution", "title": "1. Старт и атрибуция", "status": "Временный вход — единая статья" if enabled else "Обычный вход", "description": "Временный маршрут использует общие правила Telegram/MAX; покупатели сохраняют служебный вход, блокировки и стоп-метки исключают приглашение. Старые маркетинговые доставки при включённом режиме на паузе.", "nodes": nodes, "edges": edges, "issues": []}


def apps_menu_graph(session: Session) -> dict[str, Any]:
    usage_map = content_usages(session)
    admin_content = session.scalar(select(ContentItem).where(ContentItem.code == "tpl_apps_strength_admin"))
    nodes = [
        {"id": "apps_entry", "kind": "module_entry", "label": "Открыта общая ссылка приложения", "subtitle": "apps / dqs / training / metabolism / recipes", "position": 1, "details": {"Tracking": "Не применяется", "Welcome": "Не запускается"}},
        {"id": "apps_identity", "kind": "condition", "label": "Найти пользователя по Telegram ID", "subtitle": "Существующий messenger_accounts либо новый пустой профиль", "position": 2, "details": {"Источник": "messenger_accounts.platform_user_id"}},
        {"id": "apps_access", "kind": "condition", "label": "Есть действующий доступ?", "subtitle": "Только active user_accesses", "position": 3, "details": {"Источник": "resources + user_accesses"}},
        {"id": "apps_buttons", "kind": "message", "label": "Показать доступные приложения", "subtitle": "Одна кнопка или меню всех приложений", "position": 4, "details": {"Безопасность": "Mini App повторно проверяет initData и доступ"}},
        {"id": "apps_denied", "kind": "message", "label": "Сообщить, что доступа нет", "subtitle": "Кнопка «Написать мне»", "position": 5, "details": {"Доступ": "Не выдаётся этим модулем"}},
        {"id": "apps_refresh", "kind": "action", "label": "Обновить", "subtitle": "Повторно прочитать права и изменить то же сообщение", "position": 6, "details": {"Telegram API": "editMessageText"}},
        {"id": "apps_exit", "kind": "module_exit", "label": "Открыть Mini App", "subtitle": "Серверная проверка Telegram initData", "position": 7, "details": {"Результат": "Приложение или отказ"}},
        {"id": "apps_admin_entry", "kind": "module_entry", "label": "Открыта служебная ссылка администратора", "subtitle": "/start training_admin", "position": 8, "details": {"Доступ": "Только через серверную admin-session"}},
        {"id": "apps_admin_message", "kind": "message", "label": "Открыть мобильную админку тренировок", "subtitle": "Служебная ссылка на экран входа", "position": 9, "details": {"Контент": "tpl_apps_strength_admin", "Ссылка": "/admin/strength?mobile=1", "Граница доступа": "Серверная admin-сессия, а не секретность ссылки"}},
        {"id": "apps_admin_exit", "kind": "module_exit", "label": "Мобильная админка тренировок", "subtitle": "Поиск клиента и managed-режим", "position": 10, "details": {"Безопасность": "Админская сессия и серверная проверка каждого API"}},
    ]
    if admin_content:
        nodes[-2]["content"] = authoring_payload(admin_content, usage_map.get(admin_content.code, []))
    nodes.extend([
        {"id": "strength_completed", "kind": "event", "label": "Клиент заполнил рабочий факт тренировки", "subtitle": "Только собственный вход клиента; один раз на session_id", "position": 11, "details": {"Источник": "backend/app/strength_completion.py", "Факт": "tg_tracking_events: strength_workout_completed"}},
        {"id": "strength_owner_alert", "kind": "message", "label": "Потренил:", "subtitle": "Служебные факты Сергею в оба аккаунта", "position": 12, "details": {"Контент": "Технический payload: имя, дата, шаблон, первый факт по МСК и ссылка на журнал клиента", "Очередь": "masterclass_notifications", "Квитанции": "tg_owner_payment_alert_deliveries", "Маршрут": "STRENGTH_COMPLETION_BOT_ROLE / STRENGTH_COMPLETION_RECIPIENT_IDS"}},
    ])
    edges = [
        {"id": "apps:strength-completed", "source": "strength_completed", "target": "strength_owner_alert", "label": "strength_workout_completed", "branch": "event"},
        {"id": "apps:1", "source": "apps_entry", "target": "apps_identity", "label": "Telegram update", "branch": "default"},
        {"id": "apps:2", "source": "apps_identity", "target": "apps_access", "label": "user_id определён", "branch": "default"},
        {"id": "apps:3", "source": "apps_access", "target": "apps_buttons", "label": "Да", "branch": "true"},
        {"id": "apps:4", "source": "apps_access", "target": "apps_denied", "label": "Нет", "branch": "false"},
        {"id": "apps:5", "source": "apps_buttons", "target": "apps_exit", "label": "Нажато приложение", "branch": "default"},
        {"id": "apps:6", "source": "apps_buttons", "target": "apps_refresh", "label": "Нажато «Обновить»", "branch": "refresh"},
        {"id": "apps:7", "source": "apps_refresh", "target": "apps_access", "label": "То же сообщение", "branch": "default"},
        {"id": "apps:8", "source": "apps_admin_entry", "target": "apps_admin_message", "label": "Telegram update", "branch": "admin"},
        {"id": "apps:9", "source": "apps_admin_message", "target": "apps_admin_exit", "label": "Нажата кнопка", "branch": "default"},
    ]
    return {"level": "module", "module_code": "apps_menu", "title": "Мои приложения", "status": "Исполняемый служебный модуль", "description": "Общие короткие ссылки показывают только приложения с действующими серверными правами.", "nodes": nodes, "edges": edges, "issues": []}


def postpurchase_graph(session: Session) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    usage_map = content_usages(session)
    for index, trigger in enumerate(TRIGGERS, 1):
        event_id = f"event:{trigger['step_key']}"
        condition_id = f"condition:{trigger['step_key']}"
        message_id = trigger["step_key"]
        item = session.scalar(select(ContentItem).where(ContentItem.code == trigger["content_code"]))
        nodes.extend((
            {"id": event_id, "kind": "event", "label": trigger["trigger"], "subtitle": "Доменное событие или due-сигнал", "position": index * 3 - 2, "details": {"Источник": "backend/app/masterclass_routes.py", "Очередь": "masterclass_notifications", "Триггер": trigger["trigger"]}},
            {"id": condition_id, "kind": "condition", "label": "Проверить перед отправкой", "subtitle": trigger["condition"], "position": index * 3 - 1, "details": {"Точный факт": trigger["condition"], "Права": "user_accesses + resources", "Исполнение": "telegram-bot/service/app/masterclass_dispatch.py"}},
        ))
        message = {"id": message_id, "kind": "message", "label": trigger["title"], "subtitle": trigger["purpose"], "position": index * 3, "details": {"Получатель": trigger["recipient"], "Контент": trigger["content_code"], "Хранение": "tg_content_items", "Доставка": "masterclass_notifications → tg_manual_messages"}}
        if item:
            message["content"] = authoring_payload(item, usage_map.get(item.code, []))
        nodes.append(message)
        edges.extend((
            {"id": f"{message_id}:event", "source": event_id, "target": condition_id, "label": "Наступил срок", "branch": "event"},
            {"id": f"{message_id}:yes", "source": condition_id, "target": message_id, "label": "Да", "branch": "true"},
        ))
    nodes.append({"id": "postpurchase_exit", "kind": "module_exit", "label": "Цепочка мастер-класса завершена", "subtitle": "Следующий модуль пока отключён", "position": len(TRIGGERS) * 3 + 1, "details": {"Следующий модуль": "postmasterclass_nurture", "Статус": "disabled"}})
    if TRIGGERS:
        edges.append({"id": "postpurchase:exit", "source": TRIGGERS[-1]["step_key"], "target": "postpurchase_exit", "label": "Отправлено или безопасно пропущено", "branch": "default"})
    return {"level": "module", "module_code": "postpurchase_masterclass", "title": "4. После покупки мастер-класса", "status": "Событийный модуль · test-only", "description": "Каждая строка читается слева направо: событие → точная проверка → редактируемое сообщение. Ветка «нет» означает безопасный пропуск без отправки.", "nodes": nodes, "edges": edges, "issues": []}


def service_module_graph(module_code: str) -> dict[str, Any]:
    if module_code == "inbox":
        nodes = [
            {"id": "message", "kind": "entry", "label": "Получено обычное сообщение", "subtitle": "Telegram update", "details": {"Исполнение": "main.py:process_update"}},
            {"id": "store", "kind": "technical", "label": "Сохранить incoming", "subtitle": "Текст, caption или тип вложения", "details": {"Хранение": "tg_manual_messages"}},
            {"id": "timeline", "kind": "module_exit", "label": "Показать в ленте человека", "subtitle": "Вместе с автоматическими и ручными исходящими", "details": {"API": "/contacts/{id}/timeline"}},
            {"id": "reply", "kind": "entry", "label": "Ответ владельца", "subtitle": "Из карточки пользователя", "details": {"Доставка": "Telegram Bot API"}},
            {"id": "log_reply", "kind": "module_exit", "label": "Сохранить outgoing", "subtitle": "Статус и Telegram message ID", "details": {"Хранение": "tg_manual_messages"}},
        ]
        edges = [
            {"id": "inbox:1", "source": "message", "target": "store", "label": "Не Start", "branch": "default"},
            {"id": "inbox:2", "source": "store", "target": "timeline", "label": "Сохранено", "branch": "default"},
            {"id": "inbox:3", "source": "reply", "target": "log_reply", "label": "Отправлено/ошибка", "branch": "default"},
        ]
    else:
        nodes = [
            {"id": "draft", "kind": "entry", "label": "Создать draft", "subtitle": "Текст, медиа, кнопки и сегмент", "details": {"Хранение": "tg_broadcasts / tg_content_items"}},
            {"id": "preview", "kind": "technical", "label": "Посчитать аудиторию", "subtitle": "Точное число и sample", "details": {"Предохранитель": "maintenance allowlist"}},
            {"id": "confirm", "kind": "condition", "label": "Число получателей подтверждено?", "subtitle": "При изменении аудитории запуск отклоняется", "details": {"API": "launch / schedule"}},
            {"id": "deliver", "kind": "technical", "label": "Зафиксировать recipients и отправить", "subtitle": "Идемпотентно по broadcast + contact", "details": {"Хранение": "tg_broadcast_recipients"}},
            {"id": "result", "kind": "module_exit", "label": "Результаты и retry failed", "subtitle": "Sent/failed по каждому человеку", "details": {"Повтор": "только failed"}},
        ]
        edges = [
            {"id": "broadcast:1", "source": "draft", "target": "preview", "label": "Предпросмотр", "branch": "default"},
            {"id": "broadcast:2", "source": "preview", "target": "confirm", "label": "Показано владельцу", "branch": "default"},
            {"id": "broadcast:3", "source": "confirm", "target": "deliver", "label": "Да", "branch": "true"},
            {"id": "broadcast:4", "source": "confirm", "target": "preview", "label": "Нет/изменилось", "branch": "false"},
            {"id": "broadcast:5", "source": "deliver", "target": "result", "label": "Завершено", "branch": "default"},
        ]
    module = next(item for item in TELEGRAM_MODULES if item["code"] == module_code)
    return {"level": "module", "module_code": module_code, "title": module["name"], "status": module["status"], "description": "Автоматическая текстовая проекция исполняемой служебной логики.", "nodes": nodes, "edges": edges, "issues": []}


def module_graph(session: Session, module_code: str) -> dict[str, Any]:
    if module_code == "start_attribution":
        return start_attribution_graph(session)
    if module_code == "postpurchase_masterclass":
        return postpurchase_graph(session)
    if module_code == "apps_menu":
        return apps_menu_graph(session)
    if module_code in {"inbox", "broadcasts"}:
        return service_module_graph(module_code)
    if module_code in {"welcome_intensive", "prepurchase_nurture", "postmasterclass_nurture"}:
        return sequence_graph(session, module_code, "")
    module = next((item for item in TELEGRAM_MODULES if item["code"] == module_code), None)
    if not module:
        raise LookupError(module_code)
    return {"level": "module", "module_code": module_code, "title": module["name"], "status": module["status"], "description": "Подробная последовательность появится после фиксации и утверждения требований.", "nodes": [{"id": "module_draft", "kind": "module", "label": module["name"], "subtitle": module["status"], "details": {"Статус": module["status"], "Канон": module["card"]}}], "edges": [], "issues": [{"severity": "warning", "code": "module_not_designed", "message": "Подробная логика этого модуля ещё не утверждена."}]}


def component_for_step(step: SequenceStep) -> str | None:
    config = step.configuration or {}
    condition = config.get("condition") or config.get("key")
    if condition == "subscription_check":
        return "subscription.check"
    if condition == "has_product":
        return "purchase.check"
    return None


def version_for_sequence(session: Session, sequence: Sequence, status: str = "published") -> SequenceVersion | None:
    query = select(SequenceVersion).where(SequenceVersion.sequence_id == sequence.id)
    if status:
        preferred = session.scalar(query.where(SequenceVersion.status == status).order_by(SequenceVersion.version_no.desc()))
        if preferred:
            return preferred
    return session.scalar(query.order_by(SequenceVersion.version_no.desc()))


def graph_issues(session: Session, version: SequenceVersion) -> list[dict[str, str]]:
    steps = list(session.scalars(select(SequenceStep).where(SequenceStep.sequence_version_id == version.id, SequenceStep.enabled.is_(True))))
    edges = list(session.scalars(select(SequenceEdge).where(SequenceEdge.sequence_version_id == version.id, SequenceEdge.enabled.is_(True))))
    issues: list[dict[str, str]] = []
    if not steps:
        return [{"severity": "error", "code": "empty_sequence", "message": "В цепочке нет активных блоков."}]

    by_key = {step.step_key: step for step in steps}
    outgoing: dict[str, list[SequenceEdge]] = defaultdict(list)
    incoming: dict[str, int] = defaultdict(int)
    for edge in edges:
        if edge.from_step_key not in by_key:
            issues.append({"severity": "error", "code": "missing_source", "message": f"Связь начинается из отсутствующего блока {edge.from_step_key}."})
            continue
        if not edge.to_step_key and not edge.target_sequence_code:
            issues.append({"severity": "error", "code": "empty_target", "message": f"У связи из {edge.from_step_key} не задано продолжение."})
        if edge.to_step_key and edge.to_step_key not in by_key:
            issues.append({"severity": "error", "code": "missing_target", "message": f"Блок {edge.from_step_key} ведёт в отсутствующий блок {edge.to_step_key}."})
        if edge.target_sequence_code and not session.scalar(select(Sequence.id).where(Sequence.code == edge.target_sequence_code)):
            issues.append({"severity": "error", "code": "missing_sequence", "message": f"Блок {edge.from_step_key} ведёт в отсутствующую цепочку {edge.target_sequence_code}."})
        outgoing[edge.from_step_key].append(edge)
        if edge.to_step_key in by_key:
            incoming[edge.to_step_key] += 1

    for step in steps:
        if step.kind in {"MESSAGE", "PHOTO", "VIDEO", "VIDEO_NOTE", "VOICE"} and not step.content_item_id:
            issues.append({"severity": "error", "code": "missing_content", "message": f"В блоке «{step.label}» не выбрано сообщение."})
        elif step.content_item_id:
            content = session.get(ContentItem, step.content_item_id)
            if content and (not (content.purpose or "").strip() or not (content.writer_brief or "").strip()):
                issues.append({"severity": "warning", "code": "missing_content_brief", "message": f"Для сообщения «{step.label}» не заполнены цель и ТЗ писателю."})
            if content and is_placeholder_text(content.body_source) and not (
                content.media_kind in {"photo", "video", "video_note", "voice"}
                and (content.media_path or content.telegram_file_id)
            ):
                issues.append({"severity": "warning", "code": "content_placeholder", "message": f"В сообщении «{step.label}» пока стоит текстовая заглушка."})
        if step.kind == "DELAY" and step.delay_seconds is None:
            issues.append({"severity": "error", "code": "missing_delay", "message": f"В блоке «{step.label}» не указана задержка."})
        if step.kind == "CONDITION":
            branches = {edge.branch_key for edge in outgoing[step.step_key]}
            if "true" not in branches:
                issues.append({"severity": "error", "code": "missing_true_branch", "message": f"У условия «{step.label}» нет ветки «да»."})
            if "false" not in branches:
                issues.append({"severity": "error", "code": "missing_false_branch", "message": f"У условия «{step.label}» нет ветки «нет»."})
        elif step.kind != "STOP" and not outgoing[step.step_key]:
            issues.append({"severity": "error", "code": "dead_end", "message": f"После блока «{step.label}» не задано продолжение."})

    first = min(steps, key=lambda item: item.position)
    reached: set[str] = set()
    queue = deque([first.step_key])
    while queue:
        key = queue.popleft()
        if key in reached:
            continue
        reached.add(key)
        queue.extend(edge.to_step_key for edge in outgoing[key] if edge.to_step_key in by_key)
    for step in steps:
        if step.step_key not in reached:
            issues.append({"severity": "error", "code": "unreachable", "message": f"До блока «{step.label}» невозможно дойти от начала цепочки."})

    visiting: set[str] = set()
    visited: set[str] = set()

    def has_unapproved_cycle(key: str) -> bool:
        if key in visiting:
            return True
        if key in visited:
            return False
        visiting.add(key)
        for edge in outgoing[key]:
            if edge.to_step_key and not (edge.condition or {}).get("allow_cycle") and has_unapproved_cycle(edge.to_step_key):
                return True
        visiting.remove(key)
        visited.add(key)
        return False

    if has_unapproved_cycle(first.step_key):
        issues.append({"severity": "error", "code": "cycle", "message": "Обнаружен цикл, который явно не разрешён в настройках связи."})
    return issues


def sequence_graph(session: Session, sequence_code: str, status: str = "published") -> dict[str, Any]:
    sequence = session.scalar(select(Sequence).where(Sequence.code == sequence_code))
    if not sequence:
        raise LookupError(sequence_code)
    version = version_for_sequence(session, sequence, status)
    if not version:
        return {"level": "sequence", "title": sequence.name, "nodes": [], "edges": [], "issues": []}
    rows = session.execute(
        select(SequenceStep, ContentItem)
        .outerjoin(ContentItem, ContentItem.id == SequenceStep.content_item_id)
        .where(SequenceStep.sequence_version_id == version.id, SequenceStep.enabled.is_(True))
        .order_by(SequenceStep.position)
    ).all()
    edges = list(session.scalars(select(SequenceEdge).where(SequenceEdge.sequence_version_id == version.id, SequenceEdge.enabled.is_(True)).order_by(SequenceEdge.priority)))
    usage_map = content_usages(session)
    nodes = []
    for step, content in rows:
        component_code = component_for_step(step)
        component = SYSTEM_COMPONENTS.get(component_code or "", {})
        graph_node = {
            "id": step.step_key,
            "step_id": step.id,
            "kind": step.kind.lower(),
            "label": step.label,
            "subtitle": content.title if content else (component.get("name") or step.kind),
            "position": step.position,
            "sequence_code": sequence.code,
            "configuration": step.configuration or {},
            "details": {
                "Хранение": f"tg_sequence_steps · {step.step_key}",
                "Версия": str(version.version_no),
                "Исполнение": component.get("source_ref", "telegram-bot/service/app/engine.py:advance_run"),
                "Контент": content.code if content else "—",
                "Настройки": step.configuration or {},
            },
        }
        if content:
            graph_node["content"] = authoring_payload(content, usage_map.get(content.code, []))
        nodes.append(graph_node)
    graph_edges = [{
        "id": edge.id,
        "source": edge.from_step_key,
        "target": edge.to_step_key or f"sequence:{edge.target_sequence_code}",
        "label": edge.label or {"true": "Да", "false": "Нет", "default": "Далее"}.get(edge.branch_key, edge.branch_key),
        "branch": edge.branch_key,
        "external": bool(edge.target_sequence_code),
    } for edge in edges]
    target_codes = sorted({edge.target_sequence_code for edge in edges if edge.target_sequence_code})
    for code in target_codes:
        target = session.scalar(select(Sequence).where(Sequence.code == code))
        nodes.append({"id": f"sequence:{code}", "kind": "sequence", "label": target.name if target else code, "subtitle": "Переход в другую цепочку", "sequence_code": code, "details": {"Хранение": "tg_sequences", "Код": code}})
    return {
        "level": "sequence",
        "title": sequence.name,
        "sequence_code": sequence.code,
        "version": version.version_no,
        "version_status": version.status,
        "nodes": nodes,
        "edges": graph_edges,
        "issues": graph_issues(session, version),
    }


def overview_graph(session: Session, status: str = "published") -> dict[str, Any]:
    sequences = list(session.scalars(select(Sequence).order_by(Sequence.name)))
    routes = list(session.scalars(select(BotRoute).where(BotRoute.enabled.is_(True)).order_by(BotRoute.priority, BotRoute.name)))
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    used_components = {route.source_component for route in routes}
    for route in routes:
        used_components.update((route.configuration or {}).get("pipeline", []))
    for code in sorted(used_components):
        component = SYSTEM_COMPONENTS.get(code, {"name": code, "description": "Зарегистрированный системный компонент", "source_ref": "—"})
        nodes.append({"id": f"component:{code}", "kind": "system", "label": component["name"], "subtitle": "Системный блок", "details": {"Исполнение": component["source_ref"], "Описание": component["description"]}})
    for route in routes:
        route_id = f"route:{route.code}"
        nodes.append({"id": route_id, "kind": "entry", "label": route.name, "subtitle": f"{route.trigger_kind}: {route.trigger_value}", "details": {"Хранение": "tg_bot_routes", "Триггер": f"{route.trigger_kind}: {route.trigger_value}", "Настройки": route.configuration}})
        pipeline = [route.source_component, *(route.configuration or {}).get("pipeline", [])]
        previous = route_id
        for index, component_code in enumerate(pipeline):
            target = f"component:{component_code}"
            edges.append({"id": f"{route_id}:component:{index}", "source": previous, "target": target, "label": "Вход" if index == 0 else "Далее", "branch": "default"})
            previous = target
        edges.append({"id": f"{route_id}:target", "source": previous, "target": f"sequence:{route.target_sequence_code}", "label": "Запустить", "branch": "default"})
    issues: list[dict[str, str]] = []
    for sequence in sequences:
        version = version_for_sequence(session, sequence, status)
        sequence_issues = graph_issues(session, version) if version else [{"severity": "warning", "code": "no_version", "message": "Нет версии для отображения."}]
        errors = sum(issue["severity"] == "error" for issue in sequence_issues)
        nodes.append({
            "id": f"sequence:{sequence.code}",
            "kind": "sequence",
            "label": sequence.name,
            "subtitle": f"Версия {version.version_no if version else '—'} · {sequence.status}",
            "sequence_code": sequence.code,
            "details": {"Хранение": "tg_sequences / tg_sequence_versions", "Код": sequence.code, "Ошибок проверки": errors, "Описание": sequence.description or "—"},
        })
        if version:
            for edge in session.scalars(select(SequenceEdge).where(SequenceEdge.sequence_version_id == version.id, SequenceEdge.target_sequence_code.is_not(None), SequenceEdge.enabled.is_(True))):
                edges.append({"id": f"overview:{edge.id}", "source": f"sequence:{sequence.code}", "target": f"sequence:{edge.target_sequence_code}", "label": edge.label or edge.branch_key, "branch": edge.branch_key})
        issues.extend({**issue, "sequence_code": sequence.code, "sequence_name": sequence.name} for issue in sequence_issues)
    return {"level": "overview", "title": "Карта всей логики бота", "nodes": nodes, "edges": edges, "issues": issues}
