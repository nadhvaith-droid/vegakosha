# SPDX-License-Identifier: Apache-2.0
"""Discord webhook notifier: routes per subsystem folder path, embeds preview thumbnails and direct links."""
from __future__ import annotations

import json
import re
import urllib.parse
from typing import Any

from kosha_sdk import AddinContext, Health
from kosha_sdk.http import HttpError
from kosha_sdk.notify import Notice, Notifier, NotifyError

COLORS = {
    "error": 0xD93829,
    "warning": 0xD9822B,
    "success": 0x2EA043,
    "info": 0x2F81F7,
}

DOC_LINK_RE = re.compile(r"(https?://[^/\s#]+)/#/(?:doc|pin)/(\d+)(?:/(\d+))?", re.I)


def parse_routes(raw: str | dict[str, str] | None) -> dict[str, str]:
    if isinstance(raw, dict):
        data = raw
    else:
        try:
            data = json.loads(str(raw or "{}").strip() or "{}")
        except ValueError:
            return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in data.items():
        prefix = "/" + str(k or "").strip().strip("/")
        url = str(v or "").strip()
        if prefix != "/" and url.startswith(("https://", "http://")):
            out[prefix] = url
    return out


def route_webhook(notice: Notice, default_url: str, routes: dict[str, str]) -> str:
    """Pick the longest matching subsystem prefix webhook URL, falling back to default_url."""
    hay = f"{notice.title}\n{notice.body}\n{notice.kind}\n{notice.key}".lower()
    best_url = ""
    best_len = -1
    for prefix, url in routes.items():
        clean = prefix.strip().lower()
        name = clean.lstrip("/")
        if clean in hay or re.search(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])", hay):
            if len(clean) > best_len:
                best_len = len(clean)
                best_url = url
    return best_url or default_url


def discord_payload(notice: Notice, base_url: str = "") -> dict[str, Any]:
    title = (notice.title or "Kosha Notification").strip()[:256]
    desc = notice.short_body(1800) if notice.body else ""
    link = (notice.link or "").strip()
    embed: dict[str, Any] = {
        "title": title,
        "description": desc,
        "color": COLORS.get(notice.severity, COLORS["info"]),
    }
    if link.startswith(("https://", "http://")):
        embed["url"] = link

    m = DOC_LINK_RE.search(link)
    base = (base_url or (m.group(1) if m else "")).rstrip("/")
    doc_id = m.group(2) if m else ""
    if base and doc_id:
        embed["thumbnail"] = {"url": f"{base}/api/documents/{doc_id}/preview"}
        links = [
            f"[Open in Viewer]({link})",
            f"[Download CAD / STEP / Gerbers]({base}/api/documents/{doc_id}/file)",
            f"[Derived Artifacts]({base}/api/documents/{doc_id}/artifacts)",
        ]
        embed.setdefault("fields", []).append({"name": "Quick Links", "value": " · ".join(links), "inline": False})

    if notice.for_line():
        embed.setdefault("fields", []).append({"name": "Recipients", "value": notice.for_line(), "inline": True})

    return {"username": "Kosha PDM", "embeds": [embed]}


class DiscordNotifier(Notifier):
    def __init__(self, ctx: AddinContext):
        super().__init__(ctx)
        s = ctx.settings
        self._default_url = str(s.get("webhook_url") or "").strip()
        self._routes = parse_routes(s.get("subsystem_routes"))
        self._base_url = str(s.get("public_base_url") or "").strip().rstrip("/")
        self._timeout_s = float(s.get("timeout_s") or 15)
        self._verify_tls = bool(s.get("verify_tls", True))

    def _valid_url(self, url: str) -> bool:
        p = urllib.parse.urlsplit(url)
        return p.scheme in ("http", "https") and bool(p.netloc)

    def health(self) -> Health:
        if not self._valid_url(self._default_url) and not self._routes:
            return Health.down("Paste a Discord webhook URL (starts with https://discord.com/api/webhooks/...).")
        return Health.up(f"Discord webhook ready ({len(self._routes)} subsystem route(s)).")

    def send(self, notice: Notice) -> None:
        target = route_webhook(notice, self._default_url, self._routes)
        if not self._valid_url(target):
            raise NotifyError("No valid Discord webhook URL is configured for this notification.")
        parts = urllib.parse.urlsplit(target)
        host = f"{parts.scheme}://{parts.netloc}"
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        client = self.ctx.http(host, timeout_s=self._timeout_s, verify_tls=self._verify_tls, retries=0)
        try:
            client.post(path, discord_payload(notice, base_url=self._base_url))
        except HttpError as e:
            if e.status == 429:
                raise NotifyError("Discord rate limit hit (HTTP 429). Kosha will retry shortly.", status=429) from None
            raise NotifyError(f"Discord refused webhook message (HTTP {e.status}): {e}", status=e.status) from None
