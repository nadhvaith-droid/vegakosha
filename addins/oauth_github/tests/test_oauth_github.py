# SPDX-License-Identifier: Apache-2.0
"""Tests for GitHub OAuth2 sign-in add-in (domain & org allowlisting)."""
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ADDIN_DIR = HERE.parent
ROOT = ADDIN_DIR.parents[1]
sys.path[:0] = [str(ADDIN_DIR), str(ROOT / "sdk" / "python")]

from kosha_oauth_github.provider import GitHubOAuthProvider  # noqa: E402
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

    def post(self, path, json_body=None, *, form=None, headers=None):
        assert form is not None
        return _FakeResp(self._r["token"])

    def get(self, path, headers=None):
        if path == "/user":
            return _FakeResp(self._r["user"])
        if path == "/user/emails":
            return _FakeResp(self._r["emails"])
        if path == "/user/orgs":
            return _FakeResp(self._r.get("orgs", []))
        return _FakeResp({})


class _TestCtx(AddinContext):
    def __init__(self, addin_id, settings, responses):
        super().__init__(addin_id=addin_id, settings=settings)
        self._responses = responses

    def http(self, base_url: str, **_kw):
        return _FakeHttp(self._responses)


def _ctx(settings, responses):
    return _TestCtx("org.kosha.oauth-github", settings, responses)


def test_github_manifest_domain_and_org_allowlist():
    assert check_manifest(ADDIN_DIR) == []
    settings = {
        "client_id": "gh-123",
        "client_secret": "ghsec-456",
        "allowed_domains": "*@youruniversity.edu",
        "allowed_orgs": "formula-racing",
    }
    p_ok = GitHubOAuthProvider(_ctx(settings, {
        "token": {"access_token": "gho_abc"},
        "user": {"id": 4242, "login": "daniel-okafor", "name": "Daniel Okafor"},
        "emails": [{"email": "dokafor@youruniversity.edu", "verified": True, "primary": True}],
        "orgs": [{"login": "Formula-Racing"}],
    }))
    assert p_ok.health().ok
    st = p_ok.start("https://pdm.test/cb", "s1")
    assert "read%3Aorg" in st.url

    ident = p_ok.finish("https://pdm.test/cb", {"code": "c1", "state": "s1"}, st.saved)
    assert ident.external_id == "github:4242"
    assert ident.username == "daniel-okafor"
    assert "oauth:auto" in ident.groups and "org:formula-racing" in ident.groups

    # Wrong domain or missing org rejected
    p_bad_org = GitHubOAuthProvider(_ctx(settings, {
        "token": {"access_token": "gho_abc"},
        "user": {"id": 4243, "login": "outsider", "name": "Outsider"},
        "emails": [{"email": "out@youruniversity.edu", "verified": True}],
        "orgs": [{"login": "other-org"}],
    }))
    with pytest.raises(SignInError):
        p_bad_org.finish("https://pdm.test/cb", {"code": "c1", "state": "s1"}, st.saved)
