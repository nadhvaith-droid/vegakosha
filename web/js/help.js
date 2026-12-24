// SPDX-License-Identifier: AGPL-3.0-or-later
// 4-Tab Engineering Reference Drawer (? / F1) + Language Selector.
// Zero raw colour literals, zero box-shadows, zero Unicode checkmarks or emojis.
import { S, h, mount, icon, get, dialog, toast, fail, can, ago } from './core.js';
import { t, setLanguage, currentLanguage } from './locale.js';
import { isBridgeConnected, syncNow } from './bridge.js?v=20261224b';

const MANUALS = [
  {
    code: 'VK-QS-001',
    title: 'Quick-Start & Legacy Migration Guide',
    desc: 'Day-1 fresh project setup and 5-stage legacy shared-drive / WhatsApp rescue playbook.',
    href: '/docs/manuals/VEGAKosha_QuickStart_and_Migration_Guide.pdf',
  },
  {
    code: 'VK-REF-001',
    title: 'Engineering Reference Manual',
    desc: 'Complete specification: 1:1 C:\\Kosha\\ mirror, lifecycle gates, WBS tracker, BOMs, ECOs, Deviations, and Admin.',
    href: '/docs/manuals/VEGAKosha_Engineering_Reference_Manual.pdf',
  },
  {
    code: 'VK-CARD-001',
    title: 'Workstation & Workshop Reference Cards',
    desc: '2 standalone printable A4 sheets: Engineer Desk Card and Shop Floor Machinist Verification Card.',
    href: '/docs/manuals/VEGAKosha_Desk_and_Shop_Cards.pdf',
  },
];

function quickWorkflowTab() {
  return h('div', { class: 'col', style: { gap: '12px' } },
    h('div', { class: 'help-sec-h' }, 'Daily CAD / KiCad Loop'),
    h('ol', { class: 'help-ol' },
      h('li', null, h('strong', null, 'Verify Sync: '), 'Confirm ', h('code', { class: 'mono' }, 'C:\\Kosha Connected'), ' in the Home Quick-Launch bar.'),
      h('li', null, h('strong', null, 'Create or Check Out: '), 'Click ', h('strong', null, '+ New Design'), ' (auto-PN + launches SolidWorks/KiCad) or press ', h('span', { class: 'kbd' }, 'Ctrl+O'), ' to check out and clear ', h('code', { class: 'mono' }, 'ReadOnly'), '.'),
      h('li', null, h('strong', null, 'Edit Natively: '), 'Save directly into ', h('code', { class: 'mono' }, 'C:\\Kosha\\'), ' with ', h('span', { class: 'kbd' }, 'Ctrl+S'), ' (never rename or move files in Windows Explorer).'),
      h('li', null, h('strong', null, 'Check In / Push: '), 'Press ', h('span', { class: 'kbd' }, 'Ctrl+I'), ' or click ', h('strong', null, 'Upload / Push'), ' for dependency-ordered upload. Disk file returns to ', h('code', { class: 'mono' }, 'ReadOnly'), '.'),
      h('li', null, h('strong', null, 'Review & Release: '), 'Advance via the Dotted Lifecycle Rail in the Inspector. Use ', h('span', { class: 'kbd' }, 'Ctrl+R'), ' to revise Released parts.')),
    h('div', { class: 'help-sec-h' }, 'Lifecycle State Summary'),
    h('table', { class: 'tbl' },
      h('thead', null, h('tr', null, ['State', 'Disk Lock', 'Transition Rule'].map(x => h('th', null, x)))),
      h('tbody', null, [
        ['In work', 'Writable when checked out', 'Active design; inline Data Card edits allowed.'],
        ['Prototyping', 'ReadOnly (synced)', 'Fast-Track pre-freeze iteration.'],
        ['In review', 'ReadOnly (locked)', 'Awaiting Subsystem Lead or Approver sign-off.'],
        ['Released', 'ReadOnly (frozen)', 'Locked for manufacturing; Revise opens next letter.'],
        ['Obsolete', 'ReadOnly (archived)', 'Do not manufacture; retained for audit history.'],
      ].map(([st, lk, rule]) => h('tr', null,
        h('td', { class: 'mono small', style: { fontWeight: 600 } }, st),
        h('td', { class: 'small muted' }, lk),
        h('td', { class: 'small' }, rule))))));
}

function shortcutsTab() {
  const rows = [
    ['Ctrl+K', 'Global', 'Open Command Palette (jump to part, file, ECO, screen)'],
    ['/', 'Global', 'Focus top global search bar'],
    ['F1', 'Global', 'Open this Engineering Reference Drawer'],
    ['Ctrl+O', 'Explorer', 'Check Out selected file(s) and clear ReadOnly on disk'],
    ['Ctrl+I', 'Explorer', 'Check In selected file(s) as next version'],
    ['Ctrl+R', 'Explorer', 'Revise Released file (keeps prior revision frozen)'],
    ['Ctrl+U', 'Explorer', 'Show Where Used (parent assemblies and BOMs)'],
    ['Space', 'Explorer', 'Open interactive 2D / 3D / ECAD Viewer'],
    ['F2', 'Explorer', 'Inline Rename (checked-out file or folder)'],
    ['Del', 'Explorer', 'Move selected file(s) to Recycle Bin (restorable)'],
    ['Backspace', 'Explorer', 'Navigate up one folder'],
    ['F5', 'Explorer', 'Refresh folder and local sync state'],
  ];
  return h('div', { class: 'col', style: { gap: '8px' } },
    h('table', { class: 'tbl' },
      h('thead', null, h('tr', null, ['Shortcut', 'Scope', 'Action'].map(x => h('th', null, x)))),
      h('tbody', null, rows.map(([k, sc, act]) => h('tr', null,
        h('td', null, h('span', { class: 'kbd' }, k)),
        h('td', { class: 'small muted' }, sc),
        h('td', { class: 'small' }, act))))));
}

function governanceTab() {
  return h('div', { class: 'col', style: { gap: '12px' } },
    h('div', { class: 'help-sec-h' }, 'Folder Release Modes'),
    h('div', { class: 'dc-spec' },
      h('div', { class: 'dc-lbl' }, 'Fast-Track'),
      h('div', { class: 'dc-val' }, 'Engineers can self-release prototypes directly with a brief note.'),
      h('div', { class: 'dc-lbl' }, 'Controlled'),
      h('div', { class: 'dc-val' }, 'Requires Subsystem Lead or Approver sign-off and Preflight Impact verification before Release.'),
      h('div', { class: 'dc-lbl' }, 'Four-Eyes Rule'),
      h('div', { class: 'dc-val' }, 'Requesters can never approve their own Deviation or Controlled Change Order.')),
    h('div', { class: 'help-sec-h' }, 'Role Capability Matrix'),
    h('table', { class: 'tbl' },
      h('thead', null, h('tr', null, ['Role', 'Key Permissions'].map(x => h('th', null, x)))),
      h('tbody', null, [
        ['Viewer / Machinist', 'Browse vault, 2D/3D/ECAD viewers, #/shop fabrication view, download released files & BOMs.'],
        ['Engineer', 'Check out/in, upload, + New Design, Fast-Track release, Revise, raise ECOs, Deviations, Pins & Sandboxes.'],
        ['Approver / Lead', 'Approve Controlled releases, ECOs & Deviations; advance Project Stages (with logged Override); subsystem Force-Unlock & Vault Hygiene.'],
        ['Administrator', 'Users, roles, numbering, feature toggles, backups, Cold GDrive tiering, Audit Log, and 2-admin Permanent Purge.'],
      ].map(([role, perm]) => h('tr', null,
        h('td', { class: 'small', style: { fontWeight: 600, whiteSpace: 'nowrap' } }, role),
        h('td', { class: 'small' }, perm))))));
}

function manualsDiagTab() {
  const diagHost = h('div', { class: 'dc-spec' });
  const renderDiag = (srvText, bkRow) => {
    const bridgeOn = isBridgeConnected();
    const rows = [
      [
        'Desktop Sync (127.0.0.1:47321)',
        h('span', { class: 'row', style: { gap: '6px', width: '100%' } },
          h('span', { style: { color: bridgeOn ? 'var(--ok)' : 'var(--muted)', fontWeight: 500 } }, bridgeOn ? 'Connected' : 'Offline'),
          h('span', { class: 'spacer' }),
          bridgeOn
            ? h('button', { type: 'button', class: 'btn sm ghost', onclick: () => syncNow().then(() => toast('Synced C:\\Kosha\\', 'ok')).catch(fail) }, 'Sync Now')
            : h('span', { class: 'small muted' }, 'Start VEGAKosha Desktop')),
      ],
      ['Server Health', h('span', { class: 'mono small' }, srvText)],
    ];
    if (bkRow) rows.push(bkRow);
    mount(diagHost, rows.flatMap(([k, v]) => [h('div', { class: 'dc-lbl' }, k), h('div', { class: 'dc-val' }, v)]));
  };

  renderDiag('Checking...', null);
  Promise.all([
    get('/api/health').catch(() => null),
    can('admin') ? get('/api/admin/diagnostics').catch(() => null) : Promise.resolve(null),
  ]).then(([hlth, diag]) => {
    const ver = diag?.versions?.kosha ? `Online · v${diag.versions.kosha}` : (hlth?.ok ? 'Online' : 'Unreachable');
    let bkRow = null;
    if (diag?.backup) {
      const bk = diag.backup;
      const ok = Boolean(bk.last?.ok && !bk.warning);
      const lbl = bk.last?.at ? `${ok ? 'Verified' : 'Attention'} · ${ago(bk.last.at)}` : 'Not recorded';
      bkRow = ['Encrypted Backup', h('span', { style: { color: ok ? 'var(--ok)' : 'var(--warn)', fontWeight: 500 } }, lbl)];
    }
    renderDiag(ver, bkRow);
  });

  return h('div', { class: 'col', style: { gap: '12px' } },
    h('div', { class: 'help-sec-h' }, 'Controlled PDF Manuals'),
    h('div', { class: 'help-manuals' }, MANUALS.map(m =>
      h('div', { class: 'help-manual-row' },
        h('div', { class: 'col', style: { gap: '2px', flex: 1, minWidth: 0 } },
          h('div', { class: 'row', style: { gap: '6px' } },
            h('span', { class: 'fs-type-tag' }, m.code),
            h('strong', { class: 'small' }, m.title)),
          h('span', { class: 'small muted' }, m.desc)),
        h('a', { class: 'btn sm', href: m.href, target: '_blank', rel: 'noopener' }, icon('download', 13), 'PDF')))),
    h('div', { class: 'help-sec-h' }, 'Live Workstation & Server Diagnostics'),
    diagHost);
}

export function helpDialog(_key) {
  let active = 'workflow';
  const tabsEl = h('div', { class: 'help-tabs', role: 'tablist', 'aria-label': 'Engineering Reference sections' });
  const bodyEl = h('div', { class: 'help-body' });

  const TABS = [
    ['workflow', 'Quick Workflow', quickWorkflowTab],
    ['shortcuts', 'Keyboard Shortcuts', shortcutsTab],
    ['governance', 'Governance & Roles', governanceTab],
    ['manuals', 'Manuals & Diagnostics', manualsDiagTab],
  ];

  const render = () => {
    mount(tabsEl, TABS.map(([id, label]) => h('button', {
      type: 'button',
      role: 'tab',
      'aria-selected': String(active === id),
      onclick: () => { active = id; render(); },
    }, label)));
    const entry = TABS.find(x => x[0] === active) || TABS[0];
    mount(bodyEl, entry[2]());
  };

  render();
  dialog({
    title: 'VEGAKosha Engineering Reference',
    wide: true,
    body: h('div', { class: 'help-drawer' }, tabsEl, bodyEl),
    actions: [{ label: 'Close', primary: true }],
  });
}

export function languageDialog() {
  const r = S.locales || { languages: [{ code: 'en', name: 'English', covered: 100 }], locale: { name: 'India' } };
  const chosen = currentLanguage();
  const opts = r.languages.map(l => {
    const input = h('input', { type: 'radio', name: 'language', value: l.code, checked: l.code === chosen || (chosen.slice(0, 2) === l.code) });
    input.addEventListener('change', async () => {
      if (!input.checked) return;
      try { await setLanguage(l.code); toast(t('language.saved', 'Language changed.'), 'ok'); setTimeout(() => location.reload(), 600); } catch (e) { fail(e); }
    });
    return h('label', { class: 'check' }, input, h('span', null, h('b', null, l.name),
      l.covered < 100 ? h('small', null, `${l.covered}% of the screen text is translated; the rest stays in English.`) : null));
  });
  dialog({ title: t('language.title', 'Language'), body: [
    h('div', { class: 'theme-opts', role: 'radiogroup', 'aria-label': 'Language' }, opts),
    h('p', { class: 'muted small', style: { margin: 0 } }, t('language.hint', '', { locale: r.locale.name }))],
  actions: [{ label: 'Done', primary: true }] });
}
