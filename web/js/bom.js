// SPDX-License-Identifier: AGPL-3.0-or-later
// Engineering BOMs: list, indented editor, validation, import, compare.
import { S, h, mount, clear, icon, get, post, put, patch, toast, fail, dialog, confirmDlg, contextMenu, stateChip, revStamp, ago, upload, can, debounce, drafts, draftBanner, makeSplitter } from './core.js';
import { bomDeviations, lineDeviationChips, mountRecordPanels } from './deviations.js';
import { favButton } from './workbench.js';
import { mountGrid, isoDate } from './grid.js';
import { downloadWithProgress } from './progress.js';

const changed = () => window.dispatchEvent(new Event('kosha:changed'));

export async function renderBoms(container, _m, _p, { setTitle }) {
  setTitle('Engineering BOMs');
  const r = await get('/api/boms');
  let stateFilter = '';
  let selectedId = null;
  let masterGrid = null;
  let detailGrid = null;

  const q = h('input', { class: 'input', type: 'search', placeholder: 'Filter part number or description...', 'aria-label': 'Filter BOMs', style: { width: '280px', height: '28px', minHeight: '28px' } });
  const tabs = h('div', { class: 'md-tabs', role: 'group', 'aria-label': 'BOM state' });
  const masterHost = h('div', { class: 'md-master' });
  const detail = h('aside', { class: 'md-detail', hidden: true, 'aria-label': 'BOM inspector' });
  const body = h('div', { class: 'md-body' });
  const defaultDetailW = Math.max(440, Math.min(1100, Math.round((container.clientWidth || 1280) * 0.56)));
  const sep = makeSplitter({ key: 'bom-detail', cssVar: '--md-detail-w', container: body, defaultPx: defaultDetailW, min: 440, max: 1100, invert: true });
  body.append(masterHost, sep, detail);

  const closeDetail = () => {
    selectedId = null;
    if (detailGrid) { detailGrid.destroy(); detailGrid = null; }
    detail.hidden = true;
    body.classList.remove('with-detail');
  };

  const openDetail = async b => {
    selectedId = b.id;
    detail.hidden = false;
    body.classList.add('with-detail');
    if (detailGrid) { detailGrid.destroy(); detailGrid = null; }
    mount(detail,
      h('div', { class: 'md-detail-h' },
        h('span', { class: 'mono', style: { fontWeight: 600 } }, b.part_number),
        h('span', { class: 'ellipsis muted small', style: { flex: 1 } }, b.description),
        h('a', { class: 'btn sm', href: `#/bom/${b.id}`, title: 'Open full-screen BOM editor' }, icon('external', 13), 'Full screen'),
        h('button', { class: 'btn ghost icon', 'aria-label': 'Close inspector', onclick: closeDetail }, icon('x', 15))),
      h('div', { class: 'md-detail-b muted small' }, 'Loading BOM lines...'));
    try {
      const d = await get(`/api/boms/${b.id}`);
      if (selectedId !== b.id) return;
      const rows = (d.tree && d.tree.length ? d.tree : d.lines || []);
      const totalCost = rows.reduce((acc, l) => acc + (Number(l.unit_price || 0) * Number(l.quantity || 0)), 0);
      const exportBtn = h('button', {
        class: 'btn sm',
        onclick: e => {
          const rect = e.currentTarget.getBoundingClientRect();
          const dl = url => {
            const a = h('a', { href: url, download: '' });
            document.body.appendChild(a); a.click(); a.remove();
          };
          const tok = encodeURIComponent(S.token);
          contextMenu(rect.left, rect.bottom + 4, [
            { label: 'Excel (.xlsx)', icon: 'download', run: () => dl(`/api/boms/${b.id}/export?format=xlsx&access_token=${tok}`) },
            { label: 'McMaster Order CSV', icon: 'download', run: () => dl(`/api/boms/${b.id}/purchasing-export?format=mcmaster&access_token=${tok}`) },
            { label: 'DigiKey / Mouser BOM CSV', icon: 'download', run: () => dl(`/api/boms/${b.id}/purchasing-export?format=digikey&access_token=${tok}`) },
            { label: 'JLCPCB / PCBWay ZIP', icon: 'download', run: () => dl(`/api/boms/${b.id}/purchasing-export?format=jlcpcb&access_token=${tok}`) },
          ]);
        },
      }, icon('download', 13), 'Export BOM ▾');

      const linesHost = h('div', { class: 'md-detail-grid' });
      mount(detail,
        h('div', { class: 'dc-banner' },
          h('div', { class: 'dc-banner-top' },
            icon('bom', 16, 'ft-ic ft-asm'),
            h('span', { class: 'dc-title' }, d.bom.description || d.bom.part_number),
            exportBtn,
            h('a', { class: 'btn primary sm', href: `#/bom/${b.id}`, title: 'Open full-screen BOM editor' }, icon('external', 13), 'Edit'),
            h('button', { class: 'btn ghost icon', 'aria-label': 'Close inspector', onclick: closeDetail }, icon('x', 15))),
          h('div', { class: 'dc-banner-meta' },
            h('span', { class: 'mono', style: { fontWeight: 600, color: 'var(--ink)' } }, d.bom.part_number),
            revStamp(d.bom.revision),
            stateChip(d.bom.state === 'released' ? 'released' : 'draft', d.bom.state === 'released' ? 'Released' : 'Draft'))),
        h('div', { class: 'md-detail-b' },
          h('div', { class: 'dc-spec' },
            h('div', { class: 'dc-lbl' }, 'Lines'),
            h('div', { class: 'dc-val mono' }, String(rows.length)),
            h('div', { class: 'dc-lbl' }, 'Source'),
            h('div', { class: 'dc-val' }, sourceLabel(d.bom.source)),
            h('div', { class: 'dc-lbl' }, 'Est. cost'),
            h('div', { class: 'dc-val mono' }, totalCost > 0 ? `$${totalCost.toFixed(2)}` : '')),
          linesHost));

      detailGrid = mountGrid(linesHost, {
        rowData: rows,
        autoSize: false,
        emptyText: 'No BOM lines yet. Open the editor to add parts.',
        columnDefs: [
          {
            headerName: 'Part Number',
            field: 'part_number',
            width: 122,
            minWidth: 116,
            cellClass: 'ag-cell-mono',
            valueGetter: p => p.data?.part_number || p.data?.mpn || '',
            cellStyle: p => ({ paddingLeft: `${8 + (p.data?.depth || 0) * 12}px` }),
          },
          { headerName: 'Description', field: 'description', flex: 1.6, minWidth: 185, valueGetter: p => p.data?.description || p.data?.value || '' },
          { headerName: 'Make/Buy', field: 'make_or_buy', width: 84, minWidth: 78, valueFormatter: p => { const v = String(p.value || p.data?.make_buy || '').trim(); return v ? v.charAt(0).toUpperCase() + v.slice(1) : ''; } },
          {
            headerName: 'Vendor / Status',
            width: 116,
            minWidth: 100,
            valueGetter: p => [p.data?.vendor_name, p.data?.order_status && p.data.order_status !== 'Not Ordered' ? p.data.order_status : ''].filter(Boolean).join(' · '),
          },
          { headerName: 'Qty', field: 'quantity', width: 54, minWidth: 48, headerClass: 'ag-right-aligned-header', cellClass: 'ag-cell-num', valueFormatter: p => (p.value ?? p.data?.qty ?? 1) },
          { headerName: 'Unit $', field: 'unit_price', width: 72, minWidth: 68, headerClass: 'ag-right-aligned-header', cellClass: 'ag-cell-num', valueFormatter: p => (p.value != null && p.value !== '' ? `$${Number(p.value).toFixed(2)}` : '') },
        ],
      });
    } catch (e) { fail(e); }
  };

  const filtered = () => {
    const f = q.value.toLowerCase();
    return (r.boms || []).filter(b => (!stateFilter || (stateFilter === 'released' ? b.state === 'released' : b.state !== 'released'))
      && (!f || `${b.part_number} ${b.description}`.toLowerCase().includes(f)));
  };

  const drawTabs = () => mount(tabs, [['', 'All'], ['draft', 'Draft'], ['released', 'Released']].map(([k, l]) =>
    h('button', { type: 'button', 'aria-pressed': String(stateFilter === k), onclick: () => { stateFilter = k; drawTabs(); masterGrid.setRowData(filtered()); } }, l)));

  q.addEventListener('input', () => masterGrid.setRowData(filtered()));
  const bar = h('div', { class: 'md-bar' },
    tabs,
    q,
    h('span', { class: 'spacer' }),
    can('engineer') ? h('button', { class: 'btn primary sm', onclick: newBomDialog }, icon('plus', 14), 'New BOM') : null);
  mount(container, h('div', { class: 'md-wrap' }, bar, body));
  drawTabs();

  masterGrid = mountGrid(masterHost, {
    rowData: filtered(),
    autoSize: false,
    emptyText: 'No BOMs match this filter.',
    getRowId: p => String(p.data.id),
    columnDefs: [
      { headerName: 'Assembly', field: 'part_number', width: 124, minWidth: 114, cellClass: 'ag-cell-mono' },
      { headerName: 'Description', field: 'description', flex: 1, minWidth: 150, cellClass: 'ag-cell-primary' },
      { headerName: 'Rev', field: 'revision', width: 68, minWidth: 64, cellRenderer: p => revStamp(p.value) },
      {
        headerName: 'State',
        field: 'state',
        width: 106,
        minWidth: 100,
        cellRenderer: p => stateChip(p.value === 'released' ? 'released' : 'draft', p.value === 'released' ? 'Released' : 'Draft'),
      },
      { headerName: 'Lines', field: 'lines', width: 62, minWidth: 58, headerClass: 'ag-right-aligned-header', cellClass: 'ag-cell-num' },
      { headerName: 'Source', field: 'source', width: 124, minWidth: 110, cellClass: 'ag-cell-sec', valueFormatter: p => sourceLabel(p.value) },
      { headerName: 'Updated', field: 'updated_at', width: 104, minWidth: 100, cellClass: 'ag-cell-sec', valueFormatter: p => isoDate(p.value) },
    ],
    onRowClicked: ev => { if (ev.data) openDetail(ev.data); },
    onRowDoubleClicked: ev => { if (ev.data) location.hash = `#/bom/${ev.data.id}`; },
  });

  return () => {
    if (masterGrid) masterGrid.destroy();
    if (detailGrid) detailGrid.destroy();
  };
}

// The whole tree as one ZIP with a transmittal list, for a consultant or vendor.
function packAndGo(b) {
  const released = h('input', { type: 'checkbox', checked: true });
  dialog({ title: `Pack and Go: ${b.part_number} rev ${b.revision}`, body: [
    h('p', { style: { marginTop: 0 } }, 'Every file of every part in this BOM, in one ZIP with a transmittal list of revisions and fingerprints. To send it outside the company with a record, use Send to vendor on the released files instead.'),
    h('label', { class: 'check' }, released, 'Released files only')],
  actions: [{ label: 'Cancel' }, { label: 'Download ZIP', primary: true, onClick: () => {
    downloadWithProgress({
      title: `Pack & Go: ${b.part_number} Rev ${b.revision}`,
      url: `/api/boms/${b.id}/pack-and-go?${released.checked ? 'released=1&' : ''}access_token=${encodeURIComponent(S.token)}`,
      filename: `${b.part_number}_Rev${b.revision}_PackAndGo.zip`,
      steps: ['Collect referenced files & transmittal list', 'Stream ZIP archive bytes', 'Save ZIP to disk'],
    });
  } }] });
}

const sourceLabel = s => ({ solidworks: 'SolidWorks add-in', kicad: 'KiCad schematic', file_references: 'Assembly file', import: 'Imported table', manual: 'Manual' })[s] || s;
const PROCESSES = ['COTS', 'CNC', 'Waterjet/Laser', '3D Print', 'Sheet Metal', 'Composite', 'PCB Fab', 'PCBA'];
const ORDER_STATUSES = ['Not Ordered', 'Requested', 'Ordered', 'Shipped', 'Received'];
const HARDWARE_STATUSES = [
  ['unset', 'Unset'],
  ['on_hand', 'On hand'],
  ['missing_unaccounted', 'Missing / unaccounted'],
  ['remake_needed', 'Remake needed'],
  ['to_order', 'To order'],
];

export function itemPicker(onPick, placeholder = 'Type a part number or description') {
  const inp = h('input', { class: 'input', placeholder, 'aria-label': 'Find part', autocomplete: 'off' });
  const list = h('div', { style: { maxHeight: '220px', overflow: 'auto', border: '1px solid var(--line)', borderRadius: '6px', marginTop: '6px' } });
  const search = debounce(async () => {
    const r = await get(`/api/items?q=${encodeURIComponent(inp.value.trim())}&limit=30`);
    mount(list, r.items.length ? r.items.map(it => h('button', { class: 'list-row', style: { width: '100%', border: 0, background: 'transparent', textAlign: 'left', cursor: 'pointer' }, onclick: () => onPick(it) },
      h('span', { class: 'mono', style: { minWidth: '140px' } }, it.part_number), h('span', { class: 'ellipsis', style: { flex: 1 } }, it.description), stateChip(it.state)))
      : h('div', { class: 'empty small' }, 'No matching part.'));
  }, 200);
  inp.addEventListener('input', search);
  search();
  return h('div', null, inp, list);
}

function newBomDialog() {
  let picked = null;
  const label = h('div', { class: 'small' }, 'Pick the assembly this BOM belongs to.');
  const pn = h('input', { class: 'input mono', placeholder: 'e.g. ASM-200-000', id: 'nb-pn' });
  const ds = h('input', { class: 'input', placeholder: 'e.g. MAIN ASSEMBLY', id: 'nb-ds' });
  dialog({ title: 'New BOM', body: [label, itemPicker(it => { picked = it; label.textContent = `Selected: ${it.part_number} ${it.description}`; }),
    h('div', { class: 'muted small' }, 'Or make a new assembly part number:'),
    h('div', { class: 'form-grid' }, h('div', { class: 'field' }, h('label', { for: 'nb-pn' }, 'Part number'), pn), h('div', { class: 'field' }, h('label', { for: 'nb-ds' }, 'Description'), ds))],
  actions: [{ label: 'Cancel' }, { label: 'Create BOM', primary: true, onClick: async () => {
    const body = picked ? { item_id: picked.id } : { part_number: pn.value.trim(), description: ds.value.trim() };
    if (!body.item_id && !body.part_number) { toast('Pick an assembly or type a part number', 'err'); return false; }
    const r = await post('/api/boms', body);
    location.hash = `#/bom/${r.bom_id}`;
  } }] });
}

export async function renderBom(container, [id], _p, { setTitle }) {
  let data, edits = null, view = 'indented', showHwAudit = false;
  const draftKey = `bom.${id}`;            // unsaved line edits, kept in this browser until saved or discarded
  const collapsed = new Set();
  const load = async () => { data = await get(`/api/boms/${id}`); data.devs = await bomDeviations(id); edits = null; setTitle(`BOM ${data.bom.part_number}`); draw(); };

  const draw = () => {
    const b = data.bom;
    const draft = b.state !== 'released';
    const eng = can('engineer') && draft;
    if (edits && eng) drafts.set(draftKey, edits);
    const errors = data.issues.filter(i => i.severity === 'error').length;
    const warns = data.issues.filter(i => i.severity === 'warning').length;
    const revSel = h('select', { class: 'input', style: { width: 'auto' }, 'aria-label': 'BOM revision', onchange: e => { location.hash = `#/bom/${e.target.value}`; } },
      data.revisions.map(r => h('option', { value: r.id, selected: r.id === b.id }, `Revision ${r.revision} (${r.state})`)));
    const head = h('div', { class: 'page-head' },
      h('div', { style: { flex: 1, minWidth: '300px' } }, h('div', { class: 'small muted' }, 'Engineering BOM'),
        h('h1', null, h('a', { href: `#/item/${b.item_id}`, class: 'mono', style: { color: 'inherit', textDecoration: 'none' } }, b.part_number), ' ', h('span', { style: { fontWeight: 400 } }, b.description), ' ', favButton('bom', b.id)),
        h('div', { class: 'row wrap', style: { marginTop: '8px' } }, revSel,
          h('span', { class: `chip st-${draft ? 'draft' : 'released'}` }, draft ? 'Draft: can be edited' : 'Released: locked'),
          h('span', { class: 'muted small' }, `Source: ${sourceLabel(b.source)} · updated ${ago(b.updated_at)}`),
          data.assembly_document ? h('a', { class: 'small', href: `#/doc/${data.assembly_document.id}` }, data.assembly_document.filename) : null)),
      h('div', { class: 'row wrap', style: { alignSelf: 'flex-start' } },
        eng && data.assembly_document ? h('button', { class: 'btn', title: 'Rebuild from the SolidWorks assembly', onclick: regenerate }, icon('refresh', 16), 'Rebuild from model') : null,
        eng ? h('button', { class: 'btn', onclick: importDlg }, icon('upload', 16), 'Import SolidWorks BOM') : null,
        h('button', { class: 'btn', onclick: () => compareDlg() }, icon('layers', 16), 'Compare'),
        h('a', { class: 'btn', href: `#/bom-view/${b.item_id}` }, 'Views and cost'),
        h('button', { class: 'btn', onclick: () => packAndGo(b) }, icon('download', 16), 'Pack and Go'),
        h('a', { class: 'btn', href: `/api/boms/${b.id}/export?format=xlsx&access_token=${encodeURIComponent(S.token)}` }, icon('download', 16), 'Excel'),
        h('a', { class: 'btn', href: `/api/boms/${b.id}/purchasing-export?format=mcmaster&access_token=${encodeURIComponent(S.token)}`, download: '' }, icon('download', 16), 'McMaster CSV'),
        h('a', { class: 'btn', href: `/api/boms/${b.id}/purchasing-export?format=digikey&access_token=${encodeURIComponent(S.token)}`, download: '' }, icon('download', 16), 'DigiKey/Mouser'),
        h('a', { class: 'btn', href: `/api/boms/${b.id}/purchasing-export?format=jlcpcb&access_token=${encodeURIComponent(S.token)}`, download: '' }, icon('download', 16), 'JLCPCB ZIP'),
        draft && can('approver') ? h('button', { class: 'btn primary', disabled: errors > 0, title: errors ? 'Fix the errors first' : 'Lock this BOM and release it', onclick: release }, icon('release', 16), 'Release BOM') : null));

    const lines = edits || data.lines.map(l => ({ ...l }));
    const hasEcad = lines.some(l => l.refdes || l.mpn || l.footprint) || data.tree.some(l => l.refdes || l.mpn || l.footprint);
    const hasCfg = lines.some(l => l.configuration_name) || data.tree.some(l => l.configuration_name);
    const tableWrap = h('div', { class: 'panel', style: { overflow: 'auto', flex: '1 1 640px', minWidth: 0 } });
    const viewSeg = h('div', { class: 'seg' }, [['indented', 'Indented'], ['flat', 'This level']].map(([k, l]) =>
      h('button', { 'aria-pressed': String(view === k), onclick: () => { view = k; draw(); } }, l)));
    const toolbar = h('div', { class: 'panel-h' }, viewSeg, h('span', { class: 'muted small' }, `${data.lines.length} lines on this level · ${data.tree.length} rows in total`),
      h('label', { class: 'check small', style: { marginLeft: '10px' }, title: 'Optional legacy overhaul audit tag (no stock/warehouse tracking)' },
        h('input', { type: 'checkbox', checked: showHwAudit, onchange: e => { showHwAudit = e.target.checked; draw(); } }),
        'Hardware Audit'),
      h('span', { class: 'spacer' }),
      eng ? h('button', { class: 'btn sm', onclick: () => addLineDlg(lines) }, icon('plus', 14), 'Add part') : null,
      eng ? h('button', { class: 'btn sm', onclick: () => quickCotsDlg() }, icon('plus', 14), 'Quick-Add COTS') : null,
      edits ? h('button', { class: 'btn sm', onclick: () => { edits = null; drafts.clear(draftKey); draw(); } }, 'Discard changes') : null,
      edits ? h('button', { class: 'btn sm primary', onclick: () => save(lines) }, icon('check', 14), 'Save changes') : null);
    tableWrap.appendChild(toolbar);
    const kept = eng && !edits ? draftBanner(draftKey, v => { edits = v; draw(); }) : null;
    if (kept) tableWrap.appendChild(h('div', { style: { padding: '10px 12px 0' } }, kept));

    const issuesBy = {};
    for (const i of data.issues) (issuesBy[i.part_number] = issuesBy[i.part_number] || []).push(i);
    const cols = [
      '', 'Find', 'Part number', 'Description', 'Qty', view === 'indented' ? 'Total' : null,
      hasEcad ? 'RefDes' : null, hasEcad ? 'Value' : null, hasEcad ? 'Footprint' : null, hasEcad ? 'MPN' : null,
      hasCfg ? 'Config' : null,
      'Unit', 'Material', 'Make/Process', 'Vendor / SKU', 'Unit $', 'Status', showHwAudit ? 'Hardware' : null, 'Budget', 'Rev', 'State', '',
    ].filter(c => c !== null);
    const tbody = h('tbody');
    if (view === 'flat' || edits) {
      lines.forEach((l, i) => tbody.appendChild(lineRow(l, 1, i, lines, eng, issuesBy, false, undefined, { hasEcad, hasCfg })));
    } else {
      let hideBelow = null;
      for (const r of data.tree) {
        if (hideBelow !== null && r.level > hideBelow) continue;
        hideBelow = null;
        const key = r.path;
        if (collapsed.has(key)) hideBelow = r.level;
        tbody.appendChild(lineRow(r, r.level, data.lines.findIndex(l => l.id === r.id), lines, eng && r.level === 1, issuesBy, true, key, { hasEcad, hasCfg }));
      }
    }
    if (!tbody.children.length) tbody.appendChild(h('tr', null, h('td', { colspan: cols.length }, h('div', { class: 'empty' },
      'This BOM is empty. ', eng ? 'Rebuild it from the model, import the BOM table exported from SolidWorks, or add parts one by one.' : ''))));
    tableWrap.appendChild(h('table', { class: 'tbl bom-grid' }, h('thead', null, h('tr', null, cols.map(c => h('th', null, c)))), tbody));

    const rollup = data.cost_rollup;
    const side = h('aside', { class: 'panel', style: { flex: '0 1 340px', minWidth: '280px', alignSelf: 'flex-start' } },
      h('div', { class: 'panel-h' }, h('h2', null, 'Checks & Cost'), h('span', { class: 'spacer' }),
        errors ? h('span', { class: 'chip st-failed' }, `${errors} error${errors > 1 ? 's' : ''}`) : null,
        warns ? h('span', { class: 'chip', style: { background: 'var(--warn-bg)', color: 'var(--warn)' } }, `${warns} warning${warns > 1 ? 's' : ''}`) : null),
      h('div', { class: 'panel-b' },
        rollup ? h('div', { style: { marginBottom: '12px', paddingBottom: '10px', borderBottom: '1px solid var(--line)' } },
          h('div', { class: 'small muted' }, 'BOM Cost Rollup'),
          h('div', { style: { fontSize: '20px', fontWeight: 700, margin: '2px 0 6px' } }, `${rollup.currency || 'USD'} ${(rollup.total_cost || 0).toFixed(2)}`),
          rollup.by_subsystem?.length ? h('table', { class: 'tbl small' },
            h('thead', null, h('tr', null, h('th', null, 'Budget code'), h('th', { class: 'num' }, 'Lines'), h('th', { class: 'num' }, 'Cost'))),
            h('tbody', null, rollup.by_subsystem.map(s => h('tr', null,
              h('td', { class: 'mono' }, s.code), h('td', { class: 'num' }, s.line_count), h('td', { class: 'num' }, `$${(s.total_cost || 0).toFixed(2)}`))))) : null) : null,
        data.issues.length ? data.issues.map(i => h('div', { class: 'issue' },
          h('span', { class: `sev-${i.severity}` }, icon(i.severity === 'info' ? 'info' : 'warn', 16)),
          h('div', null, i.part_number ? h('b', { class: 'mono' }, i.part_number, ' ') : null, i.message)))
          : h('div', { class: 'banner ok small' }, icon('check'), h('div', null, 'No problems found. This BOM is ready to release.'))));

    mount(container, h('div', { class: 'page-pad' }, head,
      draft ? h('div', { class: 'banner info', style: { marginBottom: '14px' } }, icon('info'), h('div', null,
        'Check the quantities, fix anything listed under ', h('b', null, 'Checks'), ', then an approver presses ', h('b', null, 'Release BOM'),
        '. Sub-assemblies show their own parts indented below them.')) : null,
      h('div', { class: 'row wrap', style: { alignItems: 'flex-start', gap: '16px' } }, tableWrap, side)));
    mountRecordPanels(container.firstChild, 'bom', id);
  };

  const lineRow = (r, level, idx, lines, editable, issuesBy, indented, key, opts = {}) => {
    const tw = indented && r.has_children ? h('button', { class: 'tw', 'aria-label': 'Expand or collapse', onclick: () => { collapsed.has(key) ? collapsed.delete(key) : collapsed.add(key); draw(); } },
      icon(collapsed.has(key) ? 'chevR' : 'chevD', 14)) : h('span', { style: { display: 'inline-block', width: '18px' } });
    const qty = editable && idx >= 0
      ? h('input', { class: 'qty', type: 'number', min: '0', step: 'any', value: lines[idx].qty, 'aria-label': `Quantity of ${r.part_number}`,
        oninput: e => { if (!edits) edits = lines; edits[idx].qty = parseFloat(e.target.value) || 0; drafts.set(draftKey, edits); markDirty(); } })
      : h('span', null, r.qty);
    const iss = issuesBy[r.part_number] || [];
    return h('tr', null,
      h('td', { class: 'lvl', style: { paddingLeft: `${8 + (level - 1) * 18}px`, whiteSpace: 'nowrap' } }, tw, level > 1 ? `L${level}` : ''),
      h('td', { class: 'mono' }, r.find_number),
      h('td', { class: 'mono nowrap' }, h('a', { href: `#/item/${r.item_id}` }, r.part_number), r.cycle ? ' ⟲' : '', lineDeviationChips(data.devs, r.item_id)),
      h('td', null, r.description, r.standard_item_id ? h('span', { class: 'chip std', style: { marginLeft: '6px' } }, 'has standard') : null),
      h('td', { class: 'num' }, qty),
      indented && !edits ? h('td', { class: 'num muted' }, r.ext_qty) : null,
      opts.hasEcad ? h('td', { class: 'mono small' }, r.refdes || h('span', { class: 'muted' }, '')) : null,
      opts.hasEcad ? h('td', { class: 'small' }, r.value || h('span', { class: 'muted' }, '')) : null,
      opts.hasEcad ? h('td', { class: 'mono small' }, r.footprint || h('span', { class: 'muted' }, '')) : null,
      opts.hasEcad ? h('td', { class: 'mono small' }, r.mpn || h('span', { class: 'muted' }, '')) : null,
      opts.hasCfg ? h('td', { class: 'small' }, r.configuration_name || h('span', { class: 'muted' }, '')) : null,
      h('td', null, r.uom || r.item_uom),
      h('td', null, r.material || h('span', { class: 'muted' }, '')),
      h('td', null, r.make_or_buy || r.make_buy),
      h('td', { class: 'small' }, r.vendor_name ? h('div', null, r.vendor_name, r.vendor_sku ? h('div', { class: 'mono muted' }, r.vendor_sku) : null) : h('span', { class: 'muted' }, '')),
      h('td', { class: 'num small' }, r.unit_price != null ? `$${Number(r.unit_price).toFixed(2)}` : h('span', { class: 'muted' }, '')),
      h('td', { class: 'small' }, r.order_status || 'Not Ordered'),
      showHwAudit ? h('td', { class: 'small' }, (can('engineer') && r.id) ? h('select', {
        class: 'input sm',
        onchange: async e => {
          try {
            await patch(`/api/bom-lines/${r.id}`, { hardware_status: e.target.value });
            r.hardware_status = e.target.value;
            toast('Hardware status saved', 'ok');
          } catch (err) { fail(err); }
        },
      }, HARDWARE_STATUSES.map(([v, l]) => h('option', { value: v, selected: (r.hardware_status || 'unset') === v }, l))) : (HARDWARE_STATUSES.find(([v]) => v === (r.hardware_status || 'unset'))?.[1] || 'Unset')) : null,
      h('td', { class: 'mono small' }, r.subsystem_budget_code || h('span', { class: 'muted' }, '')),
      h('td', null, r.revision),
      h('td', null, stateChip(r.state)),
      h('td', { class: 'nowrap' }, iss.length ? h('span', { class: `sev-${iss[0].severity}`, title: iss.map(i => i.message).join('\n') }, icon('warn', 15)) : null,
        editable && r.id ? h('button', { class: 'btn ghost sm', title: 'Edit procurement metadata', onclick: () => editProcurementDlg(r) }, icon('edit', 14)) : null,
        editable && idx >= 0 ? h('button', { class: 'btn ghost sm', 'aria-label': `Remove ${r.part_number}`, onclick: () => { if (!edits) edits = lines; edits.splice(idx, 1); draw(); } }, icon('trash', 14)) : null));
  };

  const editProcurementDlg = r => {
    const proc = h('select', { class: 'input' }, [h('option', { value: '' }, '(Default)'), ...PROCESSES.map(p => h('option', { value: p, selected: r.make_or_buy === p }, p))]);
    const vendor = h('input', { class: 'input', value: r.vendor_name || '', placeholder: 'McMaster-Carr / DigiKey / JLCPCB' });
    const sku = h('input', { class: 'input mono', value: r.vendor_sku || '', placeholder: 'Vendor SKU / LCSC #' });
    const url = h('input', { class: 'input', value: r.product_url || '', placeholder: 'https://...' });
    const price = h('input', { class: 'input', type: 'number', step: '0.01', min: '0', value: r.unit_price ?? '' });
    const lead = h('input', { class: 'input', type: 'number', min: '0', value: r.lead_time_days ?? '' });
    const ord = h('input', { class: 'input', type: 'number', step: 'any', min: '0', value: r.qty_ordered ?? 0 });
    const rec = h('input', { class: 'input', type: 'number', step: 'any', min: '0', value: r.qty_received ?? 0 });
    const st = h('select', { class: 'input' }, ORDER_STATUSES.map(s => h('option', { value: s, selected: (r.order_status || 'Not Ordered') === s }, s)));
    const budget = h('input', { class: 'input mono', value: r.subsystem_budget_code || '', placeholder: 'e.g. SUSP-2026' });
    dialog({
      title: `Procurement: ${r.part_number}`,
      body: h('div', { class: 'form-grid' },
        h('div', { class: 'field' }, h('label', null, 'Make / Process'), proc),
        h('div', { class: 'field' }, h('label', null, 'Budget code'), budget),
        h('div', { class: 'field' }, h('label', null, 'Vendor'), vendor),
        h('div', { class: 'field' }, h('label', null, 'Vendor SKU / LCSC #'), sku),
        h('div', { class: 'field' }, h('label', null, 'Unit price (USD)'), price),
        h('div', { class: 'field' }, h('label', null, 'Lead time (days)'), lead),
        h('div', { class: 'field' }, h('label', null, 'Order status'), st),
        h('div', { class: 'field' }, h('label', null, 'Qty ordered'), ord),
        h('div', { class: 'field' }, h('label', null, 'Qty received'), rec),
        h('div', { class: 'field', style: { gridColumn: '1 / -1' } }, h('label', null, 'Product URL'), url)),
      actions: [{ label: 'Cancel' }, { label: 'Save', primary: true, onClick: async () => {
        try {
          await patch(`/api/bom-lines/${r.id}`, {
            make_or_buy: proc.value, vendor_name: vendor.value.trim(), vendor_sku: sku.value.trim(),
            product_url: url.value.trim(), unit_price: price.value === '' ? null : parseFloat(price.value),
            lead_time_days: lead.value === '' ? null : parseInt(lead.value, 10),
            qty_ordered: parseFloat(ord.value) || 0, qty_received: parseFloat(rec.value) || 0,
            order_status: st.value, subsystem_budget_code: budget.value.trim(),
          });
          toast('Procurement updated', 'ok');
          await load();
        } catch (e) { fail(e); return false; }
      } }],
    });
  };

  const markDirty = () => {
    const bar = container.querySelector('.panel-h');
    if (bar && !bar.querySelector('.dirty')) {
      bar.append(h('button', { class: 'btn sm dirty', onclick: () => { edits = null; drafts.clear(draftKey); draw(); } }, 'Discard'),
        h('button', { class: 'btn sm primary dirty', onclick: () => save(edits) }, icon('check', 14), 'Save changes'));
    }
  };

  const save = async lines => {
    try {
      data = await put(`/api/boms/${id}/lines`, { lines: lines.map(l => ({ item_id: l.item_id, part_number: l.part_number, description: l.description, qty: l.qty, uom: l.uom, find_number: l.find_number, refdes: l.refdes, value: l.value, footprint: l.footprint, mpn: l.mpn, manufacturer: l.manufacturer, dnp: l.dnp, configuration_name: l.configuration_name, make_or_buy: l.make_or_buy, vendor_name: l.vendor_name, vendor_sku: l.vendor_sku, product_url: l.product_url, unit_price: l.unit_price, currency: l.currency, lead_time_days: l.lead_time_days, qty_ordered: l.qty_ordered, qty_received: l.qty_received, order_status: l.order_status, subsystem_budget_code: l.subsystem_budget_code, hardware_status: l.hardware_status || 'unset' })) });
      edits = null; drafts.clear(draftKey); toast('BOM saved', 'ok'); draw();
    } catch (e) { fail(e); }
  };

  const addLineDlg = lines => {
    const qty = h('input', { class: 'input', type: 'number', value: 1, min: 0, step: 'any', id: 'al-q' });
    let picked = null;
    const info = h('div', { class: 'small' }, 'Choose a part, or type a new part number below.');
    const pn = h('input', { class: 'input mono', id: 'al-pn', placeholder: 'New part number' });
    const ds = h('input', { class: 'input', id: 'al-ds', placeholder: 'Description' });
    dialog({ title: 'Add a part to the BOM', body: [info, itemPicker(it => { picked = it; info.textContent = `Selected: ${it.part_number} ${it.description}`; }),
      h('div', { class: 'form-grid' }, h('div', { class: 'field' }, h('label', { for: 'al-pn' }, 'New part number'), pn), h('div', { class: 'field' }, h('label', { for: 'al-ds' }, 'Description'), ds),
        h('div', { class: 'field' }, h('label', { for: 'al-q' }, 'Quantity'), qty))],
    actions: [{ label: 'Cancel' }, { label: 'Add', primary: true, onClick: async () => {
      const next = (edits || lines).slice();
      if (picked) next.push({ item_id: picked.id, part_number: picked.part_number, description: picked.description, qty: parseFloat(qty.value) || 1 });
      else if (pn.value.trim()) next.push({ part_number: pn.value.trim().toUpperCase(), description: ds.value.trim(), qty: parseFloat(qty.value) || 1 });
      else { toast('Choose or type a part', 'err'); return false; }
      await save(next);
    } }] });
  };

  const quickCotsDlg = () => {
    const url = h('input', { class: 'input', id: 'qc-url', placeholder: 'Paste McMaster / DigiKey / Mouser / LCSC URL' });
    const mpn = h('input', { class: 'input mono', id: 'qc-mpn', placeholder: 'Optional MPN (e.g. 91292A135)' });
    const ds = h('input', { class: 'input', id: 'qc-ds', placeholder: 'Description (e.g. M6x20 Ti SHCS)' });
    const qty = h('input', { class: 'input', type: 'number', value: 1, min: 0.01, step: 'any', id: 'qc-q' });
    const price = h('input', { class: 'input', type: 'number', step: '0.01', min: 0, id: 'qc-p', placeholder: '0.00' });
    const budget = h('input', { class: 'input mono', id: 'qc-b', placeholder: 'e.g. SUSP-2026' });
    dialog({
      title: 'Quick-Add COTS Part',
      body: h('div', { class: 'form-grid' },
        h('div', { class: 'field', style: { gridColumn: '1 / -1' } }, h('label', { for: 'qc-url' }, 'Supplier URL (McMaster, DigiKey, Mouser, LCSC)'), url),
        h('div', { class: 'field' }, h('label', { for: 'qc-mpn' }, 'MPN / SKU'), mpn),
        h('div', { class: 'field' }, h('label', { for: 'qc-ds' }, 'Description'), ds),
        h('div', { class: 'field' }, h('label', { for: 'qc-q' }, 'Qty'), qty),
        h('div', { class: 'field' }, h('label', { for: 'qc-p' }, 'Unit Price (USD)'), price),
        h('div', { class: 'field' }, h('label', { for: 'qc-b' }, 'Budget Code'), budget)),
      actions: [{ label: 'Cancel' }, { label: 'Add COTS Part', primary: true, onClick: async () => {
        try {
          await post(`/api/boms/${id}/quick-cots`, {
            url: url.value.trim(), mpn: mpn.value.trim(), description: ds.value.trim(),
            qty: parseFloat(qty.value) || 1,
            unit_price: price.value === '' ? null : parseFloat(price.value),
            subsystem_budget_code: budget.value.trim(),
          });
          toast('COTS part added to BOM', 'ok');
          await load();
        } catch (e) { fail(e); return false; }
      } }],
    });
  };

  const regenerate = async () => {
    if (!await confirmDlg('Rebuild from model', 'Replace the lines of this draft BOM with the components of the SolidWorks assembly?', 'Rebuild')) return;
    try {
      const r = await post('/api/boms/generate', { document_id: data.assembly_document.id });
      toast(`${r.lines} lines built from the ${r.source === 'solidworks' ? 'SolidWorks add-in data' : 'assembly file references (check quantities)'}.`, 'ok');
      if (r.unresolved.length) toast(`Could not identify: ${r.unresolved.join(', ')}`, 'err');
      if (r.bom_id !== Number(id)) location.hash = `#/bom/${r.bom_id}`; else load();
    } catch (e) { fail(e); }
  };

  const importDlg = () => {
    const file = h('input', { class: 'input', type: 'file', accept: '.xlsx,.csv', id: 'imp-f' });
    dialog({ title: 'Import a SolidWorks BOM', body: [
      h('div', { class: 'banner info small' }, icon('info'), h('div', null, 'In SolidWorks, right-click the BOM table › Save As › Excel (.xlsx) or CSV. Include the ITEM NO., PART NUMBER, DESCRIPTION and QTY columns. Indented item numbers (1, 1.1, 1.2…) create sub-assembly BOMs automatically.')),
      h('div', { class: 'field' }, h('label', { for: 'imp-f' }, 'BOM file'), file)],
    actions: [{ label: 'Cancel' }, { label: 'Import', primary: true, onClick: async () => {
      if (!file.files[0]) { toast('Choose a file', 'err'); return false; }
      const fd = new FormData(); fd.append('file', file.files[0]);
      const r = await upload(`/api/boms/${id}/import`, fd);
      toast(`Imported ${r.rows} rows: ${r.lines} lines on this level${r.sub_assemblies.length ? `, ${r.sub_assemblies.length} sub-assembly BOMs` : ''}.`, 'ok');
      if (r.skipped_released.length) toast(`Released sub-assembly BOMs were not changed: ${r.skipped_released.join(', ')}`, 'err');
      load();
    } }] });
  };

  const compareDlg = () => {
    const others = data.revisions.filter(r => r.id !== data.bom.id);
    if (!others.length) { toast('There is only one revision of this BOM.', ''); return; }
    const sel = h('select', { class: 'input', id: 'cmp' }, others.map(r => h('option', { value: r.id }, `Revision ${r.revision}`)));
    const out = h('div');
    const run = async () => {
      const c = await get(`/api/boms/${data.bom.id}/compare?with=${sel.value}`);
      const sec = (title, rows, fn) => rows.length ? h('div', null, h('h3', { style: { margin: '8px 0 4px' } }, `${title} (${rows.length})`), rows.map(fn)) : null;
      mount(out, (c.added.length || c.removed.length || c.changed.length) ? [
        sec('Added', c.added, r => h('div', { class: 'small', style: { color: 'var(--ok)' } }, `+ ${r.part_number} ${r.description} × ${r.qty}`)),
        sec('Removed', c.removed, r => h('div', { class: 'small', style: { color: 'var(--err)' } }, `− ${r.part_number} ${r.description} × ${r.qty}`)),
        sec('Quantity changed', c.changed, r => h('div', { class: 'small' }, `${r.part_number} ${r.description}: ${r.from_qty} → ${r.to_qty}`))]
        : h('p', { class: 'muted' }, 'No differences on this level.'));
    };
    sel.addEventListener('change', run);
    dialog({ title: `Compare with another revision`, body: [h('div', { class: 'field' }, h('label', { for: 'cmp' }, 'Compare this BOM with'), sel), out], actions: [{ label: 'Close' }] });
    run();
  };

  const release = async () => {
    if (!await confirmDlg('Release BOM', `Release ${data.bom.part_number} revision ${data.bom.revision}? It will be locked.`, 'Release')) return;
    try { await post(`/api/boms/${id}/release`); toast('BOM released', 'ok'); changed(); load(); } catch (e) { fail(e); }
  };
  await load();
}
