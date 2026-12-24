// SPDX-License-Identifier: AGPL-3.0-or-later
// Standard-parts library: browse by category, filter by size, search by designation, "Use this part".
import { S, h, mount, icon, get, post, toast, fail, dialog, debounce, can, makeSplitter } from './core.js';
import { fieldControl, newPartNumberDialog } from './numbering.js';
import { mountGrid } from './grid.js';

const changed = () => window.dispatchEvent(new Event('kosha:changed'));
const NOT_CHECKED = 'Not yet checked against the standard. Check the dimensions in the standard before you rely on them.';

function verifiedCell(row) {
  return row.verified
    ? h('span', { class: 'chip st-released', title: `Verified against ${row.standard}${row.edition ? ':' + row.edition : ''}` }, icon('check', 13, 'st-check'), 'Verified')
    : h('span', { class: 'muted small', title: NOT_CHECKED }, 'Unverified');
}

const noRole = 'You need the engineer role to add parts to Kosha.';

/** "Use this part": choose the options, see the part number, then create or find the item. */
export function useDialog(table, row, preset = {}, onUsed) {
  const opts = { ...preset };
  const out = h('div', { class: 'panel', style: { background: 'var(--panel-2)' }, 'aria-live': 'polite' });
  const btn = h('button', { class: 'btn primary', type: 'button' }, icon('check', 16), 'Use this part');
  const why = h('span', { class: 'small muted', style: { flex: 1 } });
  let last = null;
  let seq = 0;
  const controls = {};
  const allowed = can('engineer');
  const setBtn = (ok, reason) => { btn.disabled = !ok; btn.title = ok ? '' : reason; why.textContent = ok ? '' : reason; };
  const refresh = debounce(async () => {
    const mine = ++seq;
    let r;
    try { r = await post('/api/library/preview', { table: table.id, row: row.key, options: opts }); } catch (e) { fail(e); return; }
    if (mine !== seq) return;
    last = r;
    for (const [n, c] of Object.entries(controls)) c.setError(opts[n] ? (r.errors || {})[n] : '');
    if (!r.ok) {
      mount(out, h('div', { class: 'panel-b small muted' }, 'Choose the options to see the part number.'));
      setBtn(false, Object.keys(r.errors || {}).some(k => opts[k]) ? 'Fix the option marked in red first.' : 'Choose the options first.');
      return;
    }
    const ex = r.existing;
    mount(out, h('div', { class: 'panel-b col', style: { gap: '6px' } },
      h('div', { class: 'small muted' }, 'Designation'), h('div', { style: { fontWeight: 600 } }, r.designation),
      h('div', { class: 'small muted' }, 'Part number'),
      h('div', { class: 'mono', style: { fontSize: '20px', fontWeight: 700, wordBreak: 'break-all' } }, r.part_number),
      h('div', null, r.description),
      ex ? h('div', { class: 'banner ok small' }, icon('check'), h('div', null, 'Already in VEGAKosha as ', h('a', { href: `#/item/${ex.id}` }, ex.part_number), '. Using it again adds nothing new.'))
        : h('div', { class: 'small muted' }, 'VEGAKosha will create this part, marked as bought out, ready for BOMs.')));
    if (!allowed) setBtn(false, noRole); else setBtn(true);
    btn.lastChild.textContent = ex ? 'Use the existing part' : 'Use this part';
  }, 150);
  const fields = table.options.map(f => {
    const c = fieldControl(f, opts[f.name], v => { opts[f.name] = v; refresh(); });
    controls[f.name] = c;
    return c.el;
  });
  const dims = h('dl', { class: 'props' }, table.columns.flatMap(c => [h('dt', null, c.label), h('dd', null, `${row.values[c.name]}${c.unit ? ' ' + c.unit : ''}`)]),
    h('dt', null, 'Standard'), h('dd', null, row.standard, row.edition ? `:${row.edition}` : ''));
  let dlg;
  btn.addEventListener('click', async () => {
    if (!last || !last.ok) return;
    btn.disabled = true;
    try {
      const r = await post('/api/library/use', { table: table.id, row: row.key, options: opts });
      toast(r.message, 'ok');
      changed();
      mount(dlg.el.querySelector('.dlg-b'), h('div', { class: 'col', style: { gap: '12px' } },
        h('div', { class: 'banner ok' }, icon('check'), h('div', null, r.message)),
        h('div', { class: 'mono', style: { fontSize: '22px', fontWeight: 700, userSelect: 'all' } }, r.part_number),
        h('div', null, r.item.description),
        h('div', { class: 'row wrap' },
          h('a', { class: 'btn primary', href: `#/item/${r.item.id}` }, icon('external', 16), 'Open the part'),
          h('button', { class: 'btn', onclick: async () => { try { await navigator.clipboard.writeText(r.part_number); toast('Copied', 'ok'); } catch (e) { toast('Copy did not work in this browser; select the number instead.', 'err'); } } }, icon('copy', 16), 'Copy part number'))));
      if (onUsed) onUsed(r);
    } catch (e) { fail(e); btn.disabled = false; }
  });
  dlg = dialog({ title: `${table.standard} ${row.key}`, body: [
    h('div', { class: 'small muted' }, table.label),
    row.verified ? null : h('div', { class: 'banner small' }, icon('warn'), h('div', null, NOT_CHECKED)),
    dims,
    fields.length ? h('div', { class: 'form-grid', style: { gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))' } }, fields) : null,
    out, h('div', { class: 'row' }, why, btn)], actions: [{ label: 'Close' }] });
  refresh();
  return dlg;
}

export async function renderLibrary(container, _m, params, { setTitle }) {
  setTitle('Standard parts library');
  const ov = await get('/api/library');
  const tables = ov.categories.flatMap(c => c.tables);
  let tableId = tables.some(t => t.id === params.table) ? params.table : (tables[0] && tables[0].id);
  let size = params.size || '';
  const qInput = h('input', { class: 'input', type: 'search', id: 'lib-q', value: params.q || '', autocomplete: 'off', style: { width: '380px', maxWidth: '100%', height: '28px', minHeight: '28px' },
    placeholder: 'Search designation (e.g. M16x60, 6205-2RS)' });
  const side = h('nav', { class: 'lib-side', 'aria-label': 'Library categories' });
  const main = h('section', { class: 'lib-main' });
  let grid = null;
  let alive = true;

  const keepUrl = () => {
    const p = new URLSearchParams();
    if (qInput.value.trim()) p.set('q', qInput.value.trim());
    else { if (tableId) p.set('table', tableId); if (size) p.set('size', size); }
    history.replaceState(null, '', `#/library${p.toString() ? '?' + p : ''}`);
  };

  const drawSide = () => mount(side, ov.categories.map(c => [
    h('div', { class: 'tree-sec' }, `${c.name} (${c.code})`),
    c.tables.map(t => h('button', {
      type: 'button',
      class: `tree-node ${t.id === tableId && !qInput.value.trim() ? 'active' : ''}`,
      onclick: () => { tableId = t.id; size = ''; qInput.value = ''; keepUrl(); drawSide(); loadTable(); },
    },
    h('span', { style: { flex: 1 } }, h('b', { class: 'mono' }, t.standard), ' ', h('span', { class: 'small' }, t.label)),
    h('span', { class: 'cnt' }, t.rows)))]));

  const loadTable = async () => {
    if (!tableId) return;
    const r = await get(`/api/library/tables/${encodeURIComponent(tableId)}${size ? `?size=${encodeURIComponent(size)}` : ''}`);
    if (!alive) return;
    if (grid) { grid.destroy(); grid = null; }
    const t = r.table;
    const sizeCol = t.columns.find(c => c.name === t.size);
    const sizeSel = h('select', { class: 'input', id: 'lib-size', style: { width: 'auto', minWidth: '130px', height: '28px', minHeight: '28px' }, onchange: e => { size = e.target.value; keepUrl(); loadTable(); } },
      h('option', { value: '' }, 'All sizes'), t.sizes.map(s => h('option', { value: s, selected: s === size }, `${s}${sizeCol.unit ? ' ' + sizeCol.unit : ''}`)));
    const cols = t.columns;
    const keyCol = (/^\{(\w+)\}$/.exec(t.key) || [])[1];
    const hasVerified = r.rows.some(row => row.verified);

    const gridHost = h('div', { class: 'wb-grid-slot' });
    mount(main,
      h('div', { class: 'md-bar', style: { background: 'var(--panel-2)' } },
        h('span', { class: 'mono', style: { fontWeight: 600 } }, t.standard),
        h('span', null, t.label),
        h('span', { class: 'small muted' }, `${t.rows} sizes`),
        h('span', { class: 'spacer' }),
        h('label', { for: 'lib-size', class: 'small muted' }, sizeCol.label),
        sizeSel),
      gridHost);

    const colDefs = [];
    if (!keyCol) colDefs.push({ headerName: 'Size', field: 'key', minWidth: 88, flex: 0.7, cellClass: 'ag-cell-mono' });
    for (const c of cols) {
      const hdr = `${c.label}${c.unit ? ` (${c.unit})` : ''}`;
      const minW = Math.max(120, hdr.length * 8 + 34);
      colDefs.push({
        headerName: hdr,
        minWidth: minW,
        flex: 1,
        headerClass: c.type === 'text' ? '' : 'ag-right-aligned-header',
        cellClass: c.type === 'text' ? (c.name === keyCol ? 'ag-cell-mono' : '') : 'ag-cell-num',
        valueGetter: p => p.data?.values?.[c.name] ?? '',
      });
    }
    colDefs.push({
      headerName: 'Standard',
      minWidth: 130,
      flex: 1,
      cellClass: 'ag-cell-mono',
      valueGetter: p => `${p.data?.standard || ''}${p.data?.edition ? `:${p.data.edition}` : ''}`,
    });
    if (hasVerified) {
      colDefs.push({
        headerName: 'Verification',
        width: 118,
        minWidth: 112,
        cellRenderer: p => (p.data ? verifiedCell(p.data) : ''),
      });
    }
    colDefs.push({
      headerName: 'Action',
      width: 90,
      minWidth: 84,
      sortable: false,
      resizable: false,
      cellRenderer: p => (p.data ? h('button', {
        class: 'btn sm',
        title: can('engineer') ? 'Choose options and add this part to VEGAKosha' : noRole,
        onclick: e => { e.stopPropagation(); useDialog({ ...t, options: r.options }, p.data); },
      }, 'Add') : null),
    });

    grid = mountGrid(gridHost, {
      rowData: r.rows,
      rowHeight: 30,
      emptyText: 'No sizes match this filter.',
      columnDefs: colDefs,
      onRowDoubleClicked: ev => { if (ev.data) useDialog({ ...t, options: r.options }, ev.data); },
    });
  };

  const runSearch = debounce(async () => {
    const q = qInput.value.trim();
    keepUrl();
    drawSide();
    if (!q) { loadTable(); return; }
    let r;
    try { r = await get(`/api/library/search?q=${encodeURIComponent(q)}&limit=60`); } catch (e) { fail(e); return; }
    if (!alive || q !== qInput.value.trim()) return;
    if (grid) { grid.destroy(); grid = null; }
    const tableDefs = {};
    const hasVerified = r.hits.some(hit => hit.verified);
    const gridHost = h('div', { class: 'wb-grid-slot' });
    mount(main,
      h('div', { class: 'md-bar', style: { background: 'var(--panel-2)' } },
        h('span', { style: { fontWeight: 600 } }, `Parts matching "${q}"`),
        h('span', { class: 'spacer' }),
        h('span', { class: 'small muted mono' }, `${r.total} found`)),
      gridHost);

    const colDefs = [
      { headerName: 'Designation', field: 'designation', width: 180, cellClass: 'ag-cell-mono' },
      {
        headerName: 'Part number',
        field: 'part_number',
        width: 170,
        cellClass: 'ag-cell-mono',
        cellRenderer: p => (p.data?.existing ? h('a', { href: `#/item/${p.data.existing.id}` }, p.value) : (p.value || '')),
      },
      { headerName: 'Description', field: 'description', flex: 1, minWidth: 200 },
    ];
    if (hasVerified) {
      colDefs.push({ headerName: 'Verification', width: 112, cellRenderer: p => (p.data ? verifiedCell(p.data) : '') });
    }
    colDefs.push({
      headerName: '',
      width: 86,
      sortable: false,
      cellRenderer: p => (p.data ? h('button', {
        class: 'btn sm ghost',
        onclick: async e => {
          e.stopPropagation();
          try {
            const hit = p.data;
            const def = tableDefs[hit.table] = tableDefs[hit.table] || await get(`/api/library/tables/${encodeURIComponent(hit.table)}`);
            const row = def.rows.find(x => x.key === hit.row);
            useDialog({ ...def.table, options: def.options }, row, hit.options);
          } catch (err) { fail(err); }
        },
      }, p.data.existing ? 'Open' : 'Add') : null),
    });

    grid = mountGrid(gridHost, {
      rowData: r.hits,
      rowHeight: 30,
      emptyText: 'Nothing matches. Try a size (M16, 6205) or standard (ISO 4017, DIN 912).',
      columnDefs: colDefs,
    });
  }, 250);
  qInput.addEventListener('input', runSearch);

  const bar = h('div', { class: 'md-bar' },
    h('label', { for: 'lib-q', class: 'sr-only' }, 'Search the library'),
    qInput,
    h('span', { class: 'spacer' }),
    h('button', { class: 'btn primary sm', onclick: () => newPartNumberDialog() }, icon('plus', 14), 'New part number'));

  const libBody = ov.installed ? h('div', { class: 'lib-body' }) : null;
  if (libBody) {
    const sep = makeSplitter({ key: 'lib-side', cssVar: '--lib-side-w', container: libBody, defaultPx: 260, min: 180, max: 420 });
    libBody.append(side, sep, main);
  }
  mount(container, h('div', { class: 'lib-wrap' },
    bar,
    !ov.installed ? h('div', { class: 'page-pad' }, h('div', { class: 'banner info' }, icon('info'), h('div', null,
      'No standard-parts data is installed yet. ',
      S.user.role === 'admin' ? [h('a', { href: '#/admin?tab=packs' }, 'Install the Standard parts pack'), ' under Admin › Packs.'] : 'Ask your admin to install the Standard parts pack under Admin › Packs.')))
      : libBody));

  if (ov.installed) {
    drawSide();
    if (qInput.value.trim()) runSearch(); else await loadTable();
  }
  return () => { alive = false; if (grid) grid.destroy(); };
}
