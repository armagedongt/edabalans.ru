# Tilda / Robokassa → PostgreSQL

Статус: `current`

После переноса основной endpoint ниже доступен на новом домене. Старые
`edabalans.ru`/`api.edabalans.ru` могут продолжать принимать уже настроенные
Tilda webhook: это совместимость, не подтверждение перенастройки Tilda.
Сохранённые T123-вставки относятся к legacy-интеграции; менять Tilda отдельно не поручено.

Production endpoint:

```text
POST https://похудение-это-есть.рф/api/integrations/tilda/payments
```

## Действующая оплата и граница совместимости

После переноса сайта новые покупки на главной, в личном кабинете и в материалах
Мастер-класса оформляются через прямой Robokassa checkout. Маршрут каждой кнопки,
подтверждение платежа и сценарий `/pay` описаны у владельца
[прямой оплаты](ROBOKASSA_PAYMENTS.md#контракт-каждой-кнопки-покупки).
Опубликованные цены принадлежат [каталогу цен](knowledge-base/PRICING_CATALOG.md),
правила выдачи — [правам доступа](knowledge-base/ACCESS_RULES.md).

Этот документ нужен для уже настроенных Tilda webhook и совместимых старых
вставок с корзиной ST100. Они сохраняются для обработки legacy-заказов.
Новые кнопки и новые покупатели идут через прямой checkout.

## Совместимый checkout старой корзины

В явно сохранённой Tilda-вставке сервер создаёт `offer_checkouts` и помещает
в заказ короткую ссылку на его ID. Webhook возвращает эту ссылку и email
покупателя. Сервер сопоставляет заказ, проверяет срок, версию цены, сумму и
состав ресурсов, сохраняет снимок в `payments` и выдаёт положенные права.

Короткая подпись заказа содержит название из каталога и номер checkout. Номер
разрешается только при единственном совпадении в допустимом контексте заказа;
неоднозначный заказ требует ручной сверки. Старый полный формат `EB-<UUID>` продолжает распознаваться для выпущенных заказов.
Определять тариф только по сумме нельзя: у различных предложений она может
совпадать. Старые `site.masterclass.basic`, `site.masterclass.recipes` и
`site.masterclass.consult` сохраняют стабильные коды.

Исторически при подготовке переноса использовались `/api/pricing/site/checkout`,
`/api/pricing/site/preview-checkout` и встраивание `masterclass-sales` рядом с
корзиной ST100. Этот этап завершён переключением публичной главной на прямую
оплату. Архивные фрагменты и совместимые маршруты не определяют реализацию новых
кнопок.

Tilda sends `application/x-www-form-urlencoded` and authenticates with the
`X-Tilda-Webhook-Token` header. The secret exists only in the production `.env`
and in the Tilda receiver settings.

## Data mapping

The webhook preserves the payment fields previously written to Google Sheets.

| Tilda / legacy Google field | PostgreSQL |
| --- | --- |
| `Name`, `ma_name` | `users.display_name` |
| `Email`, `ma_email` | `user_emails` and `payments.email_at_purchase` |
| `Phone`, `ma_phone` | `user_phones` |
| `paymentsystem` | `payments.payment_system` |
| `orderid` | `payments.external_order_id` |
| `paymentid` | `payments.external_payment_id` |
| `products` | `payments.product_name_raw`, then exact `product_aliases` lookup |
| `price` | `payments.amount` |
| `Currency` / `Валюта` | `payments.currency` |
| `Payment status` / `Статус оплаты` | `payments.payment_status` |
| `referer` | payment landing/referrer and attribution |
| `formid` | `payments.external_form_id` |
| `Form name` / `Название формы` | `payments.form_name_raw` |
| `sent` | `payments.source_event_at` |
| `requestid`, `tranid` | `payments.external_request_id` |
| full request | `payments.raw_payload` |

An exact order or payment ID is idempotent. A paid mapped product grants its
configured `user_accesses`. An unknown product is saved without access for manual
review.

## Действия после подтверждённой оплаты

Совместимый webhook сохраняет подтверждённую покупку и выдаёт права по своему
сопоставлению. Повторный webhook не создаёт вторую покупку или повторную выдачу.
Legacy Tilda checkout сам не запускает действующую выдачу пароля и письма.

Для первой подтверждённой прямой покупки включён post-paid onboarding.
Действующий порядок входа, повторной покупки и выдачи доступов закреплён в
[ACCESS_RULES.md](knowledge-base/ACCESS_RULES.md#новая-обычная-покупка) и
[ROBOKASSA_PAYMENTS.md](ROBOKASSA_PAYMENTS.md#единый-checkout-для-кнопок-сайта).
Открытие страницы успеха в браузере не подтверждает платёж.

Исторический этап сентября 2026 года использовал выключенный onboarding до
боевой приёмки, а планируемая первичная выдача пароля через Telegram/MAX была
частью подготовки переноса. Текущее состояние и настройки берутся из
[ROBOKASSA_PAYMENTS.md](ROBOKASSA_PAYMENTS.md#runtime-настройки).

Историческая проверка SMTP от 05.09.2026: домен отправителя был добавлен в
Mailganer/SaM oTPravil и прошёл DNS-проверки, в REG.RU сохранены выданные
провайдером записи SPF, DKIM и DMARC. Тогда использовался
`api.samotpravil.ru:1127` с `SMTP_USE_SSL=true` и `SMTP_STARTTLS=false`.
Текущие параметры почты проверяются в действующей конфигурации и по
[операционному контракту](OPERATIONS.md), исторический снимок их не заменяет.

## Историческая настройка сохранённой Tilda-интеграции

Ниже — порядок, использованный при запуске параллельной интеграции. Служит
справкой для диагностики старых webhook; новое подключение или изменение
производственной настройки требует отдельного поручения.

1. Site settings → Forms → Webhook.
2. Set the endpoint URL above.
3. Send the API key in an HTTP header named `X-Tilda-Webhook-Token`.
4. In every used ST100 cart: Content → select this Webhook receiver.
5. Keep Google Sheets selected during parallel verification.
6. Site settings → Payment systems → Robokassa → enable sending to
   receivers only after successful payment.
7. Republish every page containing a changed ST100 cart.
8. Set the existing Tilda success page in the connected payment system. Its text
   is informational only; it must not contain email, password or claim tokens.
9. The replacement landing was prepared without a Tilda Members Area receiver;
   the active site now uses the server account flow.

The legacy merchant Result URL was left at Tilda during the transition. Direct
checkout uses its own `ResultUrl2` from the server; see [the current payment
contract](ROBOKASSA_PAYMENTS.md).
