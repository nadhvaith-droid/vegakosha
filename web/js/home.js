// SPDX-License-Identifier: AGPL-3.0-or-later
// Engineering Workbench Home: Carbon summary bar, collapsible Action Required grid, full-width AG Grid Recent Releases.
import { S, h, mount, icon, get, patch, stateChip, fileNameEl, stripPnPrefix, revStamp, userChip, can, toast, fail } from './core.js';
import { mountGrid, isoDate } from './grid.js';
import { allDirtyLocalFiles, isBridgeConnected, openInApp, syncNow } from './bridge.js?v=20261206k';

export async function renderHome(container, _m, _p, { setTitle }) {
  setTitle('Home');
  mount(container, h('div', { class: 'page-pad muted small' }, 'Loading workbench...'));
  const d = await get('/api/dashboard/student');

  const myOut = d.checked_out_by_me || [];
  const mySubs = d.my_subsystems || [];
  const revChanges = d.pending_my_review?.changes || [];
  const revDocs = d.pending_my_review?.documents || [];
  const pins = d.assigned_pins || [];
  const releases = d.recent_releases || [];
  const reviewTotal = revChanges.length + revDocs.length;
  const releasedCount = d.counts?.released ?? releases.length;
  const actionCount = myOut.length + reviewTotal + pins.length;

  const grids = [];

  const localDirty = allDirtyLocalFiles();
  const subStrip = mySubs.length ? h('div', { class: 'wb-sub-strip' },
    h('span', { class: 'wb-kpi-lbl', style: { marginRight: '8px' } }, 'My Subsystems'),
    ...mySubs.map(sub => h('a', { class: 'btn sm ghost', href: `#/files/${sub.id}` },
      icon('folder', 14),
      sub.name,
      h('span', { class: 'badge quiet' }, sub.file_count ?? 0)))) : null;

  const localBanner = localDirty.length ? h('div', { class: 'wb-queue-banner' },
    icon('kosha', 15),
    h('span', null, `${localDirty.length} unsynced local file${localDirty.length === 1 ? '' : 's'} in C:\\Kosha\\`),
    h('span', { class: 'spacer' }),
    ...localDirty.slice(0, 3).map(lf => h('button', {
      class: 'btn sm ghost',
      title: `Open ${lf.relative_path} in native app`,
      onclick: () => openInApp(lf.relative_path, true).catch(fail),
    }, lf.filename)),
    h('a', { class: 'btn sm primary', href: '#/files' }, 'Review in Explorer')) : null;

  const kpiTile = (href, ic, label, val) => h('a', { class: 'wb-kpi-item', href },
    h('span', { class: 'wb-kpi-head' }, icon(ic, 14, 'wb-kpi-ic'), h('span', { class: 'wb-kpi-lbl' }, label)),
    h('span', { class: 'wb-kpi-val' }, val));

  const summary = h('cds-tile', { class: 'wb-summary-tile' },
    h('div', { class: 'wb-kpi-strip' },
      kpiTile('#/files?view=checked_out', 'checkout', 'Checked Out', myOut.length),
      kpiTile('#/files?view=waiting_review', 'review', 'Pending Review', reviewTotal),
      kpiTile('#/files?view=open_pins', 'pin', 'Open Design Pins', pins.length),
      kpiTile('#/files?view=recently_released', 'shieldCheck', 'Released Files', releasedCount)),
    h('span', { class: 'spacer' }),
    h('div', { class: 'row', style: { gap: '8px' } },
      isBridgeConnected() ? h('button', { class: 'btn sm ghost', title: 'Sync C:\\Kosha\\ now', onclick: () => syncNow().then(() => toast('Synced C:\\Kosha\\', 'ok')).catch(fail) }, icon('refresh', 14), 'Sync') : null,
      h('a', { class: 'btn primary sm', href: '#/files' }, icon('kosha', 14), 'Open Explorer'),
      h('a', { class: 'btn sm', href: '#/boms' }, icon('bom', 14), 'BOMs'),
      h('a', { class: 'btn sm', href: `/api/archive/season?access_token=${encodeURIComponent(S.token)}`, download: '' }, icon('download', 14), 'Export Season ZIP')));

  let actionBlock = null;
  if (actionCount > 0) {
    const actionRows = [
      ...myOut.map(doc => ({
        kind: 'Checked Out',
        pn: doc.part_number || '',
        name: doc.filename,
        rev: doc.revision || '',
        detail: [doc.folder_name || 'Vault', doc.lock_duration_label ? `locked ${doc.lock_duration_label}` : '', doc.machine_name || ''].filter(Boolean).join(' · '),
        state: doc.state,
        href: `#/files/${doc.folder_id}?select=${doc.id}`,
      })),
      ...revChanges.map(a => ({
        kind: 'ECO Approval',
        pn: a.number,
        name: a.title,
        rev: '',
        detail: `Requested by ${a.requested_by_name}`,
        state: 'in_review',
        href: `#/change/${a.id}`,
      })),
      ...revDocs.map(doc => ({
        kind: 'File Review',
        pn: doc.part_number || '',
        name: doc.filename,
        rev: doc.revision || '',
        detail: `${doc.folder_name || 'Vault'} · v${doc.version}`,
        state: doc.state,
        href: `#/files/${doc.folder_id}?select=${doc.id}`,
      })),
      ...pins.map(p => ({
        kind: p.severity === 'blocker' ? 'Blocker Pin' : 'Design Pin',
        pn: (p.view_type || '').toUpperCase(),
        name: p.filename,
        rev: '',
        detail: p.body,
        state: p.severity === 'blocker' ? 'failed' : 'in_work',
        href: `#/doc/${p.document_id}`,
        pinId: p.id,
      })),
    ];
    const actionHost = h('div', { class: 'wb-grid-slot' });
    actionBlock = h('section', { class: 'wb-action-slot', 'aria-label': 'Action Required' },
      h('div', { class: 'wb-section-bar' },
        h('span', null, 'Action Required'),
        h('span', { class: 'badge quiet' }, actionCount)),
      actionHost);
    setTimeout(() => {
      if (!actionHost.isConnected) return;
      grids.push(mountGrid(actionHost, {
        rowData: actionRows,
        columnDefs: [
          { headerName: 'Queue', field: 'kind', width: 120 },
          { headerName: 'Part / ID', field: 'pn', width: 130, cellClass: 'ag-cell-mono' },
          { headerName: 'Item', field: 'name', flex: 1, minWidth: 200 },
          { headerName: 'Rev', field: 'rev', width: 64, cellClass: 'ag-cell-mono' },
          { headerName: 'Details', field: 'detail', flex: 1, minWidth: 200 },
          {
            headerName: 'State',
            field: 'state',
            width: 120,
            cellRenderer: p => stateChip(p.value),
          },
          {
            headerName: '',
            field: 'pinId',
            width: 90,
            sortable: false,
            cellRenderer: p => (p.value && can('engineer') ? h('button', {
              class: 'btn sm ghost',
              onclick: async e => {
                e.stopPropagation();
                try {
                  await patch(`/api/pins/${p.value}`, { status: 'resolved' });
                  toast('Pin resolved', 'ok');
                  renderHome(container, _m, _p, { setTitle });
                } catch (err) { fail(err); }
              },
            }, 'Resolve') : null),
          },
        ],
        onRowClicked: ev => { if (ev.data?.href) location.hash = ev.data.href; },
      }));
    }, 0);
  }

  const relHost = h('div', { class: 'wb-grid-slot' });
  const relSection = h('section', { class: 'wb-grid-slot', 'aria-label': 'Recent Releases and Team Activity' },
    h('div', { class: 'wb-section-bar' },
      h('span', null, 'Recent Releases & Team Activity'),
      h('span', { class: 'badge quiet' }, releases.length),
      h('span', { class: 'spacer' }),
      h('a', { class: 'small', style: { textTransform: 'none', letterSpacing: '0', fontWeight: 500 }, href: '#/files?view=recently_released' }, 'View all releases')),
    relHost);

  let healthBlock = null;
  if (can('approver')) {
    try {
      const th = await get('/api/projects/health');
      const over = th.overdue_deliverables || [];
      const stale = th.stale_checkouts || [];
      const longL = th.long_lead_alerts || [];
      const totalAlerts = over.length + stale.length + longL.length;
      if (totalAlerts > 0) {
        healthBlock = h('section', { class: 'wb-action-slot', 'aria-label': 'Team Health and Bottlenecks' },
          h('div', { class: 'wb-section-bar' },
            h('span', null, 'Team Health & Bottlenecks'),
            h('span', { class: 'badge quiet' }, totalAlerts)),
          h('div', { class: 'page-pad col', style: { gap: '6px' } },
            ...over.slice(0, 5).map(x => h('a', { class: 'small', href: `#/project/${x.project_id}` },
              h('strong', null, 'Overdue Deliverable: '), `${x.project_code} · ${x.title} (${x.assignee_name || 'Unassigned'}, due ${x.due_date})`)),
            ...stale.slice(0, 5).map(x => h('a', { class: 'small', href: `#/doc/${x.id}` },
              h('strong', null, 'Stale Check-out (>72h): '), `${x.filename} (${x.locked_by_name || 'Locked'})`)),
            ...longL.slice(0, 5).map(x => h('a', { class: 'small', href: `#/project/${x.project_id}` },
              h('strong', null, 'Long-Lead Not Ordered: '), `${x.project_code} · ${x.part_number} (${x.lead_time_days}d lead vs ${x.days_remaining}d to ${x.stage_gate || 'gate'})`))));
      }
    } catch (e) { /* non-fatal */ }
  }

  mount(container, h('div', { class: 'wb-home' }, summary, subStrip, localBanner, healthBlock, actionBlock, relSection));

  grids.push(mountGrid(relHost, {
    rowData: releases,
    emptyText: 'No releases recorded yet.',
    columnDefs: [
      { headerName: 'Part Number', field: 'part_number', width: 135, cellClass: 'ag-cell-mono' },
      {
        headerName: 'File Name',
        field: 'filename',
        flex: 2,
        minWidth: 240,
        cellClass: 'ag-cell-primary',
        cellRenderer: p => {
          const r = p.data;
          if (!r) return '';
          const clean = stripPnPrefix(r.filename, r.part_number);
          return h('div', { class: 'name' }, fileNameEl(clean, r.filename));
        },
      },
      {
        headerName: 'Rev',
        field: 'revision',
        width: 82,
        cellRenderer: p => revStamp(p.value),
      },
      {
        headerName: 'Status',
        field: 'state',
        width: 120,
        cellRenderer: () => stateChip('released', 'Released'),
      },
      { headerName: 'Subsystem', field: 'folder_name', width: 150, cellClass: 'ag-cell-sec', valueFormatter: p => p.value || 'Vault' },
      {
        headerName: 'Released By',
        field: 'by',
        width: 165,
        cellRenderer: p => userChip(p.value),
      },
      {
        headerName: 'Date',
        field: 'at',
        width: 120,
        minWidth: 115,
        cellClass: 'ag-cell-sec',
        valueFormatter: p => isoDate(p.value),
      },
    ],
    onRowClicked: ev => { if (ev.data?.id) location.hash = `#/doc/${ev.data.id}`; },
  }));

  const onLocal = () => { if (container.isConnected) renderHome(container, _m, _p, { setTitle }); };
  window.addEventListener('kosha:local-changed', onLocal, { once: true });

  return () => {
    window.removeEventListener('kosha:local-changed', onLocal);
    for (const g of grids) g.destroy();
  };
}
