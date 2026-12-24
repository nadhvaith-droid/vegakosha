# SPDX-License-Identifier: AGPL-3.0-or-later
"""ASGI application: API routes + the web client."""
from __future__ import annotations

import contextlib
import logging
import os
import secrets

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import addins, config, db, legal, notify_outbox, publish, security, sessions, web
from .apisafety import ApiMiddleware
from .headers import SecurityHeadersMiddleware
from .api import load_all as _load_api

_load_api()   # every module in kosha/api registers its routes

log = logging.getLogger("kosha")


class StartupError(RuntimeError):
    """Kosha can't start safely; the message says what to change."""


def bootstrap() -> None:
    config.ensure_dirs()
    db.init()
    if not db.scalar("SELECT COUNT(*) FROM users"):
        pw = os.environ.get("KOSHA_ADMIN_PASSWORD") or ""
        if pw:
            problem = security.password_problem(pw, "admin")
            if problem:
                raise StartupError(f"KOSHA_ADMIN_PASSWORD is not accepted: {problem} Set a stronger first admin "
                                   "password in kosha.env (or leave it empty to have one made up) and start Kosha "
                                   "again. Nothing was created yet.")
        else:
            pw = secrets.token_urlsafe(15)
        db.insert("users", {"username": "admin", "full_name": "VEGAKosha Administrator", "email": "", "role": "admin",
                            "password_hash": security.hash_password(pw), "ui_mode": "expert", "created_at": db.now()})
        if os.environ.get("KOSHA_ADMIN_PASSWORD"):
            log.warning("Created first user 'admin' with the password from KOSHA_ADMIN_PASSWORD. "
                        "Change it after signing in.")
        else:
            log.warning("Created first user 'admin' with password %r. Change it after signing in.", pw)
    try:
        sessions.purge()
    except Exception:   # housekeeping only
        log.exception("Could not tidy up old sessions")
    if not db.scalar("SELECT COUNT(*) FROM folders"):
        db.insert("folders", {"parent_id": None, "name": "Kosha", "created_at": db.now()})
    from . import practice
    practice.ensure()
    addins.registry.discover()
    try:
        from .vault import seal_existing
        seal_existing()         # secrets stored before they were kept encrypted
    except Exception:   # never stop the start for this; they are sealed next time
        log.exception("Could not seal stored secrets")


@contextlib.asynccontextmanager
async def lifespan(app):
    try:
        bootstrap()
    except StartupError as e:
        log.error("%s", e)
        raise
    if os.environ.get("KOSHA_DISABLE_WORKER") != "1":
        notify_outbox.start_worker()
        publish.start_worker()
        from .health import start_worker as start_health_checks   # file fingerprints, nightly check, alerts
        start_health_checks()
        from . import librarian
        librarian.start_worker()
    from .inputs import start_worker as start_text_reader   # inputs library: reads file text in the background
    start_text_reader()
    yield


class _RevalidatingStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        resp = await super().get_response(path, scope)
        if path.endswith((".js", ".css")):
            resp.headers["Cache-Control"] = "no-cache"
        return resp


async def index(request):
    return FileResponse(config.STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


async def health(request):
    """Server is up. Public; used by monitoring and by the start-up scripts."""
    return JSONResponse({"ok": True})


def create_app() -> Starlette:
    manuals_dir = config.STATIC_DIR.parent / "docs" / "manuals"
    routes = list(web.routes) + [
        Route("/api/health", health),
        Route("/privacy", legal.privacy),
        Route("/terms", legal.terms),
        Route("/", index),
        Mount("/static", app=_RevalidatingStaticFiles(directory=str(config.STATIC_DIR)), name="static"),
    ]
    if manuals_dir.is_dir():
        routes.append(Mount("/docs/manuals", app=StaticFiles(directory=str(manuals_dir)), name="manuals"))

    async def not_found(request, exc):
        if request.url.path.startswith("/api/"):
            return JSONResponse(web.error_body("Not found", "not_found", request), status_code=404)
        return FileResponse(config.STATIC_DIR / "index.html")

    async def not_allowed(request, exc):
        return JSONResponse(web.error_body(f"{request.method} is not possible here.", "method_not_allowed", request),
                            status_code=405)

    middleware = [Middleware(ApiMiddleware), Middleware(SecurityHeadersMiddleware),
                  Middleware(GZipMiddleware, minimum_size=1024)]
    return Starlette(routes=routes, lifespan=lifespan, middleware=middleware,
                     exception_handlers={404: not_found, 405: not_allowed})


app = create_app()
