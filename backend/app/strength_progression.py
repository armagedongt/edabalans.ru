"""Server-side implementation of the Strength progression policy.

The original JS model is retained only in the test fixtures for parity checks.
"""
from copy import deepcopy
from datetime import date
import json
import math
import re

VERSION = "policy-0.5.1"


def number(value):
    if isinstance(value, bool) or value is None or value == "":
        return None
    try:
        n = float(str(value).replace(",", "."))
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(n):
        return None
    return int(n) if n.is_integer() else n


def recorded(row, mode):
    return bool(row and row["w"] is not None and row["w"] >= 0 and row["r"] is not None
                and row["r"] > 0 and (mode == "duration" or isinstance(row["r"], int)))


def complete(row, mode):
    return recorded(row, mode) and (mode != "external" or row["w"] > 0)


def reserve(row):
    return min(3, max(0, 10 - row["rpe"]))


def capacity(row):
    return row["w"] * (1 + (row["r"] + reserve(row)) / 30)


def cost(row, actual, mode):
    weight = math.log(row["w"] / actual["w"]) if mode == "external" else 0
    return max(0, weight, math.log((30 + row["r"]) / (30 + actual["r"])) + weight)


def recommend(data):
    profile = data["profile"]
    mode = profile.get("mode") or "external"
    base = deepcopy(data["baseline"])
    records = [h for h in data["history"] if h["date"] and h["date"] <= data["targetDate"]]
    records.sort(key=lambda h: h["id"] if data.get("historyOrder") == "journal" else (h["date"], h["id"]))
    records = records[-5:]
    work_indices = [i for i, row in enumerate(base) if row["role"] != "warmup"]
    result = dict(version=VERSION, code="hold", next=base, changed=[], used=[h["id"] for h in records],
                  reasons=[], formulas=[], budget=0, granularity=False)

    def hold(code, reason):
        result.update(code=code, next=deepcopy(data["baseline"]))
        result["reasons"].append(reason)
        return result

    if data.get("alreadyApplied"):
        return hold("already-applied", "По этим результатам план уже рассчитан. Новую прибавку не добавляем.")
    limits = profile.get("timeRange" if mode == "duration" else "range") or []
    lo, hi = limits[:2] if len(limits) >= 2 else (None, None)
    valid = (isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and 0 < lo <= hi
             and (mode == "duration" or isinstance(lo, int) and isinstance(hi, int)))
    if data.get("limitation"):
        reason = data["limitation"]
        if reason["code"] == "no-history" and data.get("offerStarter") and valid and mode in MODES:
            for i in work_indices:
                base[i]["r"] = lo
            result.update(code="no-history", reasons=["Черновик с нижней границы диапазона. Подходящую нагрузку выберите на тренировке; план не записан."])
            return result
        return hold(reason["code"], reason["reason"])
    if mode not in MODES:
        return hold("unsupported", "Нужна настройка типа упражнения.")
    if not work_indices:
        return hold("no-work", "Нет отмеченных рабочих подходов.")
    if not valid or any(row["role"] not in ("warmup", "work") for row in base):
        return hold("configuration", "Укажите рабочий диапазон. Текущий план сохранён.")
    loads = profile.get("loads") or []
    raise_weight = mode == "external" and loads and all(w > 0 and (not i or w > loads[i-1]) for i, w in enumerate(loads))
    if mode == "duration" and not (profile.get("timeStep") or 0) > 0:
        return hold("configuration", "Для времени нужен явно настроенный положительный шаг.")
    if not records:
        return hold("no-history", "Нет предшествующих фактических записей.")
    latest = records[-1]
    if any(latest.get(k) for k in ("hold", "pain", "techniqueIssue")):
        return hold("coach", "Есть явное ограничение: решение тренера.")
    if latest.get("reduced"):
        return hold("reduced", "Облегчённый день сохранён; обычная база повторяется без новой прибавки.")
    if latest.get("changedConditions"):
        return hold("conditions", "Условия изменены: сначала подтвердить сопоставимость.")
    ordinary = [h["sets"] for h in records if not any(h.get(k) for k in
                ("reduced", "changedConditions", "hold", "pain", "techniqueIssue"))]
    a = ordinary[-1]
    b = ordinary[-2] if len(ordinary) > 1 else []

    def eligible(rows, i):
        return i < len(rows) and complete(rows[i], mode) and rows[i]["role"] == "work"

    def attained(rows, i):
        return eligible(rows, i) and rows[i]["w"] == base[i]["w"] and rows[i]["r"] >= base[i]["r"]

    comparable = [i for i in work_indices if eligible(a, i) and complete(base[i], mode)
                  and a[i]["w"] == base[i]["w"]]
    work = [i for i in comparable if lo <= base[i]["r"] <= hi and a[i]["r"] <= hi
            and (a[i].get("rpe") is None or 5 <= a[i]["rpe"] <= 10)]
    if not work and any(not lo <= base[i]["r"] <= hi or a[i]["r"] > hi for i in comparable):
        return hold("range", "Факт вне выбранного диапазона. Уточните диапазон, если хотите учесть эти повторы.")
    if not work:
        return hold("partial", "Нет сопоставимых рабочих подходов для прибавки. Проверьте вес, повторы и диапазон.")
    partial = len(work) != len(work_indices)
    repetitions_only = partial or (mode == "external" and not raise_weight)
    if partial:
        result["reasons"].append("Подходы с пропущенными или несопоставимыми данными оставлены без изменений.")
    if mode == "external" and not raise_weight:
        result["reasons"].append("Шаг оборудования не задан или не совпадает с рабочими весами. Можно менять только повторы.")

    def enough(rows):
        return all(attained(rows, i) for i in work)

    def stable(u, v):
        if u["w"] == v["w"]:
            return abs(u["r"] - v["r"]) <= max(1, (u["r"] + v["r"]) * .05)
        return (mode == "external" and u.get("rpe") is not None and v.get("rpe") is not None
                and abs(capacity(u) / capacity(v) - 1) <= .05)

    anchor = None
    for j in range(len(ordinary)-3, -1, -1):
        u, v = ordinary[j:j+2]
        if enough(u) and enough(v) and all(stable(u[i], v[i]) for i in work):
            anchor = deepcopy(base)
            for i in work:
                anchor[i]["r"] = (u[i]["r"] + v[i]["r"]) / 2
            break

    def severe(rows):
        reference = anchor or base
        return sum(eligible(rows, i) and rows[i]["w"] == reference[i]["w"]
                   and rows[i]["r"] <= reference[i]["r"] * .8 for i in comparable) >= min(2, len(comparable))

    if severe(a):
        if severe(b):
            return hold("repeated-drop", "Повторяющийся сильный спад: сохранить базу и показать тренеру, без автоматической разгрузки.")
        if anchor:
            return hold("possible-outlier", "Сильный спад относительно устойчивого участка: повторить базу без прибавки; причина не диагностируется.")
        return hold("large-miss", "Большое недовыполнение базовой цели, но устойчивого прошлого участка не хватает. Повтор без дополнительного роста.")
    if repetitions_only and any(base[i]["r"] > a[i]["r"] and a[i].get("rpe") is not None and
                                base[i]["r"] - a[i]["r"] <= max(0, reserve(a[i])-1) for i in work):
        return hold("existing-target", "В плане уже есть прибавка к последнему факту. Оставляем её до следующей тренировки.")
    if not repetitions_only:
        for i in work:
            base[i]["r"] = max(base[i]["r"], a[i]["r"])
    if all(a[i].get("rpe") is not None and a[i]["rpe"] >= 9 for i in work):
        return hold("all-high-rpe", "Все рабочие подходы RPE9–10: повторить план. Разминка не открывает прибавку.")
    wave = work if len(work) == 1 else work[-2:] + work[:-2][::-1]
    if not any(a[i].get("rpe") is not None and a[i]["rpe"] <= 8 for i in work):
        if repetitions_only:
            return hold("partial", "Для осторожной прибавки нужен подход с известным запасом повторов.")
        if not b or not enough(a) or not enough(b):
            return hold("no-rpe-history", "Без рабочего запаса нужны две выполненные сопоставимые записи для осторожного роста повторов.")
        i = next((i for i in wave if a[i].get("rpe") is None and a[i]["r"] <= base[i]["r"] < hi), None)
        if i is None:
            return hold("no-reserve", "Нет готовой позиции с неизвестным RPE и местом до верхней границы.")
        base[i]["r"] = min(hi, base[i]["r"] + (profile["timeStep"] if mode == "duration" else 1))
        result.update(code="conservative-reps", changed=[i], next=deepcopy(data["baseline"]))
        result["next"][i] = base[i]
        result["reasons"].append("Два выполнения без RPE: один небольшой шаг в одной неизвестной строке, вес неизменен.")
        return result
    ready = sorted((i for i in wave if a[i].get("rpe") is not None and a[i]["rpe"] <= 9), key=lambda i: a[i]["rpe"])
    result["queue"] = [i+1 for i in ready]
    if mode == "duration":
        if partial:
            return hold("partial", "Для прибавки времени нужен полный факт рабочих подходов.")
        i = next((i for i in ready if a[i]["rpe"] <= 8 and attained(a, i) and base[i]["r"] < hi), None)
        if i is None:
            return hold("no-candidate", "Время повторить: готовой позиции до верхней границы нет.")
        base[i]["r"] = min(hi, base[i]["r"] + profile["timeStep"])
        result.update(code="time", changed=[i], next=deepcopy(data["baseline"]))
        result["next"][i] = base[i]
        result["reasons"].append("Один настроенный шаг времени; формула Epley не применяется.")
        return result
    informative = not partial and b and all(eligible(b, i) for i in work)
    limit = (.03 if informative else .015) + 1e-10

    def total(rows):
        return sum(cost(rows[i], a[i], mode) for i in work) / len(work_indices)

    if total(base) > limit:
        return hold("catch-up", "Повтор базовой цели уже превышает условный бюджет; дополнительной прибавки нет.")
    exception = None
    changed = result["changed"]
    for attempt in range(2):
        for i in ready:
            fact, target = a[i], base[i]
            if any(f["set"] == i+1 for f in result["formulas"]):
                continue
            if (target["r"] < hi and (not repetitions_only or target["r"] <= fact["r"])
                    and target["r"]+1-fact["r"] <= max(0, reserve(fact)-1) and target["r"]+1 >= lo):
                candidate = {**target, "r": target["r"]+1}
            elif not attempt and raise_weight and not repetitions_only and target["r"] >= hi and fact["r"] >= hi:
                w = next((w for w in loads if w > target["w"]), None)
                if w is None:
                    continue
                r = min(hi, fact["r"], math.floor(30 * (capacity(fact) / w - 1) - 1 + 1e-10))
                if r < lo:
                    result["reasons"].append(f"Следующая ступень в подходе {i+1} выводит прогноз ниже диапазона.")
                    continue
                candidate = {**target, "w": w, "r": r}
            else:
                continue
            trial = base.copy()
            trial[i] = candidate
            if total(trial) <= limit:
                base[i] = candidate
                if i not in changed:
                    changed.append(i)
                if repetitions_only:
                    result.update(code="progress", budget=total(base))
                    result["reasons"].insert(0, f"Добавлен один повтор в подходе {i+1}.")
                    return result
                if candidate["w"] != fact["w"]:
                    result["formulas"].append(dict(set=i+1, capacity=capacity(fact), weight=candidate["w"], reps=candidate["r"]))
            elif not changed and fact["rpe"] <= 8 and candidate["w"] != fact["w"] and informative and enough(a) and enough(b) and not exception:
                exception = (i, candidate)
    if not changed and exception:
        i, base[i] = exception
        changed.append(i)
        result["granularity"] = True
        result["formulas"].append(dict(set=i+1, capacity=capacity(a[i]), weight=base[i]["w"], reps=base[i]["r"]))
    result.update(budget=total(base), next=deepcopy(data["baseline"]))
    for i in changed:
        result["next"][i] = base[i]
    if not changed:
        result.update(code="no-candidate")
        result["reasons"].append("Допустимой новой прибавки сейчас нет: повтор базовой цели.")
    elif result["granularity"]:
        result.update(code="one-real-step")
        result["reasons"].append("Одна реальная ступень выше условного бюджета; без остальных новых прибавок.")
    else:
        result.update(code="progress")
        result["reasons"].append("Рост в готовых рабочих позициях; готовность важнее очереди, при равенстве — предпоследний, последний, остальные.")
    return result


MODES = {"external", "bodyweight", "assisted", "duration"}



def _fact(row, mode):
    w = number(row.get("fact_weight"))
    return {"w": 0 if w is None and mode in ("duration", "bodyweight") else w,
            "r": number(row.get("fact_reps")), "rpe": number(row.get("rpe")),
            "role": "warmup" if row.get("role") == "warmup" else "work"}


def _signature(records):
    def value(v):
        n = number(v)
        return "" if n is None else n

    facts = [[day["session_id"], [None if row.get("role") == "warmup" else
             [value(row.get(key)) for key in ("fact_weight", "fact_reps", "rpe")]
             for row in exercise.get("sets", [])]] for day, exercise in records[-5:]]
    text = json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
    data = text.encode("utf-16-le")
    digest = 2166136261
    for i in range(0, len(data), 2):
        digest = ((digest ^ int.from_bytes(data[i:i+2], "little")) * 16777619) & 0xffffffff
    return f"facts-v1:{digest:x}"


def calculate(workouts, target, exercise, settings):
    """Use only the server's ordered history. The target is never a source."""
    mode = settings.get("mode")
    exercise_id = exercise["exercise_id"]
    target_date = target.get("date") or ""
    previous = []
    for day in workouts:
        if day.get("session_id") == target.get("session_id"):
            break
        if day.get("source") == "model_example_at_owner_request":
            continue
        item = next((e for e in day.get("exercises", []) if e.get("exercise_id") == exercise_id), None)
        if item:
            previous.append((day, item))
    prior = [(day, item) for day, item in previous if any(
        row.get("role") != "warmup" and recorded(_fact(row, mode), mode) for row in item.get("sets", []))]
    dated = [(day, item) for day, item in prior if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day.get("date") or "")]
    target_date = target_date or max((day["date"] for day, _ in dated), default="")
    comparable = [(day, item) for day, item in dated if day["date"] <= target_date]
    last = comparable[-1][1].get("sets", []) if comparable else []
    warmups = next((item["sets"] for day, item in reversed(previous)
                    if (not target.get("date") or not day.get("date") or day["date"] <= target_date)
                    and any(recorded(_fact(row, mode), mode) for row in item.get("sets", []))), [])
    has_plan = any(row.get("role") != "warmup" and any(row.get(k) not in ("", None)
                   for k in ("plan_weight", "plan_reps")) for row in exercise.get("sets", []))
    limitation = None
    if not comparable:
        limitation = dict(code="no-history", reason="Для прибавки пока нет предыдущего результата с датой.")
    elif any(item not in dated for item in prior[prior.index(comparable[-1])+1:]):
        limitation = dict(code="undated", reason="У более свежего результата нет даты. Оставляем план без прибавки.")
    elif settings.get("last_reduced") and not has_plan:
        limitation = dict(code="configuration", reason="После облегчённого занятия нужен обычный план. Прибавку пока не предлагаем.")
    baseline, warmup_indices = [], []
    for i, row in enumerate(exercise.get("sets", [])):
        w, r = number(row.get("plan_weight")), number(row.get("plan_reps"))
        warmup = row.get("role") == "warmup"
        if warmup and i < len(warmups):
            old = _fact(warmups[i], mode)
            if recorded(old, mode):
                w, r = old["w"], old["r"]
                warmup_indices.append(i)
        elif not warmup and not has_plan:
            old = _fact(last[i], mode) if i < len(last) else {}
            w, r = old.get("w"), old.get("r")
        if w is None and mode in ("bodyweight", "duration"):
            w = 0
        baseline.append({"w": w if w is not None and w >= 0 else None,
                         "r": r if r is not None and r > 0 else None,
                         "role": "warmup" if warmup else "work"})
    history = [dict(id=str(i).zfill(12), date=day["date"], sets=[_fact(row, mode) for row in item.get("sets", [])])
               for i, (day, item) in enumerate(comparable)]
    if history:
        history[-1].update(reduced=bool(settings.get("last_reduced")),
                           changedConditions=bool(settings.get("changed_conditions")), hold=bool(settings.get("hold")))
    limits = settings.get("rep_range")
    limits = [number(x) for x in limits[:2]] if isinstance(limits, list) else []
    profile = dict(mode=mode, range=limits, timeRange=limits, timeStep=number(settings.get("time_step")))
    weights = [row["w"] for row in baseline if row["role"] == "work"]
    step = number(settings.get("load_step"))
    if mode == "external" and step and step > 0 and weights and all(w and w > 0 for w in weights):
        start = min(weights)
        if all(abs((w-start)/step-round((w-start)/step)) <= 1e-7 for w in weights):
            profile["loads"] = sorted(set(weights + [round(w+step, 6) for w in weights]))
    evidence = _signature(comparable)
    legacy = [(day, item) for day, item in previous if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day.get("date") or "")
              and any(row.get("role") != "warmup" and any(row.get(k) not in ("", None) for k in ("fact_weight", "fact_reps"))
                      for row in item.get("sets", []))]
    legacy_date = target.get("date") or max((day["date"] for day, _ in legacy), default="")
    legacy = sorted((pair for pair in legacy if pair[0]["date"] <= legacy_date), key=lambda pair: pair[0]["date"])
    result = recommend(dict(profile=profile, baseline=baseline, history=history, historyOrder="journal",
                       targetDate=target_date, limitation=limitation,
                       alreadyApplied=exercise.get("progression_evidence") in (evidence, _signature(legacy)),
                       offerStarter=not has_plan and not prior and not any(settings.get(k) for k in
                           ("last_reduced", "changed_conditions", "hold"))))
    repeatable = bool(history and not limitation and result["code"] not in
                      ("unsupported", "configuration", "coach", "reduced", "conditions", "context"))
    rows = [row if (i in warmup_indices if row["role"] == "warmup" else
                    (result["changed"] or repeatable) and recorded(row, mode)) else None
            for i, row in enumerate(result["next"])]
    return dict(result={k: result[k] for k in ("code", "changed", "next", "reasons", "version")},
                application=dict(rows=rows, needsReview=not result["changed"] and not repeatable
                                 and any(row["role"] != "warmup" for row in baseline)),
                request=dict(evidence=evidence, sourceIds=[dict(number=day.get("session_number"), date=day["date"])
                                                            for day, _ in comparable[-2:]]))


def preview(state, catalog, body, can_coach):
    if type(body.get("version")) is not int or body["version"] != state.version:
        return {"ok": False, "error": "Данные изменились. Обновите журнал и повторите расчёт."}
    workouts = sorted(state.workouts or [], key=lambda day: (not day.get("session_number"),
                       int(day.get("session_number") or 0), str(day.get("created_at") or "")))
    items = {str(item["exercise_id"]): item for item in catalog}
    manual = body.get("mode") == "manual"
    if manual:
        if not can_coach:
            raise ValueError("Ручной расчёт доступен тренеру")
        target = next((day for day in workouts if day.get("session_id") == body.get("session_id")), None)
        if not target:
            raise ValueError("Тренировка не найдена")
        if not isinstance(body.get("exercise_id"), str):
            raise ValueError("Не указано упражнение")
        requested = [body["exercise_id"]]
    else:
        shapes = body.get("exercises")
        if not isinstance(shapes, list) or len(shapes) > 200:
            raise ValueError("Неверный список упражнений")
        requested = {}
        for shape in shapes:
            if not isinstance(shape, dict) or not isinstance(shape.get("id"), str):
                raise ValueError("Неверное упражнение")
            roles = shape.get("roles")
            if not isinstance(roles, list) or len(roles) > 100 or any(r not in ("warmup", "work") for r in roles):
                raise ValueError("Неверные типы подходов")
            requested[shape["id"]] = roles
        date_value = date.fromisoformat(str(body.get("date", ""))).isoformat()
        target = {"session_id": None, "date": date_value}
    plans = {}
    for key in requested:
        item = items.get(key)
        if not item:
            continue
        settings = item.get("training") or {}
        if manual:
            exercise = next((e for e in target.get("exercises", []) if e.get("exercise_id") == key), None)
            if not exercise:
                raise ValueError("Упражнение не найдено")
            options = body.get("settings") or {}
            if not isinstance(options, dict):
                raise ValueError("Неверные параметры")
            settings = {**settings, **{k: options[k] for k in ("mode", "load_step", "rep_range", "time_step",
                        "hold", "last_reduced", "changed_conditions") if k in options}}
        else:
            if not settings:
                continue
            exercise = {"exercise_id": key, "sets": [{"role": role} for role in requested[key]]}
        plans[key] = calculate(workouts, target, exercise, settings)
    return {"ok": True, "plans": plans, "version": state.version}
