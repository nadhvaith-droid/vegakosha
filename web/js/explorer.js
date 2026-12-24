// SPDX-License-Identifier: AGPL-3.0-or-later
// The Explorer: folders, files, ribbon, preview pane, right-click menus, drag & drop.
import {
  S, h, mount, clear, icon, get, post, patch, del, upload, resumableUpload, RESUMABLE_FROM, toast, fail, busy, dialog, confirmDlg, prompt,
  contextMenu, closeMenu, stateChip, typeChip, cadIcon, fileNameEl, stripPnPrefix, revStamp, userChip, lockBadge, lifecyclePipe,
  fmtDate, ago, fmtSize, fileUrl, downloadDoc, store, can, thumb, makeSplitter, STATE_PLAIN, STATE_LABEL,
} from './core.js';
import { openViewer } from './viewer.js';
import { mountGrid, isoDate } from './grid.js';
import { createNamingWidget } from './naming.js?v=20261221a';
import { preflightDialog, showReceipt } from './preflight.js';
import { openProgressModal } from './progress.js';
import { auditCell } from './sheet.js';
import {
  isBridgeConnected, localFilesForFolder, localStatusFor, syncNow, startBridge,
  createFromTemplate, openInApp, readLocalFile, markSynced,
} from './bridge.js?v=20261224b';

const NATIVE_EXTS = new Set(['sldprt', 'sldasm', 'slddrw', 'kicad_pro', 'kicad_sch', 'kicad_pcb', 'docx', 'xlsx', 'pptx', 'step', 'stp', 'dxf']);

const E = {
  folders: [], byId: new Map(), kids: new Map(),
  expanded: new Set(store('expanded') || []),
  cur: null, quickView: null, data: null, sel: new Set(), anchor: null, focus: null,
  sort: store('sort') || { key: 'name', dir: 1 },
  view: store('view') || 'details',
  showPreview: store('preview') !== false,
  dock: store('inspectDock') || 'right',
  inspectTab: store('inspectTab') || 'preview',
  visibleCols: new Set(store('ex_cols') || ['part_number', 'state', 'revision', 'version', 'checked_out_name', 'created_by_name', 'updated_at']),
  filter: '', details: new Map(), boms: new Map(), contains: new Map(), whereUsed: new Map(), pinsFor: null, pinsEl: null,
};
let ui = null;

const QUICK_VIEWS = [
  ['checked_out', 'Checked Out By Me', 'checkout'],
  ['waiting_review', 'Waiting My Review', 'review'],
  ['open_pins', 'My Open Pins', 'info'],
  ['recently_released', 'Recently Released', 'release'],
];

const changed = () => window.dispatchEvent(new Event('kosha:changed'));

export async function renderExplorer(container, [folderParam], params, { setTitle }) {
  setTitle('Explorer');
  await loadFolders();
  const qv = params.view && QUICK_VIEWS.some(([k]) => k === params.view) ? params.view : null;
  let fid = qv ? null : (folderParam ? Number(folderParam) : (store('folder') || null));
  if (!qv && (!fid || !E.byId.has(fid))) fid = rootId();
  if (!qv && !folderParam) { history.replaceState(null, '', `#/files/${fid}`); }
  if (E.cur !== fid || E.quickView !== qv) { E.sel.clear(); E.focus = null; E.anchor = null; E.filter = ''; }
  E.quickView = qv;
  E.cur = fid;
  if (fid) {
    store('folder', fid);
    for (const f of pathTo(fid)) E.expanded.add(f.id);
  }
  buildLayout(container);
  await loadContents();
  if (params.select) { E.sel = new Set([`d:${params.select}`]); E.focus = `d:${params.select}`; }
  renderAll();
  ui.list.focus({ preventScroll: true });
  if (params.new === '1' && can('engineer')) {
    history.replaceState(null, '', E.cur ? `#/files/${E.cur}` : '#/files');
    setTimeout(() => {
      const btn = ui?.toolbar?.querySelector('button[title*="template" i]') || ui?.toolbar?.querySelector('button');
      if (btn) openNewDesignMenu({ currentTarget: btn });
    }, 60);
  }
  const onKey = e => globalKeys(e);
  const onLocal = () => { if (ui) { renderList(); renderSelection(); } };
  document.addEventListener('keydown', onKey);
  window.addEventListener('kosha:local-changed', onLocal);
  return () => {
    document.removeEventListener('keydown', onKey);
    window.removeEventListener('kosha:local-changed', onLocal);
    if (ui && ui.grid) { ui.grid.destroy(); ui.grid = null; }
    ui = null;
  };
}

// ------------------------------------------------------------------ data
async function loadFolders() {
  const r = await get('/api/folders');
  E.folders = r.folders;
  E.byId = new Map(r.folders.map(f => [f.id, f]));
  E.kids = new Map();
  for (const f of r.folders) {
    const k = f.parent_id || 0;
    if (!E.kids.has(k)) E.kids.set(k, []);
    E.kids.get(k).push(f);
  }
}
const rootId = () => (E.kids.get(0) || [])[0]?.id;
function pathTo(id) {
  const out = [];
  let f = E.byId.get(id);
  const seen = new Set();
  while (f && !seen.has(f.id)) { seen.add(f.id); out.unshift(f); f = E.byId.get(f.parent_id); }
  return out;
}
async function loadContents() {
  if (E.quickView) {
    const r = await get(`/api/documents?view=${encodeURIComponent(E.quickView)}`);
    E.data = { folder: null, folders: [], documents: r.documents || [] };
  } else {
    E.data = await get(`/api/folders/${E.cur}/contents`);
  }
  E.details.clear();
  E.boms.clear();
  E.contains.clear();
  E.whereUsed.clear();
  E.pinsFor = null;
  E.pinsEl = null;
  const keys = new Set(rows().map(r => r.key));
  for (const k of [...E.sel]) if (!keys.has(k)) E.sel.delete(k);
}
async function refresh(keepSel = true) {
  const sel = new Set(E.sel);
  await loadFolders();
  await loadContents();
  if (keepSel) { const keys = new Set(rows().map(r => r.key)); E.sel = new Set([...sel].filter(k => keys.has(k))); }
  renderAll();
  changed();
}

function currentFolderRelPath() {
  if (E.quickView || !E.cur) return '';
  const chain = pathTo(E.cur);
  // Skip the single root "Kosha" container folder so C:\Kosha\<Subsystem>\... matches 1:1
  const segs = chain.length > 1 && !chain[0].parent_id ? chain.slice(1) : chain;
  return segs.map(f => f.name).join('/');
}

function docRelPath(d) {
  const base = currentFolderRelPath();
  return base ? `${base}/${d.filename}` : d.filename;
}

function rows() {
  if (!E.data) return [];
  const f = E.filter.toLowerCase();
  const folders = E.data.folders.map(x => ({ key: `f:${x.id}`, kind: 'folder', ...x, filename: x.name }));
  const localMap = new Map();
  if (!E.quickView && isBridgeConnected()) {
    for (const lf of localFilesForFolder(currentFolderRelPath())) {
      localMap.set((lf.filename || '').toLowerCase(), lf);
    }
  }
  const seenNames = new Set();
  const docs = E.data.documents.map(x => {
    const lc = localMap.get((x.filename || '').toLowerCase());
    seenNames.add((x.filename || '').toLowerCase());
    return {
      key: `d:${x.id}`,
      kind: 'doc',
      ...x,
      local_status: lc ? lc.status : null,
      relative_path: lc ? lc.relative_path : docRelPath(x),
    };
  });
  const localOnly = [];
  for (const [lname, lf] of localMap.entries()) {
    if (seenNames.has(lname)) continue;
    localOnly.push({
      key: `l:${lf.relative_path}`,
      kind: 'local',
      filename: lf.filename,
      relative_path: lf.relative_path,
      state: 'local_only',
      local_status: 'local_only',
      updated_at: lf.modified_utc,
      size: lf.size_bytes,
      ext: (lf.filename.split('.').pop() || '').toLowerCase(),
    });
  }
  const match = r => !f || [r.filename, r.part_number, r.description].some(v => (v || '').toLowerCase().includes(f));
  const k = E.sort.key;
  const val = r => {
    if (k === 'name') return (r.filename || '').toLowerCase();
    if (k === 'updated_at') return r.updated_at || r.created_at || '';
    const v = r[k];
    return typeof v === 'string' ? v.toLowerCase() : (v ?? '');
  };
  const cmp = (a, b) => (val(a) < val(b) ? -1 : val(a) > val(b) ? 1 : 0) * E.sort.dir;
  return [...folders.filter(match).sort(cmp), ...localOnly.filter(match).sort(cmp), ...docs.filter(match).sort(cmp)];
}
const selectedDocs = () => rows().filter(r => r.kind === 'doc' && E.sel.has(r.key));
const selectedLocalRows = () => rows().filter(r => (r.kind === 'local' || r.local_status === 'modified_locally') && E.sel.has(r.key));
const selectedRows = () => rows().filter(r => E.sel.has(r.key));

// ------------------------------------------------------------------ action rules
function acts(d) {
  const det = E.details.get(d.id);
  if (det && det.actions) return det.actions;
  const me = S.user.id;
  const eng = can('engineer'), appr = can('approver');
  const mine = d.checked_out_by === me, out = !!d.checked_out_by;
  const A = (ok, why) => ({ ok, why: ok ? '' : why });
  return {
    checkout: A(eng && !out && d.state === 'in_work', !eng ? 'View-only access' : out ? (mine ? 'Already checked out to you' : `Checked out by ${d.checked_out_name}`) : d.state === 'released' ? 'Released: press Revise first' : 'Not in work'),
    checkin: A(mine, 'Check out first'),
    undo_checkout: A(mine || (out && S.user.role === 'admin'), 'Not checked out to you'),
    submit: A(eng && d.state === 'in_work' && !out, out ? 'Check in first' : 'Only files in work'),
    send_back: A(eng && d.state === 'in_review', 'Only files in review'),
    release: A(appr && ['in_work', 'in_review'].includes(d.state) && !out, !appr ? 'Needs approver role' : out ? 'Check in first' : 'Already released'),
    revise: A(eng && d.state === 'released', 'Only released files are revised'),
    obsolete: A(appr && d.state === 'released', 'Needs approver and a released file'),
    delete: A(eng && !out && d.state === 'in_work', 'Released files cannot be deleted'),
    edit: A(mine, 'Check out to edit'),
    generate_bom: A(eng && d.doc_type === 'assembly', 'Only assemblies'),
  };
}
function allOk(name, docs) { return docs.length > 0 && docs.every(d => acts(d)[name]?.ok); }
function why(name, docs) {
  if (!docs.length) return 'Select a file first';
  const bad = docs.find(d => !acts(d)[name]?.ok);
  return bad ? acts(bad)[name]?.why || '' : '';
}

// ------------------------------------------------------------------ layout
function buildLayout(container) {
  const toolbar = h('div', { class: 'toolbar', role: 'toolbar', 'aria-label': 'File actions' });
  const back = h('button', { class: 'btn ghost icon', 'aria-label': 'Back', title: 'Back (Alt+Left)', onclick: () => history.back() }, icon('back', 15));
  const fwd = h('button', { class: 'btn ghost icon', 'aria-label': 'Forward', title: 'Forward (Alt+Right)', onclick: () => history.forward() }, icon('fwd', 15));
  const up = h('button', { class: 'btn ghost icon', 'aria-label': 'Up one folder', title: 'Up (Backspace)', onclick: goUp }, icon('up', 15));
  const crumbs = h('div', { class: 'crumbs', role: 'navigation', 'aria-label': 'Folder path' });
  const filter = h('input', { class: 'input filter', type: 'search', placeholder: 'Filter this folder...', 'aria-label': 'Filter this folder', value: E.filter });
  filter.addEventListener('input', () => { E.filter = filter.value; renderList(); renderStatus(); });
  const addr = h('div', { class: 'addr' }, back, fwd, up, crumbs, filter);
  const govBar = h('div', { class: 'gov-bar', 'aria-label': 'Folder governance' });
  const tree = h('div', { class: 'ex-tree', role: 'tree', 'aria-label': 'Quick views and subsystems' });
  const list = h('div', { class: 'ex-list', tabindex: '0', role: 'grid', 'aria-label': 'Files' });
  const preview = h('aside', { class: 'ex-preview', 'aria-label': 'Inspection pane' });
  const body = h('div', { class: `ex-body ${E.showPreview ? '' : 'no-preview'} ${E.dock === 'bottom' ? 'dock-bottom' : ''}` });
  const treeSep = makeSplitter({ key: 'ex-tree', cssVar: '--ex-tree-w', container: body, defaultPx: 216, min: 150, max: 380 });
  treeSep.classList.add('splitter-tree');
  const pvSep = makeSplitter({ key: 'ex-pv', cssVar: '--ex-pv-w', container: body, defaultPx: 390, min: 280, max: 640, invert: true });
  pvSep.classList.add('splitter-pv');
  body.append(tree, treeSep, list, pvSep, preview);
  const status = h('div', { class: 'statusbar', role: 'status' });
  mount(container, h('div', { class: 'explorer' }, toolbar, addr, govBar, body, status));
  ui = { toolbar, crumbs, govBar, tree, list, preview, body, status, filter };

  list.addEventListener('keydown', listKeys);
  list.addEventListener('contextmenu', e => {
    if (e.target.closest('tr[data-key], .tile')) return;
    e.preventDefault();
    E.sel.clear(); renderSelection();
    contextMenu(e.clientX, e.clientY, [
      { label: 'Add files…', icon: 'upload', run: () => pickFiles(), disabled: !can('engineer') },
      { label: 'New folder', icon: 'folderPlus', run: newFolder, disabled: !can('engineer') },
      { label: 'Create Sandbox…', icon: 'copy', run: () => import('./sandboxes.js').then(m => m.createSandboxDialog({ folderId: E.cur, label: E.data?.folder?.name || 'Folder' }, () => refresh())), disabled: !can('engineer') },
      '-',
      { label: 'Refresh', icon: 'refresh', key: 'F5', run: () => refresh() },
    ]);
  });
  list.addEventListener('mousedown', e => {
    if (!e.target.closest('tr[data-key], .tile, .ag-root-wrapper') && e.button === 0) { E.sel.clear(); renderSelection(); }
  });
  // drag & drop from the desktop
  list.addEventListener('dragover', e => {
    if ([...e.dataTransfer.types].includes('Files')) { e.preventDefault(); list.classList.add('dragover'); }
  });
  list.addEventListener('dragleave', e => { if (e.target === list) list.classList.remove('dragover'); });
  list.addEventListener('drop', e => {
    list.classList.remove('dragover');
    if (e.dataTransfer.files.length) { e.preventDefault(); dropped(e.dataTransfer, E.cur); }
  });
}

function renderAll() {
  if (!ui) return;   // the Explorer was closed while data was loading
  renderTree(); renderCrumbs(); renderList(); renderSelection();
}

function govModeEl(cf) {
  const controlled = cf.effective_workflow_mode === 'controlled';
  return h('span', {
    class: `gov-mode ${controlled ? 'controlled' : 'fast'}`,
    title: controlled
      ? 'Requires Subsystem Lead sign-off before Release'
      : 'Engineers can self-release prototypes',
  },
  icon(controlled ? 'shieldLock' : 'bolt', 14),
  h('span', null, controlled ? 'Controlled' : 'Fast-Track'));
}

function renderCrumbs() {
  if (!ui) return;
  clear(ui.crumbs);
  if (E.quickView) {
    const label = QUICK_VIEWS.find(([k]) => k === E.quickView)?.[1] || E.quickView;
    ui.crumbs.appendChild(h('button', { 'aria-current': 'page' }, `Quick view › ${label}`));
    ui.govBar.hidden = true;
    return;
  }
  pathTo(E.cur).forEach((f, i, arr) => {
    if (i) ui.crumbs.appendChild(h('span', { class: 'sep' }, icon('chevR', 14)));
    const dn = /^Training\b/i.test(f.name) && f.name.includes('safe to try') ? 'Training Sandbox' : f.name;
    ui.crumbs.appendChild(h('button', { onclick: () => go(f.id), 'aria-current': i === arr.length - 1 ? 'page' : null }, dn));
  });
  const cf = E.data?.folder;
  if (cf) {
    ui.govBar.hidden = false;
    const controlled = cf.effective_workflow_mode === 'controlled';
    mount(ui.govBar,
      govModeEl(cf),
      cf.lead_name ? userChip(cf.lead_name, 'Lead', false) : h('span', { class: 'ag-cell-sec' }, 'Team-wide release'),
      h('span', { class: 'spacer' }),
      h('span', { class: 'ag-cell-sec', style: { fontSize: '12.5px' } },
        controlled ? 'Requires Subsystem Lead sign-off before Release' : 'Engineers can self-release prototypes'));
  } else {
    ui.govBar.hidden = true;
  }
}

// ------------------------------------------------------------------ tree
function renderTree() {
  if (!ui) return;   // the Explorer was closed while data was loading
  clear(ui.tree);
  ui.tree.appendChild(h('div', { class: 'tree-sec' }, 'Quick views'));
  for (const [k, label, ic] of QUICK_VIEWS) {
    const b = h('button', { type: 'button', class: `qv-btn ${E.quickView === k ? 'active' : ''}`,
      onclick: () => goView(k) }, icon(ic, 15), h('span', { class: 'ellipsis' }, label));
    ui.tree.appendChild(b);
  }
  ui.tree.appendChild(h('div', { class: 'tree-sec' }, 'Subsystems'));
  const add = (parent, depth) => {
    for (const f of (E.kids.get(parent) || [])) {
      const hasKids = (E.kids.get(f.id) || []).length > 0;
      const open = E.expanded.has(f.id);
      const active = !E.quickView && f.id === E.cur;
      const tw = h('button', { class: 'tw', 'aria-label': open ? 'Collapse' : 'Expand', tabindex: '-1', style: { visibility: hasKids ? 'visible' : 'hidden' } }, icon(open ? 'chevD' : 'chevR', 14));
      tw.addEventListener('click', ev => { ev.stopPropagation(); toggle(f.id); });
      const displayName = /^Training\b/i.test(f.name) && f.name.includes('safe to try') ? 'Training Sandbox' : f.name;
      const modeTitle = /^Training\b/i.test(f.name) && f.name.includes('safe to try')
        ? 'Safe practice workspace'
        : `${f.effective_workflow_mode === 'controlled' ? 'Controlled' : 'Fast-Track'}${f.lead_name ? ` · Lead: ${f.lead_name}` : ''}`;
      const node = h('div', { class: `tree-node ${active ? 'active' : ''}`, role: 'treeitem', title: modeTitle, 'aria-expanded': hasKids ? String(open) : null, 'aria-selected': String(active), tabindex: active ? '0' : '-1', style: { paddingLeft: `${8 + depth * 14}px` } },
        tw, icon(open && hasKids ? 'folderOpen' : 'folder', 16), h('span', { class: 'ellipsis' }, displayName), f.files ? h('span', { class: 'cnt' }, f.files) : null);
      node.addEventListener('click', () => go(f.id));
      node.addEventListener('dblclick', () => toggle(f.id));
      node.addEventListener('keydown', e => {
        if (e.key === 'ArrowRight' && hasKids && !open) toggle(f.id);
        if (e.key === 'ArrowLeft' && open) toggle(f.id);
        if (e.key === 'Enter') go(f.id);
      });
      node.addEventListener('contextmenu', e => { e.preventDefault(); folderMenu(e, f); });
      // drop target: move files, or upload from desktop
      node.addEventListener('dragover', e => { e.preventDefault(); node.classList.add('drop'); });
      node.addEventListener('dragleave', () => node.classList.remove('drop'));
      node.addEventListener('drop', e => {
        e.preventDefault(); node.classList.remove('drop');
        const ids = e.dataTransfer.getData('application/x-kosha-docs');
        if (ids) moveDocs(ids.split(',').map(Number), f.id);
        else if (e.dataTransfer.files.length) dropped(e.dataTransfer, f.id);
      });
      ui.tree.appendChild(node);
      if (open) add(f.id, depth + 1);
    }
  };
  add(0, 0);
}
function toggle(id) { E.expanded.has(id) ? E.expanded.delete(id) : E.expanded.add(id); store('expanded', [...E.expanded]); renderTree(); }

function go(id) { if (id && (E.quickView || id !== E.cur)) location.hash = `#/files/${id}`; }
function goView(k) { location.hash = `#/files?view=${encodeURIComponent(k)}`; }
function goUp() { const f = E.byId.get(E.cur); if (f && f.parent_id) go(f.parent_id); }

// ------------------------------------------------------------------ list
const COLS = [
  ['name', 'Name', null, true],
  ['part_number', 'PN', 102],
  ['state', 'State', 96],
  ['revision', 'Rev', 42],
  ['version', 'Ver', 68],
  ['checked_out_name', 'Locked By', 96],
  ['created_by_name', 'Owner', 96],
  ['updated_at', 'Updated', 82],
  ['description', 'Description', 160],
];

function activeCols() {
  return COLS.filter(c => c[3] || E.visibleCols.has(c[0]));
}

function columnMenu(e) {
  e.preventDefault();
  const b = e.currentTarget.getBoundingClientRect();
  contextMenu(b.left, b.bottom + 4, COLS.filter(c => !c[3]).map(([k, label]) => ({
    label: `${E.visibleCols.has(k) ? '● ' : '   '}${label}`,
    run: () => {
      if (E.visibleCols.has(k)) E.visibleCols.delete(k); else E.visibleCols.add(k);
      store('ex_cols', [...E.visibleCols]);
      renderList(); renderSelection();
    },
  })));
}

function renderList() {
  if (!ui) return;
  if (ui.grid) { ui.grid.destroy(); ui.grid = null; }
  clear(ui.list);
  const rs = rows();
  if (!rs.length) {
    ui.list.appendChild(h('div', { class: 'empty' },
      h('div', { style: { marginBottom: '10px' } }, icon('folderOpen', 34)),
      E.filter ? `Nothing here matches "${E.filter}".` : (E.quickView ? 'Nothing in this quick view.' : 'This folder is empty.'),
      can('engineer') && !E.filter && !E.quickView ? h('div', { style: { marginTop: '12px' } },
        h('p', { class: 'muted' }, 'Drag files here from your computer, or'),
        h('button', { class: 'btn primary', onclick: () => pickFiles() }, icon('upload'), 'Add files')) : null));
    renderStatus();
    return;
  }
  if (E.view === 'tiles') return renderTiles(rs);

  const showPnCol = E.visibleCols.has('part_number');
  const colDefs = [
    {
      headerName: 'Name',
      field: 'filename',
      flex: 1,
      minWidth: 220,
      cellClass: 'ag-cell-primary',
      cellRenderer: p => {
        const r = p.data;
        if (!r) return '';
        let displayName = r.kind === 'folder' && /^Training\b/i.test(r.filename) && r.filename.includes('safe to try') ? 'Training Sandbox' : r.filename;
        if (r.kind === 'doc' && showPnCol && r.part_number) displayName = stripPnPrefix(displayName, r.part_number);
        let refBadge = null;
        if (r.kind === 'doc' && (r.ref_count || 0) > 0) {
          const preview = r.ref_preview || [];
          const unpushed = preview.filter(fn => localStatusFor(`${E.data?.folder?.path || ''}/${fn}`) === 'local_only').length;
          refBadge = h('button', {
            type: 'button',
            class: `ref-chip ${unpushed ? 'warn' : ''}`,
            title: `${preview.join('\n')}${r.ref_count > preview.length ? `\n+${r.ref_count - preview.length} more` : ''}`,
            onclick: e => {
              e.stopPropagation();
              E.sel = new Set([r.key]);
              E.inspectTab = 'where';
              E.showPreview = true;
              store('inspectTab', 'where');
              store('preview', true);
              ui.body.classList.remove('no-preview');
              renderSelection();
            },
          }, unpushed ? `↳ ${unpushed} unpushed` : `↳ ${r.ref_count} ref${r.ref_count === 1 ? '' : 's'}`);
        }
        return h('div', { class: 'name' },
          r.kind === 'folder' ? icon('folder', 16, 'ft-ic ft-asm') : cadIcon(r.filename, 15),
          r.kind === 'folder' ? h('span', { class: 'fn', title: r.filename }, displayName) : fileNameEl(displayName, r.filename),
          r.standard_part ? h('span', { class: 'chip std', title: `Duplicate of standard part ${r.standard_part}` }, 'Use ' + r.standard_part) : null,
          refBadge);
      },
    },
  ];
  if (showPnCol) {
    colDefs.push({ headerName: 'PN', field: 'part_number', width: 112, minWidth: 108, cellClass: 'ag-cell-mono', valueFormatter: p => p.value || '' });
  }
  if (E.visibleCols.has('state')) {
    colDefs.push({
      headerName: 'State',
      field: 'state',
      width: 105,
      minWidth: 102,
      cellRenderer: p => {
        const r = p.data;
        if (!r || r.kind === 'folder') return '';
        if (r.kind === 'local' || r.local_status === 'local_only') {
          return h('span', { class: 'chip st-review', title: 'Exists only in C:\\Kosha\\ — click Upload / Push to add to vault' }, 'Local Only');
        }
        if (r.local_status === 'modified_locally') {
          return h('span', { class: 'row', style: { gap: '4px' } },
            stateChip(p.value),
            h('span', { class: 'chip st-review', title: 'Modified in C:\\Kosha\\ — click Upload / Push to check in' }, 'Modified'));
        }
        return stateChip(p.value);
      },
    });
  }
  if (E.visibleCols.has('revision')) {
    colDefs.push({
      headerName: 'Rev',
      field: 'revision',
      width: 76,
      minWidth: 72,
      cellRenderer: p => (p.data?.kind === 'doc' ? revStamp(p.value) : ''),
    });
  }
  if (E.visibleCols.has('version')) {
    colDefs.push({
      headerName: 'Version',
      field: 'version',
      width: 68,
      minWidth: 64,
      cellClass: 'ag-cell-mono',
      cellRenderer: p => {
        const r = p.data;
        if (!r || r.kind !== 'doc') return '';
        const lc = r.local_cache;
        return lc?.stale
          ? h('span', { title: lc.stale_label }, h('b', null, `v${r.version}`), ' ', h('span', { class: 'chip st-failed' }, `L:v${lc.local_version}`))
          : h('span', null, `v${r.version}`, lc ? h('span', { class: 'muted' }, ` / L:v${lc.local_version}`) : null);
      },
    });
  }
  if (E.visibleCols.has('checked_out_name')) {
    colDefs.push({
      headerName: 'Locked By',
      field: 'checked_out_name',
      width: 110,
      minWidth: 104,
      cellRenderer: p => {
        const r = p.data;
        if (!r || r.kind !== 'doc' || !r.checked_out_by) return '';
        const tip = [r.checked_out_at ? `Checked out ${ago(r.checked_out_at)}` : '', r.machine_name, r.lock_reason].filter(Boolean).join(' · ');
        return lockBadge(r.checked_out_by, r.checked_out_name, tip);
      },
    });
  }
  if (E.visibleCols.has('created_by_name')) {
    colDefs.push({
      headerName: 'Owner',
      field: 'created_by_name',
      width: 150,
      minWidth: 136,
      cellRenderer: p => (p.data?.kind === 'doc' ? userChip(p.value) : ''),
    });
  }
  if (E.visibleCols.has('updated_at')) {
    colDefs.push({
      headerName: 'Updated',
      field: 'updated_at',
      width: 105,
      minWidth: 102,
      cellClass: 'ag-cell-sec',
      valueGetter: p => (p.data?.kind === 'folder' ? p.data.created_at : p.data?.updated_at),
      valueFormatter: p => isoDate(p.value),
    });
  }
  if (E.visibleCols.has('description')) {
    colDefs.push({
      headerName: 'Description',
      field: 'description',
      flex: 1,
      minWidth: 160,
      valueGetter: p => (p.data?.kind === 'folder' ? `${p.data.files} file${p.data.files === 1 ? '' : 's'}` : (p.data?.description || '')),
    });
  }

  let syncingSel = false;
  ui.grid = mountGrid(ui.list, {
    rowData: rs,
    columnDefs: colDefs,
    autoSize: false,
    rowSelection: 'multiple',
    getRowId: p => p.data.key,
    onSelectionChanged: ev => {
      if (syncingSel) return;
      const picked = ev.api.getSelectedRows();
      E.sel = new Set(picked.map(r => r.key));
      E.focus = picked.length ? picked[picked.length - 1].key : null;
      E.anchor = E.focus;
      if (picked.length && !E.showPreview) {
        E.showPreview = true;
        store('preview', true);
        ui.body.classList.remove('no-preview');
      }
      renderSelection(true);
    },
    onRowDoubleClicked: ev => { if (ev.data) open(ev.data); },
    onCellContextMenu: ev => {
      if (!ev.data || !ev.event) return;
      ev.event.preventDefault();
      if (!E.sel.has(ev.data.key)) {
        ev.node.setSelected(true, true);
      }
      rowMenu(ev.event, ev.data);
    },
  });

  if (ui.grid.api && E.sel.size) {
    syncingSel = true;
    ui.grid.api.forEachNode(node => {
      if (E.sel.has(node.data?.key)) node.setSelected(true);
    });
    syncingSel = false;
  }
  renderStatus();
}

function rowEl(r, cols) {
  const tr = h('tr', { 'data-key': r.key, 'aria-selected': String(E.sel.has(r.key)), class: E.sel.has(r.key) ? 'sel' : '' });
  for (const [k] of cols) {
    let cell;
    if (k === 'name') {
      cell = h('div', { class: 'name' }, r.kind === 'folder' ? icon('folder', 20) : thumb(r),
        h('span', { class: 'fn' }, r.filename),
        r.kind === 'doc' ? typeChip(r.ext) : null,
        r.standard_part ? h('span', { class: 'chip std', title: `Duplicate of standard part ${r.standard_part}` }, 'Use ' + r.standard_part) : null);
    } else if (r.kind === 'folder') {
      cell = k === 'description' ? h('span', { class: 'muted' }, `${r.files} file${r.files === 1 ? '' : 's'}`) : k === 'updated_at' ? h('span', { class: 'muted' }, fmtDate(r.created_at, false)) : '';
    } else if (k === 'state') cell = stateChip(r.state);
    else if (k === 'version') {
      const lc = r.local_cache;
      cell = lc?.stale
        ? h('span', { class: 'mono', title: lc.stale_label }, h('b', null, `v${r.version}`), ' ', h('span', { class: 'chip st-failed' }, `Local v${lc.local_version}`))
        : h('span', { class: 'mono' }, `v${r.version}`, lc ? h('span', { class: 'small muted' }, ` · L:v${lc.local_version}`) : null);
    } else if (k === 'checked_out_name') {
      const tip = [r.checked_out_at ? `Checked out ${ago(r.checked_out_at)}` : '', r.machine_name, r.lock_reason].filter(Boolean).join(' · ');
      cell = r.checked_out_by ? h('span', { class: 'chip out', title: tip }, icon('checkout', 12), r.checked_out_by === S.user.id ? 'You' : r.checked_out_name) : '';
    } else if (k === 'created_by_name') cell = h('span', { class: 'muted' }, r.created_by_name || '');
    else if (k === 'updated_at') cell = h('span', { class: 'muted mono', title: fmtDate(r.updated_at) }, ago(r.updated_at));
    else if (k === 'part_number') cell = h('span', { class: 'mono' }, r.part_number || '');
    else if (k === 'revision') cell = h('span', { class: 'mono', style: { fontWeight: 600 } }, r.revision);
    else cell = r[k] ?? '';
    tr.appendChild(h('td', { title: k === 'description' || k === 'name' ? (r[k === 'name' ? 'filename' : k] || '') : null }, cell));
  }
  attachRowEvents(tr, r);
  return tr;
}

function renderTiles(rs) {
  if (!ui) return;   // the Explorer was closed while data was loading
  const grid = h('div', { class: 'ex-tiles' });
  for (const r of rs) {
    const t = h('div', { class: `tile ${E.sel.has(r.key) ? 'sel' : ''}`, 'data-key': r.key, role: 'gridcell', 'aria-selected': String(E.sel.has(r.key)) },
      h('div', { class: 'tim' }, r.kind === 'folder' ? icon('folder', 44, 'ft-ic ft-asm') : (r.preview_kind ? h('img', { src: fileUrl(r.id, 'preview', r.version), alt: '', loading: 'lazy' }) : cadIcon(r.filename, 36))),
      h('div', { class: 'tb' },
        h('div', { class: 'row', style: { gap: '5px', minWidth: 0 } },
          r.kind === 'folder' ? null : cadIcon(r.filename, 14),
          h('b', { class: 'ellipsis', style: { flex: 1, fontSize: '12.5px' }, title: r.filename }, r.kind === 'doc' && r.part_number ? stripPnPrefix(r.filename, r.part_number) : r.filename)),
        r.kind === 'doc' ? h('div', { class: 'row wrap', style: { gap: '6px' } },
          r.part_number ? h('span', { class: 'mono small muted' }, r.part_number) : null,
          revStamp(r.revision),
          stateChip(r.state),
          r.checked_out_by ? h('span', { class: 'chip out', title: r.checked_out_name }, icon('checkout', 12)) : null) : h('span', { class: 'muted small' }, `${r.files} files`)));
    attachRowEvents(t, r);
    grid.appendChild(t);
  }
  ui.list.appendChild(grid);
  renderStatus();
}

function attachRowEvents(el, r) {
  el.addEventListener('mousedown', e => {
    if (e.button === 2 && E.sel.has(r.key)) return;
    select(r.key, e.ctrlKey || e.metaKey, e.shiftKey);
  });
  el.addEventListener('dblclick', () => open(r));
  el.addEventListener('contextmenu', e => { e.preventDefault(); rowMenu(e, r); });
  if (r.kind === 'doc') {
    el.setAttribute('draggable', 'true');
    el.addEventListener('dragstart', e => {
      if (!E.sel.has(r.key)) select(r.key, false, false);
      e.dataTransfer.setData('application/x-kosha-docs', selectedDocs().map(d => d.id).join(','));
      e.dataTransfer.effectAllowed = 'move';
    });
  } else {
    el.addEventListener('dragover', e => { e.preventDefault(); el.classList.add('sel'); });
    el.addEventListener('dragleave', () => { if (!E.sel.has(r.key)) el.classList.remove('sel'); });
    el.addEventListener('drop', e => {
      e.preventDefault(); e.stopPropagation();
      const ids = e.dataTransfer.getData('application/x-kosha-docs');
      if (ids) moveDocs(ids.split(',').map(Number), r.id);
      else if (e.dataTransfer.files.length) dropped(e.dataTransfer, r.id);
    });
  }
}

function select(key, additive, range) {
  const rs = rows();
  if (range && E.anchor) {
    const a = rs.findIndex(x => x.key === E.anchor), b = rs.findIndex(x => x.key === key);
    if (!additive) E.sel.clear();
    for (let i = Math.min(a, b); i <= Math.max(a, b); i++) E.sel.add(rs[i].key);
  } else if (additive) {
    E.sel.has(key) ? E.sel.delete(key) : E.sel.add(key);
    E.anchor = key;
  } else {
    E.sel = new Set([key]);
    E.anchor = key;
  }
  E.focus = key;
  renderSelection();
}

function renderSelection(fromGrid = false) {
  if (!ui) return;
  if (!fromGrid && ui.grid?.api) {
    ui.grid.api.forEachNode(node => {
      const want = E.sel.has(node.data?.key);
      if (node.isSelected() !== want) node.setSelected(want);
    });
  }
  for (const el of ui.list.querySelectorAll('[data-key]')) {
    const on = E.sel.has(el.dataset.key);
    el.classList.toggle('sel', on);
    el.classList.toggle('focus', el.dataset.key === E.focus);
    el.setAttribute('aria-selected', String(on));
  }
  renderToolbar(); renderBanner(); renderPreview(); renderStatus();
  const one = selectedDocs();
  if (one.length === 1 && !E.details.has(one[0].id)) loadDetail(one[0].id);
}

async function loadDetail(id) {
  try {
    const d = await get(`/api/documents/${id}`);
    E.details.set(id, d);
    const cur = selectedDocs();
    if (cur.length === 1 && cur[0].id === id) { renderToolbar(); renderBanner(); renderPreview(); }
  } catch (e) { /* deleted meanwhile */ }
}

function renderStatus() {
  if (!ui) return;
  const rs = rows();
  const mine = (E.data?.documents || []).filter(d => d.checked_out_by === S.user.id).length;
  mount(ui.status,
    h('span', { class: 'mono' }, `${rs.length} item${rs.length === 1 ? '' : 's'}`),
    E.sel.size ? h('span', { class: 'mono' }, `${E.sel.size} selected`) : null,
    mine ? h('span', null, `${mine} checked out to you`) : null);
}

// ------------------------------------------------------------------ toolbar
function tbBtn(ic, label, run, enabled, whyText, key, primary) {
  const b = h('button', {
    class: `tb-btn ${primary ? 'primary' : ''}`,
    disabled: !enabled,
    title: enabled ? (key ? `${label} (${key})` : label) : whyText || label,
  }, h('span', { class: 't' }, icon(ic, 15), h('span', null, label)));
  b.addEventListener('click', () => run());
  return b;
}

function renderToolbar() {
  if (!ui) return;
  const docs = selectedDocs();
  const one = docs.length === 1 ? docs[0] : null;
  const eng = can('engineer');
  const g = (...b) => h('div', { class: 'tb-group' }, b.filter(Boolean));
  const mineOut = docs.length > 0 && docs.every(d => d.checked_out_by === S.user.id);

  const left = g(
    eng && !E.quickView ? h('button', {
      class: 'tb-btn primary',
      title: 'Create a new SolidWorks, KiCad, Word, or Excel file in C:\\Kosha\\ and open it directly',
      onclick: e => openNewDesignMenu(e),
    }, h('span', { class: 't' }, icon('plus', 15), h('span', null, 'New Design ▾'))) : null,
    tbBtn('upload', 'Add files', () => pickFiles(), eng, 'View-only access', null, false),
    tbBtn('folderPlus', 'New folder', newFolder, eng, 'View-only access'),
    eng ? h('button', { class: 'btn ghost icon', title: 'Sandboxes for this folder', 'aria-label': 'Sandboxes', onclick: () => import('./sandboxes.js').then(m => m.sandboxListDialog(E.cur, () => refresh())) }, icon('copy', 15)) : null,
    eng ? h('button', { class: 'btn ghost icon', title: 'Recycle bin', 'aria-label': 'Recycle bin', onclick: () => { location.hash = '#/bin'; } }, icon('trash', 15)) : null,
  );

  const localSel = selectedLocalRows();
  let contextual = null;
  if (localSel.length > 0 && docs.length === 0) {
    const oneLocal = localSel.length === 1 ? localSel[0] : null;
    contextual = g(
      h('span', { class: 'tb-sel-count mono' }, `${localSel.length} local`),
      tbBtn('upload', 'Upload / Push', () => doPushLocal(localSel), eng, 'Engineer role required', null, true),
      oneLocal ? tbBtn('external', 'Open in App', () => doOpenInApp(oneLocal), true, '') : null,
    );
  } else if (docs.length > 0) {
    const moreBtn = h('button', {
      class: 'tb-btn',
      title: 'More actions for selected files',
      onclick: e => {
        const r = e.currentTarget.getBoundingClientRect();
        contextMenu(r.left, r.bottom + 4, [
          { label: 'Submit for review', icon: 'review', run: () => doState(docs, 'in_review'), disabled: !allOk('submit', docs), title: why('submit', docs) },
          { label: one ? `Revise to ${acts(one).next_revision || 'next'}` : 'Revise', icon: 'revise', key: 'Ctrl+R', run: () => doRevise(docs), disabled: !allOk('revise', docs), title: why('revise', docs) },
          { label: 'Undo check-out', icon: 'unlock', run: () => doUndo(docs), disabled: !allOk('undo_checkout', docs), title: why('undo_checkout', docs) },
          '-',
          { label: 'Open in App (C:\\Kosha)', icon: 'external', run: () => one && doOpenInApp(one), disabled: !one },
          { label: 'Open in viewer', icon: 'cube', key: 'Space', run: () => one && openViewer(one), disabled: !one },
          { label: 'Change request', icon: 'change', run: () => newChange(docs), disabled: !eng },
          { label: 'Open / generate BOM', icon: 'bom', run: () => one && openBom(one), disabled: !one || one.doc_type !== 'assembly', title: 'Assemblies only' },
        ]);
      },
    }, h('span', { class: 't' }, h('span', null, 'More ▾')));

    contextual = g(
      h('span', { class: 'tb-sel-count mono' }, `${docs.length} selected`),
      one ? tbBtn('external', 'Open in App', () => doOpenInApp(one), true, '') : null,
      localSel.length ? tbBtn('upload', 'Push Local', () => doPushLocal(localSel), eng, '', null, true) : null,
      allOk('checkout', docs) ? tbBtn('checkout', 'Check out', () => doCheckout(docs), true, '', 'Ctrl+O', !mineOut && !localSel.length) : null,
      mineOut ? tbBtn('checkin', 'Check in', () => doCheckin(docs), true, '', 'Ctrl+I', !localSel.length) : null,
      allOk('release', docs) ? tbBtn('release', 'Release', () => doState(docs, 'released'), true, '', null, false) : null,
      one && one.item_id ? tbBtn('link', 'Where used', () => whereUsed(one), true, '', 'Ctrl+U') : null,
      tbBtn('download', 'Download', () => docs.forEach(d => downloadDoc(d.id)), true, ''),
      moreBtn,
    );
  }

  const right = g(
    h('button', {
      class: 'btn ghost sm',
      title: isBridgeConnected() ? 'Sync C:\\Kosha\\ now (connected)' : 'Refresh Explorer & ping VEGAKosha Desktop',
      onclick: async () => {
        try {
          startBridge(true);
          if (isBridgeConnected()) await syncNow();
        } catch (e) { /* offline */ }
        await refresh();
        toast(isBridgeConnected() ? 'Synced with C:\\Kosha\\' : 'Refreshed Explorer', 'ok');
      },
    }, icon('refresh', 14), 'Sync'),
    h('button', { class: 'btn ghost sm', title: 'Choose which columns to show', onclick: e => columnMenu(e) }, 'Columns ▾'),
    h('button', { class: 'btn ghost sm', title: 'Toggle inspection pane position (right or bottom)', onclick: () => { E.dock = E.dock === 'right' ? 'bottom' : 'right'; store('inspectDock', E.dock); ui.body.classList.toggle('dock-bottom', E.dock === 'bottom'); } }, 'Dock'),
    h('div', { class: 'seg', role: 'group', 'aria-label': 'View mode' },
      h('button', { type: 'button', 'aria-pressed': String(E.view !== 'tiles'), title: 'List table view', onclick: () => { E.view = 'details'; store('view', E.view); renderList(); renderToolbar(); } }, 'List'),
      h('button', { type: 'button', 'aria-pressed': String(E.view === 'tiles'), title: 'Gallery thumbnail view', onclick: () => { E.view = 'tiles'; store('view', E.view); renderList(); renderToolbar(); } }, 'Gallery')),
    h('button', { class: 'btn ghost icon', 'aria-label': 'Inspection pane', title: 'Show or hide inspection pane', onclick: () => { E.showPreview = !E.showPreview; store('preview', E.showPreview); ui.body.classList.toggle('no-preview', !E.showPreview); renderPreview(); } }, icon('panel', 15)),
  );

  mount(ui.toolbar, left, contextual, h('span', { class: 'spacer' }), right);
}

// ------------------------------------------------------------------ guidance (subtle hint moved to Inspector empty state)
function renderBanner() {}

// ------------------------------------------------------------------ inspection pane
const INSPECT_TABS = [
  ['preview', 'Preview'],
  ['properties', 'Data Card'],
  ['versions', 'Versions'],
  ['where', 'Refs'],
  ['bom', 'BOM'],
  ['pins', 'Pins'],
];

function renderPreview() {
  if (!ui) return;   // the Explorer was closed while data was loading
  clear(ui.preview);
  if (!E.showPreview) return;
  const sel = selectedRows();
  if (!sel.length) {
    const f = E.data?.folder;
    const qvLabel = QUICK_VIEWS.find(([k]) => k === E.quickView)?.[1];
    const folderTitle = f ? (/^Training\b/i.test(f.name) && f.name.includes('safe to try') ? 'Training Sandbox' : f.name) : (qvLabel || 'Vault');
    ui.preview.append(
      h('div', { class: 'dc-banner' },
        h('div', { class: 'dc-banner-top' },
          icon('folder', 16, 'ft-ic ft-asm'),
          h('span', { class: 'dc-title' }, folderTitle)),
        f ? h('div', { class: 'dc-banner-meta' },
          govModeEl(f),
          f.lead_name ? userChip(f.lead_name, 'Lead', true) : null) : null),
      h('div', { class: 'pv-body' },
        h('div', { class: 'dc-spec' },
          h('div', { class: 'dc-lbl' }, 'Folders'),
          h('div', { class: 'dc-val mono' }, String(E.data?.folders.length || 0)),
          h('div', { class: 'dc-lbl' }, 'Files'),
          h('div', { class: 'dc-val mono' }, String(E.data?.documents.length || 0)))));
    return;
  }
  if (sel.length > 1) {
    ui.preview.appendChild(h('div', { class: 'pv-body' }, h('h2', null, `${sel.length} items selected`),
      h('ul', { class: 'small', style: { paddingLeft: '18px', margin: 0 } }, sel.slice(0, 12).map(r => h('li', null, r.filename)))));
    return;
  }
  const r = sel[0];
  if (r.kind === 'folder') {
    const fn = /^Training\b/i.test(r.name) && r.name.includes('safe to try') ? 'Training Sandbox' : r.name;
    const fMeta = E.byId.get(r.id) || r;
    ui.preview.appendChild(h('div', { class: 'pv-body' },
      h('div', { class: 'row' }, icon('folder', 22, 'ft-ic ft-asm'), h('h2', { style: { fontSize: '15px' } }, fn)),
      h('div', { class: 'gov-card' },
        h('div', { class: 'row wrap', style: { gap: '8px' } },
          govModeEl(fMeta),
          fMeta.lead_name ? userChip(fMeta.lead_name, 'Lead', false) : null),
        h('div', { style: { fontSize: '13px', color: 'var(--ag-sec-ink)' } }, `${r.files} files in this subsystem folder.`)),
      h('button', { class: 'btn primary sm', style: { alignSelf: 'flex-start' }, onclick: () => go(r.id) }, 'Open folder')));
    return;
  }
  const det = E.details.get(r.id);
  const canOut = acts(r).checkout?.ok;
  const mineLock = r.checked_out_by === S.user.id;
  const nextRev = acts(r).next_revision || 'next';
  const preflightHost = h('div', { hidden: true });

  const openPreflight = async targetState => {
    preflightHost.hidden = false;
    clear(preflightHost);
    const pnIn = h('input', { class: 'input mono', value: r.part_number || '', placeholder: 'Auto PN' });
    const matIn = h('input', { class: 'input', value: det?.item?.material || '', placeholder: 'Material (e.g. 6061-T6)' });
    if (!r.part_number && r.folder_id) {
      post('/api/numbering/preview', { folder_id: r.folder_id, ext: r.ext || '' })
        .then(res => { if (res?.part_number && !pnIn.value) pnIn.value = res.part_number; })
        .catch(() => {});
    }
    const applyBtn = h('button', {
      class: 'btn primary sm',
      onclick: async () => {
        try {
          if (!r.part_number && pnIn.value.trim()) {
            const alloc = await post('/api/numbering/allocate', {
              folder_id: r.folder_id,
              description: r.description || stripPnPrefix(r.filename, r.part_number),
              ext: r.ext || '',
            });
            r.part_number = alloc.part_number || pnIn.value.trim();
            if (alloc.item?.id && matIn.value.trim()) {
              await patch(`/api/items/${alloc.item.id}`, { material: matIn.value.trim() });
            }
          } else if (det?.item?.id && matIn.value.trim()) {
            await patch(`/api/items/${det.item.id}`, { material: matIn.value.trim() });
          }
          await post(`/api/documents/${r.id}/state`, { to: targetState, comment: 'Pre-flight applied' });
          toast(`Applied & moved to ${STATE_LABEL[targetState] || targetState}`, 'ok');
          preflightHost.hidden = true;
          await refresh();
        } catch (e) { fail(e); }
      },
    }, targetState === 'released' ? 'Apply & Release' : 'Apply & Submit');
    preflightHost.appendChild(h('div', { class: 'preflight-pop' },
      h('div', { class: 'preflight-pop-h' },
        icon('warn', 13),
        h('span', null, 'Pre-flight: fill required PN / Material'),
        h('span', { class: 'spacer' }),
        h('button', { class: 'btn ghost icon', style: { width: '20px', height: '20px', minHeight: '20px' }, onclick: () => { preflightHost.hidden = true; } }, icon('x', 12))),
      h('div', { class: 'preflight-row' }, pnIn, matIn, applyBtn)));
  };

  const tryTransition = targetState => {
    if ((targetState === 'in_review' || targetState === 'released') && (!r.part_number || !det?.item?.material) && can('engineer') && !r.checked_out_by) {
      openPreflight(targetState);
      return;
    }
    doState([r], targetState);
  };

  let primaryAction;
  if (r.kind === 'local' || r.local_status === 'local_only') {
    primaryAction = h('button', { class: 'btn primary sm', title: 'Upload local file to vault', onclick: () => doPushLocal([r]) }, icon('upload', 13), 'Upload to Vault');
  } else if (mineLock) {
    primaryAction = h('button', { class: 'btn primary sm', title: 'Check in new version (Ctrl+I)', onclick: () => doCheckin([r]) }, icon('checkin', 13), `Check In v${(r.version || 0) + 1}`);
  } else if (canOut) {
    primaryAction = h('button', {
      class: 'btn primary sm',
      title: isBridgeConnected() ? 'Check out & open in native app (Ctrl+O)' : 'Check out file (Ctrl+O)',
      onclick: async () => {
        await doCheckout([r]);
        if (isBridgeConnected()) doOpenInApp(r).catch(() => {});
      },
    }, icon('checkout', 13), isBridgeConnected() ? 'Check Out & Open' : 'Check Out');
  } else if (r.state === 'in_review' && acts(r).release?.ok) {
    primaryAction = h('button', { class: 'btn primary sm', title: 'Release revision', onclick: () => tryTransition('released') }, icon('release', 13), 'Release');
  } else if (r.state === 'released' && acts(r).revise?.ok) {
    primaryAction = h('button', { class: 'btn primary sm', title: 'Keep current rev frozen and open next rev (Ctrl+R)', onclick: () => doRevise([r]) }, icon('revise', 13), `Revise → REV ${nextRev}`);
  } else {
    primaryAction = h('button', { class: 'btn sm', title: 'Open in native application', onclick: () => doOpenInApp(r) }, icon('external', 13), 'Open in App');
  }

  // Interactive 5-Node Lifecycle Rail with Dotted Next-Step Signifier
  const STAGES = [
    ['in_work', 'In work'],
    ['prototyping', 'Prototyping'],
    ['in_review', 'In review'],
    ['released', 'Released'],
    ['obsolete', 'Obsolete'],
  ];
  const curIdx = Math.max(0, STAGES.findIndex(([k]) => k === r.state));
  const fastTrack = r.workflow_mode !== 'controlled';
  const validNext = new Set();
  if (!r.checked_out_by && can('engineer')) {
    if (r.state === 'in_work') {
      if (fastTrack) validNext.add('prototyping');
      validNext.add('in_review');
      if (acts(r).release?.ok) validNext.add('released');
    } else if (r.state === 'prototyping') {
      validNext.add('in_review');
      if (acts(r).release?.ok) validNext.add('released');
    } else if (r.state === 'in_review') {
      if (acts(r).release?.ok) validNext.add('released');
    } else if (r.state === 'released' && acts(r).obsolete?.ok) {
      validNext.add('obsolete');
    }
  }
  const railNodes = [];
  STAGES.forEach(([key, label], idx) => {
    if (idx > 0) railNodes.push(h('span', { class: 'lc-arrow' }, '→'));
    const isCur = key === r.state;
    const isDone = idx < curIdx && r.state !== 'obsolete';
    const isNext = validNext.has(key);
    if (isNext) {
      railNodes.push(h('button', {
        type: 'button',
        class: 'lc-node next',
        title: `Transition to ${label}${key === 'released' ? '' : ' (click to proceed)'}`,
        onclick: () => tryTransition(key),
      }, label));
    } else {
      railNodes.push(h('span', {
        class: `lc-node ${isCur ? 'current' : isDone ? 'done' : 'locked'}`,
        title: isCur ? `Current state: ${label}` : isDone ? `Completed: ${label}` : label,
      }, isDone ? icon('check', 11) : null, label));
    }
  });
  if (r.state === 'released' && acts(r).revise?.ok) {
    railNodes.push(h('span', { class: 'lc-arrow' }, '·'));
    railNodes.push(h('button', {
      type: 'button',
      class: 'lc-node next',
      title: `Revise to REV ${nextRev} (Ctrl+R)`,
      onclick: () => doRevise([r]),
    }, `↻ REV ${nextRev}`));
  }

  const idBanner = h('div', { class: 'dc-banner' },
    h('div', { class: 'dc-banner-top' },
      cadIcon(r.filename, 16),
      h('span', { class: 'dc-title', title: r.filename }, stripPnPrefix(r.filename, r.part_number) || r.filename),
      primaryAction),
    h('div', { class: 'dc-banner-meta' },
      r.part_number ? h('span', { class: 'mono', style: { fontWeight: 600, color: 'var(--ink)' } }, r.part_number) : null,
      revStamp(r.revision),
      stateChip(r.state),
      r.version ? h('span', { class: 'mono muted' }, `v${r.version}`) : null),
    h('div', { class: 'lc-rail', role: 'group', 'aria-label': 'Lifecycle transitions' }, railNodes),
    preflightHost);
  const tabBar = h('div', { class: 'pv-tabs', role: 'tablist' }, INSPECT_TABS.map(([k, label]) =>
    h('button', { type: 'button', role: 'tab', class: `pv-tab ${E.inspectTab === k ? 'active' : ''}`, 'aria-selected': String(E.inspectTab === k),
      onclick: () => { E.inspectTab = k; store('inspectTab', k); renderPreview(); } }, label)));
  ui.preview.append(idBanner, tabBar);

  if (E.inspectTab === 'preview') {
    const ecadOpenLabel = r.viewer_kind === 'ecad' ? 'Open ECAD viewer' : 'Open viewer';
    const img = r.preview_kind
      ? h('div', { class: 'dc-preview', title: 'Open in viewer', onclick: () => openViewer(r) },
        h('img', { src: fileUrl(r.id, 'preview', r.version), alt: `Preview of ${r.filename}` }),
        h('button', { class: 'btn sm open', onclick: e => { e.stopPropagation(); openViewer(r); } }, icon('cube', 14), ecadOpenLabel))
      : h('div', { class: 'dc-preview' }, h('div', { class: 'muted', style: { textAlign: 'center', padding: '0 20px' } }, icon('file', 32),
        h('p', { class: 'small', style: { margin: '6px 0 0' } }, det?.meta?.preview_note || 'No preview available')));
    const ecadMeta = det?.meta?.ecad_kind === 'kicad_pcb'
      ? h('div', { class: 'small muted', style: { marginTop: '4px' } },
        `${det.meta.width_mm || '?'} × ${det.meta.height_mm || '?'} mm · ${det.meta.layer_count || 2} layers · ${det.meta.net_count || 0} nets`)
      : det?.meta?.ecad_kind === 'kicad_schematic'
        ? h('div', { class: 'small muted', style: { marginTop: '4px' } },
          `${det.meta.component_count || 0} components · ${(det.meta.sheets || []).length} sub-sheets`)
        : null;
    const pipeSteps = [['in_work', 'In Work'], ['prototyping', 'Prototype'], ['in_review', 'In Review'], ['released', 'Released']];
    const nextHint = r.state === 'released'
      ? 'Locked for manufacturing. Revise to start the next revision.'
      : r.state === 'in_review'
        ? 'Waiting for Subsystem Lead or Approver sign-off.'
        : r.checked_out_by
          ? `Checked out by ${r.checked_out_by === S.user.id ? 'you' : r.checked_out_name}. Check in before review.`
          : 'Ready to check out or submit for review.';
    ui.preview.append(img, h('div', { class: 'pv-body' },
      lifecyclePipe(pipeSteps, r.state, nextHint),
      det?.pcb_sync?.schematic_newer ? h('div', { class: 'banner err small' }, icon('warn'), h('div', null, det.pcb_sync.warning)) : null,
      h('div', { class: 'row', style: { gap: '8px' } },
        h('h2', { style: { overflowWrap: 'anywhere', flex: 1 } }, fileNameEl(r.filename)),
        revStamp(r.revision)),
      ecadMeta,
      h('div', { class: 'row wrap' },
        h('a', { class: 'btn sm', href: `#/doc/${r.id}` }, icon('info', 14), 'All details'),
        h('button', { class: 'btn sm', onclick: () => downloadDoc(r.id) }, icon('download', 14), 'Download')),
      det ? historyMini(det) : h('p', { class: 'muted small' }, 'Loading details...')));
    return;
  }

  const body = h('div', { class: 'pv-body' });
  ui.preview.appendChild(body);
  if (E.inspectTab === 'properties') {
    const item = det?.item;
    const lc = det?.local_cache || r.local_cache;
    const isFrozen = r.state === 'released' || r.state === 'obsolete';
    const canEditMeta = !isFrozen && can('engineer') && (r.checked_out_by === S.user.id || S.user.role === 'admin');
    const canEditMat = !isFrozen && can('engineer') && Boolean(item?.id);
    const descIn = isFrozen
      ? h('span', null, r.description || '')
      : h('input', { class: 'dc-inline', value: r.description || '', disabled: !canEditMeta, placeholder: canEditMeta ? 'Add description' : 'Check out to edit' });
    const matIn = isFrozen
      ? h('span', null, item?.material || '')
      : h('input', { class: 'dc-inline', value: item?.material || '', disabled: !canEditMat, placeholder: item?.id ? 'Add material' : 'Assign PN first' });
    const saveMetaBtn = (canEditMeta || canEditMat) ? h('button', {
      class: 'btn sm',
      onclick: async () => {
        try {
          if (canEditMeta && descIn.value.trim() !== (r.description || '')) {
            await patch(`/api/documents/${r.id}`, { description: descIn.value.trim() });
            r.description = descIn.value.trim();
            if (det) det.description = r.description;
          }
          if (canEditMat && matIn.value.trim() !== (item.material || '')) {
            await patch(`/api/items/${item.id}`, { material: matIn.value.trim() });
            item.material = matIn.value.trim();
          }
          toast('Data Card saved', 'ok');
          refresh(false);
        } catch (e) { fail(e); }
      },
    }, icon('check', 13), 'Save') : null;
    const relEvent = isFrozen ? (det?.events || []).find(ev => ev.to_state === r.state) : null;
    const lockStrip = isFrozen ? h('div', { class: `dc-lock-strip ${r.state === 'obsolete' ? 'obs' : ''}` },
      icon(r.state === 'obsolete' ? 'circleSlash' : 'shieldLock', 14),
      h('span', null, r.state === 'obsolete'
        ? `Obsolete · Do not use${relEvent ? ` · ${fmtDate(relEvent.at, false)}` : ''}`
        : `Frozen for Manufacturing${relEvent ? ` · Released by ${relEvent.by} · ${fmtDate(relEvent.at, false)}` : ''}`),
      det?.audit_receipt ? auditCell(det.audit_receipt) : null) : null;
    const specRows = [
      ['Part number', h('span', { class: 'mono' }, r.part_number || '')],
      ['Description', descIn],
      ['Material', matIn],
      ['Revision', h('span', { class: 'row', style: { gap: '6px' } }, revStamp(r.revision), stateChip(r.state))],
      ['Workflow', r.workflow_mode === 'controlled' ? 'Controlled' : 'Fast-Track'],
      ['Version', h('span', { class: 'mono' }, `v${r.version}${lc ? ` (Local: v${lc.local_version})` : ''}`)],
      ['Owner', r.created_by_name ? userChip(r.created_by_name) : ''],
      ['Locked by', r.checked_out_by ? lockBadge(r.checked_out_by, r.checked_out_name, r.lock_reason || '') : 'Unlocked'],
      ['Modified', h('span', { class: 'mono small' }, fmtDate(r.updated_at))],
      ['File UUID', h('span', { class: 'mono small muted' }, det?.file_uuid || r.file_uuid || '')],
      item?.item_uuid ? ['Item UUID', h('span', { class: 'mono small muted' }, item.item_uuid)] : null,
      det?.audit_receipt ? ['Audit Record', auditCell(det.audit_receipt)] : null,
    ].filter(Boolean);
    body.append(...[
      lockStrip,
      item?.standard_part ? h('div', { class: 'banner info small' }, icon('common'), h('div', null, 'Duplicate of standard part ', h('a', { href: `#/item/${item.standard_part.id}` }, item.standard_part.part_number), '.')) : null,
      lc?.stale ? h('div', { class: 'banner err small' }, icon('warn'), h('div', { class: 'row wrap', style: { flex: 1, gap: '6px' } },
        h('span', null, lc.stale_label),
        h('button', { class: 'btn sm', onclick: () => { downloadDoc(r.id, undefined, 'track=1'); setTimeout(() => refresh(), 300); } }, 'Get Latest'))) : null,
      h('div', { class: 'dc-spec' }, specRows.flatMap(([k, v]) => [h('div', { class: 'dc-lbl' }, k), h('div', { class: 'dc-val' }, v)])),
      h('div', { class: 'row', style: { gap: '6px' } },
        [saveMetaBtn, h('a', { class: 'btn sm', href: `#/doc/${r.id}` }, icon('info', 13), 'Full record')].filter(Boolean)),
      det?.data_card ? renderDataCardForm(r, det.data_card, isFrozen) : null,
    ].filter(Boolean));
    return;
  }
  if (!det) { body.appendChild(h('p', { class: 'muted small' }, 'Loading…')); return; }
  if (E.inspectTab === 'versions') {
    body.appendChild(det.versions?.length ? h('table', { class: 'tbl' },
      h('thead', null, h('tr', null, ['Ver', 'Rev', 'By', 'Comment', ''].map(t => h('th', null, t)))),
      h('tbody', null, det.versions.slice(0, 12).map(v => h('tr', null,
        h('td', null, h('b', null, `v${v.version}`)),
        h('td', null, v.revision),
        h('td', { class: 'small' }, v.by),
        h('td', { class: 'small muted' }, v.comment || ''),
        h('td', { class: 'nowrap' }, h('button', { class: 'btn sm', onclick: () => { downloadDoc(r.id, v.version, 'track=1'); setTimeout(() => refresh(), 300); } }, `Get v${v.version}`))))))
      : h('div', { class: 'empty' }, 'No versions.'));
    body.appendChild(h('div', { class: 'row wrap', style: { marginTop: '8px', gap: '8px' } },
      h('a', { class: 'btn sm', href: `#/doc/${r.id}?tab=outputs` }, icon('external', 14), 'Derived artifacts & outputs')));
    return;
  }
  if (E.inspectTab === 'where') {
    const cTree = E.contains.get(r.id);
    const wTree = E.whereUsed.get(r.id);
    if (!cTree || !wTree) {
      body.appendChild(h('p', { class: 'small muted' }, 'Loading references…'));
      Promise.all([
        cTree ? Promise.resolve(cTree) : get(`/api/files/${r.id}/contains?version=${r.version}`),
        wTree ? Promise.resolve(wTree) : get(`/api/files/${r.id}/where-used?version=${r.version}`),
      ]).then(([c, w]) => {
        E.contains.set(r.id, c);
        E.whereUsed.set(r.id, w);
        if (E.inspectTab === 'where' && selectedRows()[0]?.id === r.id) renderPreview();
      }).catch(() => {});
      return;
    }
    const REF_LABEL = {
      ecad_pcb_link: 'Schematic link',
      sw_ref: 'CAD reference',
      assembly_child: 'Component',
      drawing_ref: 'Drawing of',
      kicad_sheet: 'Sub-sheet',
      gerber_source: 'PCB source',
    };
    const renderRefTree = (nodes, childKey) => h('ul', { style: { listStyle: 'none', margin: '0 0 0 12px', padding: 0 } },
      nodes.map(n => {
        const sub = n[childKey] || [];
        const refLabel = REF_LABEL[n.ref_type] || (n.ref_type || '').replace(/_/g, ' ');
        return h('li', { style: { marginBottom: '4px' } },
          h('div', { class: 'row wrap', style: { gap: '6px' } },
            h('a', { href: `#/doc/${n.document_id}`, class: 'small' }, n.filename),
            n.part_number ? h('span', { class: 'mono small muted' }, n.part_number) : null,
            refLabel ? h('span', { class: 'chip sm' }, refLabel) : null,
            n.configuration_name ? h('span', { class: 'small muted' }, `[${n.configuration_name}]`) : null,
            stateChip(n.state, `Rev ${n.revision}`),
            n.cycle ? h('span', { class: 'small sev-warning' }, '(cycle)') : null),
          sub.length ? renderRefTree(sub, childKey) : null);
      }));
    const cNodes = cTree.children || [];
    const wNodes = wTree.parents || [];
    const metaRefs = det.meta?.references || [];
    body.append(
      h('h3', { style: { margin: '0 0 6px' } }, `Contains (${cNodes.length})`),
      cNodes.length ? renderRefTree(cNodes, 'children')
        : (metaRefs.length ? h('div', { class: 'small mono' }, metaRefs.join(', ')) : h('p', { class: 'small muted' }, 'No child file references.')),
      h('h3', { style: { margin: '12px 0 6px' } }, `Where used: files (${wNodes.length})`),
      wNodes.length ? renderRefTree(wNodes, 'parents') : h('p', { class: 'small muted' }, 'No parent CAD/ECAD files reference this file.'),
      h('h3', { style: { margin: '12px 0 6px' } }, `Used in BOMs (${det.where_used.length})`),
      det.where_used.length
        ? h('div', null, det.where_used.map(w => h('div', { class: 'small', style: { marginBottom: '4px' } },
          h('a', { href: `#/bom/${w.bom_id}` }, w.part_number), ` ${w.description} · qty ${w.qty}`)))
        : h('p', { class: 'small muted' }, 'Not used in any parent BOM yet.'));
    return;
  }
  if (E.inspectTab === 'bom') {
    if (!det.bom) {
      body.appendChild(h('p', { class: 'small muted' }, r.doc_type === 'assembly' ? 'No BOM built for this revision yet.' : 'No BOM linked to this file.'));
      if (det.actions?.generate_bom?.ok) {
        body.appendChild(h('button', { class: 'btn sm', onclick: () => openBom(r) }, icon('bom', 14), 'Build BOM from assembly'));
      }
      return;
    }
    const cached = E.boms.get(det.bom.id);
    if (!cached) {
      body.appendChild(h('p', { class: 'small muted' }, 'Loading BOM lines…'));
      get(`/api/boms/${det.bom.id}`).then(b => { E.boms.set(det.bom.id, b); if (E.inspectTab === 'bom') renderPreview(); }).catch(() => {});
      return;
    }
    const lines = cached.lines || [];
    body.append(
      h('div', { class: 'row' }, h('b', null, `BOM Rev ${det.bom.revision}`), h('span', { class: 'spacer' }), h('a', { class: 'btn sm', href: `#/bom/${det.bom.id}` }, 'Open full BOM')),
      lines.length ? h('table', { class: 'tbl' }, h('thead', null, h('tr', null, ['PN', 'Description', 'Qty'].map(t => h('th', null, t)))),
        h('tbody', null, lines.map(l => h('tr', null, h('td', { class: 'mono small' }, l.part_number), h('td', { class: 'small' }, l.description), h('td', { class: 'num small' }, l.qty)))))
        : h('p', { class: 'small muted' }, 'BOM has 0 lines.'));
    return;
  }
  if (E.inspectTab === 'pins') {
    if (E.pinsFor === r.id && E.pinsEl) {
      body.appendChild(E.pinsEl);
    } else {
      body.appendChild(h('p', { class: 'small muted' }, 'Loading review pins…'));
      import('./pins.js').then(m => {
        E.pinsFor = r.id;
        E.pinsEl = m.pinsInspectorPanel(r, {
          onJump: pin => openViewer(r, pin ? { version: pin.version, pinId: pin.id } : {}),
        });
        if (E.inspectTab === 'pins' && selectedRows()[0]?.id === r.id) renderPreview();
      }).catch(() => {});
    }
  }
}

function renderDataCardForm(doc, dc, readOnly = false) {
  const props = dc.schema?.properties || {};
  const required = new Set(dc.schema?.required || []);
  const values = dc.values || {};
  const inputs = {};
  const editable = !readOnly && can('engineer');
  if (readOnly) {
    const rows = Object.entries(props).flatMap(([key, spec]) => {
      const cur = values[key] ?? spec.default ?? '';
      const display = spec.type === 'boolean' ? (cur ? 'Yes' : 'No') : String(cur ?? '');
      return [h('div', { class: 'dc-lbl' }, spec.title || key), h('div', { class: 'dc-val' }, display)];
    });
    return h('section', { style: { marginTop: '12px' } },
      h('div', { class: 'row', style: { marginBottom: '6px' } },
        h('h3', { style: { margin: 0 } }, dc.title || 'Data Card'),
        h('span', { class: 'spacer' }),
        h('span', { class: 'chip' }, dc.category)),
      h('div', { class: 'dc-spec' }, rows));
  }
  const fields = Object.entries(props).map(([key, spec]) => {
    const label = (spec.title || key) + (required.has(key) ? ' *' : '');
    const cur = values[key] ?? spec.default ?? '';
    let inp;
    if (spec.type === 'boolean') {
      inp = h('input', { type: 'checkbox', checked: Boolean(values[key]), disabled: !editable });
    } else if (Array.isArray(spec.enum) && spec.enum.length) {
      inp = h('select', { class: 'input', disabled: !editable },
        [h('option', { value: '' }, ''), ...spec.enum.map(v => h('option', { value: String(v), selected: String(cur) === String(v) }, String(v)))]);
    } else {
      inp = h('input', {
        class: 'input',
        type: (spec.type === 'number' || spec.type === 'integer') ? 'number' : 'text',
        step: spec.type === 'integer' ? '1' : 'any',
        value: String(cur ?? ''),
        disabled: !editable,
      });
    }
    inputs[key] = { inp, spec };
    return h('div', { class: 'field' }, h('label', { class: 'small' }, label), inp);
  });

  return h('section', { style: { marginTop: '14px', paddingTop: '12px', borderTop: '1px solid var(--line)' } },
    h('div', { class: 'row', style: { marginBottom: '8px' } },
      h('h3', { style: { margin: 0 } }, dc.title || 'Data Card'),
      h('span', { class: 'spacer' }),
      h('span', { class: 'chip' }, dc.category)),
    h('div', { class: 'col', style: { gap: '8px' } }, fields),
    editable && fields.length ? h('div', { style: { marginTop: '8px' } }, h('button', {
      class: 'btn sm primary',
      onclick: async () => {
        const next = {};
        for (const [k, { inp, spec }] of Object.entries(inputs)) {
          if (spec.type === 'boolean') next[k] = inp.checked;
          else if (inp.value !== '') next[k] = inp.value;
        }
        try {
          const { put } = await import('./core.js');
          const res = await put(`/api/documents/${doc.id}/data-card`, { values: next });
          const curDet = E.details.get(doc.id);
          if (curDet) curDet.data_card = res;
          toast('Data Card saved', 'ok');
        } catch (e) { fail(e); }
      },
    }, 'Save Data Card')) : null);
}

function historyMini(det) {
  const ev = det.events.slice(0, 6);
  return h('div', null, h('h3', { style: { margin: '6px 0 8px' } }, 'History'),
    h('div', { class: 'timeline' }, ev.map(e => h('div', { class: 'tl' }, h('span', { class: `dot ${e.to_state}` }),
      h('div', { class: 'small' }, h('b', null, `Rev ${e.revision} · ${STATE_LABEL[e.to_state] || (e.to_state || '').replace(/_/g, ' ')}`),
        h('div', { class: 'muted' }, `${e.by}, ${ago(e.at)}`, e.change_number ? ` · ${e.change_number}` : ''),
        e.comment ? h('div', null, e.comment) : null)))),
    det.where_used.length ? h('div', null, h('h3', { style: { margin: '12px 0 6px' } }, `Used in ${det.where_used.length}`),
      det.where_used.slice(0, 5).map(w => h('div', { class: 'small' }, h('a', { href: `#/bom/${w.bom_id}` }, w.part_number), ` ${w.description} · qty ${w.qty}`))) : null);
}

// ------------------------------------------------------------------ menus
function rowMenu(e, r) {
  if (!E.sel.has(r.key)) select(r.key, false, false);
  if (r.kind === 'folder') return folderMenu(e, r);
  const docs = selectedDocs();
  const one = docs.length === 1 ? docs[0] : null;
  const it = (label, ic, ok, whyText, run, key) => ({ label, icon: ic, disabled: !ok, why: whyText, run, key });
  contextMenu(e.clientX, e.clientY, [
    it('Open in viewer', 'cube', !!one, 'Select one file', () => openViewer(one), 'Space'),
    it('Open details page', 'info', !!one, '', () => { location.hash = `#/doc/${one.id}`; }, 'Enter'),
    it('Download', 'download', true, '', () => docs.forEach(d => downloadDoc(d.id))),
    '-',
    it('Check out', 'checkout', allOk('checkout', docs), why('checkout', docs), () => doCheckout(docs), 'Ctrl+O'),
    it('Check in…', 'checkin', docs.every(d => d.checked_out_by === S.user.id), why('checkin', docs), () => doCheckin(docs), 'Ctrl+I'),
    it('Undo check-out', 'unlock', allOk('undo_checkout', docs), why('undo_checkout', docs), () => doUndo(docs)),
    '-',
    it('Submit for review', 'review', allOk('submit', docs), why('submit', docs), () => doState(docs, 'in_review')),
    it('Send back to In work', 'back', allOk('send_back', docs), why('send_back', docs), () => doState(docs, 'in_work')),
    it('Release', 'release', allOk('release', docs), why('release', docs), () => doState(docs, 'released')),
    it(one ? `Revise to ${acts(one).next_revision || 'next'}…` : 'Revise…', 'revise', allOk('revise', docs), why('revise', docs), () => doRevise(docs), 'Ctrl+R'),
    it('Make obsolete…', 'x', allOk('obsolete', docs), why('obsolete', docs), () => doState(docs, 'obsolete')),
    it('Start a change request…', 'change', can('engineer'), 'View-only access', () => newChange(docs)),
    '-',
    it('Where used', 'link', !!one?.item_id, 'No part number', () => whereUsed(one), 'Ctrl+U'),
    one?.doc_type === 'assembly' ? it('Open / build BOM', 'bom', true, '', () => openBom(one)) : null,
    ['assembly', 'part', 'model'].includes(one?.doc_type) ? it('Copy design…', 'copy', !!one.item_id && can('engineer'), can('engineer') ? 'This file has no part number yet' : 'View-only access', () => import('./copydesign.js').then(m => m.copyDesignDialog({ document_id: one.id }))) : null,
    it('Copy tree…', 'copy', !!one && can('engineer'), 'Select one file (Engineer role)', () => copyTreeDialog({ root_document_id: one.id, label: one.filename })),
    it('Copy part number', 'copy', !!one?.part_number, 'No part number', () => navigator.clipboard.writeText(one.part_number).then(() => toast('Copied'))),
    '-',
    it('Rename…', 'edit', !!one && acts(one).edit?.ok, one ? acts(one).edit?.why : '', () => rename(one), 'F2'),
    it('Delete', 'trash', allOk('delete', docs), why('delete', docs), () => doDelete(docs), 'Del'),
  ]);
}

function folderMenu(e, f) {
  contextMenu(e.clientX, e.clientY, [
    { label: 'Open', icon: 'folderOpen', run: () => go(f.id) },
    { label: 'Add files here…', icon: 'upload', disabled: !can('engineer'), run: () => pickFiles(f.id) },
    { label: 'New folder inside…', icon: 'folderPlus', disabled: !can('engineer'), run: () => newFolder(f.id) },
    { label: 'Create Sandbox…', icon: 'copy', disabled: !can('engineer'), run: () => import('./sandboxes.js').then(m => m.createSandboxDialog({ folderId: f.id, label: f.name }, () => refresh())) },
    { label: 'Copy tree…', icon: 'copy', disabled: !can('engineer') || !f.parent_id, run: () => copyTreeDialog({ source_folder_id: f.id, label: f.name }) },
    can('approver') ? { label: 'Workflow mode…', icon: 'edit', run: () => folderWorkflowDialog(f) } : null,
    '-',
    { label: 'Rename…', icon: 'edit', disabled: !can('engineer') || !f.parent_id, run: () => renameFolder(f) },
    { label: 'Delete folder', icon: 'trash', disabled: !can('engineer') || !f.parent_id, run: () => deleteFolder(f) },
  ]);
}

async function folderWorkflowDialog(f) {
  let users = [];
  try { users = (await get('/api/users')).users || []; } catch (e) { /* viewer/non-admin fallback */ }
  const modeSel = h('select', { class: 'input', id: 'wf-mode' },
    [['', 'Inherit from parent folder'], ['fast_track', 'Fast-Track / Prototyping (self-release, no ECO)'],
     ['controlled', 'Controlled / Freeze (requires review + lead/approver)']].map(([v, l]) =>
      h('option', { value: v, selected: (f.workflow_mode || '') === v }, l)));
  const leadSel = h('select', { class: 'input', id: 'wf-lead' },
    [h('option', { value: '', selected: !f.lead_user_id }, 'Inherit / None'),
     ...users.map(u => h('option', { value: String(u.id), selected: f.lead_user_id === u.id }, `${u.full_name} (${u.role})`))]);
  dialog({
    title: `Workflow settings: ${f.name}`,
    body: h('div', { class: 'col', style: { gap: '12px' } },
      h('div', { class: 'field' }, h('label', { for: 'wf-mode' }, 'Release mode'), modeSel),
      h('div', { class: 'field' }, h('label', { for: 'wf-lead' }, 'Subsystem lead'), leadSel)),
    actions: [{ label: 'Cancel' }, { label: 'Save', primary: true, onClick: async () => {
      const wasControlled = f.effective_workflow_mode === 'controlled' || f.workflow_mode === 'controlled';
      const switchingToFast = wasControlled && modeSel.value === 'fast_track';
      const applyPatch = async () => {
        await patch(`/api/folders/${f.id}`, { workflow_mode: modeSel.value, lead_user_id: leadSel.value ? Number(leadSel.value) : null });
        toast('Workflow settings saved', 'ok');
        refresh();
      };
      if (switchingToFast) {
        preflightDialog({
          title: `Downgrade "${f.name}" to Fast-Track`,
          tier: 'high',
          keyword: 'FAST-TRACK',
          danger: true,
          confirmLabel: 'Switch to Fast-Track',
          consequences: [
            `Removes mandatory Subsystem Lead sign-off for releases in "${f.name}"`,
            'Engineers can self-release prototypes directly without ECO review',
            'Change is permanently recorded in the Audit Chain',
          ],
          rationaleLabel: 'Reason for relaxing governance',
          onConfirm: applyPatch,
        });
        return;
      }
      try { await applyPatch(); } catch (ex) { fail(ex); }
    } }],
  });
}

// ------------------------------------------------------------------ keyboard
function listKeys(e) {
  if (!ui) return;   // the Explorer was closed while data was loading
  const rs = rows();
  if (!rs.length) return;
  const idx = rs.findIndex(r => r.key === E.focus);
  const docs = selectedDocs();
  const one = docs.length === 1 ? docs[0] : null;
  const ctrl = e.ctrlKey || e.metaKey;
  const move = n => {
    e.preventDefault();
    const i = Math.max(0, Math.min(rs.length - 1, (idx < 0 ? 0 : idx + n)));
    select(rs[i].key, false, e.shiftKey);
    const el = ui.list.querySelector(`[data-key="${rs[i].key}"]`);
    if (el) el.scrollIntoView({ block: 'nearest' });
  };
  if (e.key === 'ArrowDown') return move(1);
  if (e.key === 'ArrowUp') return move(-1);
  if (e.key === 'Home') return move(-rs.length);
  if (e.key === 'End') return move(rs.length);
  if (e.key === 'Enter') { e.preventDefault(); const r = rs[idx]; if (r) (r.kind === 'folder' ? go(r.id) : (location.hash = `#/doc/${r.id}`)); return; }
  if (e.key === ' ') { e.preventDefault(); if (one) openViewer(one); return; }
  if (e.key === 'Backspace') { e.preventDefault(); goUp(); return; }
  if (e.key === 'Delete' && docs.length && allOk('delete', docs)) { e.preventDefault(); doDelete(docs); return; }
  if (e.key === 'F2' && one) { e.preventDefault(); rename(one); return; }
  if (ctrl && e.key.toLowerCase() === 'a') { e.preventDefault(); E.sel = new Set(rs.map(r => r.key)); renderSelection(); return; }
  if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
    e.preventDefault();
    const el = ui.list.querySelector(`[data-key="${E.focus}"]`);
    if (el) { const b = el.getBoundingClientRect(); rowMenu({ clientX: b.left + 60, clientY: b.bottom, preventDefault() {} }, rs[idx]); }
  }
}

function globalKeys(e) {
  if (!ui || document.querySelector('dialog[open], .viewer')) return;
  const ctrl = e.ctrlKey || e.metaKey;
  const docs = selectedDocs();
  const one = docs.length === 1 ? docs[0] : null;
  if (e.key === 'F5') { e.preventDefault(); refresh(); return; }
  if (e.altKey && e.key === 'ArrowLeft') { e.preventDefault(); history.back(); return; }
  if (e.altKey && e.key === 'ArrowRight') { e.preventDefault(); history.forward(); return; }
  if (!ctrl) return;
  const k = e.key.toLowerCase();
  if (k === 'o' && allOk('checkout', docs)) { e.preventDefault(); doCheckout(docs); }
  else if (k === 'i' && docs.length && docs.every(d => d.checked_out_by === S.user.id)) { e.preventDefault(); doCheckin(docs); }
  else if (k === 'r') { e.preventDefault(); if (allOk('revise', docs)) doRevise(docs); }
  else if (k === 'u' && one?.item_id) { e.preventDefault(); whereUsed(one); }
}

// ------------------------------------------------------------------ actions
async function doCheckout(docs) {
  const ok = [];
  for (const d of docs) {
    try { await post(`/api/documents/${d.id}/checkout`); ok.push(d); } catch (e) { fail(e); }
  }
  if (ok.length) {
    if (ok.length === 1) {
      downloadDoc(ok[0].id);
      toast(`${ok[0].filename} is checked out to you and downloading. Edit it, save it, then press Check in.`, 'ok');
    } else toast(`Checked out ${ok.length} file${ok.length > 1 ? 's' : ''}.`, 'ok');
  }
  await refresh();
}

function doCheckin(docs) {
  if (docs.length === 1) return checkinDialog(docs[0]);
  // several: release locks only (files unchanged) or upload via drag & drop
  confirmDlg('Check in files', `Check in ${docs.length} files without new content? To upload new versions, drag the saved files into this folder: files with the same name become new versions.`, 'Check in')
    .then(async yes => { if (!yes) return; for (const d of docs) { try { await post(`/api/documents/${d.id}/undo-checkout`); } catch (e) { fail(e); } } refresh(); });
}

function checkinDialog(d) {
  const file = h('input', { type: 'file', class: 'input', accept: `.${d.ext}`, id: 'ci-file' });
  const comment = h('textarea', { class: 'input', id: 'ci-comment', placeholder: 'What did you change? e.g. "Bore changed to Ø82 H7"' });
  const keep = h('input', { type: 'checkbox' });
  const bar = h('div', { class: 'progress', hidden: true }, h('div'));
  dialog({
    title: `Check in ${d.filename}`,
    body: [
      h('div', { class: 'banner info small' }, icon('info'), h('div', null, `Choose the .${d.ext} file you saved. It becomes version ${d.version + 1} of revision ${d.revision}.`)),
      h('div', { class: 'field' }, h('label', { for: 'ci-file' }, 'Saved file'), file),
      h('div', { class: 'field' }, h('label', { for: 'ci-comment' }, 'Comment'), comment),
      h('label', { class: 'check' }, keep, 'Keep it checked out (I will keep working on it)'),
      bar],
    actions: [
      { label: 'Cancel' },
      { label: 'Check in without changes', onClick: async () => { await post(`/api/documents/${d.id}/undo-checkout`); toast('Check-out released', 'ok'); refresh(); } },
      { label: 'Check in', primary: true, onClick: async () => {
        if (!file.files[0]) { toast('Choose the saved file first', 'err'); return false; }
        const fd = new FormData();
        fd.append('file', file.files[0]);
        fd.append('comment', comment.value);
        fd.append('keep_checked_out', keep.checked ? '1' : '0');
        bar.hidden = false;
        const show = p => { bar.firstChild.style.width = `${Math.round(p * 100)}%`; };
        const r = file.files[0].size >= RESUMABLE_FROM
          ? await resumableUpload(file.files[0], { document_id: d.id, comment: comment.value, keep_checked_out: keep.checked }, show)
          : await upload(`/api/documents/${d.id}/checkin`, fd, show);
        toast(`Checked in ${r.filename} as version ${r.version}.`, 'ok');
        await refresh();
      } }],
  });
}

async function doUndo(docs) {
  const forced = docs.filter(d => d.checked_out_by && d.checked_out_by !== S.user.id);
  if (forced.length) {
    const keep = h('input', { type: 'checkbox', checked: true });
    const owners = [...new Set(forced.map(d => d.checked_out_name || 'teammate'))].join(', ');
    await preflightDialog({
      title: forced.length === 1 ? `Force unlock ${forced[0].filename}` : `Force unlock ${forced.length} files`,
      tier: 'high',
      keyword: 'FORCE UNLOCK',
      danger: true,
      confirmLabel: 'Force unlock',
      consequences: [
        `Breaks active check-out lock held by: ${owners}`,
        'Unchecked-in server changes will be discarded; displaced lock holders are notified automatically',
        'Action is permanently logged in the Audit Chain',
      ],
      extraBody: h('label', { class: 'check' }, keep, "Keep displaced users' unsaved local copies as backups"),
      rationaleLabel: 'Reason for force-unlocking',
      onConfirm: async ({ rationale }) => {
        let lastReceipt = null;
        for (const d of docs) {
          const r = await post(`/api/documents/${d.id}/undo-checkout`, {
            force: d.checked_out_by !== S.user.id,
            keep_local_backup: keep.checked,
            reason: rationale,
          });
          if (r?.audit_receipt) lastReceipt = r.audit_receipt;
        }
        showReceipt(`Force-unlocked ${docs.length} file${docs.length === 1 ? '' : 's'}`, lastReceipt);
        await refresh();
      },
    });
    return;
  }
  if (!await confirmDlg('Undo check-out', `Unlock ${docs.length === 1 ? docs[0].filename : docs.length + ' files'}? Changes you have not checked in will not be saved in Kosha.`, 'Undo check-out')) return;
  for (const d of docs) { try { await post(`/api/documents/${d.id}/undo-checkout`); } catch (e) { fail(e); } }
  refresh();
}

async function doState(docs, to) {
  const labels = { in_review: 'Submit for review', released: 'Release', in_work: 'Send back to In work', obsolete: 'Make obsolete' };
  const isControlledRelease = to === 'released' && docs.some(d => (d.workflow_mode || E.data?.folder?.effective_workflow_mode) === 'controlled');
  if (isControlledRelease) {
    const revSummary = docs.length === 1 ? `REV ${docs[0].revision} (${docs[0].filename})` : `${docs.length} controlled files`;
    await preflightDialog({
      title: `Controlled Release: ${docs.length === 1 ? docs[0].filename : `${docs.length} files`}`,
      tier: 'medium',
      confirmLabel: 'Release & Freeze',
      checkboxLabel: 'I verify geometry, BOM, and references for this controlled release',
      rationaleLabel: 'Release rationale',
      rationalePlaceholder: 'e.g. Verified clearances, drawing tolerances, and parent assembly references',
      consequences: [
        `Freezes ${revSummary} permanently (read-only for manufacturing)`,
        'Marks any prior released revision as Superseded',
        'Schedules derived publish artifacts (PDF / DXF / Gerber when configured)',
        'Notifies subsystem members in the workspace',
      ],
      onConfirm: async ({ rationale }) => {
        let n = 0;
        let lastReceipt = null;
        for (const d of docs) {
          const r = await post(`/api/documents/${d.id}/state`, { to: 'released', comment: rationale });
          if (r?.audit_receipt) lastReceipt = r.audit_receipt;
          n++;
        }
        showReceipt(`Released ${n} file${n > 1 ? 's' : ''}`, lastReceipt);
        await refresh();
      },
    });
    return;
  }
  const comment = h('textarea', { class: 'input', id: 'st-c', placeholder: to === 'in_work' ? 'What needs fixing?' : 'Optional note' });
  const needsAutoPn = to === 'in_review' && docs.length === 1 && !docs[0].part_number;
  const pnWidget = needsAutoPn
    ? createNamingWidget({
        folderId: docs[0].folder_id || E.cur,
        ext: docs[0].ext || '',
        initialName: docs[0].filename,
        showPn: true,
        showLinked: true,
        excludeDocumentId: docs[0].id,
        label: 'Part name (IntelliSense)',
      })
    : null;
  dialog({
    title: labels[to],
    body: [h('p', { style: { margin: 0 } }, docs.length === 1 ? `${docs[0].filename}, revision ${docs[0].revision}` : `${docs.length} files`),
      pnWidget ? h('div', { class: 'field' }, pnWidget.el) : null,
      to === 'released' ? h('div', { class: 'banner ok small' }, icon('release'), h('div', null, 'Fast-Track release locks this revision for manufacturing.')) : null,
      to === 'obsolete' ? h('div', { class: 'banner small' }, icon('warn'), h('div', null, 'Obsolete files stay in VEGAKosha for history but are marked "do not use".')) : null,
      h('div', { class: 'field' }, h('label', { for: 'st-c' }, 'Comment'), comment)],
    actions: [{ label: 'Cancel' }, { label: labels[to], primary: true, onClick: async () => {
      let n = 0;
      let lastReceipt = null;
      if (pnWidget) {
        const val = pnWidget.getValue();
        try {
          if (!val.isSharedPn && docs[0].folder_id) {
            await post('/api/numbering/allocate', {
              folder_id: docs[0].folder_id,
              part_class: val.partClass,
              description: val.stem,
              linked_document_id: val.linkedDocumentId,
              ext: docs[0].ext || '',
            });
          }
          if (val.filename && val.filename !== docs[0].filename && docs[0].checked_out_by === S.user.id) {
            await patch(`/api/documents/${docs[0].id}`, { filename: val.filename });
          }
        } catch (e) { fail(e); return false; }
      }
      for (const d of docs) {
        try {
          const r = await post(`/api/documents/${d.id}/state`, { to, comment: comment.value });
          if (r?.audit_receipt) lastReceipt = r.audit_receipt;
          n++;
        } catch (e) { fail(e); }
      }
      if (n) showReceipt(`${labels[to]}: ${n} file${n > 1 ? 's' : ''}`, lastReceipt);
      await refresh();
    } }],
  });
}

async function doRevise(docs) {
  const d = docs[0];
  const nxt = acts(d).next_revision || 'the next revision';
  if (!await confirmDlg('Start a new revision', docs.length === 1
    ? `Keeps REV ${d.revision} frozen; opens editable REV ${nxt} of ${d.filename}.`
    : `Start new revisions of ${docs.length} released files?`, `Start revision ${docs.length === 1 ? nxt : ''}`)) return;
  for (const x of docs) { try { await post(`/api/documents/${x.id}/revise`); } catch (e) { fail(e); } }
  toast('New revision started. Check it out to make your changes.', 'ok');
  refresh();
}

async function doDelete(docs) {
  if (!await confirmDlg('Delete', `${docs.length === 1 ? docs[0].filename : docs.length + ' files'} · Moves to Recycle Bin. Restorable anytime.`, 'Delete', true)) return;
  const gone = [];
  for (const d of docs) { try { await del(`/api/documents/${d.id}`); gone.push(d); } catch (e) { fail(e); } }
  E.sel.clear();
  refresh();
  if (gone.length) toast(`${gone.length === 1 ? gone[0].filename : gone.length + ' files'} moved to the recycle bin.`, 'ok', { label: 'Undo', run: async () => {
    for (const d of gone) await post(`/api/recycle-bin/${d.id}/restore`);
    toast(gone.length === 1 ? `${gone[0].filename} is back.` : `${gone.length} files are back.`, 'ok');
    refresh();
  } });
}

const ILLEGAL_NAME_RE = /[\\/:*?"<>|]/;
const BANNED_SUFFIX_RE = /(_v\d+|_final|_new|_copy|^copy of\s)/i;

function showInlineNameBar({ label, initialValue = '', ext = '', placeholder = 'Enter name', isFile = false, onCommit }) {
  if (!ui) return;
  const old = ui.body.parentElement.querySelector('.ex-inline-bar');
  if (old) old.remove();
  const inp = h('input', {
    class: 'input ex-inline-inp',
    type: 'text',
    value: initialValue,
    placeholder,
    'aria-label': label,
  });
  const errEl = h('span', { class: 'ex-inline-err', hidden: true });
  const okBtn = h('button', { type: 'button', class: 'btn primary sm' }, 'Save');
  const cancelBtn = h('button', { type: 'button', class: 'btn sm ghost' }, 'Cancel');
  const bar = h('div', { class: 'ex-inline-bar', role: 'region', 'aria-label': label },
    h('span', { class: 'ex-inline-lbl' }, label),
    inp,
    errEl,
    okBtn,
    cancelBtn,
    h('span', { class: 'muted small' }, 'Enter to save · Esc to cancel'));

  const validate = () => {
    const v = inp.value.trim();
    let msg = '';
    if (!v) msg = 'Name is required.';
    else if (ILLEGAL_NAME_RE.test(v)) msg = 'Avoid / \\ : * ? " < > |';
    else if (isFile && BANNED_SUFFIX_RE.test(v.replace(/\.[^.]+$/, ''))) msg = 'Omit version/junk suffixes (_v2, _final, _copy).';
    errEl.hidden = !msg;
    errEl.textContent = msg;
    okBtn.disabled = Boolean(msg);
    okBtn.title = msg;
    return !msg;
  };
  const close = () => { bar.remove(); ui?.list?.focus({ preventScroll: true }); };
  const commit = async () => {
    if (!validate()) return;
    let next = inp.value.trim();
    if (isFile && ext && !next.toLowerCase().endsWith(`.${ext.toLowerCase()}`)) {
      next = `${next}.${ext}`;
    }
    okBtn.disabled = true;
    try {
      await onCommit(next);
      close();
    } catch (e) {
      fail(e);
      validate();
    }
  };
  inp.addEventListener('input', validate);
  inp.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); commit(); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
  });
  okBtn.addEventListener('click', commit);
  cancelBtn.addEventListener('click', close);

  ui.body.parentElement.insertBefore(bar, ui.body);
  validate();
  inp.focus();
  if (isFile && ext && initialValue.toLowerCase().endsWith(`.${ext.toLowerCase()}`)) {
    inp.setSelectionRange(0, initialValue.length - ext.length - 1);
  } else {
    inp.select();
  }
}

async function rename(d) {
  showInlineNameBar({
    label: `Rename ${d.filename}`,
    initialValue: d.filename,
    ext: d.ext || '',
    isFile: true,
    onCommit: async newName => {
      if (newName === d.filename) return;
      await patch(`/api/documents/${d.id}`, { filename: newName });
      toast(`Renamed to ${newName}`, 'ok');
      await refresh();
    },
  });
}

async function moveDocs(ids, folderId) {
  if (folderId === E.cur) return;
  let n = 0;
  for (const id of ids) { try { await patch(`/api/documents/${id}`, { folder_id: folderId }); n++; } catch (e) { fail(e); } }
  if (n) toast(`Moved ${n} file${n > 1 ? 's' : ''} to ${E.byId.get(folderId)?.name}.`, 'ok');
  E.sel.clear();
  refresh(false);
}

async function newFolder(parent = E.cur) {
  if (!Number.isInteger(parent)) parent = E.cur;
  showInlineNameBar({
    label: 'New folder',
    placeholder: 'Folder name',
    onCommit: async name => {
      await post('/api/folders', { parent_id: parent, name });
      E.expanded.add(parent);
      store('expanded', [...E.expanded]);
      toast(`Created folder ${name}`, 'ok');
      await refresh();
    },
  });
}
async function renameFolder(f) {
  showInlineNameBar({
    label: `Rename folder`,
    initialValue: f.name,
    placeholder: 'Folder name',
    onCommit: async name => {
      if (name === f.name) return;
      await patch(`/api/folders/${f.id}`, { name });
      toast(`Renamed folder to ${name}`, 'ok');
      await refresh();
    },
  });
}
async function deleteFolder(f) {
  if (!await confirmDlg('Delete folder', `Delete the folder "${f.name}" and everything in it? Its files wait in the recycle bin and can be put back with their folders. A folder with released files cannot be deleted.`, 'Delete', true)) return;
  try {
    const r = await del(`/api/folders/${f.id}`);
    toast(r.files_to_bin ? `Folder deleted; ${r.files_to_bin} file${r.files_to_bin > 1 ? 's are' : ' is'} in the recycle bin.` : 'Folder deleted.', 'ok');
    if (f.id === E.cur) goUp(); else refresh();
  } catch (e) { fail(e); }
}

function pickFiles(folderId) {
  if (!Number.isInteger(folderId)) folderId = E.cur;     // called from a button: never take the click for a folder
  const inp = h('input', { type: 'file', multiple: true, style: { display: 'none' } });
  inp.addEventListener('change', () => { if (inp.files.length) uploadDialog([...inp.files], folderId); inp.remove(); });
  document.body.appendChild(inp);
  inp.click();
}

// Files and whole folders dragged from Windows Explorer
async function dropped(dt, folderId) {
  const roots = [...(dt.items || [])].map(i => (i.webkitGetAsEntry ? i.webkitGetAsEntry() : null)).filter(Boolean);
  if (!roots.some(r => r.isDirectory)) return uploadDialog([...dt.files], folderId);
  const out = [];
  const readAll = reader => new Promise((res, rej) => {
    const acc = [];
    const next = () => reader.readEntries(batch => { if (!batch.length) res(acc); else { acc.push(...batch); next(); } }, rej);
    next();
  });
  const walk = async (entry, dir) => {
    if (entry.isFile) {
      if (/^(~\$|\.)|\.(bak|dwl2?|tmp)$|^thumbs\.db$/i.test(entry.name)) return;
      const file = await new Promise((res, rej) => entry.file(res, rej));
      out.push({ file, dir });
    } else if (entry.isDirectory) {
      const kids = await readAll(entry.createReader());
      for (const k of kids) await walk(k, dir ? `${dir}/${entry.name}` : entry.name);
    }
  };
  toast('Reading the dropped folders…');
  for (const r of roots) await walk(r, '');
  if (!out.length) { toast('No files found in the dropped folders.', 'err'); return; }
  uploadDialog(out, folderId);
}

function uploadDialog(files, folderId) {
  const entries = files.map(f => (f.file ? f : { file: f, dir: '' }));
  const withDirs = entries.some(e => e.dir);
  const existing = new Map((folderId === E.cur ? E.data.documents : []).map(d => [d.filename.toLowerCase(), d]));
  const comment = h('textarea', { class: 'input', id: 'up-c', placeholder: 'e.g. "First issue" or "Updated from customer comments"' });
  const keep = h('input', { type: 'checkbox' });
  const bar = h('div', { class: 'progress', hidden: true }, h('div'));
  const status = h('div', { class: 'small muted' });
  const shown = entries.slice(0, 300);
  const list = h('table', { class: 'tbl' }, h('thead', null, h('tr', null, h('th', null, 'File'), h('th', null, 'Size'), h('th', null, 'Becomes'))),
    h('tbody', null, shown.map(({ file: f, dir }) => {
      const ex = dir ? null : existing.get(f.name.toLowerCase());
      const what = !ex ? h('span', { class: 'chip st-in_work' }, 'New file')
        : ex.checked_out_by === S.user.id ? h('span', { class: 'chip st-in_review' }, `Version ${ex.version + 1} of rev ${ex.revision}`)
          : h('span', { class: 'chip st-failed' }, ex.checked_out_by ? `Locked by ${ex.checked_out_name}` : 'Check out first');
      return h('tr', null, h('td', { class: 'ellipsis', style: { maxWidth: '420px' }, title: dir ? `${dir}/${f.name}` : f.name },
        dir ? h('span', { class: 'muted' }, `${dir}/`) : null, f.name), h('td', { class: 'nowrap' }, fmtSize(f.size)), h('td', null, what));
    }), entries.length > shown.length ? h('tr', null, h('td', { colspan: 3, class: 'muted' }, `… and ${entries.length - shown.length} more`)) : null));
  const dirs = new Set(entries.map(e => e.dir).filter(Boolean));
  dialog({
    title: `Add ${entries.length} file${entries.length > 1 ? 's' : ''} to ${E.byId.get(folderId)?.name || 'folder'}`,
    wide: entries.length > 3,
    body: [
      withDirs ? h('div', { class: 'banner info small' }, icon('folderPlus'), h('div', null, `The ${dirs.size} sub-folder${dirs.size > 1 ? 's' : ''} will be recreated in Kosha.`)) : null,
      h('div', { class: 'banner info small' }, icon('info'), h('div', null, 'New files start at revision A in work. Draft names (like upright_concept_v2.sldprt) are allowed In work; assign a formal part number before review or release.')),
      h('div', { style: { maxHeight: '260px', overflow: 'auto', border: '1px solid var(--line)', borderRadius: '6px' } }, list),
      h('div', { class: 'field' }, h('label', { for: 'up-c' }, 'Comment'), comment),
      h('label', { class: 'check' }, keep, 'Keep checked out to me after adding'),
      bar, status],
    actions: [{ label: 'Cancel' }, { label: 'Add to VEGAKosha', primary: true, onClick: async () => {
      const totalBytes = entries.reduce((a, e) => a + e.file.size, 0) || 1;
      const prog = openProgressModal({
        title: `Uploading ${entries.length} file${entries.length === 1 ? '' : 's'}`,
        steps: ['Validate upload batch', 'Transfer file bytes', 'Refresh folder view'],
      });
      prog.setStep(0, 'done', `${entries.length} file${entries.length === 1 ? '' : 's'}`);
      prog.setStep(1, 'active');
      let sent = 0;
      const added = [];
      const errors = [];
      try {
        for (const e of entries.filter(x => x.file.size >= RESUMABLE_FROM)) {
          added.push(await resumableUpload(e.file, { folder_id: folderId, path: e.dir || '', comment: comment.value, keep_checked_out: keep.checked },
            p => { prog.setProgress(sent + p * e.file.size, totalBytes, `Uploading ${e.file.name}`); }));
          sent += e.file.size;
        }
        const small = entries.filter(x => x.file.size < RESUMABLE_FROM);
        for (let i = 0; i < small.length;) {
          const batch = [];
          let bytes = 0;
          while (i < small.length && batch.length < 25 && (bytes < 64e6 || !batch.length)) { batch.push(small[i]); bytes += small[i].file.size; i++; }
          const fd = new FormData();
          fd.append('folder_id', folderId);
          fd.append('comment', comment.value);
          fd.append('keep_checked_out', keep.checked ? '1' : '0');
          fd.append('paths', JSON.stringify(batch.map(e => e.dir)));
          for (const e of batch) fd.append('file', e.file);
          const r = await upload('/api/documents/upload', fd, p => {
            prog.setProgress(sent + p * bytes, totalBytes, `Uploading ${i} of ${small.length}`);
          });
          sent += bytes;
          added.push(...r.documents);
          errors.push(...r.errors);
        }
        prog.setStep(1, errors.length ? 'err' : 'done', `${added.length} uploaded`);
        prog.setStep(2, 'active');
        if (folderId !== E.cur) go(folderId); else await refresh();
        if (added.length === 1 && folderId === E.cur && !withDirs) { E.sel = new Set([`d:${added[0].id}`]); E.focus = `d:${added[0].id}`; renderSelection(); }
        prog.setStep(2, 'done', 'Synced');
        if (errors.length) prog.fail(`${added.length} uploaded, ${errors.length} failed.`);
        else prog.finish(`Added ${added.length} file${added.length > 1 ? 's' : ''}${dirs.size ? ` in ${dirs.size} folders` : ''}.`);
        for (const er of errors.slice(0, 5)) toast(`${er.filename}: ${er.error}`, 'err');
      } catch (err) {
        prog.setStep(1, 'err', err.message);
        prog.fail(err.message);
      }
    } }],
  });
}

async function whereUsed(d) {
  try {
    const r = await get(`/api/items/${d.item_id}/where-used`);
    dialog({ title: `Where ${d.part_number} is used`, body: r.where_used.length
      ? h('table', { class: 'tbl' }, h('thead', null, h('tr', null, h('th', null, 'Assembly'), h('th', null, 'Description'), h('th', null, 'BOM rev'), h('th', { class: 'num' }, 'Qty'))),
        h('tbody', null, r.where_used.map(w => h('tr', { class: 'clickable', onclick: () => { document.querySelector('dialog[open]')?.close(); location.hash = `#/bom/${w.bom_id}`; } },
          h('td', { class: 'mono' }, w.part_number), h('td', null, w.description), h('td', null, w.bom_revision, ' ', stateChip(w.bom_state === 'released' ? 'released' : 'in_work', w.bom_state)), h('td', { class: 'num' }, w.qty)))))
      : h('p', { class: 'muted' }, 'This part is not used in any BOM yet.'),
    actions: [{ label: 'Close' }] });
  } catch (e) { fail(e); }
}

async function openBom(d) {
  const det = E.details.get(d.id) || await get(`/api/documents/${d.id}`);
  if (det.bom) { location.hash = `#/bom/${det.bom.id}`; return; }
  if (!await confirmDlg('Build the engineering BOM', `There is no BOM for ${d.part_number || d.filename} revision ${d.revision} yet. Build it from the assembly now?`, 'Build BOM')) return;
  try {
    const r = await post('/api/boms/generate', { document_id: d.id });
    toast(`BOM built with ${r.lines} lines${r.quantities_verified ? '' : ' (check quantities)'}.`, 'ok');
    location.hash = `#/bom/${r.bom_id}`;
  } catch (e) {
    if (e.status === 400 && det.item) {
      if (await confirmDlg('Start an empty BOM', `${e.message}\n\nStart an empty BOM to fill in or import instead?`, 'Start BOM')) {
        const r = await post('/api/boms', { item_id: det.item.id });
        location.hash = `#/bom/${r.bom_id}`;
      }
    } else fail(e);
  }
}

function newChange(docs) {
  import('./changes.js').then(m => m.newChangeDialog(docs.map(d => d.id)));
}

function copyTreeDialog({ source_folder_id = null, root_document_id = null, label = '' }) {
  const destOpts = E.folders.map(f => h('option', { value: String(f.id), selected: f.id === E.cur }, folderPathLabel(f.id)));
  const targetSel = h('select', { class: 'input', id: 'ct-dest' }, destOpts);
  const newFolderInp = h('input', { class: 'input', id: 'ct-folder', placeholder: `${label || 'Cloned'} Copy` });
  const prefixInp = h('input', { class: 'input mono', id: 'ct-prefix', placeholder: 'e.g. CHS-200-' });
  const suffixInp = h('input', { class: 'input mono', id: 'ct-suffix', placeholder: 'e.g. -V2' });
  const incDrw = h('input', { type: 'checkbox', checked: true });
  dialog({
    title: `Copy tree: ${label || 'Selection'}`,
    body: h('div', { class: 'col', style: { gap: '10px' } },
      h('p', { class: 'small muted', style: { margin: 0 } }, 'Clones the tree and remaps file_references without duplicating stored bytes, producing a manifest for VEGAKosha Desktop / SolidWorks.'),
      h('div', { class: 'field' }, h('label', { for: 'ct-dest' }, 'Destination parent folder'), targetSel),
      h('div', { class: 'field' }, h('label', { for: 'ct-folder' }, 'New folder name (optional)'), newFolderInp),
      h('div', { class: 'form-grid' },
        h('div', { class: 'field' }, h('label', { for: 'ct-prefix' }, 'New part-number prefix'), prefixInp),
        h('div', { class: 'field' }, h('label', { for: 'ct-suffix' }, 'Filename / PN suffix'), suffixInp)),
      h('label', { class: 'check' }, incDrw, 'Include referencing CAD drawings')),
    actions: [{ label: 'Cancel' }, { label: 'Copy tree', primary: true, onClick: async () => {
      const prog = openProgressModal({
        title: `Copy tree: ${label || 'Selection'}`,
        steps: ['Clone folder structure', 'Remap file_references', 'Generate Desktop manifest'],
      });
      prog.setStep(0, 'active');
      prog.setIndeterminate('Cloning tree on server...');
      try {
        const res = await post('/api/folders/copy-tree', {
          source_folder_id, root_document_id, target_folder_id: Number(targetSel.value),
          new_folder_name: newFolderInp.value.trim(), prefix: prefixInp.value.trim(),
          suffix: suffixInp.value.trim(), include_drawings: incDrw.checked,
        });
        prog.setStep(0, 'done', `${res.created.length} file(s)`);
        prog.setStep(1, 'done', 'References remapped');
        prog.setStep(2, 'done', 'remapping_manifest.json ready');
        prog.finish(`Copied ${res.created.length} file(s) into ${res.folder.path}.`);
        const blob = new Blob([JSON.stringify(res.remapping_manifest, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        dialog({
          title: 'Copy tree complete',
          body: h('div', { class: 'col', style: { gap: '8px' } },
            h('p', null, `Created ${res.created.length} file(s) in `, h('b', null, res.folder.path), '.'),
            h('a', { class: 'btn sm', href: url, download: 'remapping_manifest.json' }, icon('download', 14), 'Download remapping_manifest.json')),
          actions: [{ label: 'Open folder', primary: true, onClick: () => { URL.revokeObjectURL(url); go(res.folder.id); } }],
        });
      } catch (e) {
        prog.setStep(0, 'err', e.message);
        prog.fail(e.message);
      }
    } }],
  });
}

function folderPathLabel(fid) {
  const parts = [];
  let cur = E.byId.get(fid);
  while (cur) { parts.unshift(cur.name); cur = cur.parent_id ? E.byId.get(cur.parent_id) : null; }
  return parts.join(' / ');
}

async function openNewDesignMenu(e) {
  const r = e.currentTarget.getBoundingClientRect();
  let templates = [
    { name: 'SolidWorks Part', ext: 'sldprt', default_filename: 'NewPart.sldprt' },
    { name: 'SolidWorks Assembly', ext: 'sldasm', default_filename: 'NewAssembly.sldasm' },
    { name: 'SolidWorks Drawing', ext: 'slddrw', default_filename: 'NewDrawing.slddrw' },
    { name: 'KiCad Project', ext: 'kicad_pro', default_filename: 'NewBoard.kicad_pro' },
    { name: 'Word Document', ext: 'docx', default_filename: 'DesignSpec.docx' },
    { name: 'Excel Workbook', ext: 'xlsx', default_filename: 'Calculations.xlsx' },
  ];
  try {
    const res = await get('/api/templates');
    if (res.templates?.length) templates = res.templates;
  } catch (err) { /* fallback */ }
  contextMenu(r.left, r.bottom + 4, templates.map(tpl => ({
    label: `${tpl.label || tpl.name} (.${tpl.ext})`,
    icon: 'file',
    run: async () => {
      const widget = createNamingWidget({
        folderId: E.cur,
        ext: tpl.ext,
        initialName: '',
        showPn: true,
        showLinked: true,
        label: `${tpl.label || tpl.name} name`,
      });
      dialog({
        title: `New ${tpl.label || tpl.name}`,
        body: widget.el,
        actions: [
          { label: 'Cancel' },
          {
            label: 'Create & Open',
            primary: true,
            onClick: async () => {
              const val = widget.getValue();
              if (!val.stem) { toast('Enter a part name.', 'err'); return false; }
              if (val.hasBannedWarning) {
                toast('Omit version/junk suffixes like _v2, _final, or _copy.', 'err');
                return false;
              }
              if (!isBridgeConnected()) {
                toast('Start VEGAKosha Desktop to create and launch files directly in C:\\Kosha\\.', 'info');
                return;
              }
              try {
                let finalName = val.filename;
                if (!val.isSharedPn && E.cur) {
                  const alloc = await post('/api/numbering/allocate', {
                    folder_id: E.cur,
                    part_class: val.partClass,
                    description: val.stem,
                    linked_document_id: val.linkedDocumentId,
                    ext: tpl.ext,
                  });
                  if (alloc.part_number && !finalName.toUpperCase().startsWith(alloc.part_number.toUpperCase())) {
                    finalName = `${alloc.part_number} ${val.stem}.${tpl.ext}`;
                  }
                }
                const out = await createFromTemplate(currentFolderRelPath(), finalName, true);
                toast(`Created ${out.relative_path} in C:\\Kosha\\ and launched native app.`, 'ok');
                renderList();
              } catch (err) { fail(err); return false; }
            },
          },
        ],
      });
    },
  })));
}

async function doOpenInApp(row) {
  const rel = row.relative_path || docRelPath(row);
  if (!isBridgeConnected()) {
    if (row.kind === 'doc') {
      downloadDoc(row.id);
      toast('VEGAKosha Desktop not detected — downloading file instead.', 'info');
    } else {
      toast('Start VEGAKosha Desktop to open local files directly.', 'info');
    }
    return;
  }
  const writable = row.kind === 'local' || row.checked_out_by === S.user.id;
  try {
    await openInApp(rel, writable);
    toast(`Opened ${row.filename} (${writable ? 'read/write' : 'read-only'})`, 'ok');
  } catch (err) { fail(err); }
}

async function doPushLocal(items) {
  if (!items.length) return;
  try {
    const orderRes = await post('/api/documents/push-order', {
      files: items.map(it => ({ filename: it.filename, path: it.relative_path || it.filename })),
    });
    const ordered = orderRes.ordered || items.map(it => ({ filename: it.filename, path: it.relative_path || it.filename }));
    const warnings = orderRes.warnings || [];
    if (warnings.length) {
      const ok = await confirmDlg('Dependency warning', `${warnings.join('\n')}\n\nProceed with Upload / Push in dependency order?`, 'Upload anyway');
      if (!ok) return;
    }
    const byName = new Map(items.map(it => [it.filename.toLowerCase(), it]));
    const prog = openProgressModal({
      title: `Push ${ordered.length} local file${ordered.length === 1 ? '' : 's'}`,
      steps: ['Resolve dependency order', 'Upload files to vault', 'Sync local state'],
    });
    prog.setStep(0, 'done', `${ordered.length} ordered`);
    prog.setStep(1, 'active');
    let pushed = 0;
    try {
      for (const step of ordered) {
        const it = byName.get((step.filename || '').toLowerCase());
        if (!it) continue;
        const fileObj = await readLocalFile(it.relative_path || docRelPath(it), it.filename);
        const fd = new FormData();
        fd.append('file', fileObj);
        if (it.kind === 'doc') {
          fd.append('comment', 'Pushed from C:\\Kosha\\');
          const res = await upload(`/api/documents/${it.id}/checkin`, fd, p => prog.setProgress(pushed + p, ordered.length, `Pushing ${it.filename}`));
          await markSynced(it.relative_path || docRelPath(it), it.id, res.document?.version || (it.version + 1), false);
        } else {
          fd.append('folder_id', String(E.cur));
          const res = await upload('/api/documents/upload', fd, p => prog.setProgress(pushed + p, ordered.length, `Uploading ${it.filename}`));
          const created = (res.documents && res.documents[0]) || res.document;
          await markSynced(it.relative_path, created?.id || 0, created?.version || 1, false);
        }
        pushed++;
        prog.setProgress(pushed, ordered.length, `Uploaded ${pushed} of ${ordered.length}`);
      }
      prog.setStep(1, 'done', `${pushed} file${pushed === 1 ? '' : 's'}`);
      prog.setStep(2, 'active');
      await refresh();
      prog.setStep(2, 'done', 'Synced');
      prog.finish(`Uploaded ${pushed} file${pushed === 1 ? '' : 's'} in dependency order.`);
    } catch (err) {
      prog.setStep(1, 'err', err.message);
      prog.fail(err.message);
    }
  } catch (err) { fail(err); }
}

function open(r) {
  if (r.kind === 'folder') { go(r.id); return; }
  if (r.kind === 'local') { doOpenInApp(r); return; }
  const ext = (r.ext || r.filename.split('.').pop() || '').toLowerCase();
  if (store('dblClickOpenApp') !== false && isBridgeConnected() && NATIVE_EXTS.has(ext) && localStatusFor(r.relative_path || docRelPath(r))) {
    doOpenInApp(r);
    return;
  }
  openViewer(r);
}
export { closeMenu };
