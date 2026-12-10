from app.config import get_settings
from app.services import keep_awake


def _settings(monkeypatch, **kw):
    s = get_settings()
    for k, v in {"keep_awake": True, "keep_awake_url": "", **kw}.items():
        monkeypatch.setattr(s, k, v)


def test_off_locally(monkeypatch):
    _settings(monkeypatch)
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)
    assert keep_awake.target_url() is None


def test_uses_render_address(monkeypatch):
    _settings(monkeypatch)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://poto-newsai.onrender.com/")
    assert keep_awake.target_url() == "https://poto-newsai.onrender.com/api/health"


def test_override_and_switch_off(monkeypatch):
    _settings(monkeypatch, keep_awake_url="https://example.test")
    assert keep_awake.target_url() == "https://example.test/api/health"
    _settings(monkeypatch, keep_awake=False)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://poto-newsai.onrender.com")
    assert keep_awake.target_url() is None
