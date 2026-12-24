# SPDX-License-Identifier: AGPL-3.0-or-later
"""Public, unauthenticated legal pages (/privacy and /terms) for Google Auth Platform branding."""
from __future__ import annotations

from starlette.responses import HTMLResponse

_BASE_CSS = """
  :root {
    --bg-canvas: #E2E4E6;
    --bg-surface: #F2F3F4;
    --bg-subtle: #EAEBED;
    --border-hairline: #C8CCD1;
    --border-strong: #AEB4BC;
    --ink-primary: #1E2125;
    --ink-secondary: #4B515A;
    --ink-muted: #555B64;
    --accent: #2E5782;
    --accent-soft: #E2E7EE;
    --accent-line: #A5B5C9;
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0;
    padding: 0;
    background: var(--bg-canvas);
    color: var(--ink-primary);
    font-family: "IBM Plex Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    font-size: 14px;
    line-height: 1.6;
  }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }
  code {
    font-family: "IBM Plex Mono", ui-monospace, SFMono-Regular, Consolas, monospace;
    font-size: 12.5px;
    background: var(--bg-subtle);
    border: 1px solid var(--border-hairline);
    padding: 1px 5px;
  }
  .wrap {
    max-width: 780px;
    margin: 28px auto 48px;
    padding: 0 16px;
  }
  .sheet {
    background: var(--bg-surface);
    border: 1px solid var(--border-strong);
    border-top: 3px solid var(--accent);
  }
  .sheet-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 16px 24px;
    background: var(--bg-subtle);
    border-bottom: 1px solid var(--border-hairline);
    flex-wrap: wrap;
  }
  .brand {
    display: inline-flex;
    align-items: center;
    gap: 10px;
  }
  .brand img { height: 28px; width: auto; display: block; }
  .meta {
    font-family: "IBM Plex Mono", ui-monospace, monospace;
    font-size: 12px;
    color: var(--ink-muted);
  }
  .sheet-body { padding: 22px 24px 26px; }
  h1 {
    margin: 0 0 6px;
    font-size: 20px;
    font-weight: 600;
    color: var(--ink-primary);
  }
  .subtitle {
    margin: 0 0 18px;
    color: var(--ink-secondary);
    font-size: 13.5px;
  }
  h2 {
    margin: 20px 0 8px;
    padding-bottom: 4px;
    font-size: 13.5px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--accent);
    border-bottom: 1px solid var(--border-hairline);
  }
  p { margin: 0 0 10px; }
  ul { margin: 0 0 12px; padding-left: 20px; }
  li { margin-bottom: 5px; }
  .callout {
    background: var(--accent-soft);
    border: 1px solid var(--accent-line);
    border-left: 3px solid var(--accent);
    padding: 10px 14px;
    margin: 14px 0;
    font-size: 13.5px;
  }
  .sheet-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 24px;
    background: var(--bg-subtle);
    border-top: 1px solid var(--border-hairline);
    font-size: 12.5px;
    color: var(--ink-muted);
    flex-wrap: wrap;
  }
  .foot-links { display: inline-flex; gap: 14px; }
"""


def _render_page(title: str, doc_code: str, body_html: str) -> HTMLResponse:
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — VEGAKosha</title>
<link rel="icon" href="/static/brand/favicon.ico?v=20261206h" sizes="any">
<link rel="icon" href="/static/brand/favicon.svg?v=20261206h" type="image/svg+xml">
<link rel="stylesheet" href="/static/vendor/fonts/ibm-plex.css">
<style>{_BASE_CSS}</style>
</head>
<body>
  <main class="wrap">
    <article class="sheet">
      <header class="sheet-head">
        <a class="brand" href="/">
          <img src="/static/brand/kosha-logo-primary.svg?v=20261206h" alt="VEGAKosha">
        </a>
        <span class="meta">{doc_code} · pdm.teamvega.space</span>
      </header>
      <div class="sheet-body">
        {body_html}
      </div>
      <footer class="sheet-foot">
        <span>VEGAKosha · Team VEGA, IIT Kharagpur</span>
        <nav class="foot-links" aria-label="Legal and navigation">
          <a href="/">Sign in</a>
          <a href="/privacy">Privacy Policy</a>
          <a href="/terms">Terms of Service</a>
        </nav>
      </footer>
    </article>
  </main>
</body>
</html>
"""
    return HTMLResponse(content=html, status_code=200)


async def privacy(request):
    body = """
      <h1>Privacy Policy</h1>
      <p class="subtitle">Effective date: December 24, 2026 · Application: <strong>VEGAKosha</strong> (Team VEGA, IIT Kharagpur)</p>

      <h2>1. Overview</h2>
      <p><strong>VEGAKosha</strong> is an internal Product Lifecycle Management (PLM) and Product Data Management (PDM) platform operated by <strong>Team VEGA, IIT Kharagpur</strong> at <code>https://pdm.teamvega.space</code> for managing engineering CAD/ECAD files, bills of materials, revisions, and design reviews.</p>
      <p>On the Google Auth Platform, the backup integration project is registered as <code>VEGAKosha Backup</code> (used by <code>rclone</code> for encrypted cloud backups), while the user-facing application name is <strong>VEGAKosha</strong>.</p>

      <h2>2. Data Accessed &amp; Purpose</h2>
      <ul>
        <li><strong>Encrypted Google Drive Backups (<code>rclone</code>)</strong>: When configured by an Administrator, VEGAKosha connects exclusively to the dedicated <code>VEGAKosha-PDM</code> Google Drive folder (isolated by folder scope) to store encrypted SQLite database backups, cold-tier archived CAD/ECAD blobs, and periodic release archives. VEGAKosha does not read, index, or modify unrelated personal Google Drive files.</li>
        <li><strong>Optional Google OAuth2 Sign-In</strong>: If a team member chooses to sign in with Google, VEGAKosha requests only basic identity profile scopes (<code>email</code> and <code>name</code>) to authenticate the user and match their Team VEGA account.</li>
        <li><strong>Engineering Workspace Activity</strong>: Files, revisions, check-out locks, BOMs, ECOs, deviations, and hash-chained audit logs created by authorized members are stored on the Team VEGA server to maintain engineering traceability.</li>
      </ul>

      <h2>3. No Selling or Third-Party Sharing</h2>
      <p>Team VEGA does <strong>not</strong> sell, rent, trade, or share user data or Google API data with third parties, advertisers, or external analytics brokers. Access is strictly limited to authorized Team VEGA members and system administrators.</p>

      <div class="callout">
        <strong>Google API Services User Data Policy (Limited Use):</strong> VEGAKosha's use and transfer to any other app of information received from Google APIs will adhere to the <a href="https://developers.google.com/terms/api-services-user-data-policy" target="_blank" rel="noopener">Google API Services User Data Policy</a>, including the Limited Use requirements.
      </div>

      <h2>4. Data Retention, Deletion &amp; Contact</h2>
      <p>Team members may request account deactivation, personal data deletion, or anonymization of profile details at any time. Engineering release audit records may retain minimal attribution where required for hardware safety and design traceability.</p>
      <p>For privacy inquiries, data deletion requests, or security concerns, contact Team VEGA at <a href="mailto:media.teamvega@gmail.com">media.teamvega@gmail.com</a>.</p>
    """
    return _render_page("Privacy Policy", "VK-LEGAL-PRIVACY", body)


async def terms(request):
    body = """
      <h1>Terms of Service</h1>
      <p class="subtitle">Effective date: December 24, 2026 · Application: <strong>VEGAKosha</strong> (Team VEGA, IIT Kharagpur)</p>

      <h2>1. Authorized Internal Use</h2>
      <p><strong>VEGAKosha</strong> (<code>https://pdm.teamvega.space</code>) is provided exclusively for authorized students, subsystem leads, faculty advisors, and approved collaborators of <strong>Team VEGA, IIT Kharagpur</strong> for engineering design, revision control, and project collaboration.</p>

      <h2>2. Account Responsibility</h2>
      <ul>
        <li>Users must keep login credentials and desktop sync tokens confidential and must not share individual accounts.</li>
        <li>Actions performed inside VEGAKosha (check-ins, approvals, releases, ECOs, deviations, and force-unlocks) are attributed to the signed-in user and permanently recorded in the tamper-evident audit chain.</li>
      </ul>

      <h2>3. Intellectual Property &amp; Confidentiality</h2>
      <p>All CAD models, ECAD schematics/PCBs, BOMs, test logs, and documentation hosted in VEGAKosha remain the internal engineering work product of Team VEGA, IIT Kharagpur unless explicitly designated otherwise. Unauthorized external redistribution of Restricted inputs or proprietary design packages is prohibited.</p>

      <h2>4. Acceptable Use &amp; System Integrity</h2>
      <ul>
        <li>Do not attempt to bypass access controls, lifecycle release gates, four-eyes approval rules, or audit logging.</li>
        <li>Do not upload malicious software, unlawful material, or bulk non-engineering personal media to the team vault or encrypted backup storage.</li>
        <li>Administrators may suspend accounts, revoke sessions, or rotate credentials if misuse or compromise is detected.</li>
      </ul>

      <h2>5. Service Availability &amp; Contact</h2>
      <p>VEGAKosha is operated on a best-effort student-team infrastructure with automated encrypted backups. For access issues, policy questions, or support, contact <a href="mailto:media.teamvega@gmail.com">media.teamvega@gmail.com</a>.</p>
    """
    return _render_page("Terms of Service", "VK-LEGAL-TERMS", body)
