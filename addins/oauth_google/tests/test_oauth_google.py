# SPDX-License-Identifier: Apache-2.0
"""Tests for Google OAuth2 sign-in add-in (domain allowlisting, PKCE, and invite bypass)."""
import sys
import urllib.parse
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ADDIN_DIR = HERE.parent
ROOT = ADDIN_DIR.parents[1]
sys.path[:0] = [str(ADDIN_DIR), str(ROOT / "sdk" / "python")]

from kosha_oauth_google.provider import GoogleOAuthProvider  # noqa: E402
from kosha_sdk import AddinContext  # noqa: E402
from kosha_sdk.signin import SignInError  # noqa: E402
from kosha_sdk.testing import check_manifest  # noqa: E402


class _FakeResp:
    def __init__(self, payload):
        self._p = payload

    def json(self):
        return self._p


class _FakeHttp:
    def __init__(self, responses):
        self._r = responses

    def post(self, path, data=None, headers=None):
        return _FakeResp(self._r["token"])

    def get(self, path, headers=None):
        return _FakeResp(self._r["userinfo"])


class _TestCtx(AddinContext):
    def __init__(self, addin_id, settings, responses):
        super().__init__(addin_id=addin_id, settings=settings)
        self._responses = responses

    def http(self, base_url: str, **_kw):
        return _FakeHttp(self._responses)


def _ctx(settings, responses):
    return _TestCtx("org.kosha.oauth-google", settings, responses)


def test_google_manifest_and_domain_allowlist():
    assert check_manifest(ADDIN_DIR) == []
    settings = {
        "client_id": "gid-123",
        "client_secret": "gsec-456",
        "allowed_domains": "*@youruniversity.edu",
        "label": "University Google",
    }
    p_ok = GoogleOAuthProvider(_ctx(settings, {
        "token": {"access_token": "tok-1"},
        "userinfo": {"sub": "g-999", "email": "asha@youruniversity.edu", "email_verified": True, "name": "Asha Menon"},
    }))
    assert p_ok.health().ok
    st = p_ok.start("https://pdm.test/api/auth/sso/org.kosha.oauth_google/callback", "state-1")
    qs = urllib.parse.parse_qs(urllib.parse.urlsplit(st.url).query)
    assert qs["hd"] == ["youruniversity.edu"]
    assert qs["code_challenge_method"] == ["S256"]
    assert qs["scope"] == ["openid email profile"]

    ident = p_ok.finish("https://pdm.test/cb", {"code": "authcode", "state": "state-1"}, st.saved)
    assert ident.external_id == "google:g-999"
    assert ident.username == "asha"
    assert "oauth:google" in ident.groups
    assert "oauth:auto" not in ident.groups

    # Personal @gmail.com blocked unless invited
    p_gmail = GoogleOAuthProvider(_ctx(settings, {
        "token": {"access_token": "tok-2"},
        "userinfo": {"sub": "g-101", "email": "freshman@gmail.com", "email_verified": True, "name": "Recruit"},
    }))
    with pytest.raises(SignInError):
        p_gmail.finish("https://pdm.test/cb", {"code": "authcode", "state": "state-1"}, st.saved)

    # Invite token bypasses domain allowlist cleanly
    saved_inv = {**st.saved, "invite_bypass_domain": True}
    ident_inv = p_gmail.finish("https://pdm.test/cb", {"code": "authcode", "state": "state-1"}, saved_inv)
    assert ident_inv.email == "freshman@gmail.com"
