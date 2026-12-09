"""Serverless push-only Telegram Bot API client."""

from __future__ import annotations

import json
import urllib.request
from typing import Any


class TelegramPublisher:
    def __init__(self, bot_token: str, channel_id: str) -> None:
        self.bot_token = bot_token
        self.channel_id = channel_id

    def send_message(
        self,
        text: str,
        dashboard_url: str | None = None,
        disable_notification: bool = False,
    ) -> int | None:
        """Send HTML message to the Telegram channel. Returns message_id or None."""
        if not self.bot_token or not self.channel_id:
            return None

        payload: dict[str, Any] = {
            "chat_id": self.channel_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "disable_notification": disable_notification,
        }
        if dashboard_url:
            payload["reply_markup"] = {
                "inline_keyboard": [
                    [
                        {
                            "text": "📊 Statistiche & Storico Live",
                            "url": dashboard_url,
                        }
                    ]
                ]
            }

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
