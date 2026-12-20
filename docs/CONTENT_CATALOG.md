# Каталог авторских материалов

Любые изображения сайта и статей: [единый контур и каталог](IMAGE_CATALOG.md).
Карточки хранятся в существующей Knowledge Library, без второй библиотеки файлов.

Статус: `current`
Состояние внедрения: серверный редактор и migration `0029` реализованы.
Проверено: 29.08.2026
План и полный будущий scope: `plans/CONTENT_CATALOG_SPEC.md`

## Назначение

Модуль хранит авторские публикации из Pikabu и Telegram, а позже из собственного
блога. Первая версия text-first: исходный текст, структурные блоки, форматирование,
метрики, CTA, ссылки, позиции медиа и доступные комментарии.

Изображения, видео и другие файлы collector **не скачивает**. Для Pikabu в БД
сохраняются исходный URL, тип, позиция и доступный preview URL. Общая таблица допускает
медиа без публичного `source_url`, потому что будущий Telegram-импорт может располагать
только платформенным идентификатором и метаданными файла. Для каждого материала
обязательна каноническая ссылка на оригинальную публикацию.

Для Pikabu collector сохраняет доступные метрики, включая заявленное число
комментариев. Тексты комментариев, дерево ответов и комментарии автора собираются
только явным запуском `--collect-comments`; по умолчанию они не попадают в локальный
авторский корпус. Динамически скрытые или недоступные ветки не подменяются
выдуманными строками.

## Компоненты

| Компонент | Назначение |
|---|---|
| `tools/pikabu_collect.py` | локальный браузерный обход профиля и постов без скачивания медиа |
| `backend/app/importers/pikabu_catalog.py` | inspect/dry-run и подтверждённый импорт JSON |
| `backend/app/importers/telegram_catalog.py` | inspect/dry-run и подтверждённый импорт Telegram Desktop JSON |
| `tools/telegram_public_metrics_collect.py` | публичные просмотры и реакции Telegram без чтения discussion/chat |
| `backend/app/importers/telegram_public_metrics.py` | dry-run и подтверждённый импорт публичных Telegram-метрик |
| `backend/app/content_service.py` | нормализация, версии, импорт и чтение каталога |
| `backend/app/content_routes.py` | защищённый API чтения и редактуры |
| `backend/app/content_authoring_service.py` | семьи, единичные материалы, кандидаты и неизменяемые редакции |
| `backend/scripts/import_content_authoring_catalog.py` | dry-run и идемпотентный импорт запечатанного локального снимка |
| `backend/app/course_material_service.py` | отдельные версии обычных материалов курса по стабильному `step.id` |
| `tools/publish_course_material.py` | публикация готовой статьи из чата без изменения Git и deploy |
| `/admin/content` | master-detail редактор по 10 семей/единичных материалов, общая шапка рабочих пространств и переход к Wiki |
| `20260822_0013_content_catalog.py` | схема PostgreSQL |
| `20260822_0014_content_comments.py` | комментарии материалов |
| `20260829_0029_content_catalog_authoring.py` | редакционная метаинформация, семьи и очередь кандидатов |

## Рабочий серверный каталог

Первый зафиксированный пакет содержит только уже разобранные опубликованные
источники: основной Telegram-канал, LeadTeh-бот, Pikabu, 18 авторских ответов
Pikabu и Telegraph. Контрольные числа снимка: 1 138 активных проявлений,
74 подтверждённые семьи, 961 единичный материал и 70 предполагаемых групп на
проверку. В Git тексты и локальные выгрузки не попадают.

Saved Messages, «Готовые посты», подборки апреля–мая и другие необработанные
источники не входят в первый импорт. Они подключаются позднее по одному источнику:
сначала смысловая очистка, затем поиск дублей/семей, dry-run и только после этого
идемпотентное добавление в тот же каталог.

У семьи в исходном серверном каталоге нет «главного оригинала»: Telegram, бот,
Pikabu и Telegraph являются равноправными неизменяемыми проявлениями. После
публикации собственной статьи её запись в `content/blog/manifest.json` становится
редакционным каноном семьи с ключом `blog:<slug>`. Прямые источники из
`source_provenance` и все члены уже подтверждённой семьи считаются проявлениями
этого канона; лишь предполагаемые совпадения требуют отдельного решения. Это не
переписывает исходный архив и не удаляет площадочные версии. Дальнейшее развитие
текста идёт из блога во внешние площадки; обратное обновление никогда не происходит
автоматически.

Для подготовки статьи блога поверх этой неизменяемой истории существует
отдельный канонический слой выбора основы:
`content/author-voice/source-selection/blog-source-families.json`. Он указывает
`preferred_basis`, предыдущие версии и дополнительные авторские источники до
публикации, а после публикации — правило перехода семьи под каноническую статью
блога. Проявления и их исходные версии не удаляются.
Человекочитаемая сводка решений находится рядом в
`blog-source-family-decisions.md`.

В редакторе над текстом находятся только ссылка на опубликованный оригинал и
привязанные медиа. Назначение, темы, смысловая разметка, редакция и технический
provenance показываются после текста. `Ctrl+S` и кнопка сохранения создают новую
неизменяемую редакцию; устаревший номер редакции возвращает конфликт вместо
перезаписи чужих изменений. Повторный импорт Telegram или Pikabu добавляет новую
исходную редакцию, но не переводит текущий текст назад поверх ручной редакции.

Локальная авторская надстройка не требует production и работает на сохранённых
снимках. `tools/build_author_catalog.py` объединяет Telegram, конструктор бота,
Pikabu, Tilda и Telegraph без изменения оригиналов. `tools/build_author_voice.py`
отделяет самостоятельные авторские тексты, фрагменты, сервисный слой, точные
дубли и контекст ответов. `tools/materialize_author_voice.py` собирает приватный
evidence pack и поисковый индекс. `tools/build_rhetorical_library.py` отдельно
строит дешёвый слой `candidate_unreviewed` по всему пригодному корпусу и принимает
в рабочую библиотеку только фрагменты с пофрагментным semantic provenance.
`tools/search_author_voice.py` по умолчанию не показывает механические кандидаты и
ищет по обычной русской фразе. Отдельный `corpus`-слой индексирует 917 пригодных
авторских текстов для проверки повторов и поиска старых наработок, не повышая их
до эталонов голоса. `tools/record_author_correction.py` сохраняет
существенные правки владельца и синхронно обновляет производные счётчики. Для
новой задачи `tools/author_workflow.py` требует явный рабочий профиль, а
`tools/prepare_author_post.py` собирает пропорциональный задаче retrieval pack с маршрутом эмоции/аргумента,
эталонами, correction chains, компактной тематической историей и режимом
редактуры. `tools/validate_author_draft.py` проверяет сохранность и возвращает
`needs_fix`, `manual_review_required` или hash-привязанный `pass`; штатный CLI
публикации принимает только свежий pass-report. Нормативные режимы и проверочная политика принадлежат только
`content/author-voice/`; полные тексты и индексы находятся только в
`C:\private\edabalans-content-authoring`.

Для статьи сайта или внутреннего материала любого курса писатель дополнительно
применяет `knowledge-base/ARTICLE_STANDARD.md`; продуктовая оболочка добавляет
навигацию и прогресс, но не создаёт второй формат текста. Точные разрешения
режимов редактуры принадлежат только
`../content/author-voice/editing-modes-v1.md`.

Обычные статьи Мастер-класса используют существующие `content_items` и
`content_item_versions`, но не смешиваются с импортированными публикациями:
внутренний источник имеет ключ `masterclass-course-materials`. Текущую версию
выбирает `latest_version_id`; старая версия остаётся доступной для восстановления.

В контрольном локальном снимке 1 765 карточек: Telegram — 509, конструктор — 796,
Tilda — 44, Telegraph — 211, Pikabu — 205. Для 33 страниц, найденных через ответы,
тело исходного поста хранится как контекст разговора; голосу обучает только отдельно
атрибутированный ответ `armagedongt` (18 ответов на 18 страницах). Pikabu-маркер
«автор комментария является автором исходного поста» для этой атрибуции не используется.

Browser collector вынесен в отдельные зависимости
`backend/requirements-collector.txt`; production backend не устанавливает Chromium.
Реальная выгрузка должна находиться вне Git-репозитория.

Локальный запуск collector-а по умолчанию text-first: он собирает статьи, ссылки,
медиа-URL и метрики, но не сохраняет тела комментариев. Для отдельного импорта
комментариев нужен явный флаг `--collect-comments`. Для голосового корпуса один
раз выполнен узкий проход `--owner-comments-only` по 33 страницам из архива
ответов: сохранены только доступные комментарии `armagedongt`. Полный сбор веток
и комментариев читателей остаётся отложенным по `plans/PIKABU_COMMENTS_DEFERRED.md`.

## Где найти названия и ссылки опубликованных статей

[Таблица статей блога](../content/author-voice/source-selection/article-source-registry.md#канон-в-блоге) —
человекочитаемое представление существующего реестра семей: название статьи,
действующий публичный URL и привязанные внешние проявления. Правила актуальности
и маршрут поиска Telegram-постов — в [README блога](knowledge-base/modules/blog/README.md#где-найти-статью-по-названию-или-ссылке).

## Telegram Desktop JSON

Реализованный этап T1 импортирует только историю публичного канала. Он не читает
discussion export, не импортирует комментарии и не подключает бота/TDLib.

Устойчивая внешняя идентичность имеет вид
`telegram:<channel_id>:<first_message_id>`. Для каждой публикации сохраняются обычная
ссылка `https://t.me/<username>/<message_id>` и вычисляемая API ссылка приложения
`tg://resolve?domain=<username>&post=<message_id>`.

Telegram Desktop не отдаёт `grouped_id`. Parser объединяет только последовательные
медиа-сообщения одного автора с одинаковым временем. Неоднозначные пачки остаются
отдельными публикациями и учитываются как `review_clusters`.

В текущем контрольном экспорте `@Fitness_Talks` обнаружено 703 записи, 694 сообщения,
509 консервативных публикаций и 73 альбома. Дублей и неизвестных полей нет. Views,
forwards и число комментариев в файле отсутствуют и не подменяются нулями. Просмотры
и реакции дополняются отдельным публичным collector. Число репостов и комментариев
публичная HTML-страница канала не отдаёт; поля интерфейса остаются пустыми до появления
подтверждённого источника.

Текст, entities, ссылки, опросы и метаданные вложений входят в неизменяемую версию.
Счётчики реакций и голосов хранятся отдельными metric snapshots, поэтому их изменение
не создаёт ложную новую версию публикации. Фото и видео из export package не читаются
и не копируются.

## Операции импорта

### Каталог Pikabu

Collector запускается локально и сохраняет JSON и browser profile только вне Git:

```powershell
pip install -r backend/requirements-collector.txt
playwright install chromium
python tools/pikabu_collect.py `
  --output C:\private\pikabu\catalog.json `
  --browser-profile C:\private\pikabu\browser-profile
```

Collector не скачивает изображения и видео: в JSON остаются только URL. Сначала
обязателен inspect без записи:

```bash
docker compose exec backend python -m app.importers.pikabu_catalog /tmp/catalog.json
```

Перед migration и первым `--apply` выполняются ручной backup и test restore. После
этого владелец отдельно подтверждает импорт:

```bash
docker compose exec backend python -m app.importers.pikabu_catalog \
  /tmp/catalog.json --apply --backup-confirmed
```

Реальный JSON после проверки не коммитится и удаляется из временного каталога.
Повторный запуск с `--refresh` обновляет форматирование, позиции медиа, метрики и
доступные комментарии. В отчёте отдельно сверяются `comments_reported` и
`comments_loaded`; расхождение допустимо только как явно видимый partial.

### Каталог Telegram-канала

Используется штатный JSON-export конкретного публичного канала из Telegram Desktop.
Файл остаётся вне Git. T1 читает тексты, entities, реакции, опросы и метаданные
вложений, но не копирует фото/видео и не принимает export группы обсуждений.

Локальный inspect без подключения к PostgreSQL:

```powershell
$env:PYTHONPATH = "backend"
python -m app.importers.telegram_catalog `
  "C:\private\telegram\result.json" `
  --channel-username Fitness_Talks
```

Перед первым `--apply` выполняются ручной backup и настоящее test restore. Migration
`20260822_0013` выпускается отдельно и не применяется обычным автодеплоем. После
этого владелец подтверждает импорт:

```bash
docker compose exec backend python -m app.importers.telegram_catalog \
  /tmp/telegram-channel/result.json \
  --channel-username Fitness_Talks --apply --backup-confirmed
```

Повторный импорт не создаёт дубли публикаций или версий. Новая версия появляется
только при изменении исходного контента; изменившиеся реакции и голоса создают
отдельный metric snapshot.

Просмотры и реакции, которых нет в Telegram Desktop JSON, собираются из публичной
страницы канала отдельным text-only шагом. Файл и browser profile остаются вне Git:

```powershell
python tools/telegram_public_metrics_collect.py `
  --channel Fitness_Talks `
  --output C:\private\telegram\public-metrics.json `
  --browser-profile C:\private\telegram\public-browser-profile `
  --headless
```

Сначала выполняется dry-run, после подтверждённого backup — импорт:

```bash
docker compose exec backend python -m app.importers.telegram_public_metrics \
  /tmp/telegram-public-metrics.json
docker compose exec backend python -m app.importers.telegram_public_metrics \
  /tmp/telegram-public-metrics.json --apply --backup-confirmed
```

Публичная страница не отдаёт надёжное число репостов и комментариев. Эти значения
не подменяются нулями и остаются пустыми до подключения подтверждённого источника.

### Единый рабочий каталог материалов

Запечатанный локальный снимок передаётся на сервер вне Git. До записи обязательны
fresh backup, test restore и dry-run с контрольными числами. Снимок размещается в
именованном release-каталоге, например
`/srv/edabalans-private/content-catalog/releases/2026-08-29`, с доступом только
root. Штатный backend этот каталог не видит; для импорта запускается одноразовый
контейнер без портов и с read-only bind mount:

```bash
docker compose run --rm --no-deps --user 0 \
  -v /srv/edabalans-private/content-catalog/releases/2026-08-29:/catalog:ro \
  backend python scripts/import_content_authoring_catalog.py --catalog /catalog
```

Первый пакет сверяется с [контрольными числами снимка](#рабочий-серверный-каталог) и 686 проявлениями с медиа-привязкой. Dry-run также
пересчитывает распределение по пяти источникам, включая 18 ответов Pikabu, и
возвращает `snapshot_digest`. Digest обязан совпасть с локальным dry-run. После
применения migration `20260829_0029` импорт запускается так:

```bash
docker compose run --rm --no-deps --user 0 \
  -v /srv/edabalans-private/content-catalog/releases/2026-08-29:/catalog:ro \
  backend python scripts/import_content_authoring_catalog.py --catalog /catalog \
  --apply --backup-confirmed --expected-digest <snapshot_digest>
```

Сразу повторить ту же apply-команду: второй отчёт обязан показать ноль созданных
карточек, редакций, членств и кандидатов. Исходный каталог на сервере после
успешной сверки переводится в read-only; рабочее редактирование выполняется только
через `/admin/content`. Saved Messages, «Готовые посты» и подборки апреля–мая этой
командой не импортируются.

## Таблицы

| Таблица | Назначение |
|---|---|
| `content_sources` | площадка и авторский аккаунт |
| `content_items` | каноническая карточка, original URL, концовка и CTA |
| `content_item_versions` | неизменяемые версии текста и блоков |
| `content_media` | позиция и метаданные изображений/видео; URL обязателен для Pikabu, но может отсутствовать у других источников |
| `content_links` | wrapped и конечные URL, тип и исключение научных источников |
| `content_metric_snapshots` | изменяемые просмотры, рейтинг, сохранения, эмоции и platform-specific `details_json` |
| `content_comments` | доступные комментарии Pikabu, родители, глубина, авторство и permalink |
| `content_import_runs` | отчёт каждого импорта и ошибки |
| `content_families` | устойчивая карточка смысловой семьи без главного поста |
| `content_family_memberships` | единственная принадлежность проявления семье |
| `content_family_candidates` | временные пары для очереди «Возможные семьи» и решение владельца |

Контентные сущности не связаны с CRM-тегами людей.

## API

Все методы требуют действующую административную сессию:

```text
GET /admin/api/content/summary
GET /admin/api/content/items
GET /admin/api/content/items/{id}
GET /admin/api/content/items/{id}/comments
GET /admin/api/content/authoring/summary
GET /admin/api/content/authoring/groups
GET /admin/api/content/authoring/groups/{group_key}
PUT /admin/api/content/authoring/items/{item_id}
GET /admin/api/content/authoring/candidates
POST /admin/api/content/authoring/candidates/decision
```

В `/admin/content` источники Pikabu и Telegram разделены вкладками и не смешиваются.
Внутри источника доступны поиск, сортировка по дате, просмотрам, лайкам/реакциям,
рейтингу, комментариям и числу ссылок, а также фильтр наличия ссылок. Карточка сохраняет
жирный/курсивный текст и кликабельные ссылки, показывает маркеры вложений в позиции
исходного блока, заметную ссылку на оригинал, CTA-текст вместе с конечным URL и все
доступные метрики. Для Pikabu под карточкой показываются импортированные комментарии.

## Граница безопасности

- migration не применяется автоматически;
- collector ничего не публикует и не редактирует на Pikabu;
- export JSON и browser profile запрещено создавать внутри Git-репозитория;
- Telegram discussion export не принимается T1-командой и остаётся будущим T2;
- `--apply` требует явный `--backup-confirmed`, а повторный запуск не создаёт
  вторые карточки, редакции, семьи или кандидатов;
- до production migration выполняются backup и test restore;
- PostgreSQL и collector не публикуются наружу.
