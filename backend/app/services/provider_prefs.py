"""Provider choices an editor makes in Settings, kept in app_settings so they apply at once (no .env edit, no redeploy).

Three sections:
  "ai"     {"smart": {"order": [...], "off": [...]}, "fast": {...}}  which AI provider is asked first, per kind of task
  "models" {"smart": {"freemodel": {"order": [...], "off": [...], "added": [...]}, ...}, "fast": {...}}
           the models tried inside each free gateway (FreeModel, NaraRouter, TokenHarbor, OpenRouter)
  "search" {"order": [...], "on": {"duckduckgo": true, ...}}         the order of web searches and which are switched on

Nothing saved means "use the built-in order and the .env switches". Readers (the AI router, web search) call `get()`; it is
cached for a few seconds so every call does not hit the database, and other server processes pick a change up within
that time. `put()` updates the cache of the process that saved.
"""

from __future__ import annotations

import logging
import threading
import time

from app.models import AppSetting

log = logging.getLogger(__name__)

KEY = "provider_prefs"
TTL_SECONDS = 10.0

_lock = threading.Lock()
_cache: tuple[float, dict] = (0.0, {})


def _read_db() -> dict:
    from app.db import SessionLocal

    with SessionLocal() as db:
        row = db.get(AppSetting, KEY)
        return dict(row.value) if row and isinstance(row.value, dict) else {}


def get(section: str) -> dict:
    """The saved choices for "ai", "models" or "search" ({} when none). A database hiccup keeps the last known choices."""
    global _cache
    with _lock:
        stamp, data = _cache
        if time.monotonic() - stamp > TTL_SECONDS:
            try:
                data = _read_db()
            except Exception as e:  # noqa: BLE001 - never stop an AI call or a search because settings can't be read
                log.warning("Could not read provider choices, using the last ones: %s", e)
            _cache = (time.monotonic(), data)
        value = data.get(section)
        return value if isinstance(value, dict) else {}


def read(db, section: str) -> dict:
    """The same, straight from this database session (the Settings page shows what is really saved)."""
    row = db.get(AppSetting, KEY)
    value = (row.value or {}).get(section) if row and isinstance(row.value, dict) else None
    return value if isinstance(value, dict) else {}


def put(db, section: str, value: dict | None) -> None:
    """Save one section (None removes it: back to the built-in choices)."""
    global _cache
    row = db.get(AppSetting, KEY)
    data = dict(row.value) if row and isinstance(row.value, dict) else {}
    if value is None:
        data.pop(section, None)
    else:
        data[section] = value
    if row is None:
        db.add(AppSetting(key=KEY, value=data))
    else:
        row.value = data  # a new dict, so the JSON column notices the change
    db.commit()
    with _lock:
        _cache = (time.monotonic(), data)


def forget() -> None:
    """Drop the cache (tests)."""
    global _cache
    with _lock:
        _cache = (0.0, {})
