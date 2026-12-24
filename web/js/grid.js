// SPDX-License-Identifier: AGPL-3.0-or-later
// Shared AG Grid Community (Balham theme) wrapper synced with Carbon g10 Light / g90 Dark.
import { h } from './core.js';

function isDark() {
  const root = document.documentElement;
  if (root.classList.contains('cds-theme-zone-g90')) return true;
  const t = root.getAttribute('data-theme');
  if (t === 'dark') return true;
  if (t === 'light' || t === 'contrast') return false;
  return Boolean(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
}

export function isoDate(iso) {
  if (!iso) return '';
  const s = String(iso);
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return s.slice(0, 10);
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s;
  const pad = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

// Long free-text columns that should elide with "..." rather than forcing horizontal scroll
const ELLIPSIS_FIELDS = new Set(['description', 'details', 'scope', 'affected_text', 'reason', 'tags', 'note', 'comment', 'detail']);

export function mountGrid(host, opts = {}) {
  const dark = isDark();
  const shouldAutoSize = opts.autoSize !== false;
  const el = h('div', { class: `ag-host ${dark ? 'ag-theme-balham-dark' : 'ag-theme-balham'}` });
  host.innerHTML = '';
  host.appendChild(el);

  const normalizedCols = (opts.columnDefs || []).map(col => {
    const f = String(col.field || '').toLowerCase();
    const hdr = String(col.headerName || '').toLowerCase();
    const isEllipsis = ELLIPSIS_FIELDS.has(f) || hdr === 'description' || hdr === 'details' || hdr === 'tags' || hdr === 'limits' || hdr === 'affects';
    if (isEllipsis) {
      const existing = col.cellClass;
      const cellClass = Array.isArray(existing)
        ? [...existing, 'ag-cell-ellipsis']
        : (typeof existing === 'string' && existing ? `${existing} ag-cell-ellipsis` : 'ag-cell-ellipsis');
      return { ...col, cellClass, tooltipField: col.tooltipField || col.field };
    }
    const out = { ...col };
    if (shouldAutoSize && out.flex && !out.width) {
      out.minWidth = Math.max(out.minWidth || 120, 140);
      delete out.flex;
    }
    return out;
  });

  const autoSizeImportant = api => {
    if (!shouldAutoSize || !api || !api.getColumns || !api.autoSizeColumns) return;
    const cols = api.getColumns() || [];
    const ids = cols
      .filter(c => {
        const def = c.getColDef ? c.getColDef() : {};
        const f = String(def.field || '').toLowerCase();
        const hdr = String(def.headerName || '').toLowerCase();
        return !(ELLIPSIS_FIELDS.has(f) || hdr === 'description' || hdr === 'details' || hdr === 'tags' || hdr === 'limits' || hdr === 'affects');
      })
      .map(c => c.getColId());
    if (ids.length) {
      requestAnimationFrame(() => {
        try { api.autoSizeColumns(ids, false); } catch (e) { /* grid destroyed */ }
      });
    }
  };

  const gridOptions = {
    rowHeight: opts.rowHeight || 34,
    headerHeight: opts.headerHeight || 32,
    animateRows: false,
    suppressDragLeaveHidesColumns: true,
    suppressCellFocus: opts.suppressCellFocus !== false,
    enableCellTextSelection: true,
    ensureDomOrder: true,
    defaultColDef: {
      sortable: true,
      resizable: true,
      suppressHeaderMenuButton: true,
      ...(opts.defaultColDef || {}),
    },
    columnDefs: normalizedCols,
    rowData: opts.rowData || [],
    rowSelection: opts.rowSelection || 'single',
    getRowId: opts.getRowId,
    onFirstDataRendered: ev => {
      autoSizeImportant(ev.api);
      if (opts.onFirstDataRendered) opts.onFirstDataRendered(ev);
    },
    onRowDataUpdated: ev => {
      autoSizeImportant(ev.api);
      if (opts.onRowDataUpdated) opts.onRowDataUpdated(ev);
    },
    onRowClicked: opts.onRowClicked,
    onRowDoubleClicked: opts.onRowDoubleClicked,
    onSelectionChanged: opts.onSelectionChanged,
    onCellContextMenu: opts.onCellContextMenu,
    overlayNoRowsTemplate: `<span class="muted small">${opts.emptyText || 'No records found.'}</span>`,
    ...(opts.extra || {}),
  };

  if (typeof window.agGrid !== 'undefined' && window.agGrid.createGrid) {
    const api = window.agGrid.createGrid(el, gridOptions);
    if (shouldAutoSize) setTimeout(() => autoSizeImportant(api), 40);
    return {
      el,
      api,
      setRowData: rows => {
        api.setGridOption('rowData', rows || []);
        if (shouldAutoSize) setTimeout(() => autoSizeImportant(api), 30);
      },
      setQuickFilter: q => api.setGridOption('quickFilterText', q || ''),
      destroy: () => { try { api.destroy(); } catch (e) { /* already destroyed */ } },
    };
  }

  // Fallback plain table only if CDN script failed to load offline
  const tbl = h('table', { class: 'tbl' },
    h('thead', null, h('tr', null, (opts.columnDefs || []).map(c => h('th', null, c.headerName || c.field || '')))),
    h('tbody', null, (opts.rowData || []).map(row => h('tr', { class: 'clickable', onclick: () => opts.onRowClicked && opts.onRowClicked({ data: row }) },
      (opts.columnDefs || []).map(c => h('td', null, c.valueGetter ? c.valueGetter({ data: row }) : (row[c.field] ?? '')))))));
  el.appendChild(tbl);
  return { el, api: null, setRowData: () => {}, setQuickFilter: () => {}, destroy: () => {} };
}
