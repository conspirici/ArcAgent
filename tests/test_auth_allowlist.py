"""Sign-in allowlist (backend/auth.py) and the deploy-facing settings it and
CORS/OAuth depend on (backend/settings.py). Pure logic — no database."""
import pytest
from fastapi import HTTPException

from backend.app.core import auth
from backend.app.core.settings import Settings


@pytest.fixture
def allowlist(monkeypatch):
    def _set(emails=(), domains=()):
        monkeypatch.setattr(auth.settings, "allowed_emails", list(emails))
        monkeypatch.setattr(auth.settings, "allowed_email_domains", list(domains))
    return _set


def test_no_allowlist_admits_everyone(allowlist):
    allowlist()
    assert auth.is_email_allowed("anyone@gmail.com", True)
    assert auth.is_email_allowed(None, False)


def test_exact_email_match_is_case_insensitive(allowlist):
    allowlist(emails=["owner@example.com"])
    assert auth.is_email_allowed("Owner@Example.com", True)
    assert not auth.is_email_allowed("other@example.com", True)


def test_domain_match(allowlist):
    allowlist(domains=["example.com"])
    assert auth.is_email_allowed("staff@example.com", True)
    assert not auth.is_email_allowed("staff@example.com.evil.io", True)
    assert not auth.is_email_allowed("staff@notexample.com", True)


def test_unverified_email_rejected_when_allowlist_set(allowlist):
    allowlist(emails=["owner@example.com"])
    assert not auth.is_email_allowed("owner@example.com", False)
    assert not auth.is_email_allowed(None, True)


def test_authorize_raises_403(allowlist):
    allowlist(emails=["owner@example.com"])
    with pytest.raises(HTTPException) as exc:
        auth._authorize({"email": "intruder@gmail.com", "email_verified": True})
    assert exc.value.status_code == 403
    token = {"email": "owner@example.com", "email_verified": True}
    assert auth._authorize(token) is token


def test_settings_derive_cors_and_oauth_redirect_from_public_urls():
    s = Settings(public_api_url="https://api.example.com/", public_web_url="https://app.example.com/")
    assert s.public_api_url == "https://api.example.com"
    assert s.cors_origins == ["https://app.example.com"]
    assert s.google_oauth_redirect_uri == "https://api.example.com/auth/google/callback"


def test_settings_explicit_values_win():
    s = Settings(
        public_web_url="https://app.example.com",
        cors_origins="https://a.example.com/, https://b.example.com",
        google_oauth_redirect_uri="https://api.example.com/custom",
        allowed_emails="Owner@Example.com, second@example.com",
    )
    assert s.cors_origins == ["https://a.example.com", "https://b.example.com"]
    assert s.google_oauth_redirect_uri == "https://api.example.com/custom"
    assert s.allowed_emails == ["owner@example.com", "second@example.com"]
