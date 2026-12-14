"""Serverless push-only Telegram Bot API client."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


def _normalize_button_url(raw: str | None) -> str:
    """Normalize and validate an inline keyboard URL for Telegram Bot API."""
    url = str(raw or "").strip()
    if not url or any(ch.isspace() for ch in url):
        return ""
    if not url.startswith(("https://", "http://", "tg://")):
        url = f"https://{url}"
    # Basic sanity check: must have a host with a dot (or tg://)
    if url.startswith(("https://", "http://")):
        host = url.split("://", 1)[1].split("/", 1)[0]
        if "." not in host:
            return ""
    return url


class TelegramPublisher:
    def __init__(self, bot_token: str, channel_id: str, miniapp_direct_url: str | None = None) -> None:
        self.bot_token = str(bot_token or "").strip()
        self.channel_id = str(channel_id or "").strip()
        self.miniapp_direct_url = _normalize_button_url(
            miniapp_direct_url if miniapp_direct_url is not None else os.environ.get("MINIAPP_DIRECT_URL", "")
        )

    def _post_json(self, method: str, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, int | None, str]:
        url = f"https://api.telegram.org/bot{self.bot_token}/{method}"
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15.0) as resp:
                return json.loads(resp.read().decode("utf-8")), resp.status, ""
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                err_body = str(exc)
            parsed: dict[str, Any] | None = None
            try:
                parsed = json.loads(err_body)
            except Exception:
                parsed = None
            return parsed, exc.code, err_body
        except Exception as exc:
            return None, None, str(exc)

    def send_message(
        self,
        text: str,
        dashboard_url: str | None = None,
        disable_notification: bool = False,
        miniapp_direct_url: str | None = None,
    ) -> int | None:
        """Send HTML message to the Telegram channel/group. Returns message_id or None."""
        if not self.bot_token or not self.channel_id:
            return None

        payload: dict[str, Any] = {
            "chat_id": self.channel_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "disable_notification": disable_notification,
        }
        keyboard_rows: list[list[dict[str, str]]] = []
        direct_url = _normalize_button_url(miniapp_direct_url or self.miniapp_direct_url)
        if direct_url:
            keyboard_rows.append(
                [
                    {
                        "text": "⚡ Apri Terminale RUNNER-01",
                        "url": direct_url,
                    }
                ]
            )
        norm_dash = _normalize_button_url(dashboard_url)
        if norm_dash:
            keyboard_rows.append(
                [
                    {
                        "text": "📊 Statistiche & Storico Live",
                        "url": norm_dash,
                    }
                ]
            )
        if keyboard_rows:
            payload["reply_markup"] = {"inline_keyboard": keyboard_rows}

        res, status, err_body = self._post_json("sendMessage", payload)
        if res and res.get("ok"):
            return int(res["result"]["message_id"])

        # Auto-heal 1: Group upgraded to supergroup -> retry with migrate_to_chat_id
        migrate_to = (res or {}).get("parameters", {}).get("migrate_to_chat_id") if isinstance(res, dict) else None
        if migrate_to:
            print(
                f"[TELEGRAM WARN] Chat {self.channel_id} migrated to supergroup {migrate_to}. "
                f"Update TELEGRAM_CHANNEL_ID secret to {migrate_to}."
            )
            self.channel_id = str(migrate_to)
            payload["chat_id"] = self.channel_id
            res, status, err_body = self._post_json("sendMessage", payload)
            if res and res.get("ok"):
                return int(res["result"]["message_id"])

        # Auto-heal 2: Invalid button URL -> retry without inline_keyboard
        desc = str((res or {}).get("description", err_body))
        if status == 400 and "BUTTON_URL_INVALID" in desc.upper() and "reply_markup" in payload:
            print(f"[TELEGRAM WARN] sendMessage BUTTON_URL_INVALID ({desc}); retrying without inline_keyboard.")
            payload.pop("reply_markup", None)
            res, status, err_body = self._post_json("sendMessage", payload)
            if res and res.get("ok"):
                return int(res["result"]["message_id"])

        print(f"[TELEGRAM ERROR] sendMessage failed (status={status}): {desc}")
        return None

    def pin_message(self, message_id: int, disable_notification: bool = True) -> bool:
        """Pin an existing message in the Telegram channel/group."""
        if not self.bot_token or not self.channel_id:
            return False
        payload = {
            "chat_id": self.channel_id,
            "message_id": int(message_id),
            "disable_notification": disable_notification,
        }
        res, status, err_body = self._post_json("pinChatMessage", payload)
        if res and res.get("ok"):
            return True
        desc = str((res or {}).get("description", err_body))
        print(f"[TELEGRAM WARN] pinChatMessage failed (status={status}): {desc}")
        return False
