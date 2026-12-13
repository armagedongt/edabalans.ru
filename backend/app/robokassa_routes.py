from __future__ import annotations

from decimal import Decimal
from html import escape
import json
from pathlib import Path
from typing import Annotated, Literal
import uuid
from urllib.parse import parse_qs, urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database import get_db
from app.legal_service import checkout_legal_snapshot, record_data_consent
from app.account_auth_routes import primary_email, require_native_user, native_session_user
from app.intensive_web_access import offer_user_id
from app.app_auth import require_placement
from app.masterclass_offer_rules import EMBED_PLACEMENTS
from app.masterclass_routes import build_offers, create_offer_checkout_record, resolve_masterclass_user
from app.models import Payment, Resource, User, UserAccess
from app.access_service import active_link, link_by_token, review_blocks_access
from app.payment_browser_grant_service import (
    auto_login_state,
    claim_payment_session,
    create_payment_browser_grant,
    set_payment_grant_cookie,
)
from app.pricing_routes import enforce_preview_checkout_rate_limit
from app.pricing_service import (
    active_pricing_version,
    pricing_entry_map,
    pricing_matrix_entry,
    site_tariff_amount,
)
from app.robokassa_service import (
    RobokassaError,
    SUCCESS_KIND_MANUAL_SERVICE,
    SUCCESS_KIND_MEMBER_OFFER,
    SUCCESS_KIND_PUBLIC_MASTERCLASS,
    confirm_payment,
    create_live_probe_payment,
    create_manual_service_payment,
    create_member_offer_payment,
    create_personal_access_payment,
    create_payment,
)
from app.robokassa_subscription_service import (
    SUCCESS_KIND_SUBSCRIPTION,
    cancel_subscription,
    create_subscription_payment,
    public_subscription_offer,
    serialize_subscription,
    subscription_for_user,
)


router = APIRouter(tags=["payments"])
GO_PAYMENT_HOSTS = {
    "go.похудение-это-есть.рф",
    "go.xn-----jlceacr3bggd8ajed5a6kl.xn--p1ai",
}
GO_TEST_PRICE_CODE = "site.masterclass.basic"
MANUAL_PAYMENT_PAGE = Path(__file__).with_name("static") / "manual-payment.html"
FIXED_PAYMENT_PAGE = Path(__file__).with_name("static") / "fixed-payment.html"
FIXED_PAYMENT_AMOUNTS = {"payment_5900": 5900, "payment_7990": 7990, "payment_9800": 9800}
SUBSCRIPTION_PAGE = Path(__file__).with_name("static") / "coaching-subscription.html"

SUCCESS_CONTENT = {
    SUCCESS_KIND_PUBLIC_MASTERCLASS: {
        "title": "Оплата прошла успешно!",
        "html": (
            "<p>Логин, пароль и обычная ссылка на личный кабинет отправлены на почту, которую вы указали при оплате.</p>"
            "<p>Если вы начали оплату в этом браузере, ниже появится кнопка быстрого входа. Она действует 60 минут после подтверждения платежа.</p>"
            "<p>Если письма нет, проверьте папку «Спам».</p>"
            "<p>При любых технических проблемах напишите мне: <a href=\"https://t.me/FitnessSergey\">в Telegram</a> или <a href=\"https://max.ru/u/f9LHodD0cOJjmbADdxMaO0UzEfR_55NRvOSwSuS3C6mWE5T27DPcpczbvEw\">в MAX</a>.</p>"
        ),
    },
    SUCCESS_KIND_MANUAL_SERVICE: {
        "title": "Оплата прошла успешно!",
        "html": (
            "<p>Чек о покупке отправлен вам на почту, которую вы указали при оплате.</p>"
            "<p>Мне тоже придёт уведомление об оплате, но вы можете сразу написать мне: <a href=\"https://t.me/FitnessSergey\">в Telegram</a> или <a href=\"https://max.ru/u/f9LHodD0cOJjmbADdxMaO0UzEfR_55NRvOSwSuS3C6mWE5T27DPcpczbvEw\">в MAX</a>.</p>"
        ),
    },
    SUCCESS_KIND_MEMBER_OFFER: {
        "title": "Оплата прошла успешно!",
        "html": (
            "<p>Чек о покупке отправлен вам на почту, которую вы указали при оплате.</p>"
            "<p>Доступ к приобретённым материалам проверяйте в <a href=\"/lk\">личном кабинете</a>.</p>"
            "<p>Если вы оплачивали консультацию или курс, который открывается после прохождения другого курса, и хотите уточнить сроки — напишите мне: <a href=\"https://t.me/FitnessSergey\">в Telegram</a> или <a href=\"https://max.ru/u/f9LHodD0cOJjmbADdxMaO0UzEfR_55NRvOSwSuS3C6mWE5T27DPcpczbvEw\">в MAX</a>.</p>"
        ),
    },
    SUCCESS_KIND_SUBSCRIPTION: {
        "title": "Первый месяц сопровождения оплачен!",
        "html": (
            "<p>Подписка активна. Следующее списание произойдёт через месяц по той же цене.</p>"
            "<p>Управлять подпиской и отключить будущие списания можно на "
            "<a href=\"/subscription\">странице подписки</a> после входа в ваш аккаунт.</p>"
            "<p>Если нужен быстрый ответ, напишите мне "
            "<a href=\"https://t.me/FitnessSergey\">в Telegram</a>.</p>"
        ),
    },
}


def _success_kind(payment: Payment) -> str:
    payload = payment.raw_payload or {}
    kind = payload.get("success_kind")
    if kind in SUCCESS_CONTENT:
        return str(kind)
    if payload.get("account_purchase"):
        return SUCCESS_KIND_MEMBER_OFFER
    return SUCCESS_KIND_PUBLIC_MASTERCLASS
GO_TEST_EMAIL = "robokassa-test@pohudenie-eto-est.invalid"


class ExternalLegalIn(BaseModel):
    accept_offer: bool = Field(strict=True)
    data_consent: bool = Field(strict=True)


def require_external_consent(body: ExternalLegalIn) -> None:
    if not body.accept_offer or not body.data_consent:
        raise HTTPException(422, "Примите оферту и отдельно подтвердите согласие на обработку данных")


class RobokassaCheckoutIn(ExternalLegalIn):
    course_support: bool | None = Field(default=None, strict=True)
    price_code: str = Field(min_length=3, max_length=120)
    email: str = Field(min_length=3, max_length=320)
    intensive_offer: str | None = Field(default=None, max_length=1024)
    source_context: str | None = Field(default=None, max_length=160)
    browser_context: str | None = Field(default=None, max_length=512)
    acquisition_query: dict[
        Annotated[str, StringConstraints(max_length=64)],
        Annotated[str, StringConstraints(max_length=512)],
    ] | None = Field(default=None, max_length=8)


def native_checkout_consent(db: Session, user_id: uuid.UUID, body: ExternalLegalIn) -> dict:
    require_external_consent(body)
    snapshot = checkout_legal_snapshot("native_checkout")
    db.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
    record_data_consent(db, user_id, snapshot)
    return snapshot


class NativeOfferCheckoutIn(ExternalLegalIn):
    offer_code: str = Field(min_length=3, max_length=120)
    focus_product_code: str | None = Field(default=None, max_length=40)
    expected_price: int | None = Field(default=None, ge=0)


class NativeCourseOfferCheckoutIn(ExternalLegalIn):
    offer_code: str = Field(min_length=3, max_length=120)
    placement: str = Field(min_length=1, max_length=80)
    placement_token: str = Field(min_length=20, max_length=4096)
    expected_price: int | None = Field(default=None, ge=0)


class NativeTariffCheckoutIn(ExternalLegalIn):
    price_code: str = Field(min_length=3, max_length=120)


class ManualPaymentCheckoutIn(ExternalLegalIn):
    amount: Decimal = Field(gt=0, le=10_000_000, max_digits=14, decimal_places=2)
    payer_name: str = Field(default="", max_length=255)
    email: str = Field(min_length=3, max_length=320)
    comment: str = Field(default="", max_length=1000)


class FixedPaymentCheckoutIn(ExternalLegalIn):
    payment_page: Literal["payment_5900", "payment_7990", "payment_7900", "payment_9800"]
    payer_name: str = Field(default="", max_length=255)
    email: str = Field(min_length=3, max_length=320)
    comment: str = Field(default="", max_length=1000)


class SubscriptionCheckoutIn(ExternalLegalIn):
    email: str = Field(min_length=3, max_length=320)
    accept_terms: bool


def _require_go_test_host(request: Request) -> None:
    host = (request.url.hostname or "").lower()
    if host not in GO_PAYMENT_HOSTS and host != "testserver":
        raise HTTPException(status.HTTP_404_NOT_FOUND)


def _go_origin(request: Request) -> str:
    return f"{request.url.scheme}://{request.url.netloc}"


def _go_test_settings(request: Request, settings: Settings) -> Settings:
    origin = _go_origin(request)
    return settings.model_copy(
        update={
            "robokassa_result_url_2": f"{origin}/integrations/robokassa/result2",
            "robokassa_success_url_2": f"{origin}/payments/robokassa/success",
            "robokassa_fail_url_2": f"{origin}/payments/robokassa/fail",
        }
    )


def _go_live_probe_settings(request: Request, settings: Settings) -> Settings:
    origin = _go_origin(request)
    return settings.model_copy(
        update={
            "robokassa_test_mode": False,
            "robokassa_result_url_2": f"{origin}/integrations/robokassa/result2",
            "robokassa_success_url_2": f"{origin}/payments/robokassa/live-probe-success",
            "robokassa_fail_url_2": f"{origin}/payments/robokassa/live-probe-fail",
        }
    )


@router.get("/payment", include_in_schema=False)
@router.get("/payment_all", include_in_schema=False)
@router.get("/pay", include_in_schema=False)
def manual_payment_page() -> FileResponse:
    return FileResponse(
        MANUAL_PAYMENT_PAGE,
        media_type="text/html; charset=utf-8",
        headers={"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-cache"},
    )


@router.get("/payment_5900", include_in_schema=False)
@router.get("/payment_7990", include_in_schema=False)
@router.get("/payment_9800", include_in_schema=False)
def fixed_payment_page(request: Request) -> HTMLResponse:
    page = request.url.path.lstrip("/")
    amount = FIXED_PAYMENT_AMOUNTS[page]
    html = FIXED_PAYMENT_PAGE.read_text(encoding="utf-8")
    return HTMLResponse(
        html.replace("{{payment_page}}", page).replace("{{amount}}", f"{amount:,}".replace(",", " ")),
        headers={"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-cache"},
    )


@router.get("/payment_7900", include_in_schema=False)
def legacy_fixed_payment_page() -> RedirectResponse:
    return RedirectResponse("/payment_7990", status_code=308)


@router.get("/subscription", include_in_schema=False)
@router.get("/subscription/", include_in_schema=False)
def coaching_subscription_page() -> FileResponse:
    return FileResponse(
        SUBSCRIPTION_PAGE,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/api/payments/robokassa/subscription/offer")
def robokassa_subscription_offer(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    if not settings.robokassa_recurring_worker_enabled:
        raise HTTPException(503, "Подписка пока не опубликована")
    version = active_pricing_version(db)
    if version is None:
        raise HTTPException(503, "Активная версия цен не опубликована")
    try:
        return public_subscription_offer(db, version)
    except RobokassaError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/api/payments/robokassa/subscription/checkout")
def robokassa_subscription_checkout(
    body: SubscriptionCheckoutIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    _enforce_checkout_origin(request, settings)
    enforce_preview_checkout_rate_limit(request)
    if not settings.robokassa_recurring_worker_enabled:
        raise HTTPException(503, "Подписка пока не опубликована")
    require_external_consent(body)
    if not body.accept_terms:
        raise HTTPException(422, "Подтвердите ежемесячные автоматические списания")
    version = active_pricing_version(db)
    if version is None:
        raise HTTPException(503, "Активная версия цен не опубликована")
    try:
        return create_subscription_payment(
            db,
            settings,
            version,
            body.email,
            terms_ip=request.client.host if request.client else None,
            terms_user_agent=request.headers.get("user-agent"),
            legal_acceptance=checkout_legal_snapshot("subscription"),
            resume_user_id=(actor.id if (actor := native_session_user(request, db)) else None),
        )
    except RobokassaError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.get("/api/payments/robokassa/subscription/mine")
def robokassa_my_subscription(
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    user = require_native_user(request, db)
    return {"ok": True, "subscription": serialize_subscription(subscription_for_user(db, user), db)}


@router.post("/api/payments/robokassa/subscription/cancel")
def robokassa_cancel_subscription(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    _enforce_checkout_origin(request, settings)
    user = require_native_user(request, db)
    try:
        row = cancel_subscription(db, user)
    except RobokassaError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True, "subscription": serialize_subscription(row)}


def _robokassa_redirect(payment_form: dict) -> RedirectResponse:
    action = str(payment_form["action"])
    separator = "&" if "?" in action else "?"
    payment_url = f'{action}{separator}{urlencode(payment_form["fields"])}'
    return RedirectResponse(payment_url, status_code=status.HTTP_303_SEE_OTHER)


@router.get("/access-links/{token}", include_in_schema=False)
def personal_access_payment_page(token: str, db: Session = Depends(get_db)) -> HTMLResponse:
    link = link_by_token(db, token)
    if link is None or link.mode != "paid" or not active_link(link):
        raise HTTPException(status.HTTP_410_GONE, "Персональное предложение больше не доступно")
    return HTMLResponse(
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Персональное предложение</title><link rel="stylesheet" href="/assets/site-typography.css?v=20261018-brand-hero">'
        '<link rel="stylesheet" href="/legal/legal.css">'
        '</head><body><main class="legal-page"><h1>Персональное предложение</h1>'
        f'<p>К оплате: {escape(str(link.final_amount))} ₽.</p>'
        '<p>Состав и условия покупки согласованы с Исполнителем в личной переписке.</p>'
        f'<form method="post" action="/access-links/{escape(token, quote=True)}">'
        '<p><label><input type="checkbox" name="accept_offer" value="true" required> '
        'Принимаю <a href="/legal/offer" target="_blank" rel="noopener">публичную оферту</a> '
        'и условия предложения, согласованные в личной переписке.</label></p>'
        '<p><label><input type="checkbox" name="data_consent" value="true" required> '
        'Даю <a href="/legal/consent" target="_blank" rel="noopener">согласие на обработку персональных данных</a>. '
        '<a href="/legal/privacy" target="_blank" rel="noopener">Политика обработки данных</a>.</label></p>'
        '<button type="submit">Перейти к оплате</button></form></main>'
        '<div data-edabalans-site-footer></div><script src="/site-footer.js" defer></script></body></html>',
        headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer"},
    )


@router.post("/access-links/{token}", include_in_schema=False)
async def personal_access_payment_redirect(
    token: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    _enforce_checkout_origin(request, settings)
    enforce_preview_checkout_rate_limit(request)
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/x-www-form-urlencoded":
        raise HTTPException(415, "Ожидается форма оплаты")
    raw = await request.body()
    if len(raw) > 4096:
        raise HTTPException(413, "Форма оплаты слишком большая")
    try:
        form = parse_qs(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "Некорректная форма оплаты") from exc
    if form.get("accept_offer") != ["true"] or form.get("data_consent") != ["true"]:
        raise HTTPException(422, "Примите оферту и отдельно подтвердите согласие на обработку данных")
    link = link_by_token(db, token, for_update=True)
    if link is None or link.mode != "paid" or not active_link(link):
        raise HTTPException(status.HTTP_410_GONE, "Персональное предложение больше не доступно")
    try:
        checkout = create_personal_access_payment(
            db, settings, link, legal_acceptance=checkout_legal_snapshot("personal_payment"),
        )
    except RobokassaError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    return _robokassa_redirect(checkout["payment_form"])


@router.get("/robokassa-test", include_in_schema=False)
def robokassa_go_test_page(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    _require_go_test_host(request)
    if not settings.robokassa_test_mode:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    version = active_pricing_version(db)
    if version is None:
        raise HTTPException(503, "Активная версия цен не опубликована")
    entry = pricing_entry_map(db, version).get(GO_TEST_PRICE_CODE)
    if entry is None or not entry.enabled:
        raise HTTPException(503, "Тестовый тариф недоступен")
    amount = site_tariff_amount(entry)
    amount_label = f"{amount:,.0f}".replace(",", " ")
    return HTMLResponse(
        "<!doctype html><html lang=\"ru\"><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex,nofollow">'
        "<title>Проверка оплаты</title>"
        "<link rel=\"preload\" href=\"/assets/fonts/manrope-cyrillic-v1.woff2\" as=\"font\" type=\"font/woff2\" crossorigin><link rel=\"preload\" href=\"/assets/fonts/manrope-latin-v1.woff2\" as=\"font\" type=\"font/woff2\" crossorigin><link rel=\"stylesheet\" href=\"/assets/site-typography.css?v=20261018-brand-hero\"><style>body{margin:0;min-height:100svh;display:grid;place-items:center;"
        "background:#f1f9ff;font-family:var(--ed-font-body, Manrope, Arial, sans-serif)}"
        "button{padding:18px 28px;border:0;border-radius:16px;background:#159ee4;"
        "color:#fff;font-size:18px;font-weight:700;cursor:pointer;"
        "box-shadow:0 12px 30px #159ee444}</style>"
        '<form action="/robokassa-test/start" method="POST">'
        f'<button type="submit">Проверить оплату · {amount_label} ₽</button>'
        "</form></html>",
        headers={"X-Robots-Tag": "noindex, nofollow"},
    )


@router.post("/robokassa-test/start", include_in_schema=False)
def robokassa_go_test_start(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    _require_go_test_host(request)
    if not settings.robokassa_test_mode:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    enforce_preview_checkout_rate_limit(request)
    version = active_pricing_version(db)
    if version is None:
        raise HTTPException(503, "Активная версия цен не опубликована")
    try:
        checkout = create_payment(
            db,
            _go_test_settings(request, settings),
            version,
            GO_TEST_PRICE_CODE,
            GO_TEST_EMAIL,
        )
    except RobokassaError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc
    return _robokassa_redirect(checkout["payment_form"])


@router.get("/robokassa-live-probe", include_in_schema=False)
def robokassa_live_probe_page(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    _require_go_test_host(request)
    if not settings.robokassa_live_probe_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return HTMLResponse(
        "<!doctype html><html lang=\"ru\"><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex,nofollow">'
        "<title>Реальная проверка Robokassa</title>"
        "<link rel=\"preload\" href=\"/assets/fonts/manrope-cyrillic-v1.woff2\" as=\"font\" type=\"font/woff2\" crossorigin><link rel=\"preload\" href=\"/assets/fonts/manrope-latin-v1.woff2\" as=\"font\" type=\"font/woff2\" crossorigin><link rel=\"stylesheet\" href=\"/assets/site-typography.css?v=20261018-brand-hero\"><style>body{margin:0;min-height:100svh;display:grid;place-items:center;"
        "background:#f1f9ff;color:#173f70;font:16px/1.5 var(--ed-font-body, Manrope, Arial, sans-serif)}"
        "main{width:min(440px,calc(100% - 40px));padding:30px;box-sizing:border-box;"
        "border-radius:24px;background:#fff;box-shadow:0 20px 60px #176ba326}"
        "h1{font-size:25px;line-height:1.15;margin:0 0 12px}p{margin:0 0 18px}"
        "label{display:block;font-weight:700;margin-bottom:6px}input{width:100%;"
        "box-sizing:border-box;padding:14px;border:1px solid #9bc7e3;border-radius:12px;"
        "font:inherit;margin-bottom:14px}button{width:100%;padding:16px;border:0;"
        "border-radius:14px;background:#159ee4;color:#fff;font-size:18px;font-weight:700;"
        "cursor:pointer;box-shadow:0 12px 30px #159ee444}.note{font-size:14px;color:#526f8f}"
        "</style><main><h1>Реальная оплата 10 ₽</h1>"
        "<p>Отдельная техническая проверка прямой связи с Robokassa. Это настоящий платёж.</p>"
        '<form action="/robokassa-live-probe/start" method="POST">'
        '<label for="email">Email для чека</label>'
        '<input id="email" name="email" type="email" autocomplete="email" required '
        'maxlength="320" placeholder="name@example.ru">'
        '<button type="submit">Перейти к оплате · 10 ₽</button></form>'
        '<p class="note">Покупательский аккаунт, доступ к курсу и письмо этой проверкой не создаются.</p>'
        "</main></html>",
        headers={"X-Robots-Tag": "noindex, nofollow"},
    )


@router.post("/robokassa-live-probe/start", include_in_schema=False)
async def robokassa_live_probe_start(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RedirectResponse:
    _require_go_test_host(request)
    if not settings.robokassa_live_probe_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    _enforce_checkout_origin(request, settings)
    enforce_preview_checkout_rate_limit(request)
    if not request.headers.get("content-type", "").lower().startswith(
        "application/x-www-form-urlencoded"
    ):
        raise HTTPException(415, "Ожидается форма оплаты")
    body = await request.body()
    if len(body) > 4096:
        raise HTTPException(413, "Форма оплаты слишком большая")
    try:
        email = parse_qs(body.decode("utf-8"), keep_blank_values=True).get("email", [""])[0]
        checkout = create_live_probe_payment(
            db,
            _go_live_probe_settings(request, settings),
            email,
        )
    except (UnicodeDecodeError, RobokassaError) as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc
    return _robokassa_redirect(checkout["payment_form"])


def _enforce_checkout_origin(request: Request, settings: Settings) -> None:
    origin = request.headers.get("origin")
    if not origin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "checkout origin required")
    origin_host = (urlsplit(origin).hostname or "").lower()
    request_host = (request.headers.get("host") or "").split(":", 1)[0].lower()
    allowed_hosts = {
        (urlsplit(item).hostname or "").lower() for item in settings.allowed_origins_list
    }
    allowed_hosts.update({"app.edabalans.ru", request_host})
    if origin_host not in allowed_hosts:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "checkout origin rejected")


@router.post("/api/payments/robokassa/checkout")
def robokassa_checkout(
    body: RobokassaCheckoutIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    _enforce_checkout_origin(request, settings)
    enforce_preview_checkout_rate_limit(request)
    require_external_consent(body)
    version = active_pricing_version(db)
    if version is None:
        raise HTTPException(503, "Активная версия цен не опубликована")
    discount_user_id: uuid.UUID | None = None
    if body.intensive_offer:
        discount_user_id = offer_user_id(db, body.intensive_offer)
        if discount_user_id is None:
            raise HTTPException(403, "Персональная скидка истекла или недействительна")
    try:
        result = create_payment(
            db,
            settings,
            version,
            body.price_code,
            body.email,
            offer_user_id=discount_user_id,
            source_context=body.source_context,
            browser_context=body.browser_context,
            acquisition_query=body.acquisition_query,
            course_support=body.course_support,
            legal_acceptance=checkout_legal_snapshot("public_checkout"),
        )
        payment = db.scalar(select(Payment).where(
            Payment.source == "robokassa",
            Payment.external_order_id == result["invoice_id"],
        ))
        raw_grant = create_payment_browser_grant(db, payment, body.email, settings) if payment else None
        if raw_grant:
            set_payment_grant_cookie(response, raw_grant)
        return result
    except RobokassaError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc


def _payment_form_html(payment_form: dict) -> str:
    fields = "".join(
        f'<input type="hidden" name="{escape(str(name), quote=True)}" value="{escape(str(value), quote=True)}">'
        for name, value in (payment_form.get("fields") or {}).items()
    )
    action = escape(str(payment_form["action"]), quote=True)
    return (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex,nofollow"><title>Переход к оплате</title>'
        '<link rel=\"preload\" href=\"/assets/fonts/manrope-cyrillic-v1.woff2\" as=\"font\" type=\"font/woff2\" crossorigin><link rel=\"preload\" href=\"/assets/fonts/manrope-latin-v1.woff2\" as=\"font\" type=\"font/woff2\" crossorigin><link rel=\"stylesheet\" href=\"/assets/site-typography.css?v=20261018-brand-hero\"><style>body{margin:0;min-height:100svh;display:grid;place-items:center;'
        'font:16px var(--ed-font-body, Manrope, Arial, sans-serif);background:#eef8ff;color:#173f70}'
        'main{padding:28px;text-align:center}button{padding:14px 22px;border:0;border-radius:12px;'
        'background:#159ee4;color:#fff;font-weight:700}</style></head><body><main>'
        '<p>Открываю безопасную страницу оплаты…</p>'
        f'<form id="payment" action="{action}" method="POST">{fields}'
        '<button type="submit">Продолжить</button></form></main>'
        '<script>document.getElementById("payment").submit()</script></body></html>'
    )


@router.post("/payments/robokassa/start", include_in_schema=False)
@router.post("/api/payments/robokassa/start", include_in_schema=False)
async def robokassa_first_party_start(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HTMLResponse:
    """First-party checkout handoff that can safely bind the returning browser."""
    _enforce_checkout_origin(request, settings)
    enforce_preview_checkout_rate_limit(request)
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    if content_type != "application/x-www-form-urlencoded":
        raise HTTPException(415, "Ожидается форма оплаты")
    raw_body = await request.body()
    if len(raw_body) > 16_384:
        raise HTTPException(413, "Форма оплаты слишком большая")
    try:
        form = {key: values[-1] for key, values in parse_qs(raw_body.decode(), keep_blank_values=True).items()}
        support_choice = form.get("course_support")
        if support_choice is not None and support_choice not in {"true", "false"}:
            raise ValueError("Invalid course support choice")
        body = RobokassaCheckoutIn(
            course_support=None if support_choice is None else support_choice == "true",
            price_code=form.get("price_code", ""),
            email=form.get("email", ""),
            accept_offer=form.get("accept_offer") == "true",
            data_consent=form.get("data_consent") == "true",
            intensive_offer=form.get("intensive_offer") or None,
            source_context=form.get("source_context") or None,
            browser_context=form.get("browser_context") or None,
            acquisition_query={
                key: form[key]
                for key in ("utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "yclid")
                if form.get(key)
            } or None,
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise HTTPException(422, "Некорректные данные оплаты") from exc
    require_external_consent(body)
    version = active_pricing_version(db)
    if version is None:
        raise HTTPException(503, "Активная версия цен не опубликована")
    displayed_version = form.get("pricing_version")
    if displayed_version and displayed_version != str(version.version_number):
        raise HTTPException(409, "Тарифы изменились. Обновите главную страницу и выберите тариф заново.")
    discount_user_id = offer_user_id(db, body.intensive_offer) if body.intensive_offer else None
    if body.intensive_offer and discount_user_id is None:
        raise HTTPException(403, "Персональная скидка истекла или недействительна")
    try:
        result = create_payment(
            db, settings, version, body.price_code, body.email,
            offer_user_id=discount_user_id,
            source_context=body.source_context,
            browser_context=body.browser_context,
            acquisition_query=body.acquisition_query,
            course_support=body.course_support,
            require_course_support_choice=True,
            legal_acceptance=checkout_legal_snapshot("public_checkout"),
        )
        payment = db.scalar(select(Payment).where(
            Payment.source == "robokassa",
            Payment.external_order_id == result["invoice_id"],
        ))
        raw_grant = create_payment_browser_grant(db, payment, body.email, settings) if payment else None
    except RobokassaError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc
    response = HTMLResponse(
        _payment_form_html(result["payment_form"]),
        headers={"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store"},
    )
    if raw_grant:
        set_payment_grant_cookie(response, raw_grant)
    return response


@router.post("/api/payments/robokassa/manual-checkout")
def robokassa_manual_checkout(
    body: ManualPaymentCheckoutIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    _enforce_checkout_origin(request, settings)
    enforce_preview_checkout_rate_limit(request)
    require_external_consent(body)
    try:
        return create_manual_service_payment(
            db, settings, body.amount, body.payer_name, body.email, body.comment,
            legal_acceptance=checkout_legal_snapshot("manual_payment")
        )
    except RobokassaError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/payments/robokassa/fixed-checkout")
def robokassa_fixed_checkout(
    body: FixedPaymentCheckoutIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    _enforce_checkout_origin(request, settings)
    enforce_preview_checkout_rate_limit(request)
    require_external_consent(body)
    page_code = "payment_7990" if body.payment_page == "payment_7900" else body.payment_page
    try:
        return create_manual_service_payment(
            db, settings, Decimal(FIXED_PAYMENT_AMOUNTS[page_code]),
            body.payer_name, body.email, body.comment,
            legal_acceptance=checkout_legal_snapshot("manual_payment"),
        )
    except RobokassaError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/payments/robokassa/account-tariffs/checkout")
def robokassa_account_tariff_checkout(
    body: NativeTariffCheckoutIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    _enforce_checkout_origin(request, settings)
    enforce_preview_checkout_rate_limit(request)
    user = require_native_user(request, db)
    if review_blocks_access(user):
        raise HTTPException(409, "Покупка в личном кабинете доступна после проверки доступов")
    already_owned = db.scalar(
        select(UserAccess.id)
        .join(Resource, Resource.id == UserAccess.resource_id)
        .where(UserAccess.user_id == user.id, Resource.code == "ACCESS_MASTERCLASS", UserAccess.revoked_at.is_(None), UserAccess.paused_at.is_(None))
    )
    if already_owned is not None:
        raise HTTPException(409, "Мастер-класс уже доступен в личном кабинете")
    version = active_pricing_version(db)
    if version is None:
        raise HTTPException(503, "Активная версия цен не опубликована")
    try:
        legal_acceptance = native_checkout_consent(db, user.id, body)
        return create_payment(
            db, settings, version, body.price_code, primary_email(db, user.id), account_user=user,
            legal_acceptance=legal_acceptance,
        )
    except RobokassaError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/payments/robokassa/account-offers/checkout")
def robokassa_account_offer_checkout(
    body: NativeOfferCheckoutIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    from app.legacy_upgrade_service import CONFIRMED_PREFIX, OFFER_CODE, confirmed_offer_payload

    _enforce_checkout_origin(request, settings)
    enforce_preview_checkout_rate_limit(request)
    user = require_native_user(request, db)
    legal_acceptance = native_checkout_consent(db, user.id, body)
    personal = body.offer_code.startswith(CONFIRMED_PREFIX)
    if personal:
        db.refresh(user, with_for_update={"key_share": True})
        payload = confirmed_offer_payload(db, user)
    else:
        payload = build_offers(
            db, user, "offers-hub", use_pricing_catalog=settings.pricing_catalog_enabled,
            focus_product_code=body.focus_product_code, readonly=True,
        )
    card = next((item for item in (payload or {}).get("offers", []) if item["code"] == body.offer_code), None)
    if card is None:
        raise HTTPException(409, "Предложение больше не доступно")
    upgrade = payload.get("upgrade_ladder") and card["code"].startswith("upgrade:")
    if (personal or card["code"] == OFFER_CODE or upgrade or payload.get("staged_upsells")) and body.expected_price != card["price"]:
        raise HTTPException(409, "Цена изменилась. Обновите предложение.")
    try:
        checkout = create_offer_checkout_record(db, user, payload, card)
        matrix_entry = pricing_matrix_entry(payload.get("stage"), card["code"]) if payload.get("staged_upsells") else None
        return create_member_offer_payment(
            db, settings, checkout, user, primary_email(db, user.id), legal_acceptance=legal_acceptance,
            **({"matrix_entry": matrix_entry} if matrix_entry else {}),
        )
    except RobokassaError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/payments/robokassa/course-offers/checkout")
def robokassa_course_offer_checkout(
    body: NativeCourseOfferCheckoutIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    _enforce_checkout_origin(request, settings)
    enforce_preview_checkout_rate_limit(request)
    if body.placement not in EMBED_PLACEMENTS:
        raise HTTPException(422, "unknown masterclass placement")
    require_placement(request, body.placement, body.placement_token, settings)
    user = resolve_masterclass_user(request, db, "", settings)
    legal_acceptance = native_checkout_consent(db, user.id, body)
    payload = build_offers(
        db, user, body.placement, use_pricing_catalog=settings.pricing_catalog_enabled,
    )
    card = next((item for item in payload["offers"] if item["code"] == body.offer_code), None)
    if card is None:
        raise HTTPException(409, "Предложение больше не доступно")
    if payload.get("staged_upsells") and body.expected_price != card["price"]:
        raise HTTPException(409, "Цена изменилась. Обновите предложение.")
    try:
        checkout = create_offer_checkout_record(db, user, payload, card)
        matrix_entry = pricing_matrix_entry(payload.get("stage"), card["code"]) if payload.get("staged_upsells") else None
        return create_member_offer_payment(
            db, settings, checkout, user, primary_email(db, user.id),
            purchase_place="account" if body.placement == "offers-hub" else "course",
            **({"matrix_entry": matrix_entry} if matrix_entry else {}),
            legal_acceptance=legal_acceptance,
        )
    except RobokassaError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from exc


@router.post("/integrations/robokassa/result2", include_in_schema=False)
async def robokassa_result2(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PlainTextResponse:
    body = await request.body()
    if len(body) > 65_536:
        raise HTTPException(413, "ResultUrl2 is too large")
    try:
        invoice_id = confirm_payment(db, settings, body.decode("ascii"))
    except (UnicodeDecodeError, RobokassaError) as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    return PlainTextResponse(f"OK{invoice_id}")


@router.get("/api/payments/robokassa/{invoice_id}/status")
def robokassa_status(
    invoice_id: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    payment = db.scalar(
        select(Payment).where(
            Payment.source == "robokassa",
            Payment.external_order_id == invoice_id,
        )
    )
    if payment is None:
        raise HTTPException(404, "Счёт не найден")
    return {
        "ok": True,
        "invoice_id": invoice_id,
        "status": payment.payment_status,
        "success_kind": _success_kind(payment),
        "entry_mode": auto_login_state(db, request, payment, settings),
    }


@router.post("/api/payments/robokassa/{invoice_id}/claim")
def robokassa_claim_session(
    invoice_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    payment = db.scalar(select(Payment).where(
        Payment.source == "robokassa",
        Payment.external_order_id == invoice_id,
    ))
    if payment is None:
        raise HTTPException(404, "Счёт не найден")
    expires_at = claim_payment_session(db, request, response, payment, settings)
    return {"ok": True, "account_url": "/lk", "expires_at": expires_at.isoformat()}


def _return_page(
    title: str,
    message: str,
    *,
    invoice_id: str | None = None,
    return_url: str | None = "/preview/homepage-release-candidate#pricing",
    success_kind: str | None = None,
) -> HTMLResponse:
    polling = ""
    if invoice_id and invoice_id.isdigit():
        polling = f"""<script>
const statusUrl='/api/payments/robokassa/{invoice_id}/status';
const claimUrl='/api/payments/robokassa/{invoice_id}/claim';
const successContent={json.dumps(SUCCESS_CONTENT, ensure_ascii=False)};
function showPaid(kind,entryMode){{const content=successContent[kind]||successContent[{json.dumps(SUCCESS_KIND_PUBLIC_MASTERCLASS)}];document.title=content.title;document.getElementById('payment-page-title').textContent=content.title;document.getElementById('state').innerHTML=entryMode==='existing_account'?'<p>Покупка добавлена в ваш существующий личный кабинет.</p><p>Новый пароль и повторное письмо не создавались. Войдите обычным способом.</p>':content.html;const actions=document.getElementById('payment-actions');actions.innerHTML='';const button=document.createElement('button');if(entryMode==='auto_login'){{button.textContent='Перейти в личный кабинет';button.onclick=claim;actions.appendChild(button);}}else{{const link=document.createElement('a');link.href='/lk';link.textContent='Открыть личный кабинет';actions.appendChild(link);}}}}
async function claim(){{const button=document.querySelector('#payment-actions button');if(button){{button.disabled=true;button.textContent='Открываю…';}}try{{const r=await fetch(claimUrl,{{method:'POST',credentials:'same-origin'}});const d=await r.json();if(!r.ok)throw Object.assign(new Error(d.detail||'Не удалось войти'),{{status:r.status}});location.assign(d.account_url||'/lk');}}catch(error){{window.EdabalansBrowserErrors?.report('checkout-claim',error,{{surface:'checkout'}});document.getElementById('payment-error').textContent=error.message;if(button){{button.disabled=false;button.textContent='Перейти в личный кабинет';}}}}}}
let statusReportSent=false;
async function check(){{
  try {{
    const r=await fetch(statusUrl,{{credentials:'same-origin'}});
    if(!r.ok)throw Object.assign(new Error('Payment status unavailable'),{{status:r.status}});
    const d=await r.json();
    if(d.status==='paid'){{showPaid(d.success_kind,d.entry_mode);return;}}
    if(d.status==='test_paid'){{document.getElementById('state').textContent='Тестовая оплата подтверждена.';return;}}
    statusReportSent=false;
  }} catch(error) {{
    if(!statusReportSent)window.EdabalansBrowserErrors?.report('checkout-status',error,{{surface:'checkout'}});
    statusReportSent=true;
  }}
  setTimeout(check,2000);
}}
check();
</script>"""
    if success_kind:
        content = SUCCESS_CONTENT[success_kind]
        title = content["title"]
        message = content["html"]
    return_link = (
        f'<p><a href="{escape(return_url, quote=True)}">Вернуться на сайт</a></p>'
        if return_url else ""
    )
    return HTMLResponse(f"""<!doctype html><html lang=\"ru\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><meta name=\"robots\" content=\"noindex,nofollow\"><title>{title}</title><link rel=\"preload\" href=\"/assets/fonts/manrope-cyrillic-v1.woff2\" as=\"font\" type=\"font/woff2\" crossorigin><link rel=\"preload\" href=\"/assets/fonts/manrope-latin-v1.woff2\" as=\"font\" type=\"font/woff2\" crossorigin><link rel=\"stylesheet\" href=\"/assets/site-typography.css?v=20261018-brand-hero\"><style>body{{margin:0;min-height:100svh;display:grid;grid-template-rows:1fr auto;place-items:center;background:#eef8ff;color:#173f70;font:16px/1.5 var(--ed-font-body, Manrope, Arial, sans-serif)}}main{{box-sizing:border-box;width:calc(100% - 40px);max-width:560px;margin:20px;padding:32px;border-radius:24px;background:white;box-shadow:0 20px 60px #176ba326;text-align:left}}a{{color:#167bc0}}#state p{{margin:0 0 14px}}#state p:last-child{{margin-bottom:0}}#payment-actions{{margin-top:22px}}#payment-actions button,#payment-actions a{{display:inline-block;padding:14px 20px;border:0;border-radius:12px;background:#159ee4;color:#fff;text-decoration:none;font:700 16px var(--ed-font-body, Manrope, Arial, sans-serif);cursor:pointer}}#payment-error{{color:#a33;margin-top:12px}}</style></head><body><main><h1 id=\"payment-page-title\">{title}</h1><div id=\"state\">{message}</div><div id=\"payment-actions\"></div><div id=\"payment-error\" aria-live=\"polite\"></div>{return_link}</main><div style="width:100%" data-edabalans-site-footer></div><script src="/site-footer.js" defer></script>{polling}</body></html>""", headers={"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store"})


@router.get("/payments/robokassa/success", include_in_schema=False)
def robokassa_success(
    InvId: str | None = Query(default=None),
) -> HTMLResponse:
    return _return_page(
        "Проверяем оплату",
        "Robokassa приняла платёж. Ждём подтверждение от платёжного сервера…",
        invoice_id=InvId,
        return_url=None,
    )


@router.get("/preview/robokassa-success", include_in_schema=False)
def robokassa_success_preview() -> HTMLResponse:
    return _return_page(
        "Оплата прошла успешно!",
        "",
        return_url=None,
        success_kind=SUCCESS_KIND_PUBLIC_MASTERCLASS,
    )


@router.get("/preview/robokassa-success/manual-service", include_in_schema=False)
def robokassa_manual_service_success_preview() -> HTMLResponse:
    return _return_page(
        "Оплата прошла успешно!",
        "",
        return_url=None,
        success_kind=SUCCESS_KIND_MANUAL_SERVICE,
    )


@router.get("/preview/robokassa-success/member-offer", include_in_schema=False)
def robokassa_member_offer_success_preview() -> HTMLResponse:
    return _return_page(
        "Оплата прошла успешно!",
        "",
        return_url=None,
        success_kind=SUCCESS_KIND_MEMBER_OFFER,
    )


@router.get("/payments/robokassa/fail", include_in_schema=False)
def robokassa_fail(request: Request) -> HTMLResponse:
    return _return_page(
        "Оплата не завершена",
        "Деньги не списаны. Можно вернуться и попробовать ещё раз.",
        return_url=(
            "/robokassa-test"
            if (request.url.hostname or "").lower() in GO_PAYMENT_HOSTS
            else "/preview/homepage-release-candidate#pricing"
        ),
    )


@router.get("/payments/robokassa/live-probe-success", include_in_schema=False)
def robokassa_live_probe_success(
    request: Request,
    InvId: str | None = Query(default=None),
) -> HTMLResponse:
    _require_go_test_host(request)
    return _return_page(
        "Проверяем реальную оплату",
        "Robokassa приняла платёж. Ждём серверное подтверждение ResultUrl2…",
        invoice_id=InvId,
        return_url="/robokassa-live-probe",
    )


@router.get("/payments/robokassa/live-probe-fail", include_in_schema=False)
def robokassa_live_probe_fail(request: Request) -> HTMLResponse:
    _require_go_test_host(request)
    return _return_page(
        "Оплата не завершена",
        "Деньги не списаны. Можно вернуться и попробовать ещё раз.",
        return_url="/robokassa-live-probe",
    )
