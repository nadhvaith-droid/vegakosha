# SPDX-License-Identifier: Apache-2.0
"""Tests for Discord per-subsystem webhook routing, preview thumbnails, and direct links."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ADDIN_DIR = HERE.parent
ROOT = ADDIN_DIR.parents[1]
sys.path[:0] = [str(ADDIN_DIR), str(ROOT / "sdk" / "python")]

from kosha_discord.notifier import DiscordNotifier  # noqa: E402
from kosha_sdk import AddinContext  # noqa: E402
from kosha_sdk.notify import Notice, Recipient  # noqa: E402
from kosha_sdk.testing import check_manifest  # noqa: E402


class _Resp:
    status = 204
    text = ""


class _HttpCap:
    def __init__(self, base_url, sink):
        self.base = base_url
        self.sink = sink

    def post(self, path, payload, headers=None):
        self.sink.append((self.base + path, payload))
        return _Resp()


class _TestCtx(AddinContext):
    def __init__(self, settings, sink):
        super().__init__(addin_id="org.kosha.discord", settings=settings)
        self.sink = sink

    def http(self, base_url: str, **_kw):
        return _HttpCap(base_url, self.sink)


def test_discord_manifest_subsystem_routing_and_embeds():
    assert check_manifest(ADDIN_DIR) == []
    posted = []
    settings = {
        "webhook_url": "https://discord.com/api/webhooks/default/tok0",
        "subsystem_routes": json.dumps({
            "/Avionics": "https://discord.com/api/webhooks/avn/tok1",
            "/Suspension": "https://discord.com/api/webhooks/susp/tok2",
        }),
    }
    notifier = DiscordNotifier(_TestCtx(settings, posted))
    assert notifier.health().ok

    # /Avionics review pin notice -> #avionics-pdm webhook with thumbnail & direct links
    n_avn = Notice(
        title="Blocker pin in /Avionics: BMS_Master.kicad_pcb",
        body="Trace clearance below 0.2mm on U2 CAN transceiver",
        link="https://pdm.team.edu/#/doc/42",
        severity="error",
        recipients=(Recipient("Asha Menon"),),
    )
    notifier.send(n_avn)
    url1, pay1 = posted[0]
    assert url1 == "https://discord.com/api/webhooks/avn/tok1"
    emb = pay1["embeds"][0]
    assert emb["thumbnail"]["url"] == "https://pdm.team.edu/api/documents/42/preview"
    assert emb["url"] == "https://pdm.team.edu/#/doc/42"
    assert "Download CAD / STEP / Gerbers" in emb["fields"][0]["value"]

    # /Suspension release notice -> #mech-reviews webhook
    notifier.send(Notice(title="Released Rev B in /Suspension: SUS-100 Upright", severity="success", link="https://pdm.team.edu/#/doc/77"))
    assert posted[1][0] == "https://discord.com/api/webhooks/susp/tok2"

    # Unmatched folder -> fallback webhook
    notifier.send(Notice(title="General announcement", severity="info"))
    assert posted[2][0] == "https://discord.com/api/webhooks/default/tok0"
