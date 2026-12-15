# Telegram API relay

Отдельный Cloudflare Worker передаёт HTTPS-запросы production-бота в Telegram API.
Российская VM обращается к нему напрямую и больше не зависит от нестабильного
маршрута до европейской VM.

- `GET /health` — техническая проверка самого relay;
- `POST /telegram/<method>` — закрытая передача Telegram Bot API;
- `GET /telegram/file/<file_path>` — закрытая потоковая отдача файлов Telegram без кеширования;
- `RELAY_TOKEN` хранится только в Cloudflare secrets и `/opt/edabalans/.env`;
- bot token передаётся только в закрытом заголовке и удаляется перед ответом;
- Cloudflare observability выключена, чтобы URL и заголовки Telegram-запросов не
  попадали в прикладные логи.
- Worker публикуется под непредсказуемым именем; фактический URL не переносится в
  документацию и хранится только в runtime-конфигурации production.

### Вход Wrangler через Codex

Если Wrangler просит заново войти в Cloudflare, запускайте из каталога relay:

```bash
pnpm exec wrangler login --device --browser false --scopes 'account:read' 'user:read' 'workers_scripts:write'
```

На странице Cloudflare, которую выведет команда, введите код устройства и
подтвердите доступ. Дождитесь `Successfully logged in` в терминале.
15.12.2026 этот вход прошёл во встроенном браузере Codex. При обычном входе
после подтверждения доступа браузер показал `ERR_CONNECTION_REFUSED` на
`localhost:8976`. Вход по коду устройства обходится без локального порта.
Используйте его сразу во встроенном браузере или при этой ошибке.

Публикация:

```bash
pnpm install --frozen-lockfile
pnpm test
pnpm check
export PRODUCTION_RELAY_NAME='<непубличное случайное имя из runtime>'
pnpm deploy
pnpm exec wrangler secret put RELAY_TOKEN --name "$PRODUCTION_RELAY_NAME"
```

После публикации российская VM получает `TELEGRAM_API_BASE_URL` и
`TELEGRAM_GATEWAY_TOKEN`, а `TELEGRAM_PROXY_URL` очищается. Рабочая готовность
подтверждается только `/api/health/telegram` со значением
`telegram_route=relay`: эта точка означает, что настоящий long polling уже прошёл
через Worker до Telegram и вернулся в бот.

Если с production VM HTTPS на порту 443 обрывается до ответа HTTP, проверить
тот же relay через HTTPS на порту `8443`. Сначала проверить `GET /health` и
авторизованный `getMe` из контейнера бота. Если обе проверки успешны, изменить
только порт в `TELEGRAM_API_BASE_URL`, применить конфигурацию к контейнерам
`telegram-bot` и `backend` и повторно проверить `/api/health/telegram`.
Работа через `8443` подтверждена на production 08.12.2026.

Production-имя намеренно не записывается в `wrangler.jsonc`: там находится только
безопасное локальное template-имя. Оно передаётся deploy-команде через обязательную
переменную `PRODUCTION_RELAY_NAME` из runtime, иначе публикация завершается ошибкой.

Откат: checkout последнего исправного Git SHA, затем повторить `pnpm install
--frozen-lockfile`, `pnpm test`, `pnpm check`, `PRODUCTION_RELAY_NAME=... pnpm deploy`. Secret сохраняется
Cloudflare; если создаётся новый Worker, `RELAY_TOKEN` нужно записать заново до
переключения production.
