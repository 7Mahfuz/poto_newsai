"""Pool of API keys for one provider.

Each key gets its own requests-per-minute limiter. Calls go to the next key that has capacity
(round-robin). A key that hits a 429 is put on cooldown and skipped; once every key is cooling
down, the provider reports RateLimited and the router falls back to the other provider.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field


@dataclass
class KeySlot:
    index: int
    key: str
    rpm: int
    calls: list[float] = field(default_factory=list)
    cooldown_until: float = 0.0
    total_calls: int = 0
    rate_limited: int = 0

    @property
    def label(self) -> str:
        return f"key#{self.index + 1}"

    def wait_time(self, now: float) -> float:
        """Seconds until this key can take a call (0 = now)."""
        if now < self.cooldown_until:
            return self.cooldown_until - now
        self.calls = [t for t in self.calls if now - t < 60]
        if len(self.calls) < self.rpm:
            return 0.0
        return 60 - (now - self.calls[0]) + 0.05


class AllKeysLimited(Exception):
    pass


# Messages that mean "this key won't work for a long while": daily quotas, and keys the provider
# refuses (e.g. Gemini's "free tier is not available for this project" 403, or an expired key).
DAILY_OR_REFUSED = (
    "per day",
    "perday",
    "per-day",  # OpenRouter: "Rate limit exceeded: free-models-per-day"
    "daily",
    "requests per day",
    "tokens per day",
    "free tier is not available",
    "permission_denied",
    "api key not valid",
    "invalid_api_key",
    "key_expired",
)


class KeyPool:
    def __init__(self, keys: list[str], rpm: int, max_wait: float = 65.0):
        self.slots = [KeySlot(i, k, max(1, rpm)) for i, k in enumerate(keys)]
        self.max_wait = max_wait
        self._next = 0
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self.slots)

    def acquire(self, exclude: set[int] | None = None) -> KeySlot:
        """Reserve a call on the next free key, waiting briefly for per-minute capacity.

        Raises AllKeysLimited at once when every (non-excluded) key is benched after a 429, so the
        router can fall back to the other provider instead of waiting out the cooldown.
        """
        exclude = exclude or set()
        deadline = time.monotonic() + self.max_wait
        while True:
            with self._lock:
                now = time.monotonic()
                usable = [s for s in self.slots if s.index not in exclude and now >= s.cooldown_until]
                if not usable:
                    raise AllKeysLimited(f"all {len(self.slots)} key(s) are rate-limited or already tried")
                n = len(self.slots)
                best_wait = float("inf")
                for offset in range(n):
                    slot = self.slots[(self._next + offset) % n]
                    if slot not in usable:
                        continue
                    w = slot.wait_time(now)
                    if w == 0:
                        slot.calls.append(now)
                        slot.total_calls += 1
                        self._next = (slot.index + 1) % n
                        return slot
                    best_wait = min(best_wait, w)
                if now + best_wait > deadline:
                    raise AllKeysLimited("per-minute capacity exhausted on every key")
            # Every usable key is at its per-minute cap: wait for the earliest one to free up.
            time.sleep(min(best_wait, 5.0))

    def cooldown(self, slot: KeySlot, message: str = "", seconds: float | None = None) -> None:
        """Bench a key after a 429 (or a refusal). Daily-quota errors and keys the provider refuses
        outright bench it for an hour, others for a minute. `seconds` overrides both."""
        if seconds is None:
            m = message.lower()
            long_rest = any(s in m for s in DAILY_OR_REFUSED)
            seconds = 3600 if long_rest else 60
        with self._lock:
            slot.rate_limited += 1
            slot.cooldown_until = time.monotonic() + seconds

    def all_resting(self) -> bool:
        """True when no key can take a call until a cooldown ends (waiting a few seconds won't help)."""
        now = time.monotonic()
        return bool(self.slots) and all(now < s.cooldown_until for s in self.slots)

    def status(self) -> list[dict]:
        now = time.monotonic()
        return [
            {
                "key": s.label,
                "calls": s.total_calls,
                "rate_limited": s.rate_limited,
                "cooling_down_s": max(0, round(s.cooldown_until - now)),
            }
            for s in self.slots
        ]
