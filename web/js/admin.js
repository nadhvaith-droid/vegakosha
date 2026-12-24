// SPDX-License-Identifier: AGPL-3.0-or-later
// Administration (users, rules, audit) and global search results.
import { S, h, mount, icon, get, post, put, patch, toast, fail, dialog, fmtDate, ago, tabs, stateChip, typeChip, userChip, thumb, can, upload, newPassword, confirmDlg, contextMenu } from './core.js';
import { addinsTab } from './addins.js';
import { backupsTab, securityTab } from './admin_ops.js';
import { packsTab } from './packs.js';
import { notifyAdminTab } from './notify.js';
import { THEMES, themeLabel, applyTheme, currentTheme } from './theme.js';
import { userDirectoryDialog } from './directory.js';
import { aiAdminTab, askLink } from './ai.js';
import { accessTab, reviewTab, userAccessDialog, accessChips, loadAccessMeta } from './access.js';
import { mountGrid, isoDate } from './grid.js';

const ADMIN_GROUPS = [
  ['TEAM & ACCESS', [
    ['users', 'Users & Invites', 'users'],
    ['access', 'Roles & Access', 'shieldLock'],
    ['security', 'Sign-in & Sessions', 'checkout'],
  ]],
  ['ENGINEERING', [
    ['rules', 'Numbering & Subsystems', 'list'],
    ['datacards', 'Data Cards', 'file'],
    ['packs', 'Standard Packs', 'grid'],
    ['features', 'Feature Toggles', 'settings'],
  ]],
  ['GOVERNANCE & AUTOMATION', [
    ['approvals', 'Approval Routes', 'review'],
    ['hygiene', 'Vault Hygiene', 'check'],
    ['cad', 'CAD Publish', 'cube'],
    ['notify', 'Notifications', 'bell'],
    ['webhooks', 'Webhooks', 'link'],
    ['ai', 'AI Assistant', 'sparkle'],
  ]],
  ['SYSTEM', [
    ['backups', 'Backups & Storage', 'download'],
    ['addins', 'Add-ins', 'external'],
    ['audit', 'Audit Log', 'clock'],
  ]],
];

const APPROVER_GROUPS = [
  ['GOVERNANCE', [
    ['review', 'Access Review', 'shieldLock'],
    ['hygiene', 'Vault Hygiene', 'check'],
  ]],
  ['SYSTEM', [
    ['audit', 'Audit Log', 'clock'],
  ]],
];

export async function renderAdmin(container, _m, params, { setTitle }) {
  setTitle('Administration');
  let tab = params.tab || (S.user.role === 'admin' ? 'users' : 'audit');
  const cleanups = [];
  const draw = async () => {
    while (cleanups.length) { try { cleanups.pop()(); } catch (e) { /* ignore */ } }
    const groups = S.user.role === 'admin' ? ADMIN_GROUPS : APPROVER_GROUPS;
    const allItems = groups.flatMap(([, list]) => list);
    const activeItem = allItems.find(([k]) => k === tab) || allItems[0];
    tab = activeItem[0];
    const isFlush = tab === 'audit';
    const nav = h('aside', { class: 'admin-nav', 'aria-label': 'Administration categories' },
      groups.map(([gLabel, list]) => h('div', { class: 'admin-nav-group' },
        h('div', { class: 'admin-nav-h' }, gLabel),
        list.map(([k, label, ic]) => h('button', {
          type: 'button',
          class: `admin-nav-btn ${tab === k ? 'active' : ''}`,
          'aria-current': tab === k ? 'page' : null,
          onclick: () => { tab = k; draw(); },
        }, icon(ic, 15), h('span', null, label))))));
    const head = h('div', { class: 'admin-content-head' },
      icon(activeItem[2], 16),
      h('h2', null, activeItem[1]));
    const body = h('div', { class: `admin-body ${isFlush ? 'flush' : ''}` });
    const content = h('section', { class: 'admin-content' }, head, body);
    mount(container, h('div', { class: 'admin-shell' }, nav, content));
    if (tab === 'users') await users(body, draw);
    if (tab === 'access') await accessTab(body);
    if (tab === 'features') await featuresTab(body);
    if (tab === 'review') await reviewTab(body);
    if (tab === 'rules') await rules(body);
    if (tab === 'hygiene') await hygieneTab(body);
    if (tab === 'datacards') await dataCardsAdminTab(body);
    if (tab === 'approvals') await import('./ecr.js').then(m => m.routesSection(body));
    if (tab === 'cad') await cad(body);
    if (tab === 'addins') await addinsTab(body);
    if (tab === 'webhooks') await import('./programs.js').then(m => m.webhooksSection(body));
    if (tab === 'security') await securityTab(body);
    if (tab === 'backups') await backupsTab(body);
    if (tab === 'packs') await packsTab(body);
    if (tab === 'notify') await notifyAdminTab(body);
    if (tab === 'ai') await aiAdminTab(body);
    if (tab === 'audit') {
      const stop = await audit(body);
      if (stop) cleanups.push(stop);
    }
  };
  await draw();
  return () => { while (cleanups.length) { try { cleanups.pop()(); } catch (e) { /* ignore */ } } };
}

async function users(body, draw) {
  const [r, settings, am, loc] = await Promise.all([get('/api/users'), get('/api/settings'), loadAccessMeta(), get('/api/locale')]);
  const localeSel = h('select', { class: 'input', id: 'st-locale', style: { width: 'auto', minHeight: '32px' } },
    loc.locales.map(x => h('option', { value: x.code, selected: loc.locale.code === x.code }, x.name)));
  localeSel.addEventListener('change', async () => {
    try {
      await put('/api/locale', { locale: localeSel.value });
      toast('Saved. Dates, numbers and money follow it the next time people open Kosha.', 'ok');
    } catch (e) { fail(e); }
  });
  const mainRoles = am.roles.filter(x => x.main);
  const themeSel = h('select', { class: 'input', id: 'st-theme', style: { width: 'auto', minHeight: '32px' } },
    THEMES.map(([k, label]) => h('option', { value: k, selected: settings.default_theme === k }, label)));
  themeSel.addEventListener('change', async () => {
    try {
      await put('/api/settings', { default_theme: themeSel.value });
      S.defaultTheme = themeSel.value; applyTheme(currentTheme());
      toast(`Saved. Everyone who has not chosen a theme sees ${themeLabel(themeSel.value)} the next time they open Kosha.`, 'ok');
    } catch (e) { fail(e); }
  });
  const roleSel = (u) => {
    const s = h('select', { class: 'input', style: { minHeight: '30px', width: 'auto' }, 'aria-label': `Role of ${u.full_name}` },
      mainRoles.map(x => h('option', { value: x.id, selected: u.role === x.id, title: x.help }, x.name)));
    s.addEventListener('change', async () => { try { await patch(`/api/users/${u.id}`, { role: s.value }); toast('Role changed', 'ok'); } catch (e) { fail(e); } });
    return s;
  };
  mount(body,
    h('div', { class: 'row wrap', style: { marginBottom: '12px', gap: '12px' } },
      h('label', { class: 'row', style: { gap: '6px' } }, h('span', { class: 'small', style: { fontWeight: 600 } }, 'Default theme'), themeSel),
      h('label', { class: 'row', style: { gap: '6px' } }, h('span', { class: 'small', style: { fontWeight: 600 } }, 'Locale'), localeSel),
      h('span', { class: 'spacer' }),
      h('button', { class: 'btn primary sm', onclick: () => addUser(draw) }, icon('plus', 14), 'Add user')),
    h('table', { class: 'tbl' }, h('thead', null, h('tr', null, ['Name', 'User name', 'Role', 'Access', 'Theme', 'Status', ''].map(t => h('th', null, t)))),
      h('tbody', null, r.users.map(u => {
        const moreBtn = h('button', {
          class: 'btn sm',
          type: 'button',
          title: `More actions for ${u.full_name}`,
          onclick: e => {
            const rect = e.currentTarget.getBoundingClientRect();
            const items = [
              ...(u.kind === 'service' ? [{ label: 'API keys', icon: 'link', run: () => import('./programs.js').then(m => m.apiKeysDialog(u)).catch(fail) }] : []),
              { label: u.downloads_paused_at ? 'Security (downloads paused)' : 'Security', icon: 'shieldLock', run: () => import('./twostep.js').then(m => m.userSecurityDialog(u, draw)).catch(fail) },
              { label: 'Reset password', icon: 'checkout', run: () => resetPw(u) },
              { label: 'Sign out everywhere', icon: 'logout', run: () => signOutEverywhere(u) },
              { label: 'Directory link', icon: 'users', run: () => userDirectoryDialog(u) },
              ...(u.id !== S.user.id ? ['-', { label: u.active ? 'Disable account' : 'Enable account', icon: u.active ? 'warn' : 'check', run: async () => { try { await patch(`/api/users/${u.id}`, { active: !u.active }); draw(); } catch (err) { fail(err); } } }] : []),
            ];
            contextMenu(rect.right - 200, rect.bottom + 4, items);
          },
        }, '⋯ Actions');
        return h('tr', null,
          h('td', null, u.full_name),
          h('td', { class: 'mono' }, u.username),
          h('td', null, roleSel(u)),
          h('td', null, h('div', { class: 'row', style: { flexWrap: 'wrap', gap: '4px' } }, accessChips(u))),
          h('td', { class: u.ui_theme ? '' : 'muted small' }, u.ui_theme ? themeLabel(u.ui_theme) : 'Default'),
          h('td', null, h('span', { class: `chip ${u.active ? 'st-released' : 'st-obsolete'}` }, u.active ? 'Active' : 'Disabled')),
          h('td', { class: 'nowrap' }, h('div', { class: 'row', style: { gap: '4px', justifyContent: 'flex-end' } },
            h('button', { class: 'btn sm', title: 'Extra roles, vendor projects, view only and end date', onclick: () => userAccessDialog(u, draw).catch(fail) }, 'Access'),
            moreBtn)));
      }))));
}

function addUser(draw) {
  const preset = h('select', { class: 'input', id: 'nu-preset' }, [
    ['', 'Custom'],
    ['freshman', 'Freshman (Engineer)'],
    ['subsystem_lead', 'Subsystem Lead'],
    ['chief_engineer', 'Chief Engineer (Approver)'],
    ['machinist', 'Machinist / Shop Read-Only'],
  ].map(([x, l]) => h('option', { value: x }, l)));
  const f = { username: h('input', { class: 'input', id: 'nu-u' }), full_name: h('input', { class: 'input', id: 'nu-n' }), email: h('input', { class: 'input', id: 'nu-e', type: 'email' }),
    password: h('input', { class: 'input', id: 'nu-p', type: 'text', value: newPassword() }),
    role: h('select', { class: 'input', id: 'nu-r' }, [['engineer', 'Engineer'], ['checker', 'Checker'], ['approver', 'Approver'], ['viewer', 'Viewer'], ['admin', 'Administrator']].map(([x, l]) => h('option', { value: x }, l))),
    kind: h('select', { class: 'input', id: 'nu-k' }, [['person', 'Person'], ['vendor', 'Vendor or outside designer'], ['service', 'Service account (programs)']].map(([x, l]) => h('option', { value: x }, l))),
    preset };
  preset.addEventListener('change', () => {
    const map = { freshman: 'engineer', subsystem_lead: 'engineer', chief_engineer: 'approver', machinist: 'viewer' };
    if (map[preset.value]) f.role.value = map[preset.value];
  });
  const L = { username: 'User name', full_name: 'Full name', email: 'Email', password: 'Initial password', role: 'Role', kind: 'Kind of account', preset: 'Preset' };
  dialog({ title: 'Add user', body: h('div', { class: 'form-grid' }, Object.entries(f).map(([k, el]) => h('div', { class: 'field' }, h('label', { for: el.id }, L[k]), el))),
    actions: [{ label: 'Cancel' }, { label: 'Add user', primary: true, onClick: async () => {
      const body = Object.fromEntries(Object.entries(f).map(([k, el]) => [k, el.value.trim()]));
      const added = (await post('/api/users', body)).user;
      toast(`User added. Tell them their password: ${body.password}`, 'ok'); draw();
      if (body.kind === 'vendor') userAccessDialog(added, draw).catch(fail);    // a vendor needs its projects and end date
    } }] });
}

function resetPw(u) {
  const p = h('input', { class: 'input', id: 'rp', value: newPassword() });
  dialog({ title: `Reset password for ${u.full_name}`, body: h('div', { class: 'field' }, h('label', { for: 'rp' }, 'New password'), p,
    h('span', { class: 'hint' }, 'At least 10 characters. Resetting the password also signs this user out everywhere.')),
  actions: [{ label: 'Cancel' }, { label: 'Reset', primary: true, onClick: async () => { await patch(`/api/users/${u.id}`, { password: p.value }); toast(`Password reset. Tell ${u.full_name} the new password.`, 'ok'); } }] });
}

async function signOutEverywhere(u) {
  if (!await confirmDlg(`Sign ${u.full_name} out everywhere?`, `This ends every session of ${u.full_name} in browsers and CAD add-ins. Unsaved work in VEGAKosha forms is lost; files and check-outs are safe. They can sign in again at once.`, 'Sign out everywhere')) return;
  try {
    const r = await post(`/api/users/${u.id}/sign-out-everywhere`);
    toast(`${r.sessions_ended} session${r.sessions_ended === 1 ? '' : 's'} ended.`, 'ok');
  } catch (e) { fail(e); }
}

async function rules(body) {
  const [s, cap, subRes] = await Promise.all([
    get('/api/settings'),
    get('/api/numbering/capacity'),
    get('/api/numbering/subsystems').catch(() => ({ subsystems: [] })),
  ]);
  const subsystems = subRes.subsystems || [];
  const full = cap.series.filter(c => c.percent >= 50).slice(0, 20);
  const rx = h('input', { class: 'input mono', id: 'st-rx', value: s.part_number_regex });
  const skip = h('input', { class: 'input mono', id: 'st-skip', value: s.revision_skip_letters });
  const first = h('input', { class: 'input mono', id: 'st-first', value: s.first_revision, style: { maxWidth: '120px' } });
  const eco = h('input', { type: 'checkbox', checked: !!s.require_eco_for_release });
  const scheme = h('select', { class: 'input', id: 'st-scheme', style: { maxWidth: '260px' } },
    [['letters', 'Letters: A, B, C …'], ['numeric', 'Numbers: R0, R1, R2 …']].map(([v, l]) => h('option', { value: v, selected: s.revision_scheme === v }, l)));
  const fourEyes = h('input', { class: 'input mono', id: 'st-4eyes', value: (s.four_eyes_categories || []).join(', '), placeholder: 'Every category' });
  const selfOk = h('input', { type: 'checkbox', checked: !!s.allow_self_approval_with_reason });
  const obsEco = h('input', { type: 'checkbox', checked: !!s.obsolete_needs_change_order });
  const sample = h('input', { class: 'input', id: 'st-sample', value: 'PN-100-020 Main Bracket.SLDPRT' });
  const out = h('div', { class: 'small' });
  const test = () => {
    try {
      const m = sample.value.replace(/\.[^.]+$/, '').trim().match(new RegExp(rx.value, 'i'));
      out.textContent = m ? `Part number: ${(m[1] || '').toUpperCase()}   Description: ${m[2] || '(none)'}` : 'No part number found in this name.';
    } catch (e) { out.textContent = `Pattern error: ${e.message}`; }
  };
  rx.addEventListener('input', test); sample.addEventListener('input', test); test();
  mount(body, h('div', { class: 'col', style: { gap: '16px', maxWidth: '820px' } },
    h('div', { class: 'field' }, h('label', { for: 'st-rx' }, 'Part number pattern in file names'), rx,
      h('span', { class: 'hint' }, 'Regular expression. Group 1 is the part number, group 2 the description. Title-block attributes in DXF and SolidWorks properties take priority.')),
    h('div', { class: 'field' }, h('label', { for: 'st-sample' }, 'Try a file name'), sample, out),
    h('div', { class: 'form-grid' },
      h('div', { class: 'field' }, h('label', { for: 'st-first' }, 'First revision'), first),
      h('div', { class: 'field' }, h('label', { for: 'st-skip' }, 'Letters never used for revisions'), skip, h('span', { class: 'hint' }, 'ASME Y14.35 skips I, O, Q, S, X, Z'))),
    h('div', { class: 'field' }, h('label', { for: 'st-scheme' }, 'Revision scheme'), scheme,
      h('span', { class: 'hint' }, 'Chosen once, before go-live; VEGAKosha refuses a change after the first release. Legacy revisions (Rev 3, R-2) keep their own sequence.')),
    h('label', { class: 'check' }, eco, 'Files can only be released through an approved change order'),
    h('label', { class: 'check' }, obsEco, 'Spares only and obsolete are decided through a change order'),
    h('div', { class: 'field' }, h('label', { for: 'st-4eyes' }, 'Four-eyes rule (someone else approves) for these categories'), fourEyes,
      h('span', { class: 'hint' }, 'Empty means every part. A small company can list only rotating and pressure parts, for example ROT, PRV.')),
    h('label', { class: 'check' }, selfOk, 'Allow approving one\'s own work with a written reason (kept in the audit log)'),
    h('div', { class: 'field' }, h('label', null, 'How full the number series are'),
      full.length ? h('table', { class: 'tbl' }, h('tbody', null, full.map(c => h('tr', null,
        h('td', { class: 'mono' }, c.series), h('td', null, `${c.used.toLocaleString()} of ${c.of.toLocaleString()} used`),
        h('td', null, c.warning ? h('span', { class: 'chip out' }, icon('warn', 12), `${c.percent}%: plan a new series`) : `${c.percent}%`)))))
        : h('span', { class: 'hint' }, `All ${cap.series.length} series are less than half used. VEGAKosha warns the admins when one reaches 80%.`)),
    h('div', null, h('button', { class: 'btn primary', onclick: async () => {
      try {
        await put('/api/settings', { part_number_regex: rx.value, revision_skip_letters: skip.value, first_revision: first.value, require_eco_for_release: eco.checked,
          revision_scheme: scheme.value, four_eyes_categories: fourEyes.value, allow_self_approval_with_reason: selfOk.checked, obsolete_needs_change_order: obsEco.checked });
        toast('Saved', 'ok');
      } catch (e) { fail(e); }
    } }, 'Save')),
    h('div', { class: 'field', style: { marginTop: '14px' } },
      h('label', null, 'Subsystem Auto-Numbering Prefixes & Canonical Nouns'),
      h('span', { class: 'hint' }, 'Maps each top-level subsystem folder to its default PN prefix, series block, and IntelliSense canonical nouns.'),
      subsystems.length ? h('table', { class: 'tbl' },
        h('thead', null, h('tr', null, ['Subsystem', 'Prefix', 'Series', 'Canonical Nouns (comma-separated)', ''].map(x => h('th', null, x)))),
        h('tbody', null, subsystems.map(sub => {
          const pIn = h('input', { class: 'input mono', value: sub.prefix, style: { width: '90px' } });
          const sIn = h('input', { class: 'input mono', value: sub.default_series || '100', style: { width: '80px' } });
          const nIn = h('input', { class: 'input', value: (sub.nouns || []).join(', '), placeholder: 'Upright, Bellcrank, Bracket' });
          return h('tr', null,
            h('td', null, h('b', null, sub.project_folder ? `${sub.project_folder} / ${sub.subsystem_name}` : sub.subsystem_name)),
            h('td', null, pIn),
            h('td', null, sIn),
            h('td', null, nIn),
            h('td', null, h('button', {
              class: 'btn sm',
              onclick: async () => {
                try {
                  await put(`/api/numbering/subsystems/${sub.folder_id}`, {
                    prefix: pIn.value.trim(),
                    default_series: sIn.value.trim() || '100',
                    nouns: nIn.value.split(',').map(x => x.trim()).filter(Boolean),
                  });
                  toast(`Saved ${sub.subsystem_name} numbering`, 'ok');
                } catch (e) { fail(e); }
              },
            }, 'Save')));
        }))) : h('span', { class: 'hint' }, 'No subsystem folders yet.'))));
}

async function hygieneTab(body) {
  let statusFilter = 'pending';
  const load = async () => {
    let data;
    try {
      data = await get(`/api/librarian/suggestions?status=${encodeURIComponent(statusFilter)}`);
    } catch (e) {
      mount(body, h('p', { class: 'muted small' }, e.message || 'Vault Hygiene is restricted to Admins and Subsystem Leads.'));
      return;
    }
    const list = data.suggestions || [];
    mount(body, h('div', { class: 'col', style: { gap: '12px' } },
      h('div', { class: 'row wrap', style: { gap: '8px' } },
        h('div', null,
          h('h3', { style: { margin: 0 } }, 'Librarian Proposals')),
        h('span', { class: 'spacer' }),
        h('select', {
          class: 'input',
          style: { width: 'auto' },
          onchange: e => { statusFilter = e.target.value; load(); },
        }, ['pending', 'applied', 'dismissed', 'all'].map(st => h('option', { value: st, selected: statusFilter === st }, st[0].toUpperCase() + st.slice(1)))),
        h('button', {
          class: 'btn sm',
          onclick: async () => {
            try {
              const flds = (await get('/api/folders')).folders || [];
              const sel = h('select', { class: 'input' },
                flds.filter(f => f.parent_id !== null).map(f => h('option', { value: String(f.id) }, f.name)));
              const out = h('div', { class: 'col', style: { gap: '6px', marginTop: '8px' } });
              const run = async () => {
                if (!sel.value) return;
                const r = await get(`/api/files/root-assemblies?folder_id=${encodeURIComponent(sel.value)}`);
                const cands = r.candidates || [];
                mount(out, cands.length ? h('table', { class: 'tbl' },
                  h('thead', null, h('tr', null, ['Assembly', 'Children', 'Descendants', 'Parents', 'Role'].map(x => h('th', null, x)))),
                  h('tbody', null, cands.map(c => h('tr', null,
                    h('td', null, h('a', { href: `#/doc/${c.document_id}` }, c.filename)),
                    h('td', { class: 'num mono' }, c.direct_children),
                    h('td', { class: 'num mono' }, c.total_descendants),
                    h('td', { class: 'num mono' }, c.parent_count),
                    h('td', null, h('span', { class: `chip st-${c.is_root ? 'released' : 'in_work'}` }, c.is_root ? 'Root candidate' : 'Sub-assembly'))))))
                  : h('div', { class: 'small muted' }, 'No .sldasm, .kicad_pro, or .kicad_pcb files found in this folder.'));
              };
              dialog({
                title: 'Candidate Master Assembly Finder',
                wide: true,
                body: h('div', { class: 'col', style: { gap: '8px' } },
                  h('p', { class: 'small muted', style: { margin: 0 } }, 'Ranks assemblies with zero parents and the most referenced descendants inside a triage folder.'),
                  h('div', { class: 'row', style: { gap: '8px' } }, sel, h('button', { class: 'btn sm primary', type: 'button', onclick: run }, 'Find')),
                  out),
                actions: [{ label: 'Close' }],
              });
              if (sel.value) run();
            } catch (e) { fail(e); }
          },
        }, icon('bom', 14), 'Find Root Assemblies'),
        h('button', {
          class: 'btn primary sm',
          onclick: async () => {
            try {
              const r = await post('/api/librarian/scan', {});
              toast(`Scan complete: ${r.created} new suggestion(s) across ${r.scanned_documents} file(s).`, 'ok');
              load();
            } catch (e) { fail(e); }
          },
        }, icon('refresh', 14), 'Run Vault Scan Now')),
      list.length ? h('table', { class: 'tbl' },
        h('thead', null, h('tr', null, ['Rule', 'Subsystem', 'Before -> After', 'Detail', 'Action'].map(x => h('th', null, x)))),
        h('tbody', null, list.map(s => h('tr', null,
          h('td', { class: 'mono small nowrap' }, s.rule),
          h('td', { class: 'small' }, s.subsystem_name || 'Vault'),
          h('td', { class: 'small' },
            h('div', { class: 'mono' }, s.before_text || ''),
            s.after_text ? h('div', { class: 'mono muted' }, `-> ${s.after_text}`) : null),
          h('td', { class: 'small' }, h('b', null, s.title), h('div', { class: 'muted' }, s.detail)),
          h('td', { class: 'nowrap' }, s.status === 'pending' ? h('div', { class: 'row', style: { gap: '6px' } },
            h('button', {
              class: 'btn primary sm',
              onclick: async () => {
                try {
                  await post(`/api/librarian/suggestions/${s.id}/apply`, {});
                  toast('Suggestion applied and audited.', 'ok');
                  load();
                } catch (e) { fail(e); }
              },
            }, 'Approve & Apply'),
            h('button', {
              class: 'btn ghost sm',
              onclick: async () => {
                try {
                  await post(`/api/librarian/suggestions/${s.id}/dismiss`, {});
                  toast('Suggestion dismissed.', 'ok');
                  load();
                } catch (e) { fail(e); }
              },
            }, 'Dismiss')) : h('span', { class: 'small muted' }, s.status))))))
        : h('p', { class: 'muted small' }, `No ${statusFilter} suggestions.`)));
  };
  await load();
}

async function cad(body) {
  mount(body, h('div', { class: 'col', style: { gap: '14px', maxWidth: '820px' } },
    h('h2', null, 'Previews and signatures'),
    h('p', { class: 'muted' }, 'Regenerate previews for files that were added before.'),
    h('div', null, h('button', { class: 'btn', onclick: async () => { try { await post('/api/documents/reprocess-all'); toast('Regenerating previews in the background', 'ok'); } catch (e) { fail(e); } } }, icon('refresh', 16), 'Regenerate previews')),
    h('h2', null, 'SolidWorks'),
    h('p', { class: 'muted', style: { margin: 0, lineHeight: 1.5 } }, 'Install VEGAKosha add-in on each SolidWorks 2021 PC (see addins/solidworks/README.md). It checks files in with their custom properties, a 3D model for the viewer and the assembly structure for the BOM. Files added through the browser show the preview image SolidWorks embeds, when one is present.')));
}

async function dataCardsAdminTab(body) {
  const { schemas } = await get('/api/data-cards/schemas');
  const cards = schemas.map(sc => {
    const titleIn = h('input', { class: 'input', value: sc.title });
    const jsonIn = h('textarea', { class: 'input mono small', rows: 9, value: JSON.stringify(sc.schema, null, 2) });
    jsonIn.value = JSON.stringify(sc.schema, null, 2);
    return h('div', { class: 'panel', style: { padding: '14px', marginBottom: '12px' } },
      h('div', { class: 'row wrap', style: { gap: '8px', marginBottom: '8px' } },
        h('span', { class: 'chip st-in_work' }, sc.doc_category.toUpperCase()),
        h('div', { style: { flex: 1, minWidth: '220px' } }, titleIn),
        h('button', {
          class: 'btn sm primary',
          onclick: async () => {
            try {
              const parsed = JSON.parse(jsonIn.value);
              await put(`/api/data-cards/schemas/${sc.doc_category}`, { title: titleIn.value.trim(), schema: parsed });
              toast(`Saved ${sc.doc_category} Data Card schema`, 'ok');
            } catch (e) { fail(e); }
          },
        }, 'Save schema')),
      jsonIn);
  });
  mount(body, h('div', { class: 'col', style: { maxWidth: '880px' } },
    h('p', { class: 'muted small' }, 'Define custom JSON-schema properties and required fields rendered in Explorer Properties / Data Card for MCAD, Drawing, PCB, and Spec documents.'),
    cards));
}

const AUDIT_LABELS = {
  publish_succeeded: 'Published fabrication packet',
  publish_queued: 'Queued publish job',
  publish_failed: 'Publish job failed',
  oem_add: 'Added OEM cross-reference',
  bom_edit: 'Edited BOM',
  deliverable_update: 'Updated deliverable',
  deliverable_create: 'Created deliverable',
  test_campaign_create: 'Logged test campaign',
  test_campaign_update: 'Updated test campaign',
  state_prototyping: 'Changed state to Prototyping',
  state_in_work: 'Changed state to In work',
  state_in_review: 'Submitted for review',
  state_released: 'Released revision',
  state_obsolete: 'Marked obsolete',
  state_spares_only: 'Marked spares only',
  checkin: 'Checked in new version',
  checkout: 'Checked out file',
  undo_checkout: 'Undid check-out',
  force_undo_checkout: 'Force-unlocked file',
  revise: 'Started new revision',
  rename: 'Renamed file',
  move: 'Moved file',
  delete: 'Moved to recycle bin',
  restore: 'Restored from recycle bin',
  input_create: 'Added reference input',
  input_update: 'Updated reference input',
  input_delete: 'Deleted reference input',
  project_create: 'Created project',
  project_link_item: 'Linked part to project',
  bom_create: 'Created Engineering BOM',
  bom_save: 'Saved BOM edits',
  bom_release: 'Released Engineering BOM',
  eco_create: 'Created change order',
  eco_submit: 'Submitted change order',
  eco_approve: 'Approved change order',
  eco_reject: 'Rejected change order',
  eco_implement: 'Implemented change order',
  deviation_create: 'Created deviation',
  deviation_submit: 'Submitted deviation',
  deviation_approve: 'Approved deviation',
  deviation_reject: 'Rejected deviation',
  pin_create: 'Added review pin',
  pin_resolve: 'Resolved review pin',
  sandbox_create: 'Created sandbox',
  sandbox_promote: 'Promoted sandbox to trunk',
  sandbox_archive: 'Archived sandbox',
  folder_create: 'Created folder',
  folder_copy_tree: 'Copied assembly tree',
  user_create: 'Created user account',
  user_update: 'Updated user account',
  login: 'Signed in',
  login_failed: 'Failed sign-in attempt',
};

function humanAction(action) {
  if (AUDIT_LABELS[action]) return AUDIT_LABELS[action];
  if (!action) return 'Event';
  return action.replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase());
}

async function audit(body) {
  const [r, docsRes, itemsRes, inputsRes] = await Promise.all([
    get('/api/audit?limit=300'),
    get('/api/documents?limit=500').catch(() => ({ documents: [] })),
    get('/api/items?limit=500').catch(() => ({ items: [] })),
    get('/api/inputs?limit=150').catch(() => ({ inputs: [] })),
  ]);
  const docMap = new Map((docsRes.documents || []).map(d => [d.id, d]));
  const itemMap = new Map((itemsRes.items || []).map(it => [it.id, it]));
  const inputMap = new Map((inputsRes.inputs || []).map(inp => [inp.id, inp]));
  const check = S.user.role === 'admin' ? (await import('./twostep.js')).chainCheck() : null;

  const filterInp = h('input', { class: 'input', type: 'search', placeholder: 'Filter audit log by user, action, or file...', 'aria-label': 'Filter audit log', style: { width: '280px', height: '28px', minHeight: '28px' } });
  const gridHost = h('div', { class: 'audit-grid-wrap' });

  const resolveEntityEl = e => {
    const id = e.entity_id;
    if (e.entity === 'document' && id) {
      const d = docMap.get(Number(id));
      const label = d ? (d.part_number && !d.filename.startsWith(d.part_number) ? `${d.part_number} ${d.filename}` : d.filename) : `File #${id}`;
      return h('a', { href: `#/doc/${id}`, style: { fontWeight: 500 } }, label);
    }
    if (e.entity === 'item' && id) {
      const it = itemMap.get(Number(id));
      return h('a', { href: `#/item/${id}`, class: 'mono' }, it ? `${it.part_number} ${it.description || ''}`.trim() : `Part #${id}`);
    }
    if (e.entity === 'input' && id) {
      const inp = inputMap.get(Number(id));
      return h('a', { href: `#/input/${id}` }, inp ? inp.title : `Input #${id}`);
    }
    if (e.entity === 'change_order' && id) return h('a', { href: `#/change/${id}`, class: 'mono' }, `ECO #${id}`);
    if (e.entity === 'deviation' && id) return h('a', { href: `#/deviation/${id}`, class: 'mono' }, `DEV #${id}`);
    if (e.entity === 'bom' && id) return h('a', { href: `#/bom/${id}`, class: 'mono' }, `BOM #${id}`);
    return h('span', { class: 'muted mono' }, `${e.entity || 'system'}${id ? ` #${id}` : ''}`);
  };

  const rows = (r.entries || []).map(e => {
    const d = e.entity === 'document' ? docMap.get(Number(e.entity_id)) : null;
    const label = humanAction(e.action);
    return { ...e, action_label: label, target_text: d ? d.filename : `${e.entity || ''} ${e.entity_id || ''}` };
  });

  mount(body,
    h('div', { class: 'audit-bar' },
      filterInp,
      h('span', { class: 'small muted mono' }, `${rows.length} entries`),
      h('span', { class: 'spacer' }),
      check),
    gridHost);

  const grid = mountGrid(gridHost, {
    rowData: rows,
    emptyText: 'No audit entries match this filter.',
    columnDefs: [
      {
        headerName: 'Date',
        field: 'at',
        width: 155,
        minWidth: 140,
        cellClass: 'ag-cell-sec',
        valueFormatter: p => (p.value ? `${isoDate(p.value)} ${String(p.value).slice(11, 16)}` : ''),
      },
      { headerName: 'User', field: 'user', width: 155, cellRenderer: p => userChip(p.value) },
      {
        headerName: 'Action',
        field: 'action_label',
        width: 220,
        cellClass: 'ag-cell-primary',
        cellRenderer: p => h('span', { title: p.data?.action || '' }, p.value || ''),
      },
      {
        headerName: 'Target',
        field: 'target_text',
        flex: 1,
        minWidth: 220,
        cellRenderer: p => (p.data ? resolveEntityEl(p.data) : ''),
      },
      { headerName: 'Details', field: 'details', flex: 1, minWidth: 180, cellClass: 'ag-cell-sec', valueFormatter: p => String(p.value || '').replace(/\u2014/g, '|') },
    ],
  });
  filterInp.addEventListener('input', () => grid.setQuickFilter(filterInp.value.trim()));
  return () => grid.destroy();
}

export async function renderSearch(container, _m, params, { setTitle }) {
  const q = params.q || '';
  setTitle(`Search: ${q}`);
  const r = await get(`/api/search?q=${encodeURIComponent(q)}`);
  const input = document.getElementById('global-search');
  if (input) input.value = q;
  mount(container, h('div', { class: 'page-pad' },
    h('div', { class: 'page-head' }, h('div', null, h('h1', null, `Results for "${q}"`), h('div', { class: 'sub' }, `${r.documents.length} files · ${r.items.length} parts · ${r.changes.length} change orders`),
      r.understood ? h('div', { class: 'small muted', id: 'search-understood' }, `Searched for: ${r.understood}`) : null),
      h('span', { class: 'spacer' }), askLink(q), h('a', { class: 'btn', href: `#/inputs?q=${encodeURIComponent(q)}` }, icon('layers', 16), 'Search inputs too')),
    h('div', { class: 'col', style: { gap: '16px' } },
      h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', null, 'Files')),
        r.documents.length ? h('table', { class: 'tbl' }, h('tbody', null, r.documents.map(d => h('tr', { class: 'clickable', onclick: () => { location.hash = `#/files/${d.folder_id}?select=${d.id}`; } },
          h('td', { style: { width: '52px' } }, thumb(d)), h('td', null, h('b', null, d.filename), h('div', { class: 'small muted' }, d.folder_name)), h('td', null, typeChip(d.ext)),
          h('td', { class: 'mono' }, d.part_number), h('td', null, d.description), h('td', null, `Rev ${d.revision}`), h('td', null, stateChip(d.state))))))
          : h('div', { class: 'empty' }, 'No files found.')),
      h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', null, 'Parts')),
        r.items.length ? h('table', { class: 'tbl' }, h('tbody', null, r.items.map(it => h('tr', { class: 'clickable', onclick: () => { location.hash = `#/item/${it.id}`; } },
          h('td', { class: 'mono' }, it.part_number), h('td', null, it.description), h('td', null, it.material), h('td', null, it.make_buy), h('td', null, stateChip(it.state))))))
          : h('div', { class: 'empty' }, 'No parts found.')),
      r.changes.length ? h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', null, 'Change orders')),
        h('table', { class: 'tbl' }, h('tbody', null, r.changes.map(c => h('tr', { class: 'clickable', onclick: () => { location.hash = `#/change/${c.id}`; } },
          h('td', { class: 'mono' }, c.number), h('td', null, c.title), h('td', null, h('span', { class: `chip st-${c.state}` }, c.state))))))) : null)));
  void can;
}

async function featuresTab(body) {
  const data = await get('/api/admin/features');
  const f = { ...(data.features || {}) };
  const items = [
    ['ecrs', 'Change Requests (ECRs)', 'Show optional ECR intake screen alongside Review Pins and ECOs.'],
    ['standin_delegation', 'Stand-in Delegation', 'Allow approvers to appoint a colleague while away.'],
    ['oem_refs', 'OEM Cross-References', 'Show external OEM maker/model cross-reference table on item pages.'],
    ['transmittals', 'Vendor Transmittals', 'Enable formal numbered vendor transmittal packages.'],
    ['office_addin', 'Office Add-in Integration', 'Expose Word/Excel/PowerPoint task pane options.'],
  ];
  const boxes = {};
  for (const [k] of items) {
    boxes[k] = h('input', { type: 'checkbox', checked: Boolean(f[k]) });
  }
  const gatesInput = h('textarea', {
    class: 'input',
    rows: 2,
    value: (data.stage_gates || []).join(', '),
    placeholder: 'Concept, SRR, PDR, CDR, FRR, Test / Validation, Closed / Handed Over',
  });
  mount(body, h('div', { class: 'page-pad col', style: { gap: '16px', maxWidth: '760px' } },
    h('section', { class: 'panel' },
      h('div', { class: 'panel-h' }, h('h2', null, 'Optional Features')),
      h('div', { class: 'panel-b col', style: { gap: '10px' } },
        h('p', { class: 'small muted', style: { margin: 0 } }, 'Keep advanced features off by default for a clean, focused workspace. Core Review Pins, ECOs/Revise, and Deviations stay enabled.'),
        ...items.map(([k, lbl, desc]) => h('label', { class: 'row', style: { gap: '10px', alignItems: 'flex-start' } },
          boxes[k],
          h('div', null, h('div', null, h('strong', null, lbl)), h('div', { class: 'small muted' }, desc)))),
        h('div', null, h('button', {
          class: 'btn primary sm',
          onclick: async () => {
            const payload = {};
            for (const [k] of items) payload[k] = boxes[k].checked;
            try {
              const res = await put('/api/admin/features', payload);
              S.features = res.features;
              toast('Features saved. Refresh to update navigation menu.', 'ok');
            } catch (e) { fail(e); }
          },
        }, 'Save features')))),
    h('section', { class: 'panel' },
      h('div', { class: 'panel-h' }, h('h2', null, 'Project Stage Gates')),
      h('div', { class: 'panel-b col', style: { gap: '10px' } },
        h('p', { class: 'small muted', style: { margin: 0 } }, 'Comma-separated list of custom stage gates shown on project pages.'),
        gatesInput,
        h('div', null, h('button', {
          class: 'btn primary sm',
          onclick: async () => {
            const list = gatesInput.value.split(',').map(s => s.trim()).filter(Boolean);
            try {
              await put('/api/admin/stage-gates', { stage_gates: list });
              toast('Stage gates saved.', 'ok');
            } catch (e) { fail(e); }
          },
        }, 'Save stage gates'))))));
}
