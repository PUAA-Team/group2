# Stage 41-3 MT_ALLOWED_ORIGINS 默认值去掉 8765 源（40-5 残留）：
# 演示原型不发任何后端请求，8765 两个源在默认值里无实际作用；
# 默认值现为仅 8000 两个源，环境变量显式设置时仍以环境变量为准。
from model_platform.config import Settings


def test_default_allowed_origins_drop_8765(settings, monkeypatch):
    monkeypatch.delenv("MT_ALLOWED_ORIGINS", raising=False)
    assert settings.allowed_origins == (
        "http://127.0.0.1:8000", "http://localhost:8000")
    assert all("8765" not in origin for origin in settings.allowed_origins)


def test_explicit_allowed_origins_still_honored(monkeypatch, tmp_path):
    monkeypatch.setenv("MT_ALLOWED_ORIGINS", "https://example.com, http://127.0.0.1:9000")
    explicit = Settings(runtime_dir=tmp_path)
    assert explicit.allowed_origins == ("https://example.com", "http://127.0.0.1:9000")
