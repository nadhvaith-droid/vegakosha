// SPDX-License-Identifier: AGPL-3.0-or-later
// File details page and item (part master) page.
import {
  S, h, mount, clear, icon, get, post, patch, toast, fail, dialog, confirmDlg, stateChip, typeChip, fmtDate, ago, fmtSize,
  fileUrl, downloadDoc, tabs, can, thumb, STATE_PLAIN, keepDraft,
} from './core.js';
import { openViewer } from './viewer.js';
import { mountRecordPanels } from './deviations.js';
import { drawingCheckBox, ocrBox } from './ai.js';
import { itemBadges, masterPanel, oemPanel } from './itemmaster.js';
import { favButton } from './workbench.js';

const changed = () => window.dispatchEvent(new Event('kosha:changed'));

function stepper(state) {
  const steps = [['in_work', 'In work'], ['in_review', 'In review'], ['released', 'Released']];
  const idx = state === 'obsolete' || state === 'spares_only' ? 3 : steps.findIndex(s => s[0] === state);
  const out = h('div', { class: 'stepper', 'aria-label': `Lifecycle: ${state}` });
  steps.forEach(([k, label], i) => {
    if (i) out.appendChild(h('span', { class: 'line' }));
    const cls = i < idx || (state === 'released' && i === idx) || state === 'obsolete' || state === 'spares_only' ? 'done' : i === idx ? 'cur' : '';
    out.appendChild(h('span', { class: `s ${cls}` }, h('span', { class: 'dot' }, cls === 'done' ? icon('check', 10) : i + 1), label));
  });
  if (state === 'obsolete' || state === 'spares_only') { out.appendChild(h('span', { class: 'line' })); out.appendChild(h('span', { class: 's cur' }, h('span', { class: 'dot' }, '4'), state === 'obsolete' ? 'Obsolete' : 'Spares only')); }
  return out;
}

export async function renderDoc(container, [id], params, { setTitle }) {
  let tab = params.tab || 'overview';
  const load = async () => {
    const d = await get(`/api/documents/${id}`);
    setTitle(d.filename);
    draw(d);
  };
  const draw = d => {
    const A = d.actions;
    const act = (label, ic, key, run, primary) => A[key]?.ok || key === null
      ? h('button', { class: `btn ${primary ? 'primary' : ''}`, onclick: run }, icon(ic, 16), label)
      : h('button', { class: 'btn', disabled: true, title: A[key]?.why }, icon(ic, 16), label);
    const doAct = async (path, body, msg) => { try { await post(`/api/documents/${d.id}/${path}`, body); toast(msg, 'ok'); changed(); load(); } catch (e) { fail(e); } };
    const head = h('div', { class: 'page-head' },
      h('div', { class: 'pv-img light', style: { width: '210px', height: '150px', borderRadius: '8px', border: '1px solid var(--line)', flex: 'none' }, onclick: () => openViewer(d) },
        d.preview_kind ? h('img', { src: fileUrl(d.id, 'preview', d.version), alt: '', style: { maxHeight: '140px' } }) : icon('file', 40)),
      h('div', { style: { flex: 1, minWidth: '280px' } },
        h('div', { class: 'small muted' }, d.path.map(p => p.name).join(' › ')),
        h('h1', { style: { margin: '4px 0', overflowWrap: 'anywhere' } }, d.filename, ' ', favButton('doc', d.id)),
        h('div', { class: 'row wrap' }, typeChip(d.ext), d.part_number ? h('span', { class: 'mono' }, d.part_number) : null,
          h('span', null, d.description), h('span', { class: 'muted' }, `· Rev ${d.revision} · v${d.version}`),
          d.file_uuid ? h('span', { class: 'mono small muted', title: `Immutable File UUID: ${d.file_uuid}` }, d.file_uuid.slice(0, 8)) : null,
          h('span', { class: `chip ${d.workflow_mode === 'controlled' ? 'st-in_review' : 'st-in_work'}` }, d.workflow_mode === 'controlled' ? 'Controlled' : 'Fast-Track'),
          d.released_revision && d.released_revision !== d.revision ? h('span', { class: 'chip st-released' }, `Released Rev ${d.released_revision}`) : null),
        h('div', { style: { marginTop: '10px' } }, stepper(d.state)),
        h('p', { class: 'muted small', style: { margin: '6px 0 0' } }, STATE_PLAIN[d.state]),
        d.returned ? h('div', { class: 'banner err small', style: { marginTop: '10px' } }, icon('warn'), h('div', null, h('b', null, `Sent back by ${d.returned.by} ${ago(d.returned.at)}`), d.returned.comment ? `: ${d.returned.comment}` : '. Ask them what to change.')) : null,
        d.replaced_by ? h('div', { class: 'banner small', style: { marginTop: '10px' } }, icon('info'), h('div', null, 'Spares only. New machines use ', h('a', { href: `#/item/${d.replaced_by.id}` }, d.replaced_by.part_number), ` (${d.replaced_by.description}).`)) : null,
        d.checked_out_by ? h('div', { class: 'banner small', style: { marginTop: '10px' } }, icon('checkout'), h('div', { class: 'row wrap', style: { flex: 1, gap: '8px' } },
          h('span', null, `Checked out by ${d.checked_out_by === S.user.id ? 'you' : d.checked_out_name} ${ago(d.checked_out_at)}`,
            d.machine_name ? ` on ${d.machine_name}` : '', d.lock_reason ? `: "${d.lock_reason}"` : '', '.'),
          A.force_undo_checkout?.ok ? h('button', { class: 'btn sm', onclick: () => forceUndoDialog(d, load) }, icon('unlock', 14), 'Force unlock…') : null)) : null,
        d.local_cache?.stale ? h('div', { class: 'banner err small', style: { marginTop: '10px' } }, icon('warn'), h('div', { class: 'row wrap', style: { flex: 1, gap: '8px' } },
          h('span', null, h('b', null, d.local_cache.stale_label || `Stale Local File (Local: v${d.local_cache.local_version} | Server: v${d.version})`),
            d.local_cache.machine_name ? ` (${d.local_cache.machine_name})` : ''),
          h('button', { class: 'btn sm', onclick: async () => { await downloadDoc(d.id, undefined, 'track=1'); setTimeout(load, 250); } }, icon('download', 14), 'Get Latest'))) : null,
        d.local_cache?.backup_pending ? h('div', { class: 'banner info small', style: { marginTop: '10px' } }, icon('info'), h('div', null, 'Your previous check-out was force-unlocked. Save or move your local copy as a backup before downloading a fresh version.')) : null),
      h('div', { class: 'row wrap', style: { alignSelf: 'flex-start' } },
        h('button', { class: 'btn', onclick: () => openViewer(d) }, icon('cube', 16), 'View'),
        h('button', { class: 'btn', onclick: () => downloadDoc(d.id) }, icon('download', 16), 'Download'),
        act('Check out', 'checkout', 'checkout', () => doAct('checkout', {}, 'Checked out to you'), true),
        A.prototype?.ok ? act('Prototyping', 'edit', 'prototype', () => doAct('state', { to: 'prototyping' }, 'Moved to Prototyping')) : null,
        act('Submit', 'review', 'submit', () => doAct('state', { to: 'in_review' }, 'Submitted for review')),
        act('Release', 'release', 'release', () => (A.release_needs_reason ? releaseWithReason(d, A, doAct) : doAct('state', { to: 'released' }, 'Released')), true),
        A.release?.ok ? h('button', { class: 'btn', title: 'Release this revision and immediately branch the next revision In work', onclick: () => doAct('state', { to: 'released', continue_working: true }, `Released Rev ${d.revision} & started Rev ${A.next_revision}`) }, icon('revise', 16), `Release & start ${A.next_revision}`) : null,
        act(`Revise to ${A.next_revision}`, 'revise', 'revise', async () => {
          if (await confirmDlg('Start a new revision', `Start revision ${A.next_revision}? Revision ${d.revision} stays released.`, 'Start revision')) doAct('revise', {}, `Revision ${A.next_revision} started`);
        }),
        h('a', { class: 'btn ghost', href: `#/files/${d.folder_id}?select=${d.id}` }, icon('kosha', 16), 'Show in folder')));

    const tabItems = [['overview', 'Overview'], ['versions', `Versions (${d.versions.length})`], ['history', 'History'],
      ['where', `Where used (${d.where_used.length})`], ['related', `Related files (${d.related.length})`], ['changes', `Changes (${d.changes.length})`],
      ['changelog', 'Change log'], ['outputs', 'Release outputs']];
    const body = h('div', { class: 'panel', style: { marginTop: '6px' } });
    const setTab = t => { tab = t; drawTab(); };
    const drawTab = () => {
      clear(body);
      body.appendChild(tabs(tabItems, tab, setTab));
      const c = h('div', { class: 'panel-b' });
      body.appendChild(c);
      if (tab === 'overview') overview(c, d, load);
      if (tab === 'versions') versionsTab(c, d, load);
      if (tab === 'history') historyTab(c, d);
      if (tab === 'where') whereTab(c, d);
      if (tab === 'related') c.appendChild(d.related.length ? docTable(d.related) : h('div', { class: 'empty' }, 'No other files share this part number.'));
      if (tab === 'changes') changesTab(c, d);
      if (tab === 'changelog') import('./diffview.js').then(m => m.changeLogTab(c, d)).catch(fail);
      if (tab === 'outputs') outputsTab(c, d).catch(fail);
    };
    drawTab();
    mount(container, h('div', { class: 'page-pad' }, head, body));
    if (S.user.kind !== 'vendor') mountRecordPanels(container.firstChild, 'document', d.id, { revision: d.revision });
  };
  await load();
}

function overview(c, d, reload) {
  const it = d.item;
  const tb = d.meta?.title_block || {};
  const editable = d.actions.edit.ok;
  const desc = h('input', { class: 'input', value: d.description, disabled: !editable, id: 'f-desc' });
  const pn = h('input', { class: 'input mono', value: d.part_number, disabled: !editable, id: 'f-pn' });
  const kept = editable ? keepDraft(`doc.${d.id}.props`, { part_number: pn, description: desc }) : { banner: null, clear() {} };
  const left = h('div', { class: 'col', style: { flex: '1 1 380px', gap: '14px' } },
    h('h2', null, 'File properties'),
    !editable ? h('p', { class: 'muted small', style: { margin: 0 } }, d.actions.edit.why) : null,
    kept.banner,
    h('div', { class: 'form-grid' },
      h('div', { class: 'field' }, h('label', { for: 'f-pn' }, 'Part number'), pn),
      h('div', { class: 'field' }, h('label', { for: 'f-desc' }, 'Description'), desc)),
    editable ? h('div', null, h('button', { class: 'btn primary', onclick: async () => {
      try { await patch(`/api/documents/${d.id}`, { part_number: pn.value, description: desc.value }); kept.clear(); toast('Saved', 'ok'); reload(); } catch (e) { fail(e); }
    } }, 'Save properties')) : null,
    h('dl', { class: 'props' }, [
      ['Type', d.type_label], ['Revision', d.revision], ['Version', d.version], ['Created', fmtDate(d.created_at)], ['Modified', fmtDate(d.updated_at)],
      ['Size', fmtSize(d.versions[0]?.size)],
      d.meta?.units ? ['Drawing units', d.meta.units] : null,
      d.meta?.mesh ? ['Model size', d.meta.mesh.bbox.join(' × ') + ' mm'] : null,
      d.meta?.source ? ['Checked in from', d.meta.source === 'solidworks-addin' ? 'SolidWorks add-in' : d.meta.source] : null,
    ].filter(Boolean).flatMap(([k, v]) => [h('dt', null, k), h('dd', null, String(v))])),
    ocrBox(d, { onApplied: reload, locked: it ? lockedFor(it) : (editable ? {} : { description: d.actions.edit.why }) }),
    /\.(dxf|pdf|slddrw)$/i.test(d.filename) ? drawingCheckBox(d.id) : null,
    d.meta?.preview_note ? h('div', { class: 'banner info small' }, icon('info'), h('div', null, d.meta.preview_note)) : null,
    Object.keys(tb).length ? h('div', null, h('h3', { style: { margin: '6px 0' } }, 'Title block'),
      h('dl', { class: 'props' }, Object.entries(tb).flatMap(([k, v]) => [h('dt', null, k.replace(/_/g, ' ')), h('dd', null, v)]))) : null,
    d.meta?.references?.length ? h('div', null, h('h3', { style: { margin: '6px 0' } }, `Referenced files (${d.meta.references.length})`),
      h('div', { class: 'small mono' }, d.meta.references.join(', '))) : null);
  const right = it ? h('div', { class: 'col', style: { flex: '1 1 320px', gap: '12px' } },
    h('div', { class: 'row' }, h('h2', null, 'Part'), h('span', { class: 'spacer' }), h('a', { class: 'btn sm', href: `#/item/${it.id}` }, 'Open part')),
    h('dl', { class: 'props' }, [
      ['Part number', it.part_number], ['Description', it.description], ['Type', it.item_type], ['Material', it.material || ''],
      ['Make / buy', it.make_buy], ['Unit', it.uom], ['Weight', it.weight_kg ? `${it.weight_kg} kg` : ''],
      ['Released rev', `${it.revision} (${it.state.replace('_', ' ')})`],
      it.item_uuid ? ['Item UUID', h('span', { class: 'mono small muted' }, it.item_uuid)] : null,
    ].filter(Boolean).flatMap(([k, v]) => [h('dt', null, k), h('dd', null, v)])),
    it.standard_part ? h('div', { class: 'banner info small' }, icon('common'), h('div', null, 'Duplicate of standard part ', h('a', { href: `#/item/${it.standard_part.id}` }, it.standard_part.part_number), '.')) : null,
    d.bom ? h('a', { class: 'btn', href: `#/bom/${d.bom.id}` }, icon('bom', 16), `Open BOM rev ${d.bom.revision} (${d.bom.lines} lines)`) :
      d.actions.generate_bom.ok ? h('button', { class: 'btn', onclick: async () => {
        try { const r = await post('/api/boms/generate', { document_id: d.id }); location.hash = `#/bom/${r.bom_id}`; } catch (e) { fail(e); }
      } }, icon('bom', 16), 'Build BOM from this assembly') : null) : null;
  c.appendChild(h('div', { class: 'row wrap', style: { alignItems: 'flex-start', gap: '28px' } }, left, right));
}

// What an accepted AI suggestion may not change for this person (the same rules as the Save button).
function lockedFor(it) {
  if (it.state !== 'released' || can('approver')) return {};
  const why = 'This part is released: only an approver can change its description or material, or start a new revision.';
  return { description: why, material: why };
}

function versionsTab(c, d, reload) {
  c.appendChild(h('table', { class: 'tbl' },
    h('thead', null, h('tr', null, ['Version', 'Revision', 'Checked in', 'By', 'Comment', 'Size', ''].map(t => h('th', null, t)))),
    h('tbody', null, d.versions.map(v => h('tr', null,
      h('td', null, h('b', null, `v${v.version}`), d.local_cache?.local_version === v.version ? [' ', h('span', { class: 'chip st-in_work' }, 'Local')] : null), h('td', null, v.revision, v.superseded_by ? [' ', h('span', { class: 'chip st-superseded', title: 'An older released revision; nobody should make it from this one' }, `Superseded: use Rev ${v.superseded_by}`)] : null), h('td', { class: 'nowrap' }, fmtDate(v.created_at)), h('td', null, v.by),
      h('td', null, v.comment || h('span', { class: 'muted' }, '')), h('td', { class: 'nowrap' }, fmtSize(v.size)),
      h('td', { class: 'nowrap' }, h('div', { class: 'row' },
        v.viewer_kind ? h('button', { class: 'btn sm', onclick: () => openViewer(d, { version: v.version }) }, 'View') : null,
        h('button', { class: 'btn sm', title: `Download v${v.version} to local workspace`, onclick: async () => { await downloadDoc(d.id, v.version, 'track=1'); setTimeout(reload, 250); } }, `Get v${v.version}`))))))));
}

// The stamped PDF, release sheet, and derived CAD/ECAD publish artifacts attached per version.
async function outputsTab(c, d) {
  const draw = (list, artResp) => {
    const arts = artResp?.artifacts || [];
    const jobs = artResp?.jobs || [];
    const remake = can('approver') && ['released', 'spares_only'].includes(d.state)
      ? h('button', { class: 'btn sm', onclick: async e => {
        e.target.disabled = true;
        try {
          const outR = await post(`/api/documents/${d.id}/outputs`);
          draw(outR.outputs, await get(`/api/documents/${d.id}/artifacts`));
          toast('Outputs made again', 'ok');
        } catch (ex) { fail(ex); e.target.disabled = false; }
      } }, icon('refresh', 14), `Make again for Rev ${d.revision}`) : null;
    const canPublish = can('engineer') && ['kicad_sch', 'kicad_pcb', 'sldprt', 'sldasm', 'slddrw', 'step', 'stp'].includes((d.ext || '').toLowerCase());
    const pubBtn = canPublish ? h('button', { class: 'btn sm', onclick: async e => {
      e.target.disabled = true;
      try {
        await post(`/api/documents/${d.id}/publish`, { run_now: true });
        draw(list, await get(`/api/documents/${d.id}/artifacts`));
        toast('Publish job processed', 'ok');
      } catch (ex) { fail(ex); e.target.disabled = false; }
    } }, icon('refresh', 14), 'Publish artifacts') : null;
    mount(c,
      h('div', { class: 'row wrap', style: { marginBottom: '10px' } },
        h('p', { class: 'muted small', style: { margin: 0, flex: 1 } }, 'Made at every release: the PDF stamped "Released: Rev: date: approver", and a release sheet with the files and their fingerprints. Downloads carry "Uncontrolled when printed" and the date; older revisions carry a red Superseded band.'),
        remake, pubBtn),
      list.length ? h('table', { class: 'tbl' },
        h('thead', null, h('tr', null, ['Output', 'Revision', 'Version', 'Made', 'Size', ''].map(t => h('th', null, t)))),
        h('tbody', null, list.map(o => h('tr', null,
          h('td', null, h('b', null, o.label), h('div', { class: 'small muted' }, o.filename)),
          h('td', null, o.revision, o.superseded_by ? [' ', h('span', { class: 'chip st-superseded' }, `Superseded: use Rev ${o.superseded_by}`)] : null),
          h('td', null, `v${o.version}`), h('td', { class: 'nowrap' }, `${fmtDate(o.created_at)}${o.created_by_name ? ' · ' + o.created_by_name : ''}`),
          h('td', null, o.status === 'ok' ? fmtSize(o.size) : h('span', { class: 'sev-warning small' }, o.note)),
          h('td', { class: 'nowrap' }, o.status === 'ok' ? h('div', { class: 'row' },
            h('a', { class: 'btn sm', href: `/api/outputs/${o.id}/file?inline=1&access_token=${encodeURIComponent(S.token)}`, target: '_blank', rel: 'noopener' }, 'Open'),
            h('a', { class: 'btn sm', href: `/api/outputs/${o.id}/file?access_token=${encodeURIComponent(S.token)}`, download: '' }, 'Download')) : null)))))
        : h('div', { class: 'empty' }, ['released', 'spares_only'].includes(d.state) || d.versions.some(v => v.superseded_by)
          ? 'No outputs yet. This file was released before outputs were made; an approver can make them now.'
          : 'Outputs are made when this file is released.'),
      h('h3', { style: { margin: '18px 0 8px' } }, `Derived CAD & ECAD Artifacts (${arts.length})`),
      arts.length ? h('table', { class: 'tbl' },
        h('thead', null, h('tr', null, ['Artifact', 'File', 'Ver / Rev', 'Watermark', 'Size', ''].map(t => h('th', null, t)))),
        h('tbody', null, arts.map(a => h('tr', null,
          h('td', null, h('b', null, a.label)),
          h('td', { class: 'mono small' }, a.filename),
          h('td', null, `v${a.version} · Rev ${a.revision}`),
          h('td', { class: 'small muted' }, a.watermark_text || ''),
          h('td', { class: 'nowrap' }, fmtSize(a.size)),
          h('td', { class: 'nowrap' }, h('a', { class: 'btn sm', href: `/api/artifacts/${a.id}/download?access_token=${encodeURIComponent(S.token)}`, download: '' }, 'Download'))))))
        : h('div', { class: 'empty small' }, 'No derived artifacts yet. Submitting for review or releasing queues KiCad / MCAD export jobs automatically.'),
      jobs.length ? h('div', { class: 'small muted', style: { marginTop: '10px' } },
        `Recent publish jobs: ${jobs.slice(0, 5).map(j => `#${j.id} ${j.job_type} (${j.status})`).join(' · ')}`) : null);
  };
  const [outR, artR] = await Promise.all([
    get(`/api/documents/${d.id}/outputs`),
    get(`/api/documents/${d.id}/artifacts`),
  ]);
  draw(outR.outputs, artR);
}

function historyTab(c, d) {
  c.appendChild(h('div', { class: 'timeline' }, d.events.map(e => h('div', { class: 'tl' }, h('span', { class: `dot ${e.to_state}` }),
    h('div', null, h('div', null, h('b', null, `Revision ${e.revision}: ${({ in_work: 'In work', in_review: 'In review', released: 'Released', spares_only: 'Spares only', obsolete: 'Obsolete' })[e.to_state]}`),
      e.change_number ? [' · ', h('a', { href: `#/change/${e.change_order_id}` }, e.change_number)] : null),
    h('div', { class: 'small muted' }, `${e.by} · ${fmtDate(e.at)}`), e.comment ? h('div', { class: 'small' }, e.comment) : null)))));
}

function whereTab(c, d) {
  c.appendChild(d.where_used.length ? h('table', { class: 'tbl' },
    h('thead', null, h('tr', null, ['Assembly', 'Description', 'BOM revision', 'Qty'].map(t => h('th', null, t)))),
    h('tbody', null, d.where_used.map(w => h('tr', { class: 'clickable', onclick: () => { location.hash = `#/bom/${w.bom_id}`; } },
      h('td', { class: 'mono' }, w.part_number), h('td', null, w.description), h('td', null, `${w.bom_revision} (${w.bom_state})`), h('td', { class: 'num' }, w.qty)))))
    : h('div', { class: 'empty' }, d.item ? 'Not used in any BOM yet.' : 'This file has no part number, so it cannot be used in a BOM.'));
}

function changesTab(c, d) {
  c.appendChild(h('div', { class: 'row', style: { marginBottom: '10px' } },
    S.user.kind === 'vendor' || !S.features?.ecrs ? null : h('button', { class: 'btn', onclick: () => import('./ecr.js').then(m => m.raiseRequestDialog(d)) }, icon('review', 16), 'Raise change request'),
    S.user.kind === 'vendor' || !can('engineer') ? null : h('button', { class: 'btn', disabled: !['released', 'spares_only'].includes(d.state),
      title: ['released', 'spares_only'].includes(d.state) ? 'Send a link to a customer or supplier' : 'Only released files are shared outside the company',
      onclick: () => import('./share.js').then(m => m.shareDialog([d])) }, icon('external', 16), 'Share outside'),
    S.user.kind === 'vendor' || !can('engineer') || !S.features?.transmittals ? null : h('button', { class: 'btn', disabled: !['released', 'spares_only'].includes(d.state),
      title: ['released', 'spares_only'].includes(d.state) ? 'Send this revision to a supplier or customer, with a numbered record' : 'Only released files are sent outside the company',
      onclick: () => import('./transmittals.js').then(m => m.sendDialog([d])) }, icon('external', 16), 'Send to vendor'),
    can('engineer') ? h('button', { class: 'btn', onclick: () => import('./changes.js').then(m => m.newChangeDialog([d.id])) }, icon('plus', 16), 'New change order') : null));
  c.appendChild(d.changes.length ? h('table', { class: 'tbl' }, h('tbody', null, d.changes.map(x => h('tr', { class: 'clickable', onclick: () => { location.hash = `#/change/${x.id}`; } },
    h('td', { class: 'mono' }, x.number), h('td', null, x.title), h('td', null, x.action), h('td', null, h('span', { class: `chip st-${x.state}` }, x.state))))))
    : h('div', { class: 'empty' }, 'No change orders mention this file.'));
}

export function docTable(docs) {
  return h('table', { class: 'tbl' }, h('tbody', null, docs.map(x => h('tr', { class: 'clickable', onclick: () => { location.hash = `#/doc/${x.id}`; } },
    h('td', { style: { width: '52px' } }, thumb(x, 'mini')), h('td', null, x.filename), h('td', null, typeChip(x.ext)), h('td', null, `Rev ${x.revision}`), h('td', null, stateChip(x.state))))));
}

function forceUndoDialog(d, reload) {
  const reason = h('input', { class: 'input', id: 'fu-reason', placeholder: 'e.g. Teammate out of office: releasing lock' });
  const keep = h('input', { type: 'checkbox', checked: true });
  dialog({
    title: `Force unlock ${d.filename}`,
    body: h('div', { class: 'col', style: { gap: '10px' } },
      h('p', { style: { margin: 0, lineHeight: 1.5 } }, `Currently checked out by ${d.checked_out_name}${d.machine_name ? ` on ${d.machine_name}` : ''}. ${d.checked_out_name} will be notified automatically.`),
      h('div', { class: 'field' }, h('label', { for: 'fu-reason' }, 'Reason'), reason),
      h('label', { class: 'check' }, keep, "Keep displaced user's unsaved local copy as a backup file")),
    actions: [{ label: 'Cancel' }, { label: 'Force unlock', primary: true, onClick: async () => {
      try {
        await post(`/api/documents/${d.id}/undo-checkout`, { force: true, keep_local_backup: keep.checked, reason: reason.value.trim() });
        toast('Lock released and user notified', 'ok');
        await reload();
      } catch (e) { fail(e); return false; }
    } }],
  });
}

function releaseWithReason(d, A, doAct) {
  const reason = h('textarea', { class: 'input', id: 'rl-reason', rows: 3 });
  dialog({
    title: `Release ${d.filename}`,
    body: h('div', { class: 'col', style: { gap: '10px' } },
      h('p', { style: { margin: 0, lineHeight: 1.5 } }, A.release_why || 'Write why this is released.'),
      h('div', { class: 'field' }, h('label', { for: 'rl-reason' }, 'Reason (kept in the audit log)'), reason)),
    actions: [{ label: 'Cancel' }, { label: 'Release', primary: true, onClick: async () => {
      if (reason.value.trim().length < 5) { toast('Write a short reason first.', 'err'); return false; }
      await doAct('state', { to: 'released', reason: reason.value.trim() }, 'Released');
    } }],
  });
}

// ------------------------------------------------------------------ item page
export async function renderItem(container, [id], _p, { setTitle }) {
  const load = async () => {
    const r = await get(`/api/items/${id}`);
    const it = r.item;
    setTitle(it.part_number);
    const f = {};
    const field = (key, label, el) => { f[key] = el; el.id = `it-${key}`; return h('div', { class: 'field' }, h('label', { for: el.id }, label), el); };
    const sel = (key, opts) => h('select', { class: 'input' }, opts.map(([v, l]) => h('option', { value: v, selected: it[key] === v }, l)));
    const editable = can('engineer');
    mount(container, h('div', { class: 'page-pad' },
      h('div', { class: 'page-head' }, h('div', { style: { flex: 1 } }, h('div', { class: 'small muted' }, 'Part'),
        h('h1', { class: 'mono' }, it.part_number, ' ', favButton('item', it.id)), h('div', { class: 'sub' }, it.description),
        h('div', { class: 'row', style: { marginTop: '8px' } }, stateChip(it.state), h('span', { class: 'muted' }, `Revision ${it.revision} · ${it.item_type} · ${it.make_buy}`), ...itemBadges(r))),
      S.user.kind === 'vendor' ? null : h('button', { class: 'btn', id: 'item-qr', title: 'A QR code for the job card or nameplate; scanning it opens the released drawing in the shop view', onclick: () => import('./shop.js').then(m => m.qrLabelDialog(it)).catch(fail) }, icon('qr', 16), 'Print QR label'),
      can('engineer') ? h('button', { class: 'btn', title: 'Start a new design from this one, with new part numbers', onclick: () => import('./copydesign.js').then(m => m.copyDesignDialog({ item_id: it.id })).catch(fail) }, icon('copy', 16), 'Copy design…') : null),
      r.standard_part ? h('div', { class: 'banner info', style: { marginBottom: '14px' } }, icon('common'), h('div', null, 'This part is a duplicate of standard part ', h('a', { href: `#/item/${r.standard_part.id}` }, r.standard_part.part_number), ` (${r.standard_part.description}). Use it in new designs.`)) : null,
      r.duplicates.length ? h('div', { class: 'banner ok', style: { marginBottom: '14px' } }, icon('common'), h('div', null, `Standard part. It replaces: ${r.duplicates.map(x => x.part_number).join(', ')}.`)) : null,
      h('div', { class: 'grid-cards' },
        h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', null, 'Properties')), h('div', { class: 'panel-b col', style: { gap: '12px' } },
          h('div', { class: 'form-grid' },
            field('description', 'Description', h('input', { class: 'input', value: it.description, disabled: !editable })),
            field('material', 'Material', h('input', { class: 'input', value: it.material, disabled: !editable })),
            field('uom', 'Unit of measure', h('input', { class: 'input', value: it.uom, disabled: !editable })),
            field('weight_kg', 'Weight (kg)', h('input', { class: 'input', type: 'number', step: 'any', value: it.weight_kg ?? '', disabled: !editable })),
            field('make_buy', 'Make or buy', sel('make_buy', [['make', 'Make (manufactured)'], ['buy', 'Buy (purchased)']])),
            field('item_type', 'Type', sel('item_type', [['part', 'Part'], ['assembly', 'Assembly']])),
            field('item_group', 'Item group', h('input', { class: 'input', value: it.item_group, disabled: !editable, placeholder: 'Optional item group' }))),
          editable ? h('div', null, h('button', { class: 'btn primary', onclick: async () => {
            const body = {}; for (const [k, el] of Object.entries(f)) body[k] = el.value;
            try { await patch(`/api/items/${it.id}`, body); toast('Saved', 'ok'); load(); } catch (e) { fail(e); }
          } }, 'Save')) : null)),
        masterPanel(r, load),
        S.features?.oem_refs ? oemPanel(r, load) : null,
        h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', null, `Files (${r.documents.length})`)),
          r.documents.length ? docTable(r.documents) : h('div', { class: 'empty' }, 'No files yet (purchased parts often have none).')),
        h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', null, 'BOMs'), h('span', { class: 'spacer' }),
          can('engineer') ? h('button', { class: 'btn sm', onclick: async () => { try { const x = await post('/api/boms', { item_id: it.id }); location.hash = `#/bom/${x.bom_id}`; } catch (e) { fail(e); } } }, icon('plus', 14), 'New BOM') : null),
          r.boms.length ? h('table', { class: 'tbl' }, h('tbody', null, r.boms.map(b => h('tr', { class: 'clickable', onclick: () => { location.hash = `#/bom/${b.id}`; } },
            h('td', null, `Revision ${b.revision}`), h('td', null, h('span', { class: `chip st-${b.state === 'released' ? 'released' : 'draft'}` }, b.state)), h('td', { class: 'muted' }, ago(b.updated_at))))))
            : h('div', { class: 'empty' }, 'No BOM.')),
        h('section', { class: 'panel' }, h('div', { class: 'panel-h' }, h('h2', null, `Where used (${r.where_used.length})`)),
          r.where_used.length ? h('table', { class: 'tbl' }, h('tbody', null, r.where_used.map(w => h('tr', { class: 'clickable', onclick: () => { location.hash = `#/bom/${w.bom_id}`; } },
            h('td', { class: 'mono' }, w.part_number), h('td', null, w.description), h('td', { class: 'num' }, `× ${w.qty}`)))))
            : h('div', { class: 'empty' }, 'Not used in any BOM.')))));
    if (S.user.kind !== 'vendor') {      // a vendor account sees the part and its files only
      mountRecordPanels(container.firstChild, 'item', it.id);
      import('./inputs.js').then(m => m.addItemInputs(container, it)).catch(fail);   // Inputs section (inputs library)
    }
  };
  await load();
  void dialog;
}
