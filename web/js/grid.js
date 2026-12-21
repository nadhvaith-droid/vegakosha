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

export function mountGrid(host, opts = {}) {
  const dark = isDark();
  const el = h('div', { class: `ag-host ${dark ? 'ag-theme-balham-dark' : 'ag-theme-balham'}` });
  host.innerHTML = '';
  host.appendChild(el);

  const gridOptions = {
    rowHeight: opts.rowHeight || 36,
    headerHeight: opts.headerHeight || 34,
    animateRows: false,
    suppressDragLeaveHidesColumns: true,
    enableCellTextSelection: true,
    ensureDomOrder: true,
    defaultColDef: {
      sortable: true,
      resizable: true,
      suppressHeaderMenuButton: true,
      ...(opts.defaultColDef || {}),
    },
    columnDefs: opts.columnDefs || [],
    rowData: opts.rowData || [],
    rowSelection: opts.rowSelection || 'single',
    getRowId: opts.getRowId,
    onRowClicked: opts.onRowClicked,
    onRowDoubleClicked: opts.onRowDoubleClicked,
    onSelectionChanged: opts.onSelectionChanged,
    onCellContextMenu: opts.onCellContextMenu,
    overlayNoRowsTemplate: `<span class="muted small">${opts.emptyText || 'No records found.'}</span>`,
    ...(opts.extra || {}),
  };

  if (typeof window.agGrid !== 'undefined' && window.agGrid.createGrid) {
    const api = window.agGrid.createGrid(el, gridOptions);
    return {
      el,
      api,
      setRowData: rows => api.setGridOption('rowData', rows || []),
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
