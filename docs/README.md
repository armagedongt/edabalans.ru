# Навигатор по документации «Похудение — это есть.рф»

Статус: `current`  
Проверено: 18.10.2026
Назначение: единая точка входа для владельца, сотрудника и нового ИИ-чата.

**SSH/HTTPS зависают при включённом VPN на Windows:** сначала проверить
[прямое соединение через физический адаптер](https://github.com/armagedongt/edabalans.ru/blob/main/docs/runtime-health/README.md#windows-vpn-direct).
04.11.2026 VPN-маршрут давал тайм-ауты, а прямые SSH и HTTPS `/health` работали.
Для штатных API доступен `EDABALANS_SSH_DIRECT=1`; VPN и общие маршруты не менять.

Перенос уже завершён. Единственный действующий сайт —
`https://похудение-это-есть.рф`; его разделы не имеют отдельного «серверного входа».
В репозитории чат начинает с корневого `AGENTS.md`. Для чтения в Wiki начните с
[обзора базы знаний](knowledge-base/README.md). Карта адресов —
[PROJECT_IDENTITY](knowledge-base/PROJECT_IDENTITY.md), поколения и страницы
интенсива — [INTENSIVE_PAGES](INTENSIVE_PAGES.md). Старый host не предлагать в
ответах; техническую совместимость сверять у владельца, не отключать механически.

## Что читать для текущей задачи

Корневой `AGENTS.md` уже задаёт ограничения работы. Этот навигатор выбирает
материалы задачи, а не направляет обратно читать те же инструкции.

1. Найти затронутый `module_id` в `modules.toml` или `generated/module-map.md`.
   Для упоминаний сайта, продуктов, услуг, тарифов, доменов, каналов и ботов
   сначала открыть [названия, адреса и контакты](knowledge-base/PROJECT_IDENTITY.md)
   (`products.catalog`), затем прочитать выбранного владельца факта. Этот маршрут
   обязателен и для обычного ответа, а не только для изменения названия.
2. Для любой правки веб-интерфейса сначала открыть [брендбук](knowledge-base/SITE_TYPOGRAPHY.md)
   и [живой образец](/preview/app-visual-catalog/brandbook), применить `sergey-web-design`.
   Затем открыть карточку из `knowledge-base/modules/catalog/` и относящиеся к
   изменению канонические источники. Маленькой правке достаточно этой границы.
3. Для цели, состава и границ продукта прочитать нужные разделы `../PROJECT_CONTEXT.md`;
   для архитектуры, общих данных и межмодульных договоров — `../ARCHITECTURE.md`.
4. Подключить соседние модули, текущую работу и явно отложенные планы только если
   изменение зависит от них. Не читать подряд всю документацию или все skills.

## Главные разделы

| Нужно понять | Где смотреть | Владелец факта |
|---|---|---|
| Моя тайм-доска, календарь, расписание и напоминания из любого чата | [Доска и API правок](TIMEBOARD_IMPORT.md), `/timeboard/`; основной чат «Тайм-менеджмент» | `admin.control` |
| Дизайн любой страницы, приложения, CRM или админки; формы, шапки и попапы | [Брендбук интерфейсов](knowledge-base/SITE_TYPOGRAPHY.md), [живые примеры](/preview/app-visual-catalog/brandbook), раздел продолжения новым чатом | `platform.web_design`; реализации — у владельцев компонентов |
| Как называется сайт, что Сергей имеет в виду под сокращением, где продукты, каналы и боты | `knowledge-base/PROJECT_IDENTITY.md` → `PRODUCT_CATALOG.md` и владельцы настроек | `products.catalog`: общий вход, факты — у указанных владельцев |
| Как Сергею ставить задачи и что значат термины | `knowledge-base/OWNER_PROJECT_GUIDE.md` | человекочитаемая памятка |
| Где Новая админка, Новая CRM, дашборд и Боты | [Рабочие экраны](ADMIN_ARCHITECTURE.md#рабочие-экраны-и-их-владельцы) | `admin.control`, `platform.crm` |
| Продолжить работу с Новой CRM по согласованному виду и поведению | [Доска клиентов](CRM_CLIENT_BOARD.md) | `platform.crm` |
| Продолжить дашборд клиента: интерфейс, источники и расчёты | [Дашборд клиента](CLIENT_DASHBOARD.md) | `admin.control` |
| Разобрать дневник клиента из приложения питания, PDF или сообщений | [Приём клиентского дневника](CLIENT_DASHBOARD.md#приём-клиентского-дневника) | Дашборд, личность подтверждает CRM |
| Как Codex привязывает заметку, программу, доступ или оплату к существующему человеку | [Привязка к карточке CRM](knowledge-base/modules/catalog/platform.crm.md#привязка-данных-к-карточке-через-codex) | `platform.crm` |
| Какой чат ведёт задачу и каким ботом отправлять результат | `CHAT_WORKSTREAMS.md#карта-ответственности-чатов` → `knowledge-base/PROJECT_IDENTITY.md` | единая карта ответственности и маршрутов |
| Все Telegram-боты: что куда приходит, таймдоска, отчёты и выбор бота для команды «отправь мне» | [Карта отправок владельцу](knowledge-base/PROJECT_IDENTITY.md#карта-действующих-отправок) | `products.catalog`; фактические отправки — у владельцев потоков |
| Как устроены контент, курсы, страницы, дизайн и публикация | `knowledge-base/EDITORIAL_PRODUCT_SYSTEM.md` | канон редакционно-продуктового процесса |
| Где править материалы в Obsidian и Codex и как опубликовать выбранные | `knowledge-base/EDITORIAL_VAULT.md` | `platform.content`; одна внешняя рабочая папка |
| Какие уведомления существуют, от чего вызываются и что реально отправляли человеку | `knowledge-base/USER_NOTIFICATIONS.md` | `platform.content`; общий договор, оригиналы и доставка — у указанных владельцев |
| Где искать изображения, как добавлять новые, сжимать и переиспользовать без дублей | [Контур изображений](IMAGE_CATALOG.md) | `platform.content`; карточки и поиск — через `platform.knowledge` |
| Что существует и как связано | `modules.toml`, `generated/module-map.md` | registry; Markdown — производная |
| Как соотносятся AGENTS, навыки, карта и Wiki | [Обзор базы знаний](knowledge-base/README.md) | навигатор базы знаний |
| Что делает конкретный модуль | `knowledge-base/modules/catalog/<module_id>.md` | карточка модуля |
| Полные правила бизнеса/продукта | `knowledge-base/README.md` и ссылки из карточки | канонический Markdown |
| Что явно отложено | `plans/README.md` | plan-файл с module id |
| Что сейчас исследуется/реализуется | `../work/` | временные feature artifacts |
| Production, backup, restore, deploy | `OPERATIONS.md` | операционный документ и infra config |
| Доступность, Telegram/MAX, аварии, DNS, уведомления и restart | `runtime-health/README.md` | модуль `operations.health` |
| Подключить браузерные ошибки к уведомлениям CRM | [Ошибки браузера](https://github.com/armagedongt/edabalans.ru/blob/main/docs/runtime-health/BROWSER_ERRORS.md) | `operations.health`, `platform.crm` |
| Перенос публичного домена | `DOMAIN_CUTOVER_RUNBOOK.md` | повторяемый cutover, ручные действия и приёмка |
| Где старый домен ещё нужен и что осталось исправить | [Проверка остатков](DOMAIN_CUTOVER_RUNBOOK.md#остатки-старого-домена-проверка-19102026) | `operations.proxy`; совместимость, медиа, внешние настройки и отдельный preview |
| Как выбирать глубину разработки и tests | `AI_DEVELOPMENT_WORKFLOW.md` | рабочий процесс |
| Как создавать, менять и удалять модули | `knowledge-base/MODULE_DEVELOPMENT_STANDARD.md` | общий стандарт модулей |
| Как разводить параллельные чаты | `CHAT_WORKSTREAMS.md` | правила потоков |
| Где локальные файлы Codex, что сжато/удалено и как восстановить старые переписки | `LOCAL_CODEX_STORAGE.md` → карта `D:\Codex` | `operations.project-work`; подробные личные инвентари вне Git |
| Полный технический состав | `generated/module-inventory.json` | автоматически извлечённый artifact |

## Тематические канонические документы

Генерация изображений всех потоков: [единый центр «Художник»](../content/design-workflow/image-generation-protocol.md)
(`platform.web_design`): handoff, шаблоны и маршрут к существующим каталогам.

| Тема | Документ |
|---|---|
| Названия, продукты, домены, каналы, боты и контакты | `knowledge-base/PROJECT_IDENTITY.md`, `knowledge-base/PRODUCT_CATALOG.md` |
| CRM, единый клиент и импорт | [Паспорт данных](CRM_DATA_MODEL.md), [Доска клиентов](CRM_CLIENT_BOARD.md); [история начального проектирования](CRM_CORE_DESIGN.md) |
| Клиентские приложения, права и интерфейс | [Карта приложений](APPLICATION_PLATFORM.md#карта-приложений) → справочник каждого продукта и [брендбук](knowledge-base/SITE_TYPOGRAPHY.md) |
| Расчёт прогрессии силовых: модель, источники, сравнение с ИИ и возвращение к исследованию | [Точка возврата](knowledge-base/modules/strength/PROGRESSION.md), модуль `products.strength` |
| Рецепты: продукты и КБЖУ, приложение, материалы, карточки, история и доступ | `knowledge-base/RECIPE_CONTOUR.md` → владельцы частей |
| Создание и загрузка приложений курсов | `knowledge-base/COURSE_APPLICATION_STANDARD.md` |
| Платежи и доступы | `TILDA_PAYMENTS.md`, `ROBOKASSA_PAYMENTS.md`, `knowledge-base/ACCESS_RULES.md` |
| Цены | `knowledge-base/PRICING_CATALOG.md` |
| Мастер-класс | `knowledge-base/modules/masterclass/README.md` |
| Калорийный курс | `knowledge-base/modules/catalog/products.calories.md` → `knowledge-base/modules/calories/COURSE_RUNTIME.md` |
| Курс по тренировкам: назначение, программа, материалы, источники и вопросы | [Постоянная документация](knowledge-base/modules/training/README.md), модуль `products.training` |
| Приложение «Силовые тренировки»: экраны, сохранение, права и правила журнала | [Справочник приложения](knowledge-base/modules/catalog/products.strength.md), модуль `products.strength` |
| Telegram — фактическая логика | `TELEGRAM_BOT_CURRENT_LOGIC.md` |
| Telegram — дополнительные правила модулей | `knowledge-base/modules/telegram/MODULE_DEVELOPMENT_STANDARD.md` |
| Каталог материалов | `CONTENT_CATALOG.md` |
| Приём и локальная расшифровка любых голосовых, аудио и видео | [Голосовой диспетчер](knowledge-base/VOICE_TRANSCRIPTION_WORKFLOW.md), модуль `platform.content` |
| Список опубликованных статей: названия и действующие ссылки | [Таблица статей](../content/author-voice/source-selection/article-source-registry.md#канон-в-блоге); происхождение и версии — в том же реестре |
| Какие ссылки стоят в постах канала и что уже исправлено | [Готовый каталог ссылок и журнал ревизии](../content/author-voice/source-selection/ARTICLE_SOURCE_LINKING.md#готовый-каталог-ссылок-канала); начать с сохранённой карты, не собирать историю заново |
| Блог: статьи, SEO, аналитика и публикация | `knowledge-base/modules/blog/README.md`, модуль `platform.blog` |
| Писарь: единый вход, правила, источники, прошлые разборы и маршруты публикации | [Писарь](../content/author-voice/README.md); рабочая инструкция — `../content/author-voice/skill/edabalans-writer/SKILL.md` |
| Использование нашего видеоплеера: возможности, настройки и места подключения | [Использование нашего видеоплеера](../backend/app/static/video-player-development/README.md) |
| Единая библиотека, Библиотекарь и MCP | `KNOWLEDGE_LIBRARY.md` |
| Редакционная и продуктовая система | `knowledge-base/EDITORIAL_PRODUCT_SYSTEM.md` |
| Дизайн, адаптив и компоненты главной | `knowledge-base/HOMEPAGE_DESIGN_PASSPORT.md` |
| Обязательный визуальный гайдбук новых и изменяемых веб-интерфейсов: шрифты, hero, логотип, кнопки, меню и оглавления | `knowledge-base/SITE_TYPOGRAPHY.md` |
| Бесплатный интенсив | `INTENSIVE_PAGES.md` |
| Административные инструменты, порядок загрузки и правила для следующего проекта | [ADMIN_ARCHITECTURE](ADMIN_ARCHITECTURE.md#загрузка-админки-и-повторное-использование-решений) |
| Теги | `TAG_RULES.md` |
| Legacy Google | `../legacy/google/README.md` |

## Предложение, продажа и приложение — разные владельцы

Оффер не является целиком навыком Писаря: продуктовый/маркетинговый brief задаёт
предложение, Писарь формулирует текст, коммерция поставляет действующие цены и права.
Юридические документы имеют отдельный маршрут через
`knowledge-base/LEGAL_DOCUMENTS.md`, а не обычную продажную редактуру.
DQS, силовые тренировки и метаболизм остаются отдельными модулями со своими
карточками; общий `APPLICATION_PLATFORM.md` не заменяет их правила.

Точная таблица маршрутов и обязательный договор завершения —
[`Общий стандарт модулей`](knowledge-base/MODULE_DEVELOPMENT_STANDARD.md).
Расположение кода в `backend/`, `telegram-bot/` или `tools/` не образует ещё один
реестр: owner и связи берутся из `modules.toml`. Для человека и чата используются
одни и те же карточки и первоисточники.

Не поддерживать здесь ручную таблицу всех файлов, routes, symbols и таблиц: её
заменяет generator. При расхождении сначала установить фактический источник истины
и исправить registry/card/канонический документ в одном изменении.

## Два независимых статуса

`document_status` отвечает только на вопрос «можно ли доверять этому тексту»:

- `current` — актуальный утверждённый документ;
- `draft` — содержание ещё уточняется;
- `planned` — документ описывает будущее;
- `archived` — исторический контекст.

`implementation_status` отвечает на вопрос «есть ли функция в этой Git-ревизии»:

- `implemented`;
- `in_development`;
- `planned`;
- `archived`.

Это не ручной production-флаг. Production показывает карту из реально запущенной
ревизии; факт выпуска проверяется по CI и server revision.
