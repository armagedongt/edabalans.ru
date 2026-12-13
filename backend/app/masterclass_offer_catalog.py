from __future__ import annotations

from typing import TypedDict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.access_service import DISCUSSION_ACCESS
from app.models import OfferCheckout, Payment, Resource, UserAccess
from app.pricing_service import (
    STAGED_ACCOUNT_OFFERS, STAGED_COURSE_OFFERS, STAGED_UPSELL_BUNDLES,
    partial_bundles_enabled, stage_offer_settings, staged_upsell_code,
)
from app.product_catalog_service import product_public, tariff_public


class ProductFeature(TypedDict):
    code: str
    name: str
    description: str


class ProductProgramItem(TypedDict):
    title: str
    description: str


class OfferProduct(TypedDict):
    name: str
    description: str
    long_description: str
    resource: str
    standard: int
    status: str
    features: list[ProductFeature]
    presentation_intro: str
    presentation_program: list[ProductProgramItem]


class OfferCardCopy(TypedDict):
    title: str
    description: str


# Runtime owner of every product field used by single offer cards and bundle rows.
# Pricing stages remain owned by PostgreSQL; this catalog owns product identity/copy.
OFFER_PRODUCTS: dict[str, OfferProduct] = {
    "recipes": {
        "name": "Система рецептов",
        "description": "Как научиться собирать здоровые тарелки быстро, просто и вкусно — от выбора продуктов до собственных блюд.",
        "long_description": "",
        "resource": "ACCESS_RECIPES",
        "standard": 3900,
        "status": "active",
        "features": [
            {"code": "recipes", "name": "Рецепты и конструктор блюд", "description": "Готовые сочетания и понятный способ собирать собственные блюда."},
            {"code": "recipes", "name": "Выбор продуктов и готовой еды", "description": "Ориентиры для магазина, доставки и еды вне дома."},
            {"code": "recipes", "name": "Вкус и организация готовки", "description": "Как сделать полезную еду удобной и действительно приятной."},
        ],
        # Detailed presentation copy is owned by public-site recipes.md and is
        # attached to the offer payload by the runtime. Do not duplicate it here.
        "presentation_intro": "",
        "presentation_program": [],
    },
    "calories": {
        "name": "Мини-курс «Калорийный»",
        "description": "Как научиться считать калории так, чтобы вам больше никогда не пришлось считать калории.",
        "long_description": "",
        "resource": "ACCESS_CALORIES",
        "standard": 3900,
        "status": "active",
        "features": [
            {"code": "calories", "name": "Энергетический баланс без лишней математики", "description": "Понятная связь между питанием, расходом энергии и изменением веса."},
            {"code": "calories", "name": "Порции, калории и БЖУ", "description": "Практические примеры без попытки превратить питание в бухгалтерию."},
            {"code": "calories", "name": "Подсчёт как временный инструмент", "description": "Как получить навык и постепенно отказаться от постоянных расчётов."},
        ],
        # Detailed presentation copy is owned by public-site calories.md.
        "presentation_intro": "",
        "presentation_program": [],
    },
    "training": {
        "name": "Мини-курс «С дивана до тренировок»",
        "description": "Как встать с дивана и начать получать от тренировок и удовольствие, и результат.",
        "long_description": "",
        "resource": "ACCESS_STRENGTH",
        "standard": 3900,
        "status": "planned",
        "features": [
            {"code": "training", "name": "Выбор цели и подходящего уровня", "description": "Стартовая точка с учётом опыта, самочувствия и возможностей."},
            {"code": "training", "name": "Минимальный рабочий объём", "description": "Сколько нагрузки действительно нужно для первых результатов."},
            {"code": "training", "name": "Начало без перегруза", "description": "Как встроить тренировки в жизнь и не бросить после первой недели."},
        ],
        # Detailed presentation copy is owned by public-site training.md.
        "presentation_intro": "",
        "presentation_program": [],
    },
    "recordings": {
        "name": "Разборы реальных дневников питания",
        "description": "Оригиналы дневника и запись всей консультации.",
        "long_description": "",
        "resource": "ACCESS_CONSULTATION_RECORDINGS",
        "standard": 3900,
        "status": "planned",
        "features": [
            {"code": "recordings", "name": "Реальные ситуации участников", "description": "Примеры, в которых легко узнать собственные сложности."},
            {"code": "recordings", "name": "Разбор причин", "description": "Не только отдельные ошибки, но и логика, которая за ними стоит."},
            {"code": "recordings", "name": "Решения для своей ситуации", "description": "Подходы, которые можно перенести в собственное питание."},
        ],
        "presentation_intro": "Чужой разбор не заменяет личный, но часто помогает быстрее увидеть свою ситуацию со стороны. В записях важны не готовые советы, а ход мысли: почему проблема появилась и за что браться сначала.",
        "presentation_program": [
            {"title": "реальные ситуации вместо идеальных примеров", "description": "Посмотрите разборы дневников и типичных тупиков, в которых легко узнать собственные сложности с режимом, голодом, перееданием или «правильной» едой."},
            {"title": "почему решение работает", "description": "Увидите ход мысли: что проверять сначала, как отличать причину от следствия и почему один общий совет разным людям может не подойти."},
            {"title": "ориентиры для своего следующего шага", "description": "Заберёте не чужие предписания, а вопросы и способы наблюдения, которые помогут двигаться к снижению веса осознанно и без хаотичных экспериментов."},
        ],
    },
    "consultation": {
        "name": "Индивидуальная консультация",
        "description": "Разбор дневника питания, определение плана действий и ответы на любые вопросы.",
        "long_description": "",
        "resource": "ACCESS_CONSULTATION",
        "standard": 8900,
        "status": "active",
        "features": [
            {"code": "consultation", "name": "Предварительный разбор дневника", "description": "Сергей заранее изучит записи и подготовит основные выводы."},
            {"code": "consultation", "name": "Обсуждение удобным способом", "description": "После оплаты напишите мне: согласуем удобные дату и формат — звонок, голосовые или текст."},
            {"code": "consultation", "name": "Ответы на личные вопросы", "description": "Рекомендации с учётом именно вашего питания и образа жизни."},
        ],
        "presentation_intro": "Сначала я спокойно разбираю ваш дневник и вопросы, а потом мы обсуждаем выводы удобным способом: звонком, голосовыми или текстом. Цель — не выдать универсальный список запретов, а понять, какие изменения дадут вам самый заметный результат.",
        "presentation_program": [
            {"title": "сначала — ваше питание, а не общий совет", "description": "Я заранее разбираю дневник, привычки, голод и текущую точку в похудении, чтобы не тратить встречу на универсальные рекомендации."},
            {"title": "затем — приоритеты и разговор", "description": "Обсуждаем, какие изменения дадут самый заметный результат именно сейчас и что пока не стоит усложнять. Формат подбираем по ситуации: созвон, голосовые или текст."},
            {"title": "в итоге — рабочий план для жизни", "description": "Получаете ответы на свои вопросы и следующий план шагов, который можно встроить в обычную жизнь, а не только выдержать несколько дней на силе воли."},
        ],
        # Detailed presentation copy is owned by public-site consultation.md.
    },
}

DIGITAL_OFFER_PRODUCT_CODES = (
    "recipes",
    "calories",
    "training",
    "recordings",
)

# One module keeps one complete product catalog. The active presentation is a
# reversible instruction for the published site, not a second offers module or
# a second set of product copy. Revert to ``canonical`` when the full catalog
# should be shown again.
ACTIVE_OFFER_PRESENTATION = "site_short_v1"
MIN_CONSULTATION_PRICE = 7000

SITE_SHORT_OFFER_PRESENTATION = {
    "code": "site_short_v1",
    "name": "Временная короткая витрина сайта",
    "digital_product_codes": ("recipes", "calories"),
    "consultation_addon_key": "site_short",
    "standalone_consultation_stages": ("review", "standard"),
}

OFFER_CARD_COPY: dict[str, OfferCardCopy] = {
    "digital_bundle": {
        "title": "Все самостоятельные программы",
        "description": "",
    },
    "consultation_bundle": {
        "title": "Все самостоятельные программы с консультацией",
        "description": "",
    },
}


OFFER_PRODUCT_LINKS = {
    "recipes": ("recipes", 3900),
    "calories": ("calories", 3900),
    "training": ("training", 3900),
    "recordings": ("recordings", 3900),
    "consultation": ("consultation", 8900),
}


def offer_products(db: Session) -> dict[str, OfferProduct]:
    """Merge editable public catalog copy with fixed offer/runtime connections."""
    result: dict[str, OfferProduct] = {}
    for offer_code, (catalog_code, standard) in OFFER_PRODUCT_LINKS.items():
        public = product_public(db, catalog_code)
        result[offer_code] = {
            "name": public["name"],
            "description": public["description"],
            "long_description": "",
            # The editable product catalog owns public copy and its app link.
            # The offer catalog owns the sellable entitlement: the recipes app
            # itself uses the separate ``recipes`` calculator resource, while
            # owning the paid product is still recorded as ``ACCESS_RECIPES``.
            # Never use the app resource here or an existing buyer is offered
            # the same product again.
            "resource": OFFER_PRODUCTS[offer_code]["resource"],
            "standard": standard,
            "status": public["status"],
            "features": OFFER_PRODUCTS[offer_code]["features"],
            "presentation_intro": OFFER_PRODUCTS[offer_code]["presentation_intro"],
            "presentation_program": OFFER_PRODUCTS[offer_code]["presentation_program"],
        }
    discussion = product_public(db, "discussion")
    result["discussion"] = {
        "name": discussion["name"],
        "description": discussion["description"],
        "long_description": "",
        "resource": DISCUSSION_ACCESS,
        "standard": 0,
        "status": discussion["status"],
        "features": [],
        "presentation_intro": "",
        "presentation_program": [],
    }
    return result


def bundle_detail(product_code: str, products: dict[str, OfferProduct] = OFFER_PRODUCTS) -> ProductFeature:
    product = products[product_code]
    return {"code": product_code, "name": product["name"], "description": product["description"]}


def partial_bundle_copy(
    product_codes: list[str],
    products: dict[str, OfferProduct] = OFFER_PRODUCTS,
    *,
    includes_consultation: bool = False,
) -> OfferCardCopy:
    """Keep the temporary public bundle names until an owner-approved alternative exists."""
    return {
        "title": OFFER_CARD_COPY[
            "consultation_bundle" if includes_consultation else "digital_bundle"
        ]["title"],
        "description": "",
    }


def paid_credit(db, user, products, owned, weights, maximum):
    if not owned or user is None:
        return maximum
    names = {product["resource"]: code for code, product in products.items()}
    rows = db.execute(select(Resource.code, Payment.id, Payment.amount, OfferCheckout.items)
        .join(UserAccess, Resource.id == UserAccess.resource_id)
        .join(Payment, Payment.id == UserAccess.source_payment_id)
        .outerjoin(OfferCheckout, OfferCheckout.payment_id == Payment.id)
        .where(
            UserAccess.user_id == user.id, UserAccess.revoked_at.is_(None), UserAccess.paused_at.is_(None),
            Resource.code.in_([products[code]["resource"] for code in owned]),
            Payment.user_id == user.id, Payment.payment_status.in_(("paid", "confirmed")),
            Payment.amount_is_estimated.is_(False), Payment.currency == "RUB", Payment.amount.is_not(None),
        )).all()
    if {names[right] for right, *_ in rows} != owned:
        return maximum
    groups = {}
    for right, invoice, amount, items in rows:
        group = groups.setdefault(invoice, (amount, items or [], set()))
        group[2].add(names[right])
    total = 0
    for amount, items, included in groups.values():
        items = {names.get(item, item) for item in items} & weights.keys()
        weight = sum(weights[code] for code in items | included)
        total += int(amount * sum(weights[code] for code in included) / weight)
    return min(maximum, total)


def staged_masterclass_cards(db, user, stage, placement, focus, owned, products, catalog, top):
    """Build the same published ladder for the course and the account."""
    source = catalog[f"upsell.{stage}.single"]
    settings = stage_offer_settings(source)

    def entry_price(key, default):
        return settings.get(key, {}).get("price", default)

    bundle_prices = {key: entry_price(key, int(catalog[staged_upsell_code(stage, key)].sale_amount))
                     for key in STAGED_UPSELL_BUNDLES}
    weights = {code: int(catalog[f"product.{code}"].sale_amount)
               for code in ("recipes", "discussion", "calories", "consultation")}
    price = int(source.sale_amount)
    single_prices = {"recipes": price, "calories": price, "discussion": weights["discussion"],
                     "consultation": weights["consultation"]}
    if focus != "consultation" and stage in {"review", "last_week"}:
        single_prices["consultation"] = int(catalog[f"upsell.{stage}.consultation"].sale_amount)

    def card(code, title, components, amount):
        missing = [item for item in components if item not in owned and products[item]["status"] == "active"]
        if not missing or any(item not in owned and item not in missing for item in components):
            return None
        already = set(components) - set(missing)
        if len(components) == 2:
            cap = amount // 2
        else:
            rd, rc, total = (bundle_prices[key] for key in STAGED_UPSELL_BUNDLES)
            shares = {"recipes": rd // 2, "discussion": rd - rd // 2, "calories": total - rd}
            pair_caps = {frozenset(("recipes", "discussion")): rd, frozenset(("recipes", "calories")): rc}
            cap = (
                total if already == set(shares) else
                pair_caps.get(frozenset(already), sum(shares.get(item, 0) for item in already))
            )
        credit_limit = max(0, min(cap, amount))
        payable = amount - paid_credit(db, user, products, already, weights, credit_limit) if already else amount
        if "consultation" in missing:
            payable = max(MIN_CONSULTATION_PRICE, payable)
        if payable <= 0:
            return None
        return {
            "code": code, "title": products[missing[0]]["name"] if len(missing) == 1 else title,
            "composition": "bundle" if len(missing) > 1 else "single",
            "description": products[missing[0]]["description"] if len(components) == 1 else "",
            "details": [bundle_detail(item, products) for item in missing],
            "items": missing, "price": payable, "standard_price": sum(weights[item] for item in missing),
            "price_code": code, "price_entry_code": "product.discussion" if missing == ["discussion"] else None,
        }

    labels = {"recipes_discussion": tariff_public(db, "MASTERCLASS_RECIPES")["name"],
              "recipes_calories": "Система рецептов и «Калорийный»",
              "self": "Все самостоятельные дополнения"}
    singles = {item: card(f"single:{item}", products[item]["name"], (item,), entry_price(item, amount))
               for item, amount in single_prices.items()}
    allow_partial = partial_bundles_enabled(catalog)
    bundles = {item: card(f"upgrade:{item}", labels[item], options, bundle_prices[item])
               if allow_partial or owned.isdisjoint(options) else None
               for item, options in STAGED_UPSELL_BUNDLES.items()}
    full = None
    full_price = entry_price("full", top)
    if full_price and "consultation" not in owned:
        full = card("upgrade:consultation", tariff_public(db, "MASTERCLASS_CONSULT")["name"],
                    (*STAGED_UPSELL_BUNDLES["self"], "consultation"), full_price)
    cards = {**singles, **bundles, "full": full}

    def shown(key, default):
        return settings.get(key, {}).get("show", default)

    if focus == "consultation":
        defaults = ("consultation",)
    elif focus:
        defaults = (focus, *bundles, "full")
    elif placement == "offers-hub":
        defaults = STAGED_ACCOUNT_OFFERS
    else:
        defaults = STAGED_COURSE_OFFERS[stage]

    visible_keys = [key for key in defaults if shown(key, True)]
    for key in cards:
        if key not in defaults and shown(key, False):
            visible_keys.append(key)
    visible = [cards[key] for key in visible_keys if key in cards]
    if focus:
        visible = [entry for entry in visible if entry and focus in entry["items"]]
    deduplicated = {}
    for entry in visible:
        if entry is None:
            continue
        key = frozenset(entry["items"])
        if key not in deduplicated or entry["price"] < deduplicated[key]["price"]:
            deduplicated[key] = entry
    focusable = []
    for item, single in singles.items():
        if single and shown(item, True):
            focusable.append(item)
        elif any(
            entry and item in entry["items"] and shown(key, item != "consultation")
            for key, entry in {**bundles, "full": full}.items()
        ):
            focusable.append(item)
    return list(deduplicated.values()), focusable
