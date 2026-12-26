from __future__ import annotations

import json
from contextlib import ExitStack, contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote
from typing import Any

import httpx

from app.content_formatting import blog_preview_url, content_body_for_telegram


def _preview_options(body: str, configuration: dict) -> dict:
    if configuration.get("post_code") == "W1":
        return {"disable_web_page_preview": True}
    url = blog_preview_url(body, configuration)
    if url:
        return {"link_preview_options": {"url": url}}
    return {"disable_web_page_preview": not bool(configuration.get("link_preview", False))}


class TelegramError(RuntimeError):
    pass


class TelegramClient:
    def __init__(
        self,
        token: str,
        transport: httpx.BaseTransport | None = None,
        proxy_url: str = "",
        api_base_url: str = "",
        gateway_token: str = "",
        channel_id: str = "",
    ):
        self.token = token
        self.api_base_url = api_base_url.rstrip("/")
        self.base_url = self.api_base_url or f"https://api.telegram.org/bot{token}"
        self.transport = transport
        self.proxy_url = proxy_url
        self.gateway_token = gateway_token
        self.channel_id = channel_id

    def _client(self, timeout: float) -> httpx.Client:
        options: dict[str, Any] = {"timeout": timeout, "transport": self.transport}
        if self.proxy_url and not self.api_base_url and self.transport is None:
            options["proxy"] = self.proxy_url
        if self.api_base_url and self.gateway_token:
            options["headers"] = {
                "X-Edabalans-Relay-Token": self.gateway_token,
                "X-Telegram-Bot-Token": self.token,
            }
        return httpx.Client(**options)

    def call(self, method: str, payload: dict[str, Any], timeout: float = 30) -> Any:
        with self._client(timeout) as client:
            response = client.post(f"{self.base_url}/{method}", json=payload)
        if not response.is_success:
            try:
                description = str(response.json().get("description") or "").strip()
            except (ValueError, TypeError):
                description = ""
            suffix = f": {description}" if description else ""
            raise TelegramError(f"Telegram API HTTP {response.status_code}{suffix}")
        data = response.json()
        if not data.get("ok"):
            raise TelegramError(data.get("description", "Telegram API error"))
        return data["result"]

    def upload(self, method: str, payload: dict[str, Any], field: str, path: Path) -> dict[str, Any]:
        form = dict(payload)
        reply_markup = form.get("reply_markup")
        if reply_markup:
            form["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
        with path.open("rb") as stream, self._client(120) as client:
            response = client.post(f"{self.base_url}/{method}", data=form, files={field: (path.name, stream)})
        if not response.is_success:
            raise TelegramError(f"Telegram API upload HTTP {response.status_code}")
        data = response.json()
        if not data.get("ok"):
            raise TelegramError(data.get("description", "Telegram API upload error"))
        return data["result"]

    @contextmanager
    def download_file(self, file_id: str):
        try:
            result = self.call("getFile", {"file_id": file_id})
            relative_path = result.get("file_path") if isinstance(result, dict) else None
            if not relative_path or any(part in {"", ".", ".."} for part in relative_path.split("/")):
                raise TelegramError("Telegram did not return a usable original file.")
            path = quote(relative_path, safe="/")
            if self.api_base_url:
                url = f"{self.api_base_url}/file/{path}"
            else:
                url = f"https://api.telegram.org/file/bot{self.token}/{path}"
            with self._client(30) as client, client.stream("GET", url) as response:
                response.raise_for_status()
                yield response.iter_bytes(65536)
        except httpx.HTTPError:
            # The download URL contains the bot token.
            raise TelegramError("Telegram original file download failed.") from None

    def _send_editor_media(self, chat_id: str, media: list[dict], caption: str, configuration: dict[str, Any]) -> str:
        # Resume the same delivery even if an editor has since changed the step.
        if configuration.get("editor_caption"):
            return self.send_html_message(chat_id, configuration["editor_caption"], configuration=configuration)
        separate = len(caption.encode("utf-16-le")) // 2 > 1024
        if not configuration.get("media_message_id"):
            displayed_caption = "" if separate else caption
            if len(media) == 1:
                entry = media[0]
                message = SimpleNamespace(body_source=displayed_caption, media_kind=entry["kind"],
                                          media_path=entry["path"], telegram_file_id=None, title="")
                message_id = self.send_content(chat_id, message, {})
            else:
                message_id = self._send_editor_album(chat_id, media, displayed_caption)
            if separate:
                configuration["media_message_id"] = message_id
                configuration["editor_caption"] = caption
        else:
            message_id = configuration["media_message_id"]
        return self.send_html_message(chat_id, caption, configuration=configuration) if separate else message_id

    def _send_editor_album(self, chat_id: str, media: list[dict], caption: str) -> str:
        group = []
        files = {}
        with ExitStack() as stack:
            for index, entry in enumerate(media):
                key = f"media_{index}"
                path = Path(entry["path"])
                kind = entry["kind"]
                element = {"type": kind, "media": f"attach://{key}"}
                if kind == "video":
                    element["supports_streaming"] = True
                if index == 0 and caption:
                    element.update(caption=caption, parse_mode="HTML")
                group.append(element)
                files[key] = (path.name, stack.enter_context(path.open("rb")))
            with self._client(120) as client:
                response = client.post(f"{self.base_url}/sendMediaGroup",
                                       data={"chat_id": chat_id, "media": json.dumps(group, ensure_ascii=False)},
                                       files=files)
        if not response.is_success:
            raise TelegramError(f"Telegram album upload HTTP {response.status_code}")
        result = response.json()
        if not result.get("ok") or not result.get("result"):
            raise TelegramError(result.get("description", "Telegram album upload error"))
        return str(result["result"][0]["message_id"])

    @staticmethod
    def _reply_markup(configuration: dict[str, Any]) -> dict[str, Any] | None:
        buttons = configuration.get("buttons") or []
        if not buttons:
            return None

        def button_action(button: dict[str, Any]) -> dict[str, Any]:
            if button.get("web_app"):
                return {"web_app": button["web_app"]}
            if button.get("url"):
                return {"url": button["url"]}
            return {"callback_data": button["callback_data"]}

        return {
            "inline_keyboard": [[{
                "text": button["text"],
                **button_action(button),
            }] for button in buttons]
        }

    def send_content(self, chat_id: str, content: Any, configuration: dict[str, Any]) -> str:
        rendered_body = content_body_for_telegram(content)
        if configuration.get("editor_media") or configuration.get("editor_caption"):
            return self._send_editor_media(chat_id, configuration.get("editor_media", []), rendered_body, configuration)
        if configuration.get("media_separate") and content.media_kind in {"photo", "video", "voice"} and len(rendered_body) > 1024:
            media = SimpleNamespace(**vars(content))
            media.body_source = ""
            if not configuration.get("media_message_id"):
                configuration["media_message_id"] = self.send_content(chat_id, media, {"buttons": []})
            content.telegram_file_id = media.telegram_file_id
            if not configuration.get("buttons"):
                return self.send_html_message(chat_id, rendered_body, configuration=configuration)
            return self.send_content(
                chat_id, SimpleNamespace(title=getattr(content,"title","Сообщение"), body_source=rendered_body, media_kind=None, media_path=None, telegram_file_id=None), configuration)
        reply_markup = self._reply_markup(configuration)
        common: dict[str, Any] = {"chat_id": chat_id}
        if reply_markup:
            common["reply_markup"] = reply_markup

        media_ref = content.telegram_file_id or content.media_path
        if content.media_kind in {"video_note", "video", "voice", "photo"} and media_ref:
            method, field = {
                "video_note": ("sendVideoNote", "video_note"),
                "video": ("sendVideo", "video"),
                "voice": ("sendVoice", "voice"),
                "photo": ("sendPhoto", "photo"),
            }[content.media_kind]
            if content.media_kind == "video":
                common["supports_streaming"] = True
            payload = {**common, field: media_ref}
            if rendered_body and content.media_kind != "video_note":
                payload["caption"] = rendered_body
                payload["parse_mode"] = "HTML"
            local_path = Path(media_ref)
            result = self.upload(method, common | ({"caption": payload["caption"], "parse_mode": "HTML"} if "caption" in payload else {}), field, local_path) if local_path.is_file() else self.call(method, payload)
            telegram_media = result.get(field) or (result.get("photo") or [None])[-1]
            if isinstance(telegram_media, dict) and telegram_media.get("file_id"):
                content.telegram_file_id = telegram_media["file_id"]
        else:
            text = rendered_body or f"📎 Медиа будет добавлено позже: {content.title}"
            result = self.call(
                "sendMessage",
                {
                    **common,
                    "text": text,
                    "parse_mode": "HTML",
                    **_preview_options(text, configuration),
                },
            )
        return str(result["message_id"])

    def edit_content(self, chat_id: str, message_id: str, content: Any, configuration: dict[str, Any]) -> None:
        body = content_body_for_telegram(content)
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": int(message_id),
            "text": body,
            "parse_mode": "HTML",
            **_preview_options(body, configuration),
        }
        reply_markup = self._reply_markup(configuration)
        if reply_markup:
            payload["reply_markup"] = reply_markup
        try:
            self.call("editMessageText", payload)
        except TelegramError as exc:
            # Refreshing immediately can legitimately produce an identical
            # message. Telegram reports that as an error even though the menu
            # is already in the requested state.
            if "message is not modified" not in str(exc).casefold():
                raise

    def send_html_message(self, chat_id: str, text: str, *, reply_to_message_id: str | None = None,
                          configuration: dict | None = None) -> str:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            **_preview_options(text, configuration if configuration is not None else {"link_preview": False}),
        }
        if reply_to_message_id:
            payload["reply_parameters"] = {"message_id": int(reply_to_message_id)}
        result = self.call("sendMessage", payload)
        return str(result["message_id"])

    def edit_html_message(self, chat_id: str, message_id: str, text: str) -> None:
        self.call(
            "editMessageText",
            {
                "chat_id": chat_id,
                "message_id": int(message_id),
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
        )

    def delete_message(self, chat_id: str, message_id: str) -> None:
        self.call("deleteMessage", {"chat_id": chat_id, "message_id": int(message_id)})

    def answer_callback(self, callback_query_id: str, text: str = "") -> None:
        self.call("answerCallbackQuery", {"callback_query_id": callback_query_id, "text": text})

    def set_chat_menu_web_app(self, chat_id: str, text: str, url: str) -> None:
        self.call(
            "setChatMenuButton",
            {
                "chat_id": int(chat_id),
                "menu_button": {
                    "type": "web_app",
                    "text": text,
                    "web_app": {"url": url},
                },
            },
        )

    def reset_chat_menu_button(self, chat_id: str) -> None:
        self.call(
            "setChatMenuButton",
            {
                "chat_id": int(chat_id),
                "menu_button": {"type": "default"},
            },
        )

    def pin_message(self, chat_id: str, message_id: str) -> None:
        self.call("pinChatMessage", {"chat_id": chat_id, "message_id": message_id, "disable_notification": True})

    def delete_webhook(self) -> None:
        self.call("deleteWebhook", {"drop_pending_updates": False})

    def get_updates(self, offset: int | None = None, timeout: int = 25) -> list[dict[str, Any]]:
        payload: dict[str, Any] = {"timeout": timeout, "allowed_updates": ["message", "edited_message", "channel_post", "edited_channel_post", "callback_query", "my_chat_member", "chat_member", "chat_join_request"]}
        if offset is not None:
            payload["offset"] = offset
        return self.call("getUpdates", payload, timeout=timeout + 10)

    def get_chat(self, chat_id: str) -> dict[str, Any]:
        return self.call("getChat", {"chat_id": chat_id})

    def subscription_status(self, user_id: str) -> bool | None:
        if not self.channel_id:
            return None
        member = self.call("getChatMember", {"chat_id": self.channel_id, "user_id": user_id})
        status = member.get("status")
        if status in {"creator", "administrator", "member"}:
            return True
        if status == "restricted":
            return bool(member.get("is_member"))
        if status in {"left", "kicked"}:
            return False
        return None

    def create_chat_invite_link(self, chat_id: str, name: str, creates_join_request: bool = False) -> dict[str, Any]:
        return self.call("createChatInviteLink", {"chat_id": chat_id, "name": name[:32], "creates_join_request": creates_join_request})

    def revoke_chat_invite_link(self, chat_id: str, invite_link: str) -> dict[str, Any]:
        return self.call("revokeChatInviteLink", {"chat_id": chat_id, "invite_link": invite_link})
