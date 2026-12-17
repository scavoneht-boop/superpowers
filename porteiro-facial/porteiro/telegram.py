"""Telegram Bot API client. Never raises on network errors; never logs the token."""
from __future__ import annotations

import json
import logging

import requests

from porteiro.decision import ButtonPressed

log = logging.getLogger(__name__)


class TelegramClient:
    def __init__(self, token: str, chat_ids: list[int], session=None,
                 timeout_s: float = 10.0):
        self._token = token
        self._chat_ids = list(chat_ids)
        self._session = session or requests.Session()
        self._timeout = timeout_s

    def _url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self._token}/{method}"

    def _redact(self, e: Exception) -> str:
        msg = str(e).replace(self._token, "***")
        return f"{type(e).__name__}: {msg}"

    def _check(self, resp) -> dict:
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict) or data.get("ok") is not True:
            desc = data.get("description") if isinstance(data, dict) else None
            raise RuntimeError(f"telegram ok=false: {desc}")
        return data

    def notify(self, text: str, jpeg: bytes | None, button_token: str | None) -> int:
        markup = None
        if button_token is not None:
            markup = {"inline_keyboard": [[{"text": "Abrir", "callback_data": button_token}]]}
        delivered = 0
        for chat in self._chat_ids:
            method = "sendPhoto" if jpeg else "sendMessage"
            try:
                if jpeg:
                    data = {"chat_id": str(chat), "caption": text}
                    if markup:
                        data["reply_markup"] = json.dumps(markup)
                    resp = self._session.post(
                        self._url(method), data=data,
                        files={"photo": ("foto.jpg", jpeg, "image/jpeg")},
                        timeout=self._timeout)
                else:
                    payload = {"chat_id": chat, "text": text}
                    if markup:
                        payload["reply_markup"] = markup
                    resp = self._session.post(
                        self._url(method), json=payload, timeout=self._timeout)
                self._check(resp)
                delivered += 1
            except Exception as e:  # noqa: BLE001 - must never crash the service
                log.warning("telegram %s failed for chat %s: %s",
                            method, chat, self._redact(e))
        return delivered

    def poll(self, offset: int | None, timeout_s: int = 25
             ) -> tuple[list[ButtonPressed], int | None]:
        params = {"timeout": timeout_s, "allowed_updates": json.dumps(["callback_query"])}
        if offset is not None:
            params["offset"] = offset
        try:
            resp = self._session.get(self._url("getUpdates"), params=params,
                                     timeout=timeout_s + 10)
            updates = self._check(resp).get("result") or []
        except Exception as e:  # noqa: BLE001
            log.warning("telegram getUpdates failed: %s", self._redact(e))
            return [], offset
        pressed: list[ButtonPressed] = []
        new_offset = offset
        for u in updates:
            try:
                uid = u["update_id"]
                if isinstance(uid, int) and (new_offset is None or uid + 1 > new_offset):
                    new_offset = uid + 1
                cq = u.get("callback_query")
                if not isinstance(cq, dict):
                    continue
                data = cq.get("data")
                frm = cq.get("from")
                fid = frm.get("id") if isinstance(frm, dict) else None
                cid = cq.get("id")
                if (not isinstance(data, str) or not data or not isinstance(cid, str)
                        or not isinstance(fid, int) or isinstance(fid, bool)):
                    continue
                pressed.append(ButtonPressed(fid, data, cid))
            except Exception as e:  # noqa: BLE001 - malformed update
                log.warning("telegram bad update skipped: %s", self._redact(e))
        return pressed, new_offset

    def answer(self, callback_id: str, text: str) -> None:
        try:
            resp = self._session.post(
                self._url("answerCallbackQuery"),
                json={"callback_query_id": callback_id, "text": text},
                timeout=self._timeout)
            self._check(resp)
        except Exception as e:  # noqa: BLE001
            log.warning("telegram answerCallbackQuery failed: %s", self._redact(e))
