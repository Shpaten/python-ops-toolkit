#!/usr/bin/env python3
"""Dead-man-switch: монитор «тишины» cron-процессов.

Проблема: фоновые задачи умирают молча. Cron не сообщает, что процесс
перестал запускаться, завис или падает на старте — вы узнаёте об этом
через неделю, когда данные уже потеряны. Решение: каждая задача при
успешном проходе обновляет свой heartbeat-файл (`touch`), а этот скрипт
проверяет свежесть mtime и шлёт алерт в Telegram, если кто-то «замолчал».

Анти-спам: алерт уходит только при СМЕНЕ набора молчащих процессов
либо повторно не чаще раза в 6 часов (состояние хранится в JSON-файле).
При восстановлении приходит отдельное сообщение «все живы».

Запуск из cron, например каждые 10 минут:
    */10 * * * * /usr/bin/python3 /opt/tools/watchdog.py

Секреты — только из окружения:
    WATCHDOG_TG_TOKEN — токен Telegram-бота
    WATCHDOG_TG_CHAT  — chat_id получателя
"""

from __future__ import annotations

import glob
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

# (метка, glob-паттерны heartbeat-файлов, макс. возраст в минутах)
CHECKS: list[tuple[str, list[str], int]] = [
    ("data-collector", ["/var/tmp/heartbeats/collector_*.hb"], 30),
    ("report-builder", ["/var/tmp/heartbeats/report.hb"], 90),
    ("nightly-backup", ["/var/tmp/heartbeats/backup.hb"], 25 * 60),
]

STATE_FILE = Path("/var/tmp/watchdog_state.json")
REMIND_EVERY_SEC = 6 * 3600  # повторный алерт — не чаще раза в 6 часов


def newest_mtime(patterns: list[str]) -> float | None:
    """Самый свежий mtime среди файлов по всем паттернам (None — файлов нет)."""
    files = [f for pattern in patterns for f in glob.glob(pattern)]
    return max((os.path.getmtime(f) for f in files), default=None)


def find_silent() -> list[str]:
    """Метки процессов, чей heartbeat отсутствует или старше допустимого."""
    now = time.time()
    silent = []
    for label, patterns, max_age_min in CHECKS:
        mtime = newest_mtime(patterns)
        if mtime is None or now - mtime > max_age_min * 60:
            silent.append(label)
    return silent


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"silent": [], "last_alert": 0}


def send_telegram(text: str) -> None:
    """Отправка алерта; без настроенного токена — фолбэк в stdout."""
    token = os.environ.get("WATCHDOG_TG_TOKEN")
    chat = os.environ.get("WATCHDOG_TG_CHAT")
    if not token or not chat:
        print(f"[watchdog] Telegram не настроен, алерт в stdout:\n{text}")
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    urllib.request.urlopen(url, payload, timeout=10)


def main() -> None:
    silent = sorted(find_silent())
    state = load_state()
    changed = silent != sorted(state.get("silent", []))
    overdue = time.time() - state.get("last_alert", 0) > REMIND_EVERY_SEC
    if silent and (changed or overdue):
        lines = "\n".join(f"- {label}" for label in silent)
        send_telegram(f"WATCHDOG: нет heartbeat от процессов:\n{lines}")
        state["last_alert"] = time.time()
    elif not silent and state.get("silent"):
        send_telegram("WATCHDOG: все процессы снова живы.")
        state["last_alert"] = time.time()
    state["silent"] = silent
    STATE_FILE.write_text(json.dumps(state), encoding="utf-8")


if __name__ == "__main__":
    main()
