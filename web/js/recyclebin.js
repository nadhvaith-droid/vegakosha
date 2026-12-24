// SPDX-License-Identifier: AGPL-3.0-or-later
// Recycle bin: deleted files wait here and can be put back; admins purge for good, one asking and another confirming.
import { S, h, mount, get, post, put, toast, fail, dialog, ago, fmtDate, can, icon } from './core.js';
import { preflightDialog, showReceipt } from './preflight.js';

const changed = () => window.dispatchEvent(new Event('kosha:changed'));

function purgeDialog(files, done) {
  preflightDialog({
    title: `Purge ${files.length} file${files.length > 1 ? 's' : ''} for good`,
    tier: 'high',
    keyword: 'PURGE',
    danger: true,
    confirmLabel: 'Request permanent purge',
    rationaleLabel: 'Reason for permanent removal',
    rationalePlaceholder: 'e.g. Customer drawing returned under contract',
    consequences: [
      `Requests permanent erasure of ${files.length} stored file blob(s)`,
      'Requires confirmation from a second Administrator before bytes are deleted',
      'Audit metadata and history remain permanently recorded',
    ],
    extraBody: h('ul', { class: 'small', style: { margin: 0, paddingLeft: '18px' } },
      files.slice(0, 8).map(f => h('li', null, f.filename)),
      files.length > 8 ? h('li', null, `... and ${files.length - 8} more`) : null),
    onConfirm: async ({ rationale }) => {
      await post('/api/purges', { document_ids: files.map(f => f.id), note: rationale });
      toast('Purge requested. A second admin must confirm it.', 'ok');
      done();
    },
  });
}

async function adminPart(r, draw) {
  const p = await get('/api/purges');
  const days = h('input', { class: 'input', type: 'number', min: 1, max: 3650, value: r.days, style: { maxWidth: '100px' }, 'aria-label': 'Days in the recycle bin' });
  return [
    h('div', { class: 'row wrap', style: { margin: '18px 0 8px' } }, h('h2', { style: { flex: 1, margin: 0 } }, 'Purges'),
      h('label', { class: 'muted small' }, 'People can put back their own files for'), days, h('span', { class: 'muted small' }, 'days; after that an admin can.'),
      h('button', { class: 'btn sm', onclick: async () => { try { await put('/api/settings', { recycle_bin_days: Number(days.value) }); toast('Saved', 'ok'); draw(); } catch (e) { fail(e); } } }, 'Save')),
    p.requests.length ? h('table', { class: 'tbl' },
      h('thead', null, h('tr', null, ['Asked', 'By', 'Files', 'Reason', 'State', ''].map(t => h('th', null, t)))),
      h('tbody', null, p.requests.map(q => {
        const mine = q.requested_by === S.user.id;
        return h('tr', null, h('td', { class: 'small', title: q.requested_at }, ago(q.requested_at)), h('td', null, q.requested_by_name),
          h('td', { class: 'small' }, q.files.map(f => f.filename).join(', ')), h('td', { class: 'small' }, q.note),
          h('td', null, q.status === 'waiting' ? h('span', { class: 'chip st-in_review' }, 'Waiting for a second admin')
            : h('span', { class: `chip ${q.status === 'done' ? 'st-obsolete' : ''}` }, `${q.status === 'done' ? 'Purged' : 'Cancelled'} by ${q.decided_by_name} ${fmtDate(q.decided_at)}`)),
          h('td', { class: 'nowrap' }, q.status !== 'waiting' ? null : h('div', { class: 'row' },
            h('button', { class: 'btn sm danger', disabled: mine, title: mine ? 'A second admin confirms; you asked for this purge.' : 'Remove the content of these files for good',
              onclick: () => preflightDialog({
                title: `Confirm permanent purge (#${q.id})`,
                tier: 'high',
                keyword: 'PURGE',
                danger: true,
                confirmLabel: 'Confirm purge',
                rationaleLabel: 'Second-admin confirmation note',
                consequences: [
                  `Permanently removes stored bytes for: ${q.files.map(f => f.filename).join(', ')}`,
                  'Cannot be undone once executed (backups hold files until retention expires)',
                ],
                onConfirm: async () => {
                  const d = await post(`/api/purges/${q.id}/confirm`);
                  showReceipt(`Purged ${d.removed_files} stored file${d.removed_files === 1 ? '' : 's'}`, d?.audit_receipt);
                  draw();
                },
              }) }, 'Confirm purge'),
            h('button', { class: 'btn sm', onclick: async () => { try { await post(`/api/purges/${q.id}/cancel`); draw(); } catch (e) { fail(e); } } }, 'Cancel'))));
      }))) : h('p', { class: 'muted' }, 'No purges asked for.'),
  ];
}

export async function renderBin(container, _m, _p, { setTitle }) {
  setTitle('Recycle bin');
  const admin = can('admin');
  const draw = async () => {
    const r = await get('/api/recycle-bin');
    const picked = new Set();
    const purgeBtn = h('button', { class: 'btn danger', disabled: true, title: 'Tick files first', onclick: () => purgeDialog(r.files.filter(f => picked.has(f.id)), draw) }, 'Purge for good…');
    const pick = (f, on) => {
      if (on) picked.add(f.id); else picked.delete(f.id);
      purgeBtn.disabled = !picked.size;
      purgeBtn.title = picked.size ? '' : 'Tick files first';
    };
    mount(container, h('div', { class: 'page-pad' },
      h('div', { class: 'page-head' }, h('div', { style: { flex: 1 } }, h('h1', null, 'Recycle bin')),
      h('a', { class: 'btn', href: '#/files' }, icon('folder', 16), 'Back to files'),
      admin ? purgeBtn : null),
      h('div', { class: 'panel', style: { overflow: 'auto' } }, h('table', { class: 'tbl' },
        h('thead', null, h('tr', null, [admin ? '' : null, 'File', 'Part', 'Was in', 'Deleted', 'By', ''].filter(x => x !== null).map(t => h('th', null, t)))),
        h('tbody', null, r.files.length ? r.files.map(f => h('tr', null,
          admin ? h('td', null, f.purged_at || f.purge_waiting ? null : h('input', { type: 'checkbox', 'aria-label': `Pick ${f.filename}`, onchange: e => pick(f, e.target.checked) })) : null,
          h('td', null, f.filename), h('td', { class: 'mono' }, f.part_number || ''), h('td', { class: 'small' }, f.where || 'Top folder'),
          h('td', { class: 'small', title: f.deleted_at || '' }, f.deleted_at ? ago(f.deleted_at) : ''), h('td', null, f.deleted_by_name || ''),
          h('td', { class: 'nowrap' }, f.purged_at ? h('span', { class: 'chip st-obsolete' }, 'Purged')
            : [f.purge_waiting ? h('span', { class: 'chip st-in_review', style: { marginRight: '6px' } }, 'Purge asked') : null,
              h('button', { class: 'btn sm', disabled: !f.can_restore, title: f.can_restore ? 'Put it back where it was' : f.why_not, onclick: async () => {
                try { const d = await post(`/api/recycle-bin/${f.id}/restore`); toast(`${d.filename} is back.`, 'ok'); changed(); draw(); } catch (e) { fail(e); }
              } }, 'Put back')])))
          : h('tr', null, h('td', { colspan: admin ? 7 : 6 }, h('div', { class: 'empty' }, 'The recycle bin is empty.')))))),
      (r.projects && r.projects.length) ? [
        h('h2', { style: { margin: '18px 0 8px' } }, `Deleted / Scrapped Projects (${r.projects.length})`),
        h('div', { class: 'panel', style: { overflow: 'auto' } }, h('table', { class: 'tbl' },
          h('thead', null, h('tr', null, ['Code', 'Name', 'Files', 'Reason', 'Deleted', 'By', ''].map(t => h('th', null, t)))),
          h('tbody', null, r.projects.map(pr => h('tr', null,
            h('td', { class: 'mono' }, pr.code),
            h('td', null, pr.name || ''),
            h('td', { class: 'num' }, pr.file_count || 0),
            h('td', { class: 'small' }, pr.reason || ''),
            h('td', { class: 'small', title: pr.deleted_at || '' }, pr.deleted_at ? ago(pr.deleted_at) : ''),
            h('td', null, pr.deleted_by_name || ''),
            h('td', { class: 'nowrap' }, h('button', {
              class: 'btn sm',
              onclick: async () => {
                try {
                  const res = await post(`/api/recycle-bin/projects/${pr.id}/restore`, {});
                  toast(`Restored ${res.project.code} (${res.project.restored_files} file(s) put back).`, 'ok');
                  changed();
                  draw();
                } catch (e) { fail(e); }
              },
            }, 'Put back'))))))),
      ] : null,
      admin ? await adminPart(r, draw) : null));
  };
  await draw();
}
