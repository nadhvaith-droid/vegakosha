# SPDX-License-Identifier: AGPL-3.0-or-later
"""One-Click Season Archive ZIP endpoint."""
from __future__ import annotations

from starlette.responses import Response

from .. import season_archive
from ..web import Req, api, as_bool
from .files import SAFE_HEADERS


@api("GET", "/api/archive/season")
def download_season_archive(req: Req):
    data, filename = season_archive.build_season_archive(
        season=req.q("season") or "",
        released_only=as_bool(req.q("released_only")),
    )
    hdrs = dict(SAFE_HEADERS)
    hdrs["Content-Disposition"] = f'attachment; filename="{filename}"'
    return Response(data, media_type="application/zip", headers=hdrs)
