// SPDX-License-Identifier: AGPL-3.0-or-later
// Engineering change orders.
import { S, h, mount, clear, icon, get, post, patch, del, toast, fail, dialog, confirmDlg, stateChip, fileNameEl, revStamp, userChip, lifecyclePipe, ago, fmtDate, can, debounce, typeChip, makeSplitter } from './core.js';
import { mountRecordPanels } from './deviations.js';
import { favButton } from './workbench.js';
import { mountGrid, isoDate } from './grid.js';
import { preflightDialog, showReceipt } from './preflight.js';
import { formalSheet, auditCell, fmtIsoDateTime } from './sheet.js';

const changed = () => window.dispatchEvent(new Event('kosha:changed'));
const canApprove = u => ['approver', 'admin'].includes(u.role);
const DECISION = { pending: 'Waiting for decision', waiting: 'Not their turn yet', approved: 'Approved', rejected: 'Rejected' };
const CO_LABEL = { draft: 'Draft', submitted: 'Waiting for approval', approved: 'Approved', rejected: 'Rejected', implemented: 'Implemented', cancelled: 'Cancelled' };

export async function renderChanges(container, _m, params, { setTitle }) {
  setTitle('Change orders');
  let filter = params.state || '';
  let searchQ = '';
  let selectedId = null;
  let allChanges = [];
  let grid = null;

  const tabs = h('div', { class: 'md-tabs', role: 'group', 'aria-label': 'Change order status' });
  const q = h('input', { class: 'input', type: 'search', placeholder: 'Filter by ECO number or title...', 'aria-label': 'Filter change orders', style: { width: '220px', height: '28px', minHeight: '28px' } });
  const masterHost = h('div', { class: 'md-master' });
  const detail = h('aside', { class: 'md-detail', hidden: true, 'aria-label': 'Change order inspector' });
  const body = h('div', { class: 'md-body' });
  const sep = makeSplitter({ key: 'changes-detail', cssVar: '--md-detail-w', container: body, defaultPx: 540, min: 380, max: 820, invert: true });
  body.append(masterHost, sep, detail);

  const closeDetail = () => {
    selectedId = null;
    detail.hidden = true;
    body.classList.remove('with-detail');
  };

  const openDetail = async c => {
    selectedId = c.id;
    detail.hidden = false;
    body.classList.add('with-detail');
    mount(detail,
      h('div', { class: 'md-detail-h' },
        h('span', { class: 'mono', style: { fontWeight: 600 } }, c.number),
        h('span', { class: 'spacer' }),
        h('a', { class: 'btn sm', href: `#/change/${c.id}` }, icon('external', 13), 'Full screen'),
        h('button', { class: 'btn ghost icon', 'aria-label': 'Close inspector', onclick: closeDetail }, icon('x', 15))),
      h('div', { class: 'md-detail-b muted small' }, 'Loading change order...'));
    try {
      const [d, usersRes] = await Promise.all([
        get(`/api/changes/${c.id}`),
        get('/api/users').catch(() => ({ users: [] })),
      ]);
      if (selectedId !== c.id) return;
      const userMap = new Map((usersRes.users || []).map(u => [u.id, u]));
      const canAct = d.state === 'submitted' && (d.my_decision || S.user.role === 'admin');
      const quickAct = async (path, payload, msg) => {
        try { await post(`/api/changes/${c.id}/${path}`, payload); toast(msg, 'ok'); changed(); await load(); openDetail(c); } catch (e) { fail(e); }
      };
      const pendingNames = (d.approvers || []).filter(a => a.decision === 'pending').map(a => a.name || userMap.get(a.user_id)?.full_name).filter(Boolean);
      const nextHint = d.state === 'submitted'
        ? (pendingNames.length ? `Waiting for sign-off from: ${pendingNames.join(', ')}` : 'Waiting for approver sign-off.')
        : d.state === 'approved'
          ? 'Approved. Ready to implement and release new revisions.'
          : d.state === 'implemented'
            ? 'Implemented. All affected revisions are released.'
            : 'Draft. Attach affected files and submit for review.';
      const approvePreflight = () => preflightDialog({
        title: `Approve ${d.number}`,
        tier: 'medium',
        confirmLabel: 'Approve ECO',
        checkboxLabel: 'I verify affected files, revisions, and parent impacts for this ECO',
        rationaleLabel: 'Approval decision note',
        rationalePlaceholder: 'e.g. Verified form/fit/function impact and drawing updates',
        consequences: [
          `Records your approval on ${d.number} (${(d.items || []).length} affected file(s))`,
          'Once all approvers agree, ECO unlocks for Implementation & Release',
          'Decision is permanently recorded in the Audit Chain',
        ],
        onConfirm: async ({ rationale }) => {
          const res = await post(`/api/changes/${c.id}/decide`, { decision: 'approved', comment: rationale });
          showReceipt(`Approved ${d.number}`, res?.audit_receipt);
          changed();
          await load();
          openDetail(c);
        },
      });
      const implementPreflight = () => preflightDialog({
        title: `Implement ${d.number}`,
        tier: 'medium',
        confirmLabel: 'Implement & Release',
        checkboxLabel: 'I verify all affected files are checked in and ready to freeze',
        rationaleLabel: 'Implementation rationale',
        rationalePlaceholder: 'e.g. All revisions reviewed and ready for production release',
        consequences: [
          `Releases ${(d.items || []).length} affected file(s) permanently at their new revisions`,
          'Marks superseded revisions read-only and notifies subsystem members',
          'Action is permanently recorded in the Audit Chain',
        ],
        onConfirm: async ({ rationale }) => {
          const res = await post(`/api/changes/${c.id}/implement`, { comment: rationale });
          showReceipt(`Implemented ${d.number}`, res?.audit_receipt);
          changed();
          await load();
          openDetail(c);
        },
      });
      const affectedTable = (d.items || []).length
        ? h('table', { class: 'tbl' },
          h('thead', null, h('tr', null, ['PN', 'File', 'Rev', 'State'].map(t => h('th', null, t)))),
          h('tbody', null, d.items.map(it => h('tr', null,
            h('td', { class: 'mono small' }, it.document?.part_number || ''),
            h('td', null, h('a', { href: `#/doc/${it.document_id}` }, it.document ? fileNameEl(it.document.filename) : `Document #${it.document_id}`)),
            h('td', { class: 'mono small nowrap' }, it.from_revision ? `${it.from_revision} -> ${it.to_revision || it.document?.revision || ''}` : (it.document ? it.document.revision : '')),
            h('td', null, it.document ? stateChip(it.document.state) : null)))))
        : h('div', { class: 'small muted', style: { padding: '8px 12px' } }, 'No affected files attached yet.');
      const approvalsTable = (d.approvers || []).length
        ? h('table', { class: 'tbl' },
          h('thead', null, h('tr', null, ['#', 'Approver', 'Decision', 'When'].map(t => h('th', null, t)))),
          h('tbody', null, d.approvers.map((a, idx) => {
            const u = userMap.get(a.user_id);
            const who = a.name || a.full_name || u?.full_name || a.username || `User #${a.user_id}`;
            const role = u?.role ? u.role.charAt(0).toUpperCase() + u.role.slice(1) : '';
            return h('tr', null,
              h('td', { class: 'mono small' }, String(a.step || idx + 1)),
              h('td', null, userChip(who, role, true)),
              h('td', null, stateChip(a.decision, DECISION[a.decision] || a.decision)),
              h('td', { class: 'mono small muted nowrap' }, fmtIsoDateTime(a.decided_at)));
          })))
        : h('div', { class: 'small muted', style: { padding: '8px 12px' } }, 'No approvers assigned.');
      mount(detail, formalSheet({
        typeTag: 'ECO',
        idText: d.number,
        title: d.title,
        stateEl: stateChip(d.state, CO_LABEL[d.state]),
        stepperEl: lifecyclePipe([['draft', 'Draft'], ['submitted', 'In Review'], ['approved', 'Approved'], ['implemented', 'Released']], d.state, nextHint),
        headerActions: h('div', { class: 'row', style: { gap: '4px' } },
          h('a', { class: 'btn sm', href: `#/change/${c.id}` }, icon('external', 13), 'Full'),
          h('button', { class: 'btn ghost icon', 'aria-label': 'Close inspector', onclick: closeDetail }, icon('x', 15))),
        compact: true,
        accountability: [
          { label: 'Requested By', value: d.requested_by_name, asUser: true },
          { label: 'Timestamp', value: h('span', { class: 'mono' }, fmtIsoDateTime(d.created_at)) },
          { label: 'Priority / Scope', value: d.priority || 'normal' },
          { label: 'Audit Record', value: auditCell(d.audit_receipt) },
        ],
        rationale: h('div', { class: 'pre' }, d.reason || 'No rationale recorded yet.'),
        affected: affectedTable,
        approvals: approvalsTable,
        footerEl: h('div', { class: 'row', style: { gap: '6px', width: '100%' } },
          canAct ? h('button', { class: 'btn primary sm', onclick: approvePreflight }, icon('check', 13), 'Approve') : null,
          canAct ? h('button', { class: 'btn danger sm', onclick: () => quickAct('decide', { decision: 'rejected', comment: 'Rejected from inspector' }, 'Rejected') }, icon('x', 13), 'Reject') : null,
          d.state === 'approved' && can('approver') ? h('button', { class: 'btn primary sm', onclick: implementPreflight }, icon('release', 13), 'Implement') : null,
          h('span', { class: 'spacer' }),
          h('a', { class: 'btn sm ghost', href: `#/change/${c.id}` }, 'Open full sheet')),
      }));
    } catch (e) { fail(e); }
  };

  const drawTabs = () => mount(tabs, [['', 'All'], ['draft', 'Draft'], ['submitted', 'Waiting'], ['approved', 'Approved'], ['implemented', 'Implemented'], ['rejected', 'Rejected']]
    .map(([k, l]) => h('button', { type: 'button', 'aria-pressed': String(filter === k), onclick: () => { filter = k; drawTabs(); load(); } }, l)));

  const filtered = () => {
    const f = searchQ.toLowerCase();
    return allChanges.filter(c => !f || `${c.number} ${c.title} ${c.requested_by_name}`.toLowerCase().includes(f));
  };

  const load = async () => {
    const r = await get(`/api/changes${filter ? `?state=${filter}` : ''}`);
    allChanges = r.changes || [];
    if (grid) grid.setRowData(filtered());
  };

  q.addEventListener('input', () => { searchQ = q.value; if (grid) grid.setRowData(filtered()); });
  const bar = h('div', { class: 'md-bar' },
    tabs,
    q,
    h('span', { class: 'spacer' }),
    S.features?.ecrs ? h('a', { class: 'btn sm', href: '#/ecrs' }, icon('review', 14), 'Change requests') : null,
    can('engineer') ? h('button', { class: 'btn primary sm', onclick: () => newChangeDialog([]) }, icon('plus', 14), 'New change order') : null);
  mount(container, h('div', { class: 'md-wrap' }, bar, body));
  drawTabs();

  grid = mountGrid(masterHost, {
    rowData: [],
    emptyText: 'No change orders here.',
    getRowId: p => String(p.data.id),
    columnDefs: [
      { headerName: 'Number', field: 'number', width: 122, minWidth: 112, cellClass: 'ag-cell-mono' },
      { headerName: 'Title', field: 'title', flex: 2, minWidth: 180, cellClass: 'ag-cell-primary' },
      { headerName: 'Priority', field: 'priority', width: 88, cellClass: 'ag-cell-sec' },
      { headerName: 'Files', field: 'items', width: 68, headerClass: 'ag-right-aligned-header', cellClass: 'ag-cell-num' },
      { headerName: 'Requested by', field: 'requested_by_name', width: 145, cellRenderer: p => userChip(p.value) },
      { headerName: 'Created', field: 'created_at', width: 112, minWidth: 105, cellClass: 'ag-cell-sec', valueFormatter: p => isoDate(p.value) },
      { headerName: 'State', field: 'state', width: 155, minWidth: 140, cellRenderer: p => stateChip(p.value, CO_LABEL[p.value]) },
    ],
    onRowClicked: ev => { if (ev.data) openDetail(ev.data); },
    onRowDoubleClicked: ev => { if (ev.data) location.hash = `#/change/${ev.data.id}`; },
  });

  await load();
  return () => { if (grid) grid.destroy(); };
}

function docPicker(onPick) {
  const inp = h('input', { class: 'input', placeholder: 'Search files by part number, name or description', 'aria-label': 'Find files', autocomplete: 'off' });
  const list = h('div', { style: { maxHeight: '220px', overflow: 'auto', border: '1px solid var(--line)', borderRadius: '6px', marginTop: '6px' } });
  const run = debounce(async () => {
    const q = inp.value.trim();
    if (!q) { mount(list, h('div', { class: 'empty small' }, 'Type to search.')); return; }
    const r = await get(`/api/search?q=${encodeURIComponent(q)}&limit=30`);
    mount(list, r.documents.length ? r.documents.map(d => h('button', { class: 'list-row', style: { width: '100%', border: 0, background: 'transparent', cursor: 'pointer', textAlign: 'left' }, onclick: () => onPick(d) },
      typeChip(d.ext), h('span', { class: 'ellipsis', style: { flex: 1 } }, d.filename), h('span', { class: 'muted small' }, `rev ${d.revision}`), stateChip(d.state)))
      : h('div', { class: 'empty small' }, 'No files found.'));
  }, 200);
  inp.addEventListener('input', run);
  run();
  return h('div', null, inp, list);
}

export async function newChangeDialog(docIds) {
  const users = (await get('/api/users')).users.filter(u => u.active && canApprove(u) && u.id !== S.user.id);
  const picked = new Map();
  if (docIds.length) {
    for (const id of docIds) { try { const d = await get(`/api/documents/${id}`); picked.set(d.id, d); } catch (e) { /* ignore */ } }
  }
  const title = h('input', { class: 'input', id: 'co-t', placeholder: 'e.g. Increase rotor seat to Ø115' });
  const reason = h('textarea', { class: 'input', id: 'co-r', placeholder: 'Why is this change needed? (field report, cost, customer request…)' });
  const prio = h('select', { class: 'input', id: 'co-p' }, [['normal', 'Normal'], ['high', 'High'], ['urgent', 'Urgent'], ['low', 'Low']].map(([v, l]) => h('option', { value: v }, l)));
  const chosen = h('div', { class: 'col', style: { gap: '4px' } });
  const drawChosen = () => mount(chosen, picked.size ? [...picked.values()].map(d => h('div', { class: 'row small' }, typeChip(d.ext), h('span', { style: { flex: 1 } }, d.filename), `rev ${d.revision}`, stateChip(d.state),
    h('button', { class: 'btn ghost sm', 'aria-label': `Remove ${d.filename}`, onclick: () => { picked.delete(d.id); drawChosen(); } }, icon('x', 14))))
    : h('span', { class: 'muted small' }, 'No files yet.'));
  drawChosen();
  const appr = users.map(u => ({ u, cb: h('input', { type: 'checkbox' }) }));
  dialog({
    title: 'New change order', wide: true,
    body: [
      h('div', { class: 'banner info small' }, icon('info'), h('div', null, 'Describe the change and pick the affected files. After saving you can start new revisions, make your edits, then submit it for approval.')),
      h('div', { class: 'field' }, h('label', { for: 'co-t' }, 'Title'), title),
      h('div', { class: 'field' }, h('label', { for: 'co-r' }, 'Reason'), reason),
      h('div', { class: 'field', style: { maxWidth: '220px' } }, h('label', { for: 'co-p' }, 'Priority'), prio),
      h('div', { class: 'field' }, h('span', { class: 'lbl' }, 'Affected files'), chosen, docPicker(d => { picked.set(d.id, d); drawChosen(); })),
      h('div', { class: 'field' }, h('span', { class: 'lbl' }, 'Approvers'), users.length ? h('div', { class: 'row wrap' }, appr.map(a => h('label', { class: 'check' }, a.cb, `${a.u.full_name} (${a.u.role})`)))
        : h('span', { class: 'muted small' }, 'No approvers are set up yet. Ask your administrator.'),
      h('span', { class: 'hint' }, 'Leave them all unticked to use the approval route of the parts.'))],
    actions: [{ label: 'Cancel' }, { label: 'Create change order', primary: true, onClick: async () => {
      if (!title.value.trim()) { toast('Give the change a title', 'err'); return false; }
      const r = await post('/api/changes', { title: title.value, reason: reason.value, priority: prio.value, document_ids: [...picked.keys()],
        approver_ids: appr.filter(a => a.cb.checked).map(a => a.u.id) });
      changed();
      location.hash = `#/change/${r.id}`;
    } }],
  });
}

export async function renderChange(container, [id], _p, { setTitle }) {
  const users = (await get('/api/users')).users;
  const load = async () => { const c = await get(`/api/changes/${id}`); setTitle(c.number); draw(c); };
  const act = (path, body, msg) => async () => {
    try { const r = await post(`/api/changes/${id}/${path}`, body); toast(typeof msg === 'function' ? msg(r) : msg, 'ok'); changed(); draw(r); } catch (e) { fail(e); }
  };
  const draw = c => {
    const mineReq = c.requested_by === S.user.id;
    const editable = ['draft', 'rejected'].includes(c.state) && (mineReq || can('approver'));
    const myAppr = c.approvers.find(a => a.user_id === S.user.id);
    const steps = [['draft', 'Draft'], ['submitted', 'Approval'], ['approved', 'Approved'], ['implemented', 'Implemented']];
    const idx = steps.findIndex(s => s[0] === c.state);
    const stepper = h('div', { class: 'stepper' });
    steps.forEach(([k, l], i) => {
      if (i) stepper.appendChild(h('span', { class: 'line' }));
      const cls = c.state === 'implemented' || i < idx ? 'done' : i === idx ? 'cur' : '';
      stepper.appendChild(h('span', { class: `s ${cls}` }, h('span', { class: 'dot' }, cls === 'done' ? icon('check', 10) : i + 1), l));
    });
    const releasedItems = c.items.filter(i => i.action === 'release' && i.document?.state === 'released');
    const buttons = [];
    if (editable && releasedItems.length) buttons.push(h('button', { class: 'btn', onclick: act('revise', {}, r => `Started ${r.revised} new revision${r.revised === 1 ? '' : 's'}. Check them out and make your changes.`) }, icon('revise', 16), `Start new revisions (${releasedItems.length})`));
    if (editable) buttons.push(h('button', { class: 'btn primary', onclick: act('submit', {}, 'Submitted for approval') }, icon('review', 16), 'Submit for approval'));
    if (c.state === 'submitted' && (c.my_decision || (S.user.role === 'admin' && !myAppr))) {
      const forWhom = c.my_decision?.for_name ? ` for ${c.my_decision.for_name}` : '';
      buttons.push(h('button', { class: 'btn primary', onclick: () => decide('approved') }, icon('check', 16), `Approve${forWhom}`));
      buttons.push(h('button', { class: 'btn danger', onclick: () => decide('rejected') }, icon('x', 16), `Reject${forWhom}`));
    } else if (c.state === 'submitted' && myAppr?.decision === 'waiting') {
      buttons.push(h('button', { class: 'btn', disabled: true, title: 'The approvers before you on the route decide first; VEGAKosha tells you when it is your turn.' }, icon('check', 16), 'Approve'));
    }
    if (c.state === 'approved' && can('approver')) buttons.push(h('button', { class: 'btn primary', onclick: () => {
      preflightDialog({
        title: `Implement ${c.number}`,
        tier: 'medium',
        confirmLabel: 'Implement & Release',
        checkboxLabel: 'I verify all affected files and revisions are ready for manufacturing freeze',
        rationaleLabel: 'Implementation rationale',
        consequences: [
          `Releases ${c.items.length} affected file(s) permanently at their new revisions`,
          'Marks superseded revisions read-only and notifies subsystem members',
          'Action is permanently logged in the Audit Chain',
        ],
        onConfirm: async ({ rationale }) => {
          const r = await post(`/api/changes/${id}/implement`, { comment: rationale });
          showReceipt(`Implemented ${c.number}: ${(r.done || []).length} file(s) updated`, r?.audit_receipt);
          changed();
          draw(r);
        },
      });
    } }, icon('release', 16), 'Implement'));
    if (!['implemented', 'cancelled'].includes(c.state) && (mineReq || can('approver'))) buttons.push(h('button', { class: 'btn ghost', onclick: async () => {
      if (await confirmDlg('Cancel change order', `Cancel ${c.number}?`, 'Cancel change order', true)) act('cancel', {}, 'Cancelled')();
    } }, 'Cancel order'));

    const decide = decision => {
      if (decision === 'approved') {
        preflightDialog({
          title: `Approve ${c.number}`,
          tier: 'medium',
          confirmLabel: 'Approve ECO',
          checkboxLabel: 'I verify geometry, BOM, and parent impacts for this ECO',
          rationaleLabel: 'Approval decision note',
          consequences: [
            `Records your approval on ${c.number} (${c.items.length} affected file(s))`,
            'Once all approvers agree, ECO unlocks for Implementation & Release',
            'Decision is permanently recorded in the Audit Chain',
          ],
          onConfirm: async ({ rationale }) => {
            const r = await post(`/api/changes/${id}/decide`, { decision: 'approved', comment: rationale });
            showReceipt(`Approved ${c.number}`, r?.audit_receipt);
            changed();
            draw(r);
          },
        });
        return;
      }
      const cm = h('textarea', { class: 'input', id: 'dc', placeholder: 'What needs to change? (required)' });
      dialog({ title: 'Reject change', body: h('div', { class: 'field' }, h('label', { for: 'dc' }, 'Comment'), cm),
        actions: [{ label: 'Cancel' }, { label: 'Reject', danger: true, onClick: async () => {
          if (!cm.value.trim()) { toast('Say why you are rejecting this change.', 'err'); return false; }
          const r = await post(`/api/changes/${id}/decide`, { decision: 'rejected', comment: cm.value });
          showReceipt(`Rejected ${c.number}`, r?.audit_receipt);
          changed(); draw(r);
        } }] });
    };

    const guide = {
      draft: releasedItems.length ? 'Next: press "Start new revisions", check out the new revisions, make your edits and check them in. Then submit for approval.' : 'Next: make sure your edits are checked in, then submit for approval.',
      submitted: 'Waiting for the approvers below. Each approver approves or rejects with a comment.',
      approved: 'All approvers agreed. An approver presses Implement to release the files.',
      rejected: 'Rejected. Read the comments, fix the files, and submit again.',
      implemented: 'Done. The new revisions are released.',
      cancelled: 'This change order was cancelled.',
    }[c.state];

    mount(container, h('div', { class: 'page-pad' },
      h('div', { class: 'page-head' }, h('div', { style: { flex: 1, minWidth: '300px' } },
        h('div', { class: 'small muted' }, `${c.number} · requested by ${c.requested_by_name} ${ago(c.created_at)} · priority ${c.priority}`,
          c.ecr ? [' · from ', h('a', { href: `#/ecr/${c.ecr.id}` }, c.ecr.number)] : null),
        h('h1', { style: { margin: '4px 0 10px' } }, c.title, ' ', favButton('change', c.id)), stepper),
      h('div', { class: 'row wrap', style: { alignSelf: 'flex-start' } }, buttons)),
      h('div', { class: `banner ${c.state === 'rejected' ? 'err' : c.state === 'implemented' ? 'ok' : 'info'}`, style: { marginBottom: '16px' } }, icon('info'), h('div', null, guide)),
      h('div', { class: 'grid-cards' },
        h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', null, 'Details')), h('div', { class: 'panel-b col' },
          h('div', null, h('b', null, 'Reason'), h('p', { style: { margin: '4px 0 0', whiteSpace: 'pre-wrap' } }, c.reason || '')),
          c.description ? h('div', null, h('b', null, 'Description'), h('p', { style: { margin: '4px 0 0', whiteSpace: 'pre-wrap' } }, c.description)) : null,
          h('dl', { class: 'props' }, [['Submitted', c.submitted_at ? fmtDate(c.submitted_at) : ''], ['Decided', c.decided_at ? fmtDate(c.decided_at) : ''], ['Implemented', c.implemented_at ? fmtDate(c.implemented_at) : '']]
            .flatMap(([k, v]) => [h('dt', null, k), h('dd', null, v)])))),
        h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', null, `Approvers (${c.approvers.length})`), h('span', { class: 'spacer' }),
          editable ? h('button', { class: 'btn ghost sm', title: 'Replace the approvers with the approval route of the parts in this change', onclick: async () => {
            try { const r = await post(`/api/changes/${id}/route`, {}); toast(`Approvers from: ${r.routes_used.join(', ')}`, 'ok'); draw(r); } catch (e) { fail(e); }
          } }, 'Use approval route') : null,
          editable ? approverAdder(c, users, draw) : null),
        c.route_mode === 'sequential' ? h('div', { class: 'small muted', style: { padding: '0 14px' } }, 'Asked one after another, in this order.') : null,
        h('div', null, c.approvers.length ? c.approvers.map(a => h('div', { class: 'list-row' }, c.route_mode === 'sequential' ? h('span', { class: 'badge quiet' }, a.step) : icon('users', 18), h('div', { style: { flex: 1 } }, h('b', null, a.name),
          a.delegate_name ? h('div', { class: 'small muted' }, `Away: ${a.delegate_name} stands in`) : null,
          a.decided_by_name ? h('div', { class: 'small muted' }, `Decided by ${a.decided_by_name} as stand-in`) : null,
          a.comment ? h('div', { class: 'small muted' }, `"${a.comment}"`) : null, a.decided_at ? h('div', { class: 'small muted' }, ago(a.decided_at)) : null),
        h('span', { class: `chip st-${a.decision}` }, DECISION[a.decision] || a.decision),
        editable ? h('button', { class: 'btn ghost sm', 'aria-label': `Remove ${a.name}`, onclick: async () => { try { draw(await del(`/api/changes/${id}/approvers/${a.user_id}`)); } catch (e) { fail(e); } } }, icon('x', 14)) : null))
          : h('div', { class: 'empty' }, 'No approvers yet.')))),
      impactPanel(c, editable, draw),
      h('section', { class: 'panel', style: { marginTop: '16px' } }, h('div', { class: 'panel-h' }, h('h2', null, `Affected files (${c.items.length})`), h('span', { class: 'spacer' }),
        editable ? h('button', { class: 'btn sm', onclick: () => addFiles(c, draw) }, icon('plus', 14), 'Add files') : null),
      h('div', { style: { overflow: 'auto' } }, h('table', { class: 'tbl' },
        h('thead', null, h('tr', null, ['File', 'Action', 'From', 'To', 'Now', 'Checked out', ''].map(t => h('th', null, t)))),
        h('tbody', null, c.items.length ? c.items.map(it => {
          const d = it.document;
          return h('tr', null,
            h('td', null, h('a', { href: `#/doc/${d.id}` }, d.filename)),
            h('td', null, it.action === 'release' ? 'Release new revision' : it.action === 'spares_only' ? `Spares only, replaced by ${it.replacement}` : 'Make obsolete'),
            h('td', null, it.from_revision || ''), h('td', null, h('b', null, it.to_revision || d.revision)),
            h('td', null, `rev ${d.revision} `, stateChip(d.state)),
            h('td', null, d.checked_out_by ? h('span', { class: 'chip out' }, d.checked_out_name) : ''),
            h('td', null, editable ? h('button', { class: 'btn ghost sm', 'aria-label': `Remove ${d.filename}`, onclick: async () => { try { draw(await del(`/api/changes/${id}/items/${d.id}`)); } catch (e) { fail(e); } } }, icon('x', 14)) : null));
        }) : h('tr', null, h('td', { colspan: 7 }, h('div', { class: 'empty' }, 'No files yet.'))))))),
      (sec => { import('./diffview.js').then(m => m.changeLogSection(sec, c)).catch(fail); return sec; })(h('section', { class: 'panel', style: { marginTop: '16px' } })),
      c.decisions.length ? h('section', { class: 'panel', style: { marginTop: '16px' } }, h('div', { class: 'panel-h' }, h('h2', null, 'Approval record'),
        h('span', { class: 'small muted', style: { marginLeft: '8px' } }, 'Kept for good; nobody can change it.')),
      h('div', { style: { overflow: 'auto' } }, h('table', { class: 'tbl' }, h('thead', null, h('tr', null, ['When', 'Who', 'Decision', 'Revisions', 'Comment', 'Round'].map(t => h('th', null, t)))),
        h('tbody', null, c.decisions.map(x => h('tr', null, h('td', null, fmtDate(x.at)), h('td', null, x.name, x.for_name ? ` for ${x.for_name}` : ''),
          h('td', null, h('span', { class: `chip st-${x.decision}` }, DECISION[x.decision])), h('td', { class: 'small' }, x.revisions), h('td', null, x.comment || ''), h('td', { class: 'num' }, x.round))))))) : null,
      c.comments.length ? h('section', { class: 'panel', style: { marginTop: '16px' } }, h('div', { class: 'panel-h' }, h('h2', null, 'Decisions and earlier comments')),
        h('div', { class: 'panel-b col' }, c.comments.map(m => h('div', { style: { borderBottom: '1px solid var(--line-2)', paddingBottom: '8px' } },
          h('div', { class: 'small muted' }, `${m.name} · ${ago(m.at)}`), h('div', { style: { whiteSpace: 'pre-wrap' } }, m.text))))) : null));
    mountRecordPanels(container.firstChild, 'change_order', c.id);
  };
  await load();
}

// The three interchangeability questions (form, fit, function) and when the change takes effect.
function impactPanel(c, editable, draw) {
  const ic = c.interchangeability;
  const save = async body => { try { draw(await patch(`/api/changes/${c.id}`, body)); } catch (e) { fail(e); } };
  const yesNo = q => {
    const sel = h('select', { class: 'input', style: { maxWidth: '120px' }, disabled: !editable, title: editable ? '' : 'Only a draft change order can be edited.', 'aria-label': q.text },
      [['', 'Choose…'], ['yes', 'Yes'], ['no', 'No']].map(([v, l]) => h('option', { value: v, selected: q.answer === v }, l)));
    sel.addEventListener('change', () => save({ [q.key]: sel.value }));
    return h('div', { class: 'row', style: { justifyContent: 'space-between', gap: '12px' } }, h('span', null, q.text), sel);
  };
  const cust = h('input', { type: 'checkbox', checked: ic.customer_only, disabled: !editable });
  cust.addEventListener('change', () => save({ customer_only: cust.checked }));
  const eff = h('select', { class: 'input', id: 'co-eff', disabled: !editable }, Object.entries(c.effectivity_options).map(([k, l]) => h('option', { value: k, selected: c.effectivity === k }, l)));
  eff.addEventListener('change', () => save({ effectivity: eff.value }));
  const day = h('input', { class: 'input', type: 'date', id: 'co-eff-date', value: c.effective_date || '', disabled: !editable });
  day.addEventListener('change', () => save({ effective_date: day.value }));
  const serial = h('input', { class: 'input mono', id: 'co-eff-serial', value: c.effective_serial || '', placeholder: 'MX26-0042', disabled: !editable });
  serial.addEventListener('change', () => save({ effective_serial: serial.value }));
  const resultCls = { same: 'ok', new: 'err', customer: 'err' }[ic.result] || 'info';
  const parentsMissing = c.parents.filter(p => !p.in_change);
  return h('div', { class: 'grid-cards', style: { marginTop: '16px' } },
    h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', null, 'New revision or new number?')), h('div', { class: 'panel-b col' },
      ic.needed ? null : h('div', { class: 'small muted' }, 'Needed when the change makes a new revision of a released part.'),
      ic.questions.map(yesNo),
      h('label', { class: 'check' }, cust, 'This change is only for one customer'),
      h('div', { class: `banner small ${resultCls}` }, icon('info'), h('div', null, ic.text)))),
    h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', null, 'When it takes effect')), h('div', { class: 'panel-b col' },
      h('div', { class: 'field' }, h('label', { for: 'co-eff' }, 'Takes effect'), eff),
      c.effectivity === 'date' ? h('div', { class: 'field' }, h('label', { for: 'co-eff-date' }, 'From'), day) : null,
      c.effectivity === 'serial' ? h('div', { class: 'field' }, h('label', { for: 'co-eff-serial' }, 'From unit serial'), serial) : null,
      c.effectivity === 'immediate' ? h('div', { class: 'banner small err' }, icon('warn'), h('div', null, 'Open work orders are affected too: notify the shop floor after implementing. Say in the reason why it cannot wait.')) : null,
      parentsMissing.length ? h('div', { class: 'banner small' }, icon('warn'), h('div', null, 'These assemblies use a part this change replaces; add them so they get a new revision with the new part: ',
        parentsMissing.map(p => `${p.part_number} (uses ${p.uses})`).join(', '), '.')) : null)));
}

function approverAdder(c, users, draw) {
  const opts = users.filter(u => u.active && canApprove(u) && !c.approvers.some(a => a.user_id === u.id));
  if (!opts.length) return null;
  const sel = h('select', { class: 'input', style: { width: 'auto', minHeight: '28px' }, 'aria-label': 'Add approver' }, h('option', { value: '' }, 'Add approver…'), opts.map(u => h('option', { value: u.id }, u.full_name)));
  sel.addEventListener('change', async () => { if (!sel.value) return; try { draw(await post(`/api/changes/${c.id}/approvers`, { user_id: Number(sel.value) })); } catch (e) { fail(e); } });
  return sel;
}

function addFiles(c, draw) {
  const action = h('select', { class: 'input', id: 'af-a', style: { maxWidth: '260px' } }, h('option', { value: 'release' }, 'Release a new revision'),
    h('option', { value: 'spares_only', title: 'Still supplied as a spare for installed machines, not used in new ones' }, 'Make spares only'), h('option', { value: 'obsolete' }, 'Make obsolete'));
  const repl = h('input', { class: 'input mono', id: 'af-r', placeholder: 'Part number used in new machines', style: { maxWidth: '260px' } });
  const replField = h('div', { class: 'field', hidden: true }, h('label', { for: 'af-r' }, 'Replaced in new machines by'), repl);
  action.addEventListener('change', () => { replField.hidden = action.value !== 'spares_only'; });
  const dlg = dialog({ title: 'Add files to the change', body: [h('div', { class: 'field' }, h('label', { for: 'af-a' }, 'What should happen to it'), action), replField,
    docPicker(async d => { try { draw(await post(`/api/changes/${c.id}/items`, { document_id: d.id, action: action.value, replacement: repl.value })); toast(`Added ${d.filename}`, 'ok'); } catch (e) { fail(e); } })],
  actions: [{ label: 'Done' }] });
  return dlg;
}

void clear;
