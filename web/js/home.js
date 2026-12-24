// SPDX-License-Identifier: AGPL-3.0-or-later
// Engineering Cockpit Home: 2-column desktop layout (~62% main ops | ~38% hardware/alerts/telemetry).
import {
  S, h, mount, icon, get, patch, stateChip, cadIcon, fileNameEl, stripPnPrefix,
  revStamp, userChip, can, toast, fail, fileUrl, ago,
} from './core.js';
import { mountGrid, isoDate } from './grid.js';
import { allDirtyLocalFiles, isBridgeConnected, openInApp, syncNow } from './bridge.js?v=20261224b';
import { downloadWithProgress } from './progress.js';

function subCode(name) {
  const clean = String(name || '').replace(/[^A-Za-z0-9]/g, '').toUpperCase();
  const known = {
    AVIONICS: 'AVN',
    PROPULSION: 'PRP',
    AIRFRAME: 'ARF',
    RECOVERY: 'RCV',
    EJECTION: 'EJC',
    CHASSIS: 'CHS',
    SUSPENSION: 'SUS',
    POWERTRAIN: 'PWR',
    AERO: 'AER',
    PAYLOAD: 'PLD',
    STRUCTURES: 'STR',
    COMMONLIBRARY: 'LIB',
  };
  return known[clean] || clean.slice(0, 3) || 'SUB';
}

function dueDeltaLabel(iso) {
  if (!iso) return null;
  const target = new Date(String(iso).slice(0, 10) + 'T00:00:00');
  if (Number.isNaN(target.getTime())) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = Math.round((target.getTime() - today.getTime()) / 86400000);
  if (days < 0) return { text: `${Math.abs(days)}d overdue`, over: true };
  if (days === 0) return { text: 'Due today', over: true };
  return { text: `${days}d left`, over: false };
}

function statusDotClass(doc) {
  if (doc.checked_out_by) return doc.checked_out_by === S.user?.id ? 'accent' : 'warn';
  if (doc.state === 'released') return 'ok';
  if (doc.state === 'in_review') return 'warn';
  if (doc.state === 'obsolete') return 'err';
  return '';
}

const SVG_NS = 'http://www.w3.org/2000/svg';

function cadThumbSvg(filename) {
  const ext = String(filename || '').split('.').pop().toLowerCase();
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('viewBox', '0 0 140 80');
  svg.setAttribute('class', 'wb-cad-svg');
  svg.setAttribute('aria-hidden', 'true');

  const add = (tag, attrs = {}) => {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
    svg.appendChild(el);
    return el;
  };

  if (ext === 'sldasm') {
    // Exploded isometric assembly wireframe
    add('line', { x1: 70, y1: 6, x2: 70, y2: 74, class: 'wb-cad-axis' });
    add('polygon', { points: '70,12 96,24 70,36 44,24', class: 'wb-cad-fill-b wb-cad-tone-asm' });
    add('polygon', { points: '44,24 70,36 70,44 44,32', class: 'wb-cad-fill-a wb-cad-tone-asm' });
    add('polygon', { points: '96,24 70,36 70,44 96,32', class: 'wb-cad-fill-a wb-cad-tone-asm' });
    add('polygon', { points: '70,42 98,54 70,66 42,54', class: 'wb-cad-fill-b' });
    add('polygon', { points: '42,54 70,66 70,73 42,61', class: 'wb-cad-fill-a' });
    add('polygon', { points: '98,54 70,66 70,73 98,61', class: 'wb-cad-fill-a' });
    add('line', { x1: 54, y1: 35, x2: 54, y2: 49, class: 'wb-cad-hidden' });
    add('line', { x1: 86, y1: 35, x2: 86, y2: 49, class: 'wb-cad-hidden' });
  } else if (['sldprt', 'step', 'stp', 'stl', 'iges', 'igs'].includes(ext)) {
    // Isometric machined L-bracket with datum hole & hidden lines
    add('polygon', { points: '34,48 72,30 106,46 68,66', class: 'wb-cad-fill-b' });
    add('polygon', { points: '34,48 68,66 68,72 34,54', class: 'wb-cad-fill-a' });
    add('polygon', { points: '68,66 106,46 106,52 68,72', class: 'wb-cad-fill-a' });
    add('polygon', { points: '56,14 72,22 72,48 56,40', class: 'wb-cad-fill-b wb-cad-tone-part' });
    add('polygon', { points: '56,14 66,9 82,17 72,22', class: 'wb-cad-fill-a wb-cad-tone-part' });
    add('polygon', { points: '72,22 82,17 82,43 72,48', class: 'wb-cad-fill-a wb-cad-tone-part' });
    add('ellipse', { cx: 80, cy: 50, rx: 9, ry: 4.6, class: 'wb-cad-wire wb-cad-tone-part' });
    add('line', { x1: 71, y1: 50, x2: 89, y2: 50, class: 'wb-cad-axis' });
    add('line', { x1: 80, y1: 42, x2: 80, y2: 58, class: 'wb-cad-axis' });
  } else if (['dxf', 'slddrw', 'dwg', 'pdf'].includes(ext)) {
    // 2D orthographic engineering drawing sheet with title block & dimensions
    add('rect', { x: 10, y: 7, width: 120, height: 66, class: 'wb-cad-frame' });
    add('rect', { x: 13, y: 10, width: 114, height: 60, class: 'wb-cad-wire' });
    // Front view
    add('rect', { x: 24, y: 20, width: 42, height: 26, class: 'wb-cad-fill-b wb-cad-tone-drw' });
    add('circle', { cx: 45, cy: 33, r: 7, class: 'wb-cad-wire wb-cad-tone-drw' });
    add('line', { x1: 34, y1: 33, x2: 56, y2: 33, class: 'wb-cad-axis' });
    add('line', { x1: 45, y1: 22, x2: 45, y2: 44, class: 'wb-cad-axis' });
    // Side view
    add('rect', { x: 80, y: 20, width: 18, height: 26, class: 'wb-cad-fill-a' });
    add('line', { x1: 80, y1: 26, x2: 98, y2: 26, class: 'wb-cad-hidden' });
    add('line', { x1: 80, y1: 40, x2: 98, y2: 40, class: 'wb-cad-hidden' });
    // Dimension line
    add('line', { x1: 24, y1: 54, x2: 66, y2: 54, class: 'wb-cad-wire' });
    add('line', { x1: 24, y1: 48, x2: 24, y2: 57, class: 'wb-cad-frame' });
    add('line', { x1: 66, y1: 48, x2: 66, y2: 57, class: 'wb-cad-frame' });
    // Title block
    add('rect', { x: 84, y: 54, width: 43, height: 16, class: 'wb-cad-fill-a' });
    add('line', { x1: 84, y1: 62, x2: 127, y2: 62, class: 'wb-cad-frame' });
  } else if (ext === 'kicad_pcb') {
    // PCB outline with IC package, pads & routed traces
    add('rect', { x: 20, y: 12, width: 100, height: 56, rx: 3, class: 'wb-cad-fill-b wb-cad-tone-pcb' });
    add('circle', { cx: 27, cy: 19, r: 2.5, class: 'wb-cad-wire' });
    add('circle', { cx: 113, cy: 19, r: 2.5, class: 'wb-cad-wire' });
    add('circle', { cx: 27, cy: 61, r: 2.5, class: 'wb-cad-wire' });
    add('circle', { cx: 113, cy: 61, r: 2.5, class: 'wb-cad-wire' });
    add('rect', { x: 54, y: 26, width: 32, height: 28, class: 'wb-cad-fill-a wb-cad-tone-pcb' });
    add('path', { d: 'M54,32 H40 L34,38 V52', class: 'wb-cad-wire wb-cad-tone-pcb' });
    add('path', { d: 'M54,40 H44 L38,46', class: 'wb-cad-wire' });
    add('path', { d: 'M86,32 H100 L106,38 V52', class: 'wb-cad-wire wb-cad-tone-pcb' });
    add('path', { d: 'M86,44 H98 L104,50', class: 'wb-cad-wire' });
  } else if (ext === 'kicad_sch') {
    // Schematic logic block & nets
    add('rect', { x: 46, y: 18, width: 48, height: 44, class: 'wb-cad-fill-b wb-cad-tone-sch' });
    add('path', { d: 'M18,28 H46 M18,40 H46 M18,52 H46', class: 'wb-cad-wire wb-cad-tone-sch' });
    add('path', { d: 'M94,32 H122 M94,48 H122', class: 'wb-cad-wire wb-cad-tone-sch' });
    add('circle', { cx: 30, cy: 28, r: 2, class: 'wb-cad-fill-a wb-cad-tone-sch' });
    add('path', { d: 'M30,28 V66 H110 V48', class: 'wb-cad-hidden' });
  } else {
    // Neutral document wireframe
    add('rect', { x: 46, y: 10, width: 48, height: 60, class: 'wb-cad-fill-b' });
    add('line', { x1: 54, y1: 24, x2: 86, y2: 24, class: 'wb-cad-wire' });
    add('line', { x1: 54, y1: 34, x2: 86, y2: 34, class: 'wb-cad-frame' });
    add('line', { x1: 54, y1: 44, x2: 78, y2: 44, class: 'wb-cad-frame' });
    add('line', { x1: 54, y1: 54, x2: 70, y2: 54, class: 'wb-cad-frame' });
  }

  return svg;
}

function thumbBox(doc) {
  const ext = String(doc.filename || '').split('.').pop().toUpperCase() || 'FILE';
  const badge = h('span', { class: 'wb-thumb-ext' }, ext.length > 6 ? ext.slice(0, 6) : ext);
  const box = h('div', { class: 'wb-thumb-img' });
  const fallback = () => mount(box, cadThumbSvg(doc.filename), badge);
  if (doc.preview_kind === 'png') {
    const img = h('img', {
      src: fileUrl(doc.id, 'preview'),
      alt: doc.filename,
      loading: 'lazy',
      onerror: fallback,
    });
    box.append(img, badge);
    return box;
  }
  fallback();
  return box;
}

export async function renderHome(container, _m, _p, { setTitle }) {
  setTitle('Home');
  mount(container, h('div', { class: 'page-pad muted small' }, 'Loading cockpit...'));

  const [d, devHome, health, hygn, pubJobs, diag] = await Promise.all([
    get('/api/dashboard/student'),
    get('/api/deviations/home').catch(() => null),
    can('approver') ? get('/api/projects/health').catch(() => null) : Promise.resolve(null),
    can('approver') ? get('/api/librarian/suggestions?status=pending').catch(() => null) : Promise.resolve(null),
    can('engineer') ? get('/api/publish/jobs?limit=8').catch(() => null) : Promise.resolve(null),
    can('admin') ? get('/api/admin/diagnostics').catch(() => null) : Promise.resolve(null),
  ]);

  const myOut = d.checked_out_by_me || [];
  const mySubs = d.my_subsystems || [];
  const revChanges = d.pending_my_review?.changes || [];
  const revDocs = d.pending_my_review?.documents || [];
  const pins = d.assigned_pins || [];
  const myDelivs = d.my_deliverables || [];
  const releases = d.recent_releases || [];
  const activeProjects = d.active_projects || [];
  const localDirty = allDirtyLocalFiles();
  const grids = [];

  // ---- Optional compact Getting Started mission strip (top, dismissible)
  const mission = d.mission || {};
  const mDoneKey = 'kosha.mission_dismissed';
  let mDismissed = false;
  try { mDismissed = localStorage.getItem(mDoneKey) === '1'; } catch (e) { /* ignore */ }
  const mSteps = [
    { label: '1. Connect Desktop Sync', done: isBridgeConnected(), href: '#/files' },
    { label: '2. Check Out Training Part', done: Boolean(mission.checked_out_any), href: mission.training_folder_id ? `#/files/${mission.training_folder_id}` : '#/files' },
    { label: '3. Save & Check In', done: Boolean(mission.checked_in_any), href: mission.training_folder_id ? `#/files/${mission.training_folder_id}` : '#/files' },
    { label: '4. Add a Review Pin', done: Boolean(mission.pinned_any), href: mission.training_folder_id ? `#/files/${mission.training_folder_id}` : '#/files' },
  ];
  const allMissionDone = mSteps.every(s => s.done);
  if (allMissionDone) {
    try { localStorage.setItem(mDoneKey, '1'); } catch (e) { /* ignore */ }
  }
  const missionBar = (!mDismissed && !allMissionDone) ? h('div', { class: 'mission-bar', role: 'region', 'aria-label': 'First-run mission' },
    h('span', { class: 'mission-lbl' }, 'Getting Started'),
    ...mSteps.flatMap((ms, idx) => [
      idx > 0 ? h('span', { class: 'mission-sep' }, '→') : null,
      h('a', { class: `mission-step ${ms.done ? 'done' : ''}`, href: ms.href },
        ms.done ? icon('check', 13) : null,
        ms.label),
    ].filter(Boolean)),
    h('span', { class: 'spacer' }),
    h('button', {
      type: 'button',
      class: 'btn ghost icon',
      title: 'Dismiss permanently',
      'aria-label': 'Dismiss mission bar',
      onclick: () => {
        try { localStorage.setItem(mDoneKey, '1'); } catch (e) { /* ignore */ }
        missionBar.remove();
      },
    }, icon('x', 14))) : null;

  // ---- Full-width Top Quick-Launch Strip (aligns Left & Right columns onto the same baseline)
  const bridgeConnected = isBridgeConnected();
  const cmdBar = h('div', { class: 'wb-cmd-bar', role: 'toolbar', 'aria-label': 'Quick launch' },
    can('engineer') ? h('a', { class: 'btn primary sm', href: '#/files?new=1' }, icon('plus', 14), 'New Design') : null,
    h('a', { class: 'btn sm', href: '#/files' }, icon('kosha', 14), 'Open Explorer'),
    h('a', { class: 'btn sm', href: '#/boms' }, icon('bom', 14), 'BOMs'),
    h('button', {
      type: 'button',
      class: 'btn sm',
      onclick: () => downloadWithProgress({
        title: 'Season Archive ZIP',
        url: `/api/archive/season?access_token=${encodeURIComponent(S.token)}`,
        filename: 'VEGAKosha_Season_Archive.zip',
        steps: ['Collect released files & hydrate cold blobs', 'Stream archive ZIP bytes', 'Save archive to disk'],
      }),
    }, icon('download', 14), 'Season Archive ZIP'),
    localDirty.length ? h('a', { class: 'btn sm ghost', href: '#/files', title: 'Review unsynced local files in C:\\Kosha\\' },
      icon('warn', 13), `${localDirty.length} Local`) : null,
    h('span', { class: 'spacer' }),
    bridgeConnected
      ? h('button', {
        type: 'button',
        class: 'wb-sync-pill on',
        title: 'Click to sync C:\\Kosha\\ now',
        onclick: () => syncNow().then(() => toast('Synced C:\\Kosha\\', 'ok')).catch(fail),
      }, h('span', { class: 'wb-sync-dot' }), 'C:\\Kosha Connected')
      : h('a', { class: 'wb-sync-pill', href: '#/admin', title: 'Configure VEGAKosha Desktop sync' },
        h('span', { class: 'wb-sync-dot' }), 'Desktop Offline'));

  const projectsPane = activeProjects.length ? h('section', { class: 'wb-pane', 'aria-label': 'Active Projects' },
    h('div', { class: 'wb-section-bar' },
      h('span', null, 'Active Projects'),
      h('span', { class: 'badge quiet' }, activeProjects.length),
      h('span', { class: 'spacer' }),
      h('a', { class: 'small', style: { textTransform: 'none', letterSpacing: '0', fontWeight: 500 }, href: '#/projects' }, 'All projects')),
    h('div', { class: 'wb-proj-grid' }, activeProjects.map(pr => {
      const due = dueDeltaLabel(pr.next_gate_date);
      const subItems = pr.subsystems || [];
      return h('article', { class: 'wb-proj-card' },
        h('div', { class: 'wb-proj-card-h' },
          h('div', { class: 'wb-proj-title-wrap' },
            h('div', { class: 'wb-proj-code-row' },
              h('a', { class: 'wb-proj-code', href: `#/project/${pr.id}` }, pr.code),
              h('span', { class: 'wb-proj-name', title: pr.name || '' }, pr.name || pr.code)),
            h('div', { class: 'wb-proj-sub' }, [pr.team_name, pr.category].filter(Boolean).join(' · ') || 'Project')),
          h('div', { class: 'wb-proj-stage' },
            pr.current_stage ? h('span', { class: 'chip' }, pr.current_stage) : null,
            due ? h('span', { class: `wb-due ${due.over ? 'over' : ''}` }, due.text) : null)),
        subItems.length ? h('div', { class: 'wb-sub-strip-blocks', 'aria-label': 'Subsystem readiness' },
          subItems.map(sd => {
            const label = sd.status === 'ok' ? 'Released / Done' : sd.status === 'blocked' ? 'Blocked / Overdue' : sd.status === 'warn' ? 'Active' : 'Idle';
            const tip = `${sd.name}: ${label} (${sd.done}/${sd.total} deliv)`;
            const cls = `wb-sub-blk pt-st-${sd.status || 'idle'}`;
            const tag = subCode(sd.name);
            return sd.folder_id
              ? h('a', { class: cls, href: `#/files/${sd.folder_id}`, title: tip }, tag)
              : h('span', { class: cls, title: tip }, tag);
          })) : null,
        h('div', { class: 'wb-proj-foot' },
          h('span', { class: 'wb-proj-prog' }, `${pr.deliverables_done}/${pr.deliverables_total} deliv`),
          h('a', { class: 'btn sm', href: `#/project/${pr.id}` }, 'Track Project'),
          pr.folder_id ? h('a', { class: 'btn sm ghost', href: `#/files/${pr.folder_id}` }, 'Open Folder') : null));
    }))) : null;

  // ---- My Active Work (3-Tab Actionable Queue)
  const tabLocalRows = [
    ...myOut.map(doc => ({
      tag: 'OUT',
      tagCls: 'accent',
      title: doc.filename,
      meta: [doc.part_number, doc.revision ? `REV ${doc.revision}` : '', doc.folder_name || 'Vault', doc.lock_duration_label ? `locked ${doc.lock_duration_label}` : ''].filter(Boolean).join(' · '),
      href: `#/files/${doc.folder_id}?select=${doc.id}`,
    })),
    ...localDirty.map(lf => ({
      tag: 'LOCAL',
      tagCls: 'warn',
      title: lf.filename,
      meta: lf.relative_path,
      onClick: () => openInApp(lf.relative_path, true).catch(fail),
    })),
  ];
  const tabReviewRows = [
    ...revChanges.map(a => ({
      tag: 'ECO',
      tagCls: 'warn',
      title: `${a.number} ${a.title}`,
      meta: `Requested by ${a.requested_by_name}`,
      href: `#/change/${a.id}`,
    })),
    ...revDocs.map(doc => ({
      tag: 'FILE',
      tagCls: 'warn',
      title: doc.filename,
      meta: [doc.part_number, doc.folder_name || 'Vault', `v${doc.version}`].filter(Boolean).join(' · '),
      href: `#/files/${doc.folder_id}?select=${doc.id}`,
    })),
  ];
  const tabPinRows = [
    ...pins.map(p => ({
      tag: p.severity === 'blocker' ? 'BLK' : 'PIN',
      tagCls: p.severity === 'blocker' ? 'err' : 'info',
      title: `${p.filename}: ${p.body}`,
      meta: (p.view_type || '').toUpperCase(),
      href: `#/doc/${p.document_id}`,
      pinId: p.id,
    })),
    ...myDelivs.map(dl => ({
      tag: 'DLV',
      tagCls: dl.due_date && dl.due_date < new Date().toISOString().slice(0, 10) ? 'err' : 'info',
      title: dl.title,
      meta: [dl.project_code, dl.subsystem_name, dl.due_date ? `due ${dl.due_date}` : ''].filter(Boolean).join(' · '),
      href: `#/project/${dl.project_id}`,
    })),
  ];

  const totalAction = tabLocalRows.length + tabReviewRows.length + tabPinRows.length;
  let activeWorkTab = tabLocalRows.length ? 'out' : (tabReviewRows.length ? 'rev' : 'pin');
  const workBody = h('div');
  const workTabs = h('div', { class: 'wb-work-tabs', role: 'tablist', 'aria-label': 'My active work queues' });

  const renderWorkTab = () => {
    const defs = [
      ['out', 'Checked Out / Local Only', tabLocalRows.length],
      ['rev', 'Pending My Review', tabReviewRows.length],
      ['pin', 'Pins & Deliverables', tabPinRows.length],
    ];
    mount(workTabs, defs.map(([k, lbl, n]) => h('button', {
      type: 'button',
      role: 'tab',
      'aria-pressed': String(activeWorkTab === k),
      onclick: () => { activeWorkTab = k; renderWorkTab(); },
    }, lbl, h('span', { class: 'badge quiet' }, n))));

    const rows = activeWorkTab === 'out' ? tabLocalRows : (activeWorkTab === 'rev' ? tabReviewRows : tabPinRows);
    if (!rows.length) {
      mount(workBody, h('div', { class: 'wb-work-empty' },
        icon('check', 14),
        h('span', null, 'Nothing waiting in this queue.'),
        h('a', { class: 'small', href: '#/files' }, 'Browse Vault')));
      return;
    }
    mount(workBody, h('div', { class: 'wb-work-list' }, rows.map(r => {
      const inner = [
        h('span', { class: `wb-alert-tag ${r.tagCls === 'accent' ? 'info' : r.tagCls}` }, r.tag),
        h('div', { class: 'wb-work-main' },
          h('span', { class: 'wb-work-title' }, r.title),
          r.meta ? h('span', { class: 'wb-work-meta' }, r.meta) : null),
        r.pinId && can('engineer') ? h('button', {
          type: 'button',
          class: 'btn sm ghost',
          onclick: async e => {
            e.preventDefault();
            e.stopPropagation();
            try {
              await patch(`/api/pins/${r.pinId}`, { status: 'resolved' });
              toast('Pin resolved', 'ok');
              renderHome(container, _m, _p, { setTitle });
            } catch (err) { fail(err); }
          },
        }, 'Resolve') : null,
      ];
      return r.onClick
        ? h('a', { class: 'wb-work-row', href: '#/files', onclick: e => { e.preventDefault(); r.onClick(); } }, ...inner)
        : h('a', { class: 'wb-work-row', href: r.href }, ...inner);
    })));
  };

  const workPane = h('section', { class: 'wb-pane', 'aria-label': 'My Active Work' },
    h('div', { class: 'wb-section-bar' },
      h('span', null, 'My Active Work'),
      h('span', { class: 'badge quiet' }, totalAction)),
    totalAction === 0
      ? h('div', { class: 'wb-work-empty' },
        icon('check', 14),
        h('span', null, 'No files checked out or pending review'),
        h('span', { class: 'spacer' }),
        isBridgeConnected()
          ? h('button', { type: 'button', class: 'btn sm ghost', onclick: () => syncNow().then(() => toast('Synced C:\\Kosha\\', 'ok')).catch(fail) }, icon('refresh', 13), 'Sync C:\\Kosha')
          : null,
        h('a', { class: 'btn sm ghost', href: '#/files' }, 'Browse Vault'))
      : h('div', null, workTabs, workBody));
  if (totalAction > 0) renderWorkTab();

  // ---- Recent Releases & Team Activity (Compact AG Grid)
  const relHost = h('div', { class: 'wb-grid-slot' });
  const relPane = h('section', { class: 'wb-pane wb-pane-grow', 'aria-label': 'Recent Releases and Team Activity' },
    h('div', { class: 'wb-section-bar' },
      h('span', null, 'Recent Releases & Team Activity'),
      h('span', { class: 'badge quiet' }, releases.length),
      h('span', { class: 'spacer' }),
      h('a', { class: 'small', style: { textTransform: 'none', letterSpacing: '0', fontWeight: 500 }, href: '#/files?view=recently_released' }, 'View all')),
    relHost);

  // ---- Right Sidebar Column (~38%): Jump Back In + Alerts + Telemetry
  const favDocIds = new Set((S.wb?.favourites || []).filter(f => f.kind === 'document').map(f => Number(f.ref_id)));
  const recentDocs = d.recent_docs || [];
  const jumpDocs = [];
  const seenJump = new Set();
  for (const doc of recentDocs) {
    if (favDocIds.has(Number(doc.id)) && !seenJump.has(doc.id)) { seenJump.add(doc.id); jumpDocs.push(doc); }
  }
  for (const doc of recentDocs) {
    if (!seenJump.has(doc.id) && jumpDocs.length < 4) { seenJump.add(doc.id); jumpDocs.push(doc); }
  }

  const jumpPane = h('section', { class: 'wb-pane', 'aria-label': 'Jump Back In' },
    h('div', { class: 'wb-section-bar' },
      h('span', null, 'Jump Back In'),
      h('span', { class: 'badge quiet' }, jumpDocs.length)),
    jumpDocs.length
      ? h('div', { class: 'wb-thumb-grid' }, jumpDocs.map(doc => {
        const clean = stripPnPrefix(doc.filename, doc.part_number);
        const href = doc.folder_id ? `#/files/${doc.folder_id}?select=${doc.id}` : `#/doc/${doc.id}`;
        return h('a', { class: 'wb-thumb-card', href, title: doc.filename },
          thumbBox(doc),
          h('div', { class: 'wb-thumb-meta' },
            h('div', { class: 'wb-thumb-name' }, clean),
            h('div', { class: 'wb-thumb-sub' },
              doc.part_number ? h('span', { class: 'mono' }, doc.part_number) : null,
              doc.revision ? h('span', { class: 'mono' }, `REV ${doc.revision}`) : null,
              h('span', { class: `wb-status-dot ${statusDotClass(doc)}`, title: doc.checked_out_by ? `Locked by ${doc.checked_out_name || 'user'}` : doc.state }))));
      }))
      : h('div', { class: 'wb-work-empty' }, 'No recent CAD or ECAD files yet.'));

  // ---- Alerts, Deviations & Bottlenecks
  const alertRows = [];
  for (const dv of (devHome?.waiting_for_me || []).slice(0, 4)) {
    alertRows.push({ tag: 'DEV', cls: 'warn', title: `${dv.number} awaiting approval`, sub: dv.title, href: `#/deviation/${dv.id}` });
  }
  for (const dv of (devHome?.active || []).slice(0, 4)) {
    alertRows.push({ tag: 'DEV', cls: 'info', title: `${dv.number} active waiver`, sub: [dv.title, dv.limits].filter(Boolean).join(' · '), href: `#/deviation/${dv.id}` });
  }
  if (health) {
    for (const x of (health.long_lead_alerts || []).slice(0, 4)) {
      alertRows.push({ tag: 'LEAD', cls: 'warn', title: `${x.project_code} · ${x.part_number}`, sub: `${x.lead_time_days}d lead vs ${x.days_remaining}d to ${x.stage_gate || 'gate'}`, href: `#/project/${x.project_id}` });
    }
    for (const x of (health.overdue_deliverables || []).slice(0, 4)) {
      alertRows.push({ tag: 'DUE', cls: 'err', title: `${x.project_code} · ${x.title}`, sub: `${x.assignee_name || 'Unassigned'} · due ${x.due_date}`, href: `#/project/${x.project_id}` });
    }
    for (const x of (health.stale_checkouts || []).slice(0, 4)) {
      alertRows.push({ tag: 'LOCK', cls: 'warn', title: x.filename, sub: `Stale check-out >72h (${x.locked_by_name || 'Locked'})`, href: `#/doc/${x.id}` });
    }
  }
  const hygnCount = hygn?.suggestions?.length || 0;
  if (hygnCount > 0) {
    alertRows.push({ tag: 'HYG', cls: 'info', title: `${hygnCount} Vault Hygiene proposal${hygnCount === 1 ? '' : 's'}`, sub: 'Review in Admin > Vault Hygiene', href: '#/admin' });
  }

  const alertsPane = h('section', { class: 'wb-pane', 'aria-label': 'Alerts, Deviations and Bottlenecks' },
    h('div', { class: 'wb-section-bar' },
      h('span', null, 'Alerts, Deviations & Bottlenecks'),
      h('span', { class: 'badge quiet' }, alertRows.length)),
    alertRows.length
      ? h('div', { class: 'wb-alert-list' }, alertRows.map(a =>
        h('a', { class: 'wb-alert-row', href: a.href },
          h('span', { class: `wb-alert-tag ${a.cls}` }, a.tag),
          h('div', { class: 'wb-alert-body' },
            h('div', { class: 'wb-alert-title' }, a.title),
            a.sub ? h('div', { class: 'wb-alert-sub' }, a.sub) : null))))
      : h('div', { class: 'wb-work-empty' }, icon('check', 14), h('span', null, 'No active deviations or bottlenecks.')));

  // ---- Workstation & System Telemetry
  const bridgeOn = isBridgeConnected();
  const scopeText = mySubs.length ? mySubs.map(s => s.name).slice(0, 4).join(', ') + (mySubs.length > 4 ? ` +${mySubs.length - 4}` : '') : 'All vault folders';
  const jobs = pubJobs?.jobs || [];
  const pendingJobs = jobs.filter(j => j.status === 'pending' || j.status === 'running' || j.status === 'queued').length;
  const lastJob = jobs[0];
  const pubText = !can('engineer') ? null : pendingJobs > 0
    ? `${pendingJobs} pending (${lastJob?.target_agent || 'job'})`
    : (lastJob ? `${lastJob.status} · ${lastJob.target_agent || 'publish'}` : 'Idle');

  const teleRows = [
    [
      'Desktop Sync (C:\\Kosha)',
      h('span', { class: 'row', style: { gap: '6px', width: '100%' } },
        h('span', { style: { color: bridgeOn ? 'var(--ok)' : 'var(--muted)', fontWeight: 500 } }, bridgeOn ? 'Connected' : 'Offline'),
        h('span', { class: 'spacer' }),
        bridgeOn
          ? h('button', { type: 'button', class: 'btn sm ghost', onclick: () => syncNow().then(() => toast('Synced C:\\Kosha\\', 'ok')).catch(fail) }, 'Sync Now')
          : h('a', { class: 'small', href: '#/admin' }, 'Setup Desktop')),
    ],
    ['Active Workspace Scope', h('span', { class: 'ellipsis', title: scopeText }, scopeText)],
  ];
  if (pubText !== null) {
    teleRows.push(['Publish Queue', h('span', { class: 'mono', style: { fontSize: '12px' } }, pubText)]);
  }
  if (diag?.backup) {
    const bk = diag.backup;
    const ok = Boolean(bk.last?.ok && !bk.warning);
    const label = bk.last?.at ? `${ok ? 'Verified' : 'Attention'} · ${ago(bk.last.at)}` : 'Not recorded';
    teleRows.push([
      'Encrypted GDrive Backup',
      h('a', { href: '#/admin', style: { color: ok ? 'var(--ok)' : 'var(--warn)', fontWeight: 500 } }, label),
    ]);
  }

  const telemetryPane = h('section', { class: 'wb-pane wb-telemetry', 'aria-label': 'Workstation and System Telemetry' },
    h('div', { class: 'wb-section-bar' }, h('span', null, 'Workstation & System Telemetry')),
    h('div', { class: 'dc-spec' }, teleRows.flatMap(([k, v]) => [
      h('div', { class: 'dc-lbl' }, k),
      h('div', { class: 'dc-val' }, v),
    ])));

  const mainCol = h('div', { class: 'wb-col-main' }, projectsPane, workPane, relPane);
  const sideCol = h('aside', { class: 'wb-col-side', 'aria-label': 'Hardware, alerts and telemetry' }, jumpPane, alertsPane, telemetryPane);

  mount(container, h('div', { class: 'wb-home' }, missionBar, cmdBar, h('div', { class: 'wb-cockpit' }, mainCol, sideCol)));

  grids.push(mountGrid(relHost, {
    rowData: releases,
    autoSize: false,
    emptyText: 'No releases recorded yet.',
    columnDefs: [
      { headerName: 'Part Number', field: 'part_number', width: 118, minWidth: 114, cellClass: 'ag-cell-mono' },
      {
        headerName: 'File Name',
        field: 'filename',
        flex: 1,
        minWidth: 180,
        cellClass: 'ag-cell-primary',
        cellRenderer: p => {
          const r = p.data;
          if (!r) return '';
          const clean = stripPnPrefix(r.filename, r.part_number);
          return h('div', { class: 'name' }, cadIcon(r.filename, 15), fileNameEl(clean, r.filename));
        },
      },
      { headerName: 'Rev', field: 'revision', width: 70, minWidth: 66, cellRenderer: p => revStamp(p.value) },
      { headerName: 'Status', field: 'state', width: 104, minWidth: 100, cellRenderer: () => stateChip('released', 'Released') },
      { headerName: 'Subsystem', field: 'folder_name', width: 116, minWidth: 100, cellClass: 'ag-cell-sec', valueFormatter: p => p.value || 'Vault' },
      { headerName: 'Released By', field: 'by', width: 136, minWidth: 120, cellRenderer: p => userChip(p.value) },
      { headerName: 'Date', field: 'at', width: 104, minWidth: 100, cellClass: 'ag-cell-sec', valueFormatter: p => isoDate(p.value) },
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
