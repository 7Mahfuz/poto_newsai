import pytest

from app.config import Settings
from app.services.llm.keypool import KeyPool
from app.services.llm.router import RateLimited, call_with_keys


class Fake429(Exception):
    pass


def is_429(e):
    return isinstance(e, Fake429)


def test_settings_merge_and_dedupe_keys():
    s = Settings(_env_file=None, gemini_api_key="k1", gemini_api_keys=' k2, "k3",k1 ,,\nk4 ', groq_api_keys="")
    assert s.gemini_keys == ["k1", "k2", "k3", "k4"]
    assert s.groq_keys == []


def test_round_robin_spreads_calls_across_keys():
    pool = KeyPool(["a", "b", "c"], rpm=10)
    used = [call_with_keys(pool, lambda slot: slot.key, is_429) for _ in range(6)]
    assert used == ["a", "b", "c", "a", "b", "c"]


def test_rate_limited_key_is_benched_and_next_key_used():
    pool = KeyPool(["a", "b"], rpm=10)

    def call(slot):
        if slot.key == "a":
            raise Fake429("429 too many requests")
        return slot.key

    assert call_with_keys(pool, call, is_429) == "b"
    # "a" is now resting, so every following call goes to "b"
    assert [call_with_keys(pool, lambda s: s.key, is_429) for _ in range(3)] == ["b", "b", "b"]
    status = {s["key"]: s for s in pool.status()}
    assert status["key#1"]["rate_limited"] == 1 and status["key#1"]["cooling_down_s"] > 0


def test_daily_quota_rests_key_for_an_hour():
    pool = KeyPool(["a"], rpm=10)
    pool.cooldown(pool.slots[0], "Quota exceeded: GenerateRequestsPerDay")
    assert pool.status()[0]["cooling_down_s"] > 3000


def test_refused_key_rests_for_an_hour():
    pool = KeyPool(["a", "b"], rpm=10)
    pool.cooldown(pool.slots[0], "403 PERMISSION_DENIED. The Gemini API free tier is not available for this project.")
    assert pool.status()[0]["cooling_down_s"] > 3000
    assert not pool.all_resting()  # "b" still works
    assert pool.acquire().key == "b"


def test_gemini_403_rotates_to_next_key():
    from app.services.llm.gemini import _is_429

    class E(Exception):
        code = 403

    assert _is_429(E())


def test_all_keys_limited_raises_for_provider_fallback():
    pool = KeyPool(["a", "b"], rpm=10)

    def call(slot):
        raise Fake429("429")

    with pytest.raises(RateLimited):
        call_with_keys(pool, call, is_429)


def test_non_rate_limit_errors_are_not_swallowed():
    pool = KeyPool(["a", "b"], rpm=10)

    def call(slot):
        raise ValueError("bad request")

    with pytest.raises(ValueError):
        call_with_keys(pool, call, is_429)


def test_per_key_rpm_moves_to_next_key_before_waiting():
    pool = KeyPool(["a", "b"], rpm=1)
    assert pool.acquire().key == "a"
    assert pool.acquire().key == "b"  # "a" used its 1 call/minute, "b" is free
