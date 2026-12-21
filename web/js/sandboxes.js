// SPDX-License-Identifier: AGPL-3.0-or-later
// Lightweight Copy-on-Write Sandbox creation, iteration, promote-to-trunk, and archive UI.
import { S, h, clear, icon, get, post, upload, toast, fail, dialog, confirmDlg, stateChip, fmtSize, ago } from './core.js';
import { isBridgeConnected, syncSandboxToDisk } from './bridge.js?v=20261206k';

export function createSandboxDialog({ folderId = null, rootDocumentId = null, label = '' } = {}, onCreated = null) {
  const nameIn = h('input', {
    class: 'input',
    value: label ? `${label}: Experiment` : 'Design Sandbox',
    placeholder: 'e.g. Rear Wing CFD v3 Experiment',
  });
  dialog({
    title: 'Create Copy-on-Write Sandbox',
    body: h('div', { class: 'col', style: { gap: '10px' } },
      h('p', { class: 'small muted', style: { margin: 0 } },
        'Snapshots current version pointers without locking trunk. Iterate freely, then Promote to Trunk or Archive.'),
      h('div', { class: 'field' }, h('label', null, 'Sandbox name'), nameIn)),
    actions: [
      { label: 'Cancel' },
      {
        label: 'Create Sandbox',
        primary: true,
        onClick: async () => {
          if (!nameIn.value.trim()) { toast('Enter a sandbox name', 'err'); return false; }
          try {
            const r = await post('/api/sandboxes', {
              name: nameIn.value.trim(),
              source_folder_id: folderId,
              root_document_id: rootDocumentId,
            });
            toast(`Sandbox "${r.sandbox.name}" created (${r.sandbox.total_files} files)`, 'ok');
            if (onCreated) onCreated(r.sandbox);
            sandboxWorkspaceDialog(r.sandbox.id, onCreated);
          } catch (e) { fail(e); return false; }
        },
      },
    ],
  });
}

export async function sandboxListDialog(folderId, onDone) {
  let list = [];
  try {
    const qs = folderId ? `?folder_id=${folderId}` : '';
    list = (await get(`/api/sandboxes${qs}`)).sandboxes || [];
  } catch (e) { fail(e); return; }

  const host = h('div', { class: 'col', style: { gap: '8px' } });
  if (!list.length) {
    host.appendChild(h('p', { class: 'muted small' }, 'No active sandboxes in this folder yet.'));
  } else {
    for (const sb of list) {
      host.appendChild(h('div', { class: 'panel row wrap', style: { padding: '10px', gap: '8px' } },
        h('div', { style: { flex: 1, minWidth: '180px' } },
          h('b', null, sb.name),
          h('div', { class: 'small muted' }, `${sb.total_files} files · ${sb.dirty_files} modified · ${ago(sb.updated_at)}`)),
        h('button', { class: 'btn sm primary', onclick: () => { sandboxWorkspaceDialog(sb.id, onDone); } }, 'Open')));
    }
  }
  dialog({
    title: 'Sandboxes',
    body: host,
    actions: [
      { label: 'Close' },
      { label: 'New Sandbox…', primary: true, onClick: () => createSandboxDialog({ folderId }, onDone) },
    ],
  });
}

export async function sandboxWorkspaceDialog(sandboxId, onDone) {
  const wrap = h('div', { class: 'col', style: { gap: '10px' } }, h('p', { class: 'muted small' }, 'Loading sandbox…'));
  let sb = null;

  const draw = async () => {
    sb = (await get(`/api/sandboxes/${sandboxId}`)).sandbox;
    clear(wrap);
    wrap.appendChild(h('div', { class: 'row wrap', style: { gap: '8px' } },
      h('span', { class: `chip ${sb.status === 'active' ? 'st-in_work' : sb.status === 'promoted' ? 'st-released' : ''}` }, sb.status),
      h('span', { class: 'small muted' }, `${sb.total_files} files · ${sb.dirty_files} modified`),
      h('span', { class: 'spacer' }),
      sb.status === 'active' ? h('button', {
        class: 'btn sm',
        title: 'Sync sandbox files to C:\\Kosha\\_Sandboxes\\',
        onclick: async () => {
          try {
            const manifest = await get(`/api/sandboxes/${sb.id}/sync-manifest`);
            if (!isBridgeConnected()) {
              toast(`Manifest ready (${manifest.relative_root}). Start VEGAKosha Desktop to sync locally.`, 'info');
              return;
            }
            const res = await syncSandboxToDisk(manifest, S.token);
            toast(`Synced ${res.synced} file(s) to C:\\Kosha\\${res.relative_root.replace(/\//g, '\\')}`, 'ok');
          } catch (e) { fail(e); }
        },
      }, icon('folderOpen', 14), 'Sync to C:\\Kosha') : null,
      sb.status === 'active' ? h('button', {
        class: 'btn sm',
        onclick: async () => {
          if (!await confirmDlg('Archive sandbox', `Archive "${sb.name}"? Trunk files remain untouched.`, 'Archive')) return;
          try { await post(`/api/sandboxes/${sb.id}/archive`, {}); toast('Sandbox archived', 'ok'); await draw(); onDone?.(); } catch (e) { fail(e); }
        },
      }, 'Archive') : null,
      sb.status === 'active' && sb.dirty_files > 0 ? h('button', {
        class: 'btn sm primary',
        onclick: async () => {
          try {
            const res = await post(`/api/sandboxes/${sb.id}/promote`, {});
            toast(`Promoted ${(res.promoted_documents || []).length} file(s) to trunk`, 'ok');
            await draw();
            onDone?.();
          } catch (e) { fail(e); }
        },
      }, icon('release', 14), `Promote to Trunk (${sb.dirty_files})`) : null));

    const tbl = h('table', { class: 'tbl' },
      h('thead', null, h('tr', null, ['File', 'Base Ver', 'Sandbox State', 'Trunk', ''].map(t => h('th', null, t)))),
      h('tbody', null, (sb.files || []).map(sf => h('tr', null,
        h('td', null, h('b', null, sf.filename), sf.comment ? h('div', { class: 'small muted' }, sf.comment) : null),
        h('td', null, `v${sf.base_version}`),
        h('td', null, sf.dirty
          ? h('span', { class: 'chip st-review' }, `Modified (${fmtSize(sf.size)})`)
          : h('span', { class: 'muted small' }, 'Clean pointer')),
        h('td', null, stateChip(sf.trunk_state), sf.trunk_moved ? h('span', { class: 'small sev-warning', style: { marginLeft: '4px' } }, `trunk v${sf.trunk_version}`) : null),
        h('td', { class: 'nowrap' },
          h('a', { class: 'btn sm', href: `/api/sandboxes/${sb.id}/files/${sf.id}/download?access_token=${encodeURIComponent(S.token)}`, download: '' }, 'Get'),
          sb.status === 'active' ? h('button', {
            class: 'btn sm',
            style: { marginLeft: '4px' },
            onclick: () => {
              const inp = h('input', { type: 'file', hidden: true });
              inp.onchange = async () => {
                if (!inp.files?.[0]) return;
                const fd = new FormData();
                fd.append('file', inp.files[0]);
                fd.append('comment', `Updated in sandbox (${inp.files[0].name})`);
                try {
                  await upload(`/api/sandboxes/${sb.id}/files/${sf.id}/checkin`, fd);
                  toast(`Updated ${sf.filename} in sandbox`, 'ok');
                  await draw();
                } catch (e) { fail(e); }
              };
              inp.click();
            },
          }, 'Iterate…') : null)))));
    wrap.appendChild(tbl);
  };

  dialog({ title: 'Design Sandbox', wide: true, body: wrap, actions: [{ label: 'Close' }] });
  draw().catch(fail);
}
