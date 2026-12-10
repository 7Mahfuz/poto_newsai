"""Keep the free Render server awake: it calls its own public /api/health every few minutes.

Render's free plan puts a web service to sleep after ~15 minutes without an incoming request. A request to the
public address goes through Render's proxy, so it counts. Calling localhost would not.

Runs only on Render (RENDER_EXTERNAL_URL is set there automatically) or when KEEP_AWAKE_URL is set, so a local
API on a laptop never pings anything. If the server does fall asleep (a crash, a redeploy that fails), the next
visit wakes it and the pinging starts again.
"""

from __future__ import annotations

import logging
import os
import threading
import time

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)


def target_url() -> str | None:
    s = get_settings()
    if not s.keep_awake:
        return None
    base = (s.keep_awake_url or os.environ.get("RENDER_EXTERNAL_URL", "")).strip().rstrip("/")
    return f"{base}/api/health" if base else None


def start() -> str | None:
    """Start pinging in the background. Returns the address pinged, or None when it isn't running."""
    url = target_url()
    if not url:
        return None
    every = max(60, get_settings().keep_awake_minutes * 60)

    def loop() -> None:
        failures = 0
        while True:
            time.sleep(every)
            try:
                httpx.get(url, timeout=30).raise_for_status()
                failures = 0
            except Exception as e:  # noqa: BLE001 - try again next time
                failures += 1
                if failures in (1, 5) or failures % 20 == 0:
                    log.warning("Keep-awake ping to %s failed (%s in a row): %s", url, failures, e)

    threading.Thread(target=loop, name="keep-awake", daemon=True).start()
    return url
