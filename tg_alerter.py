#!/usr/bin/env python3
"""Переиспользуемый модуль Telegram-алертов для скриптов автоматизации.

Один вызов send() — доставка во все чаты из TG_CHATS с ретраями и
экспоненциальным backoff. Если токен не задан (dev-машина, CI) —
тихий фолбэк: сообщение печатается в stdout, вызывающий код не падает.

Защита от спама: не более RATE_LIMIT_PER_MIN сообщений в минуту через
файл-счётчик — сбойный цикл в вызывающем скрипте не зальёт чат.

Секреты — только из окружения:
    TG_TOKEN — токен бота
    TG_CHATS — chat_id получателей через запятую
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request

RATE_LIMIT_PER_MIN = 20
RETRIES = 3
COUNTER_FILE = "/var/tmp/tg_alerter_rate.json"
API_URL = "https://api.telegram.org/bot{token}/sendMessage"


def _rate_ok() -> bool:
    """True, если лимит сообщений в текущую минуту ещё не исчерпан."""
    minute = int(time.time() // 60)
    try:
        with open(COUNTER_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        data = {}
    if data.get("minute") != minute:
        data = {"minute": minute, "count": 0}
    if data["count"] >= RATE_LIMIT_PER_MIN:
        return False
    data["count"] += 1
    with open(COUNTER_FILE, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return True


def _post(token: str, chat_id: str, msg: str, parse_mode: str) -> None:
    """POST в Bot API с ретраями: паузы 1с, 2с перед повторами."""
    payload = urllib.parse.urlencode(
        {"chat_id": chat_id, "text": msg, "parse_mode": parse_mode}
    ).encode()
    for attempt in range(RETRIES):
        try:
            urllib.request.urlopen(API_URL.format(token=token), payload, timeout=10)
            return
        except OSError:
            if attempt == RETRIES - 1:
                raise
            time.sleep(2**attempt)


def send(msg: str, parse_mode: str = "HTML") -> bool:
    """Отправить msg во все чаты; True — хотя бы одна доставка удалась."""
    token = os.environ.get("TG_TOKEN", "").strip()
    chats = [c.strip() for c in os.environ.get("TG_CHATS", "").split(",") if c.strip()]
    if not token or not chats:
        print(f"[tg_alerter] токен/чаты не заданы, сообщение:\n{msg}")
        return False
    if not _rate_ok():
        print("[tg_alerter] rate-limit исчерпан, сообщение отброшено")
        return False
    delivered = False
    for chat_id in chats:
        try:
            _post(token, chat_id, msg, parse_mode)
            delivered = True
        except OSError as exc:
            print(f"[tg_alerter] не доставлено в {chat_id}: {exc}")
    return delivered


if __name__ == "__main__":
    send("tg_alerter: тестовое сообщение")
