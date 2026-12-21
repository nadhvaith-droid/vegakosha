# SPDX-License-Identifier: AGPL-3.0-or-later
"""Notices for Kosha's own events, queued through the outbox:

    change.submitted   -> the approvers named on the change order          (kind: approvals)
    revision.released  -> everyone who chose to hear about releases          (kind: releases, opt-in)

The listeners run in the background after the change is committed (see `Registry.listen`), and the
outbox never raises, so a notice can never block or undo the action behind it.
"""
from __future__ import annotations

import logging

from . import db, lifecycle
from . import notify_outbox as outbox
from .addins import registry

log = logging.getLogger("kosha.notify")


def on_change_submitted(event: dict) -> None:
    co = db.one("SELECT * FROM change_orders WHERE id = ?", (event.get("change_id"),))
    if not co or co["state"] != "submitted":
        return
    from .approval import with_delegates
    approvers = with_delegates([r["user_id"] for r in db.rows(
        "SELECT user_id FROM co_approvers WHERE co_id = ? AND decision = 'pending'", (co["id"],))])
    if not approvers:
        return
    names = lifecycle.user_names()
    files = db.scalar("SELECT COUNT(*) FROM co_items WHERE co_id = ?", (co["id"],))
    body = (f"{names.get(co['requested_by'], 'Someone')} asks you to approve {co['number']}: {co['title']}.\n"
            f"Priority: {co['priority']}. Files affected: {files}.")
    if co["reason"]:
        body += f"\nReason: {co['reason']}"
    outbox.enqueue(approvers, f"{co['number']} needs your approval: {co['title']}", body, f"#/change/{co['id']}",
                   "approvals", key=f"change.submitted:{co['id']}:{co['submitted_at']}", source=f"change:{co['id']}")


def on_revision_released(event: dict) -> None:
    who = event.get("user_id")
    people = [u for u in outbox.users_wanting("releases") if u != who]
    if not people:
        return
    name = lifecycle.user_names().get(who, "someone")
    pn = event.get("part_number") or ""
    title = f"Released: {pn or event.get('filename')} rev {event.get('revision')}"
    body = f"{event.get('filename')} revision {event.get('revision')} was released by {name}."
    outbox.enqueue(people, title, body, f"#/doc/{event.get('document_id')}", "releases", severity="success",
                   key=f"revision.released:{event.get('document_id')}:{event.get('revision')}",
                   source=f"document:{event.get('document_id')}")


def register() -> None:
    registry.listen("change.submitted", on_change_submitted)
    registry.listen("revision.released", on_revision_released)
