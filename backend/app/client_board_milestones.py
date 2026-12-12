"""Owner-facing course milestones derived from the participant's recorded activity."""
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.course_structure_service import DOCUMENT_KEY, DOCUMENT_TYPE, runtime_manifest, seed_manifest
from app.managed_documents import active_document
from app.masterclass_routes import aware_utc, day_access_allowed, next_local_unlock_at, purchased_group_start
from app.models import (
    DqsState,
    MasterclassDayProgress,
    MasterclassEvent,
    MasterclassStepProgress,
    MessengerAccount,
    QuestionnaireRun,
    Resource,
    UserAccess,
    UserCoursePolicy,
)

EVENTS = (
    "app_revealed_dqs", "recipes_part_1_opened", "recipes_part_2_opened", "masterclass_completed",
)
PRACTICE_DAYS = (1, 3, 8, 12)
QUESTIONNAIRES = {
    "onboarding": (
        "Стартовая анкета",
        "Удалось заполнить стартовую анкету? Что хотелось бы изменить в первую очередь?",
    ),
    "current-diet": (
        "Анкета о текущем питании",
        "Получилось описать свой обычный рацион? На каком вопросе было сложнее всего ответить?",
    ),
    "closing-review": (
        "Итоговое саморевью",
        "Удалось собрать итоги? Какой результат запишем и что стоит обсудить отдельно?",
    ),
}


def _step_reached(day, step, progress, completed, fully_unlocked):
    if progress.completed_at:
        return None
    if fully_unlocked:
        return aware_utc(progress.first_opened_at)
    ids = set(progress.required_step_ids or [])
    previous_steps = day["steps"][:day["steps"].index(step)]
    required_before = {
        item["id"] for item in previous_steps
        if not item.get("hidden") and not item.get("locked") and item.get("required", True)
        and (item["id"] in ids or int(item.get("requiredForAllAfterRevision") or 0) > progress.structure_revision_no)
    }
    if required_before <= completed.keys():
        return max([aware_utc(progress.first_opened_at), *(completed[key] for key in required_before)])
    return None


def _has_diary_entry(state):
    return state is not None and any(
        isinstance(entry, dict)
        and isinstance(entry.get("p"), list)
        and any(isinstance(portion, (float, int)) and portion > 0 for portion in entry["p"])
        for entry in (state.days or {}).values()
    )


def milestone_notifications(
    db: Session,
    paid_at_by_user: dict[UUID, datetime],
    *,
    now: datetime,
) -> dict[UUID, list[dict]]:
    if not paid_at_by_user:
        return {}
    now = aware_utc(now)
    resources = defaultdict(set)
    course_grants = {}
    for user_id, code, granted_at in db.execute(
        select(UserAccess.user_id, Resource.code, UserAccess.granted_at)
        .join(Resource, UserAccess.resource_id == Resource.id)
        .where(
            UserAccess.user_id.in_(paid_at_by_user), Resource.status == "active",
            UserAccess.revoked_at.is_(None), UserAccess.paused_at.is_(None),
            UserAccess.expires_at.is_(None) | (UserAccess.expires_at > now),
        )
    ):
        resources[user_id].add(code)
        if code == "ACCESS_MASTERCLASS":
            granted_at = aware_utc(granted_at)
            course_grants[user_id] = min(course_grants.get(user_id, granted_at), granted_at)
    ids = [user_id for user_id in paid_at_by_user if "ACCESS_MASTERCLASS" in resources[user_id]]
    if not ids:
        return {}

    active = active_document(db, DOCUMENT_TYPE, DOCUMENT_KEY)
    manifest = runtime_manifest(active.payload) if active else seed_manifest()
    course_days = {int(day["number"]): day for day in manifest["days"]}
    progress = defaultdict(dict)
    for row in db.scalars(select(MasterclassDayProgress).where(MasterclassDayProgress.user_id.in_(ids))):
        progress[row.user_id][row.day_number] = row
    completed = defaultdict(dict)
    material_progress = set()
    for row in db.scalars(select(MasterclassStepProgress).where(MasterclassStepProgress.user_id.in_(ids))):
        if row.step_id:
            completed[row.user_id][row.step_id] = aware_utc(row.completed_at)
        if row.step_kind == "article":
            material_progress.add(row.user_id)
    questionnaires = defaultdict(dict)
    for row in db.scalars(select(QuestionnaireRun).where(QuestionnaireRun.user_id.in_(ids))):
        questionnaires[row.user_id][row.kind] = row
    events = defaultdict(dict)
    for user_id, kind, occurred_at in db.execute(
        select(MasterclassEvent.user_id, MasterclassEvent.event_type, MasterclassEvent.occurred_at)
        .where(MasterclassEvent.user_id.in_(ids), MasterclassEvent.event_type.in_(EVENTS))
        .order_by(MasterclassEvent.occurred_at)
    ):
        events[user_id].setdefault(kind, aware_utc(occurred_at))
    linked = defaultdict(list)
    for user_id, preferred, linked_at in db.execute(
        select(MessengerAccount.user_id, MessengerAccount.is_preferred, MessengerAccount.linked_at).where(
            MessengerAccount.user_id.in_(ids), MessengerAccount.platform.in_(("telegram", "max")),
            MessengerAccount.linked_at.is_not(None), MessengerAccount.is_deliverable.is_(True),
        )
    ):
        linked[user_id].append((preferred, aware_utc(linked_at)))
    policies = {row.user_id: row for row in db.scalars(
        select(UserCoursePolicy).join(Resource, UserCoursePolicy.resource_id == Resource.id).where(
            UserCoursePolicy.user_id.in_(ids), Resource.code == "ACCESS_MASTERCLASS",
        )
    )}
    diaries = {
        row.user_id: row for row in db.scalars(select(DqsState).where(DqsState.user_id.in_(ids)))
    }

    result = {}
    for user_id in ids:
        policy = policies.get(user_id)
        if policy and policy.start_mode == "blocked":
            continue
        fully_unlocked = bool(policy and policy.unlock_mode == "fully_unlocked")
        usable_days = {
            number: day for number, day in course_days.items()
            if day_access_allowed(day, resources[user_id])
        }
        visits = {number: row for number, row in progress[user_id].items() if number in usable_days}
        done_steps = completed[user_id]
        forms = questionnaires[user_id]
        notes = []
        accounts = linked[user_id]
        ready_at = (
            accounts[0][1] if len(accounts) == 1
            else next((linked_at for preferred, linked_at in accounts if preferred), None)
        )

        def add(
            code: str, kind: Literal["attention", "contact"], at: datetime, title: str,
            reason: str, question: str, day: int | None = None,
        ) -> None:
            at = aware_utc(at)
            if at <= now:
                notes.append({
                    "id": f"course:{user_id}:{code}", "kind": kind, "at": at.isoformat(),
                    "title": title, "reason": reason, "question": question, "day": day,
                })

        if not visits:
            paid = max(aware_utc(paid_at_by_user[user_id]), course_grants[user_id])
            group_start = purchased_group_start(db, user_id, now)
            opens = max(paid, aware_utc(group_start)) if group_start else paid
            add(
                "no-start", "attention", opens + timedelta(hours=48), "Помочь начать Мастер-класс",
                "Курс доступен больше двух суток, а первый день ещё не открыт.",
                "Получилось войти в личный кабинет и найти первый день? Могу помочь со входом.",
                day=1,
            )
            result[user_id] = notes
            continue

        latest_day = max(visits)
        pending_day = visits[latest_day]
        onboarding = forms.get("onboarding")
        if onboarding and onboarding.status == "submitted" and onboarding.submitted_at:
            add(
                "welcome", "contact", onboarding.submitted_at, "Познакомиться после стартовой анкеты",
                "Стартовая анкета отправлена. Можно начать разговор с того, что клиент написал о своей цели.",
                "Что из вашей цели хочется взять в работу первым? Что я могу подсказать на старте?",
                day=1,
            )

        for number, visit in visits.items():
            day = usable_days[number]
            for step in day.get("steps", []):
                if step.get("hidden") or step.get("locked") or step.get("placeholder"):
                    continue
                current_form = step.get("questionnaireKind", "onboarding") if step["kind"] == "questionnaire" else step["kind"]
                if number == latest_day and current_form in QUESTIONNAIRES and not (
                    current_form in forms and forms[current_form].status in {"submitted", "skipped"}
                ) and step["id"] not in done_steps:
                    reached = _step_reached(day, step, visit, done_steps, fully_unlocked)
                    if reached:
                        label, question = QUESTIONNAIRES[current_form]
                        add(
                            f"form-{current_form}", "attention", reached + timedelta(hours=24), label,
                            "До анкеты можно дойти в открытом дне, а ответа или отметки о пропуске ещё нет.",
                            question, day=number,
                        )
                if (
                    number == latest_day and step["kind"] == "messenger" and policy and policy.course_policy_version >= 2
                    and step["id"] not in done_steps
                ):
                    reached = _step_reached(day, step, visit, done_steps, fully_unlocked)
                    if reached and ready_at is None:
                        add(
                            "messenger", "attention", reached + timedelta(hours=24), "Помочь подключить мессенджер",
                            "Клиент дошёл до подключения, но в кабинете ещё нет готового канала уведомлений.",
                            "Удобнее получать сообщения в Telegram или MAX? Показать, как подключить или выбрать основной?",
                            day=number,
                        )
                    elif reached:
                        add(
                            "messenger-progress", "attention", max(reached, ready_at) + timedelta(hours=24),
                            "Проверить шаг подключения мессенджера",
                            "Мессенджер подключён, а шаг курса больше суток остаётся незачтённым.",
                            "Получилось открыть шаг «Подключить мессенджер» и перейти к следующему материалу?",
                            day=number,
                        )

        if latest_day == 1 and user_id not in material_progress and not pending_day.completed_at:
            add(
                "first-material", "attention", aware_utc(pending_day.first_opened_at) + timedelta(hours=48),
                "Помочь с первым материалом",
                "Первый день открыт два дня, а отметок о прохождении материалов ещё нет.",
                "Получилось открыть материалы первого дня? Какой первый шаг сейчас был бы удобен?",
                day=1,
            )

        if latest_day in PRACTICE_DAYS and pending_day.task_opened_at and not pending_day.completed_at:
            day = usable_days[latest_day]
            required = {
                check["id"] for check in day.get("checks", [])
                if check.get("required", True) and not check.get("hidden")
                and (check["id"] in (pending_day.required_check_ids or [])
                     or int(check.get("requiredForAllAfterRevision") or 0) > pending_day.structure_revision_no)
            }
            if any(not (pending_day.checkmarks or {}).get(key) for key in required):
                add(
                    f"practice-{latest_day}", "attention", aware_utc(pending_day.task_opened_at) + timedelta(hours=48),
                    "Уточнить, как идёт задание",
                    f"Практика дня {latest_day} открыта два дня, часть обязательных отметок ещё не поставлена.",
                    "Что из задания получилось попробовать, а где застряли? Давайте выберем один посильный шаг.",
                    day=latest_day,
                )

        revealed_at = events[user_id].get("app_revealed_dqs")
        if revealed_at and not _has_diary_entry(diaries.get(user_id)):
            add(
                "dqs-first-entry", "attention", revealed_at + timedelta(hours=48), "Помочь с первой записью DQS",
                "Приложение DQS открыто два дня, но в дневнике ещё нет ни одной отмеченной порции.",
                "Получилось занести первый день питания? Что помешало: где найти дневник или как разнести продукты?",
            )

        if "ACCESS_RECIPES" in resources[user_id]:
            candidates = [
                (stamp, number) for stamp, number in (
                    (events[user_id].get("recipes_part_1_opened"), 7),
                    (done_steps.get("day-07-recipes-part-1"), 7),
                    (visits[8].task_opened_at if 8 in visits else None, 8),
                    (events[user_id].get("recipes_part_2_opened"), 15),
                ) if stamp
            ]
            if candidates:
                used_at, number = min((aware_utc(stamp), day_number) for stamp, day_number in candidates)
                add(
                    "recipes-check-in", "contact", used_at + timedelta(hours=24), "Спросить про рецепты",
                    "Клиент с доступом к рецептам открыл раздел или дошёл до практики. Пора узнать, что удалось попробовать.",
                    "Удалось что-нибудь приготовить по рецепту или конструктору? Какое блюдо и что было неудобно?",
                    day=number,
                )

        if 10 in visits and visits[10].completed_at:
            add(
                "midpoint", "contact", visits[10].completed_at, "Свериться в середине курса",
                "Десятый день отмечен завершённым. Можно разобрать один конкретный результат и одно препятствие.",
                "Что уже проще делать в обычной неделе, а что пока не получилось? Какой шаг берём дальше?",
                day=10,
            )

        closing = forms.get("closing-review")
        if closing and closing.status == "submitted" and closing.submitted_at:
            add(
                "review", "contact", closing.submitted_at, "Прочитать итоговое саморевью",
                "Клиент отправил итоговое саморевью. Это точка для сверки результатов или подготовки консультации.",
                "Какие выводы хотите разобрать вместе? Что должно получиться в ближайшие недели?",
                day=19,
            )
        finished_at = events[user_id].get("masterclass_completed")
        if finished_at:
            add(
                "finished", "contact", finished_at,
                "Подвести итоги прохождения",
                "Курс зафиксировал завершение. Можно договориться о следующей точке контакта.",
                "Что из Мастер-класса остаётся с вами? В чём ещё нужна помощь?",
                day=max(usable_days),
            )
        elif not any(note["kind"] == "attention" for note in notes):
            last = max(
                aware_utc(pending_day.first_opened_at), *done_steps.values(),
                aware_utc(pending_day.task_opened_at or pending_day.first_opened_at),
            )
            if pending_day.completed_at and not fully_unlocked:
                last = max(last, next_local_unlock_at(pending_day, now))
            add(
                f"pause-{latest_day}", "attention", last + timedelta(hours=72), "Спросить о паузе в прохождении",
                f"После активности или открытия следующего материала на этапе дня {latest_day} прошло три дня без новой отметки.",
                "Где остановились и что сейчас мешает продолжить? Могу подсказать, с чего вернуться.",
                day=latest_day,
            )
        result[user_id] = sorted(notes, key=lambda note: note["at"], reverse=True)
    return result
