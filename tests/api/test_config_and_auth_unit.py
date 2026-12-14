"""Unit tests for config normalization, dynamic CORS origins, and cookie security."""

from types import SimpleNamespace

from fastapi import Response

from api.core.config import Settings
from api.main import app
from api.routes.v1.auth import _set_session_cookie


def _make_request(scheme: str = "http", headers: dict[str, str] | None = None):
    return SimpleNamespace(
        url=SimpleNamespace(scheme=scheme),
        headers=headers or {},
    )


def test_settings_strips_trailing_slash_from_public_base_url():
    s = Settings(
        database_url="postgresql+asyncpg://u:p@localhost:5432/db",
        redis_url="redis://localhost:6379/0",
        secret_key="test-secret",
        public_base_url="https://finos.example.com/",
    )
    assert s.public_base_url == "https://finos.example.com"
    assert s.default_person_name != "Arun"


def test_cors_middleware_has_no_hardcoded_personal_domain():
    cors_mw = next(m for m in app.user_middleware if m.cls.__name__ == "CORSMiddleware")
    origins = cors_mw.kwargs["allow_origins"]
    assert all("arunsharma" not in o for o in origins)
    assert "http://localhost:3000" in origins
    assert "http://127.0.0.1:3000" in origins


def test_session_cookie_not_secure_on_plain_http(monkeypatch):
    monkeypatch.setattr("api.routes.v1.auth.settings.public_base_url", "http://localhost:3000")
    resp = Response()
    _set_session_cookie(resp, "tok123", _make_request(scheme="http"))
    header = resp.headers["set-cookie"].lower()
    assert "finos_session=tok123" in header
    assert "; secure" not in header


def test_session_cookie_secure_when_public_base_url_https(monkeypatch):
    monkeypatch.setattr("api.routes.v1.auth.settings.public_base_url", "https://finos.example.com")
    resp = Response()
    _set_session_cookie(resp, "tok123", _make_request(scheme="http"))
    header = resp.headers["set-cookie"].lower()
    assert "; secure" in header


def test_session_cookie_secure_when_forwarded_proto_https(monkeypatch):
    monkeypatch.setattr("api.routes.v1.auth.settings.public_base_url", "http://localhost:3000")
    resp = Response()
    _set_session_cookie(
        resp,
        "tok123",
        _make_request(scheme="http", headers={"x-forwarded-proto": "https"}),
    )
    header = resp.headers["set-cookie"].lower()
    assert "; secure" in header


def test_category_rule_update_rejects_invalid_pattern_type_and_regex():
    import pytest
    from pydantic import ValidationError
    from api.schemas.categories import CategoryRuleUpdate

    with pytest.raises(ValidationError):
        CategoryRuleUpdate(pattern_type="bogus")

    with pytest.raises(ValidationError):
        CategoryRuleUpdate(pattern_type="regex", pattern="[unclosed")
