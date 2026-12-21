# SPDX-License-Identifier: Apache-2.0
"""GitHub OAuth2 redirect sign-in provider with verified-email domain & org allowlisting."""
from __future__ import annotations

import fnmatch
import re
import urllib.parse
from typing import Any, Mapping

from kosha_sdk import AddinContext, Health
from kosha_sdk.http import HttpError
from kosha_sdk.signin import Identity, RedirectProvider, RedirectStart, SignInError

AUTH_URL = "https://github.com/login/oauth/authorize"
TOKEN_URL = "https://github.com/login/oauth/access_token"
API_BASE = "https://api.github.com"


def _parse_list(raw: str) -> list[str]:
    return [p.strip().lower() for p in re.split(r"[\s,;]+", raw or "") if p.strip()]


def email_allowed(email: str, patterns: list[str]) -> bool:
    if not patterns:
        return True
    addr = (email or "").strip().lower()
    if "@" not in addr:
        return False
    dom = addr.split("@", 1)[1]
    for pat in patterns:
        if pat.startswith("*@") and fnmatch.fnmatchcase(addr, pat):
            return True
        if pat.startswith("@") and dom == pat[1:]:
            return True
        if "@" in pat and fnmatch.fnmatchcase(addr, pat):
            return True
        if "@" not in pat and fnmatch.fnmatchcase(dom, pat.lstrip("*.")):
            return True
    return False


class GitHubOAuthProvider(RedirectProvider):
    def __init__(self, ctx: AddinContext):
        super().__init__(ctx)
        s = ctx.settings
        self.client_id = (s.get("client_id") or "").strip()
        self.client_secret = (s.get("client_secret") or "").strip()
        self.allowed_domains = _parse_list(str(s.get("allowed_domains") or ""))
        self.allowed_orgs = _parse_list(str(s.get("allowed_orgs") or ""))
        self.verify_tls = bool(s.get("verify_tls", True))
        self.timeout_s = float(s.get("timeout_s") or 10)
        self.auth_url = str(s.get("_auth_url") or AUTH_URL)
        self.token_url = str(s.get("_token_url") or TOKEN_URL)
        self.api_base = str(s.get("_api_base") or API_BASE).rstrip("/")

    def label(self) -> str:
        return str(self.ctx.settings.get("label") or "").strip() or "GitHub"

    def health(self) -> Health:
        if not self.client_id or not self.client_secret:
            return Health(ok=False, message="Fill in GitHub Client ID and Client secret.")
        parts = []
        if self.allowed_domains:
            parts.append("domains: " + ", ".join(self.allowed_domains))
        if self.allowed_orgs:
            parts.append("orgs: " + ", ".join(self.allowed_orgs))
        return Health(ok=True, message="GitHub OAuth2 ready" + (f" ({'; '.join(parts)})." if parts else "."))

    def _http(self, base: str):
        p = urllib.parse.urlsplit(base)
        return self.ctx.http(f"{p.scheme}://{p.netloc}", timeout_s=self.timeout_s, verify_tls=self.verify_tls, retries=0)

    def start(self, redirect_uri: str, state: str) -> RedirectStart:
        if not self.client_id:
            raise SignInError("GitHub Client ID is not configured.")
        scopes = ["read:user", "user:email"]
        if self.allowed_orgs:
            scopes.append("read:org")
        q = urllib.parse.urlencode({
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(scopes),
            "state": state,
        })
        return RedirectStart(url=f"{self.auth_url}?{q}", saved={})

    def finish(self, redirect_uri: str, params: Mapping[str, str], saved: Mapping[str, Any]) -> Identity:
        if params.get("error"):
            raise SignInError(f"GitHub declined sign-in ({params.get('error')}).")
        code = (params.get("code") or "").strip()
        if not code:
            raise SignInError("GitHub did not return an authorization code.")

        tp = urllib.parse.urlsplit(self.token_url)
        tok_path = (tp.path or "/") + (f"?{tp.query}" if tp.query else "")
        try:
            tr = self._http(self.token_url).post(
                tok_path,
                headers={"Accept": "application/json"},
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )
            tok = tr.json()
        except (HttpError, ValueError) as e:
            raise SignInError(f"Could not exchange GitHub authorization code: {e}") from None

        token = str(tok.get("access_token") or "")
        if not token:
            raise SignInError("GitHub token response did not include an access token.")

        gh = self._http(self.api_base)
        hdrs = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
        try:
            user = gh.get("/user", headers=hdrs).json()
            emails_raw = gh.get("/user/emails", headers=hdrs).json()
            orgs_raw = gh.get("/user/orgs", headers=hdrs).json() if self.allowed_orgs else []
        except (HttpError, ValueError) as e:
            raise SignInError(f"Could not read GitHub profile: {e}") from None

        uid = user.get("id")
        login = str(user.get("login") or "").strip()
        if not uid or not login:
            raise SignInError("GitHub profile missing id or login.")

        verified_emails = [
            e["email"].strip() for e in (emails_raw if isinstance(emails_raw, list) else [])
            if isinstance(e, dict) and e.get("verified") and e.get("email")
        ]
        if not verified_emails and user.get("email"):
            verified_emails = [str(user["email"]).strip()]

        allow_bypass = bool(saved.get("invite_bypass_domain"))
        matched_email = next((e for e in verified_emails if email_allowed(e, self.allowed_domains)), "")
        if not allow_bypass and self.allowed_domains and not matched_email:
            raise SignInError(
                f"Sign-in restricted to {', '.join(self.allowed_domains)} verified emails."
            )
        chosen_email = matched_email or (verified_emails[0] if verified_emails else "")

        org_logins = [
            str(o.get("login") or "").strip().lower()
            for o in (orgs_raw if isinstance(orgs_raw, list) else [])
            if isinstance(o, dict) and o.get("login")
        ]
        if not allow_bypass and self.allowed_orgs and not any(o in self.allowed_orgs for o in org_logins):
            raise SignInError(f"GitHub account is not a member of {', '.join(self.allowed_orgs)}.")

        groups = ["oauth:github", "oauth:auto"] + [f"org:{o}" for o in org_logins]
        return Identity(
            external_id=f"github:{uid}",
            username=login,
            full_name=str(user.get("name") or login),
            email=chosen_email,
            groups=tuple(groups),
        )
