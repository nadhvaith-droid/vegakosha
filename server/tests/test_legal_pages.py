# SPDX-License-Identifier: AGPL-3.0-or-later
"""Public unauthenticated /privacy and /terms pages for Google Auth Platform branding."""
from __future__ import annotations

import urllib.request


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _get_unauthenticated(url: str) -> tuple[int, str, str]:
    opener = urllib.request.build_opener(_NoRedirect())
    with opener.open(url, timeout=10) as resp:
        return resp.status, resp.headers.get("Content-Type", ""), resp.read().decode("utf-8")


def test_public_privacy_and_terms_pages(kosha):
    status, ctype, body = _get_unauthenticated(f"{kosha.base}/privacy")
    assert status == 200
    assert "text/html" in ctype
    assert "VEGAKosha" in body
    assert "VEGAKosha Backup" in body
    assert "media.teamvega@gmail.com" in body
    assert "VEGAKosha-PDM" in body
    assert "Google API Services User Data Policy" in body
    assert "Limited Use" in body

    status, ctype, body = _get_unauthenticated(f"{kosha.base}/terms")
    assert status == 200
    assert "text/html" in ctype
    assert "VEGAKosha" in body
    assert "media.teamvega@gmail.com" in body
    assert "Terms of Service" in body
