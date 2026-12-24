# SPDX-License-Identifier: Apache-2.0
"""Google Workspace OAuth2 + PKCE redirect sign-in provider with domain allowlisting."""
from __future__ import annotations

import base64
import fnmatch
import hashlib
import re
import secrets
import urllib.parse
from typing import Any, Mapping

from kosha_sdk import AddinContext, Health
from kosha_sdk.http import HttpError
from kosha_sdk.signin import Identity, RedirectProvider, RedirectStart, SignInError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


def _parse_patterns(raw: str) -> list[str]:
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


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class GoogleOAuthProvider(RedirectProvider):
    def __init__(self, ctx: AddinContext):
        super().__init__(ctx)
        s = ctx.settings
        self.client_id = (s.get("client_id") or "").strip()
        self.client_secret = (s.get("client_secret") or "").strip()
        self.allowed_domains = _parse_patterns(str(s.get("allowed_domains") or ""))
        self.verify_tls = bool(s.get("verify_tls", True))
        self.timeout_s = float(s.get("timeout_s") or 10)
        self.auth_url = str(s.get("_auth_url") or AUTH_URL)
        self.token_url = str(s.get("_token_url") or TOKEN_URL)
        self.userinfo_url = str(s.get("_userinfo_url") or USERINFO_URL)

    def label(self) -> str:
        return str(self.ctx.settings.get("label") or "").strip() or "Google"

    def health(self) -> Health:
        if not self.client_id or not self.client_secret:
            return Health(ok=False, message="Fill in Google Client ID and Client secret.")
        note = f"allowed: {', '.join(self.allowed_domains)}" if self.allowed_domains else "all verified emails allowed"
        return Health(ok=True, message=f"Google OAuth2 ready ({note}).")

    def _split(self, url: str):
        p = urllib.parse.urlsplit(url)
        base = f"{p.scheme}://{p.netloc}"
        path = (p.path or "/") + (f"?{p.query}" if p.query else "")
        return self.ctx.http(base, timeout_s=self.timeout_s, verify_tls=self.verify_tls, retries=0), path

    def start(self, redirect_uri: str, state: str) -> RedirectStart:
        if not self.client_id:
            raise SignInError("Google Client ID is not configured.")
        verifier = secrets.token_urlsafe(48)
        q: dict[str, str] = {
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "code_challenge": _pkce_challenge(verifier),
            "code_challenge_method": "S256",
            "access_type": "online",
            "prompt": "select_account",
        }
        if len(self.allowed_domains) == 1:
            dom = self.allowed_domains[0].lstrip("*@")
            if "." in dom:
                q["hd"] = dom
        return RedirectStart(url=f"{self.auth_url}?{urllib.parse.urlencode(q)}", saved={"verifier": verifier})

    def finish(self, redirect_uri: str, params: Mapping[str, str], saved: Mapping[str, Any]) -> Identity:
        if params.get("error"):
            raise SignInError(f"Google declined sign-in ({params.get('error')}).")
        code = (params.get("code") or "").strip()
        if not code:
            raise SignInError("Google did not return an authorization code.")
        verifier = str(saved.get("verifier") or "")

        tok_cli, tok_path = self._split(self.token_url)
        try:
            tr = tok_cli.post(
                tok_path,
                form={
                    "code": code,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                    "code_verifier": verifier,
                },
            )
            tok = tr.json()
        except HttpError as e:
            err = ""
            try:
                import json as _json
                err = _json.loads(getattr(e, "detail", "") or "{}").get("error", "")
            except (ValueError, AttributeError):
                pass
            if err == "invalid_client" or getattr(e, "status", None) == 401:
                raise SignInError("Google refused the Client ID or Client secret. Re-enter them under Admin › Add-ins.") from None
            if err == "invalid_grant":
                raise SignInError("Google refused the authorization code (expired or already used). Please try signing in again.") from None
            raise SignInError(f"Could not exchange Google authorization code ({e}{': ' + err if err else ''}).") from None
        except ValueError as e:
            raise SignInError(f"Could not parse Google token response: {e}") from None

        access_token = str(tok.get("access_token") or "")
        if not access_token:
            raise SignInError("Google token response did not include an access token.")

        ui_cli, ui_path = self._split(self.userinfo_url)
        try:
            ur = ui_cli.get(ui_path, headers={"Authorization": f"Bearer {access_token}"})
            info = ur.json()
        except (HttpError, ValueError) as e:
            raise SignInError(f"Could not read Google profile: {e}") from None

        sub = str(info.get("sub") or "").strip()
        email = str(info.get("email") or "").strip()
        if not sub or not email:
            raise SignInError("Google profile did not include sub or email.")
        if info.get("email_verified") is False:
            raise SignInError("Your Google email address is not verified.")

        allow_bypass = bool(saved.get("invite_bypass_domain"))
        if not allow_bypass and not email_allowed(email, self.allowed_domains):
            raise SignInError(f"Sign-in restricted to {', '.join(self.allowed_domains)} accounts (got {email}).")

        username = email.split("@", 1)[0]
        domain = email.split("@", 1)[1].lower() if "@" in email else ""
        groups = ["oauth:google"]
        if domain:
            groups.append(f"domain:{domain}")
        return Identity(
            external_id=f"google:{sub}",
            username=username,
            full_name=str(info.get("name") or username),
            email=email,
            groups=tuple(groups),
        )
