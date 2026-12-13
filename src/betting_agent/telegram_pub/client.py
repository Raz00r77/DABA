"""Serverless push-only Telegram Bot API client."""

from __future__ import annotations

import json
import os
import urllib.request
from typing import Any


class TelegramPublisher:
    def __init__(self, bot_token: str, channel_id: str, miniapp_direct_url: str | None = None) -> None:
        self.bot_token = bot_token
        self.channel_id = channel_id
        self.miniapp_direct_url = (
            miniapp_direct_url if miniapp_direct_url is not None else os.environ.get("MINIAPP_DIRECT_URL", "")
        ).strip()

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
        direct_url = (miniapp_direct_url or self.miniapp_direct_url).strip()
        if direct_url:
            keyboard_rows.append(
                [
                    {
                        "text": "⚡ Apri Terminale RUNNER-01",
                        "url": direct_url,
                    }
                ]
            )
        if dashboard_url:
            keyboard_rows.append(
                [
                    {
                        "text": "📊 Statistiche & Storico Live",
                        "url": dashboard_url,
                    }
                ]
            )
        if keyboard_rows:
            payload["reply_markup"] = {"inline_keyboard": keyboard_rows}

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            res = json.loads(resp.read().decode("utf-8"))
        if res.get("ok"):
            return int(res["result"]["message_id"])
        return None

    def pin_message(self, message_id: int, disable_notification: bool = True) -> bool:
        """Pin an existing message in the Telegram channel/group."""
        if not self.bot_token or not self.channel_id:
            return False
        url = f"https://api.telegram.org/bot{self.bot_token}/pinChatMessage"
        payload = {
            "chat_id": self.channel_id,
            "message_id": int(message_id),
            "disable_notification": disable_notification,
        }
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            res = json.loads(resp.read().decode("utf-8"))
        return bool(res.get("ok"))
