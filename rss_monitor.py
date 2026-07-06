#!/usr/bin/env python3
"""RSS/новостной монитор: новые записи фидов -> алерт в Telegram.

За один запуск (обычно из cron) обходит фиды из feeds.txt, находит
записи, которых ещё не видел (дедупликация по guid/link через
seen-файл JSON), фильтрует по ключевым словам и шлёт алерт через
tg_alerter. Устойчивость: битый или недоступный фид не роняет
остальные — каждый обрабатывается в собственном try/except,
на сеть стоят таймауты.

Первый запуск только заполняет seen-файл без алертов, чтобы не
вывалить в чат весь архив фида.

Конфигурация:
    feeds.txt — по одному URL фида на строку («#» — комментарий)
    KEYWORDS  — env, ключевые слова через запятую (пусто = все записи)
"""

from __future__ import annotations

import html
import json
import os
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import tg_alerter

BASE_DIR = Path(__file__).resolve().parent
FEEDS_FILE = BASE_DIR / "feeds.txt"
SEEN_FILE = BASE_DIR / "rss_seen.json"
TIMEOUT_SEC = 15
MAX_SEEN = 5000  # ограничение размера seen-файла
ATOM_NS = "http://www.w3.org/2005/Atom"


def load_feeds() -> list[str]:
    if not FEEDS_FILE.exists():
        return []
    lines = FEEDS_FILE.read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")]


def load_seen() -> list[str]:
    try:
        return json.loads(SEEN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def fetch_entries(url: str) -> list[dict]:
    """Записи фида как список словарей; понимает RSS 2.0 и Atom."""
    with urllib.request.urlopen(url, timeout=TIMEOUT_SEC) as resp:
        root = ET.fromstring(resp.read())
    entries = []
    for item in root.iter("item"):  # RSS 2.0
        link = (item.findtext("link") or "").strip()
        entries.append({
            "id": (item.findtext("guid") or link).strip(),
            "title": (item.findtext("title") or "").strip(),
            "link": link,
        })
    for item in root.iter(f"{{{ATOM_NS}}}entry"):  # Atom
        link_el = item.find(f"{{{ATOM_NS}}}link")
        link = link_el.get("href", "").strip() if link_el is not None else ""
        entries.append({
            "id": (item.findtext(f"{{{ATOM_NS}}}id") or link).strip(),
            "title": (item.findtext(f"{{{ATOM_NS}}}title") or "").strip(),
            "link": link,
        })
    return [e for e in entries if e["id"]]


def matches(title: str, keywords: list[str]) -> bool:
    """Пустой список ключевых слов означает «пропускать все записи»."""
    return not keywords or any(kw in title.lower() for kw in keywords)


def main() -> None:
    keywords = [
        k.strip().lower() for k in os.environ.get("KEYWORDS", "").split(",") if k.strip()
    ]
    first_run = not SEEN_FILE.exists()
    seen = load_seen()
    seen_set = set(seen)
    fresh: list[dict] = []
    for url in load_feeds():
        try:
            for entry in fetch_entries(url):
                if entry["id"] in seen_set:
                    continue
                seen_set.add(entry["id"])
                seen.append(entry["id"])
                if not first_run and matches(entry["title"], keywords):
                    fresh.append(entry)
        except Exception as exc:  # noqa: BLE001 — битый фид не должен ронять остальные
            print(f"[rss_monitor] фид пропущен ({url}): {exc}")
    for entry in fresh:
        title = html.escape(entry["title"]) or "(без заголовка)"
        tg_alerter.send(f"<b>RSS</b>: {title}\n{entry['link']}")
    SEEN_FILE.write_text(json.dumps(seen[-MAX_SEEN:]), encoding="utf-8")


if __name__ == "__main__":
    main()
