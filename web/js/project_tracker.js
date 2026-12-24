// SPDX-License-Identifier: AGPL-3.0-or-later
// One-page Project Tracking & Visualization (#/project/:id) + Configurable Project Dialog.
// Uses pure vanilla SVG + CSS theme tokens (zero raw colour literals, zero bundler/CDN).
import { S, h, mount, clear, icon, get, post, put, patch, del, dialog, toast, fail, can, fmtDate, stateChip, userChip } from './core.js';
import { preflightDialog, showReceipt } from './preflight.js';
import { formalSheet, auditCell, fmtIsoDateTime } from './sheet.js';

const SVG_NS = 'http://www.w3.org/2000/svg';
function s(tag, attrs = {}, children = []) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== null && v !== undefined) el.setAttribute(k, String(v));
  }
  for (const c of (Array.isArray(children) ? children : [children])) {
    if (c === null || c === undefined) continue;
    el.appendChild(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  }
  return el;
}

function trunc(text, max) {
  const str = String(text || '');
  return str.length > max ? `${str.slice(0, max - 1)}…` : str;
}

function healthClass(st) {
  if (st === 'blocked' || st === 'failed') return 'pt-st-blocked';
  if (st === 'warn' || st === 'in_review') return 'pt-st-warn';
  if (st === 'ok' || st === 'completed' || st === 'released') return 'pt-st-ok';
  return 'pt-st-idle';
}

// ------------------------------------------------ configurable project modal
export async function openProjectConfigDialog(existing, onSaved) {
  let users = [];
  let folders = [];
  let presets = {};
  let categories = ['Competition', 'Research', 'Internal R&D', 'Subsystem Build'];
  try {
    const [ur, fr, pr] = await Promise.all([
      get('/api/users'),
      get('/api/folders'),
      get('/api/projects/presets'),
    ]);
    users = ur.users || [];
    folders = fr.folders || [];
    presets = pr.presets || {};
    categories = pr.categories || categories;
  } catch (e) { /* keep empty defaults */ }

  let existingStages = [];
  if (existing?.id) {
    try {
      existingStages = (await get(`/api/projects/${existing.id}/stages`)).stages || [];
    } catch (e) { /* ignore */ }
  }

  const fCode = h('input', { class: 'input mono', value: existing?.code || '', placeholder: 'e.g. PRJ-2027-001' });
  const fName = h('input', { class: 'input', value: existing?.name || '', placeholder: 'Project title' });
  const catListId = 'pt-cat-list';
  const fCat = h('input', { class: 'input', value: existing?.category || 'Internal R&D', list: catListId });
  const catList = h('datalist', { id: catListId }, categories.map(c => h('option', { value: c })));
  const fTeam = h('input', { class: 'input', value: existing?.team_name || '', placeholder: 'e.g. Team Alpha' });
  const fLead = h('select', { class: 'input' },
    h('option', { value: '' }, 'Unassigned'),
    users.map(u => h('option', { value: String(u.id), selected: String(existing?.lead_user_id || '') === String(u.id) }, u.full_name)));
  const fStart = h('input', { class: 'input', type: 'date', value: existing?.start_date || '' });
  const fDue = h('input', { class: 'input', type: 'date', value: existing?.due_date || '' });
  const fDesc = h('textarea', { class: 'input', rows: 2 }, existing?.description || '');
  fDesc.value = existing?.description || '';

  // Dynamic Custom Properties
  let props = Object.entries(existing?.properties || {}).map(([k, v]) => ({ k, v: String(v) }));
  const propsBox = h('div', { class: 'col', style: { gap: '6px' } });
  const drawProps = () => {
    clear(propsBox);
    props.forEach((row, i) => {
      const kEl = h('input', { class: 'input sm', placeholder: 'Property name', value: row.k, oninput: () => { row.k = kEl.value; } });
      const vEl = h('input', { class: 'input sm', placeholder: 'Value', value: row.v, oninput: () => { row.v = vEl.value; } });
      propsBox.appendChild(h('div', { class: 'pt-kv-row' }, kEl, vEl,
        h('button', { class: 'btn sm ghost icon', type: 'button', title: 'Remove property', onclick: () => { props.splice(i, 1); drawProps(); } }, icon('x', 14))));
    });
    propsBox.appendChild(h('div', null, h('button', { class: 'btn sm', type: 'button', onclick: () => { props.push({ k: '', v: '' }); drawProps(); } }, icon('plus', 14), 'Add property')));
  };
  drawProps();

  // Dynamic Project Subsystems
  let subs = (existing?.subsystems || []).map(x => ({
    name: x.name || '',
    lead_user_id: x.lead_user_id || '',
    folder_id: x.folder_id || '',
    member_ids: Array.isArray(x.member_ids) ? [...x.member_ids] : [],
  }));
  const subsBox = h('div', { class: 'col', style: { gap: '6px' } });
  const drawSubs = () => {
    clear(subsBox);
    subs.forEach((row, i) => {
      const nEl = h('input', { class: 'input sm', placeholder: 'Subsystem name', value: row.name, oninput: () => { row.name = nEl.value; } });
      const lEl = h('select', { class: 'input sm', onchange: () => { row.lead_user_id = lEl.value ? Number(lEl.value) : null; } },
        h('option', { value: '' }, 'Lead (optional)'),
        users.map(u => h('option', { value: String(u.id), selected: String(row.lead_user_id || '') === String(u.id) }, u.full_name)));
      const fdEl = h('select', { class: 'input sm', onchange: () => { row.folder_id = fdEl.value ? Number(fdEl.value) : null; } },
        h('option', { value: '' }, 'Explorer folder (optional)'),
        folders.filter(fd => fd.parent_id !== null).map(fd => h('option', { value: String(fd.id), selected: String(row.folder_id || '') === String(fd.id) }, fd.name)));
      subsBox.appendChild(h('div', { class: 'pt-sub-row' }, nEl, lEl, fdEl,
        h('button', { class: 'btn sm ghost icon', type: 'button', title: 'Remove subsystem', onclick: () => { subs.splice(i, 1); drawSubs(); } }, icon('x', 14))));
    });
    subsBox.appendChild(h('div', null, h('button', { class: 'btn sm', type: 'button', onclick: () => { subs.push({ name: '', lead_user_id: null, folder_id: null, member_ids: [] }); drawSubs(); } }, icon('plus', 14), 'Add subsystem')));
  };
  drawSubs();

  // Dynamic Custom Stage Pipeline with Starter Presets
  let stages = existingStages.map(st => ({
    id: st.id || null,
    name: st.name || '',
    target_date: st.target_date || '',
    status: st.status || 'upcoming',
    checklistText: (st.checklist || []).map(c => c.text).join('\n'),
  }));
  const stagesBox = h('div', { class: 'col', style: { gap: '8px' } });
  const drawStages = () => {
    clear(stagesBox);
    stages.forEach((st, i) => {
      const nEl = h('input', { class: 'input sm', placeholder: 'Stage name', value: st.name, oninput: () => { st.name = nEl.value; } });
      const dEl = h('input', { class: 'input sm', type: 'date', value: st.target_date || '', oninput: () => { st.target_date = dEl.value; } });
      const sEl = h('select', { class: 'input sm', onchange: () => { st.status = sEl.value; } },
        [['upcoming', 'Upcoming'], ['active', 'Active'], ['completed', 'Completed'], ['blocked', 'Blocked']].map(([v, l]) =>
          h('option', { value: v, selected: st.status === v }, l)));
      const clEl = h('textarea', {
        class: 'input sm', rows: 2,
        placeholder: 'Gate checklist items (one per line)',
        oninput: () => { st.checklistText = clEl.value; },
      });
      clEl.value = st.checklistText || '';
      stagesBox.appendChild(h('div', { class: 'pt-stage-edit' },
        h('div', { class: 'pt-stage-edit-head' },
          h('span', { class: 'mono small' }, `#${i + 1}`),
          nEl, dEl, sEl,
          h('button', { class: 'btn sm ghost icon', type: 'button', title: 'Move up', disabled: i === 0, onclick: () => { [stages[i - 1], stages[i]] = [stages[i], stages[i - 1]]; drawStages(); } }, icon('up', 14)),
          h('button', { class: 'btn sm ghost icon', type: 'button', title: 'Move down', disabled: i === stages.length - 1, onclick: () => { [stages[i + 1], stages[i]] = [stages[i], stages[i + 1]]; drawStages(); } }, icon('chevD', 14)),
          h('button', { class: 'btn sm ghost icon', type: 'button', title: 'Remove stage', onclick: () => { stages.splice(i, 1); drawStages(); } }, icon('x', 14))),
        clEl));
    });
    stagesBox.appendChild(h('div', null, h('button', {
      class: 'btn sm', type: 'button',
      onclick: () => { stages.push({ id: null, name: '', target_date: '', status: 'upcoming', checklistText: '' }); drawStages(); },
    }, icon('plus', 14), 'Add stage')));
  };
  drawStages();

  const presetSel = h('select', { class: 'input sm', style: { maxWidth: '240px' } },
    h('option', { value: '' }, 'Apply starter preset…'),
    Object.entries(presets).map(([k, p]) => h('option', { value: k }, p.label)));
  presetSel.addEventListener('change', () => {
    const chosen = presets[presetSel.value];
    if (!chosen) return;
    stages = (chosen.stages || []).map(st => ({
      id: null,
      name: st.name || '',
      target_date: '',
      status: st.status || 'upcoming',
      checklistText: (st.checklist || []).join('\n'),
    }));
    if ((chosen.subsystems || []).length) {
      subs = chosen.subsystems.map(x => ({ name: x.name, lead_user_id: null, folder_id: null, member_ids: [] }));
      drawSubs();
    }
    drawStages();
    presetSel.value = '';
  });

  dialog({
    title: existing ? `Configure ${existing.code}` : 'New Project',
    wide: true,
    body: h('div', { class: 'col', style: { gap: '14px' } },
      h('div', { class: 'form-grid' },
        h('div', { class: 'field' }, h('label', null, 'Project code'), fCode),
        h('div', { class: 'field' }, h('label', null, 'Name'), fName),
        h('div', { class: 'field' }, h('label', null, 'Category'), fCat, catList),
        h('div', { class: 'field' }, h('label', null, 'Team label'), fTeam),
        h('div', { class: 'field' }, h('label', null, 'Project lead'), fLead),
        h('div', { class: 'field' }, h('label', null, 'Start date'), fStart),
        h('div', { class: 'field' }, h('label', null, 'Target date'), fDue),
        h('div', { class: 'field', style: { gridColumn: '1 / -1' } }, h('label', null, 'Description'), fDesc)),
      h('div', { class: 'pt-cfg-sec' },
        h('div', { class: 'pt-cfg-h' }, 'Custom Properties'),
        propsBox),
      h('div', { class: 'pt-cfg-sec' },
        h('div', { class: 'pt-cfg-h' }, 'Project Subsystems (Optional Folder Links)'),
        subsBox),
      h('div', { class: 'pt-cfg-sec' },
        h('div', { class: 'row', style: { alignItems: 'center', justifyContent: 'space-between', marginBottom: '6px' } },
          h('span', { class: 'pt-cfg-h', style: { margin: 0 } }, 'Custom Stage Pipeline'),
          presetSel),
        stagesBox)),
    actions: [{ label: 'Cancel' }, {
      label: existing ? 'Save structure' : 'Create project',
      primary: true,
      onClick: async () => {
        const properties = {};
        for (const row of props) {
          if (row.k.trim()) properties[row.k.trim()] = row.v.trim();
        }
        const subsystems = subs.filter(x => x.name.trim()).map(x => ({
          name: x.name.trim(),
          lead_user_id: x.lead_user_id || null,
          folder_id: x.folder_id || null,
          member_ids: x.member_ids || [],
        }));
        const stagesPayload = stages.filter(st => st.name.trim()).map(st => ({
          ...(st.id ? { id: st.id } : {}),
          name: st.name.trim(),
          target_date: st.target_date || null,
          status: st.status || 'upcoming',
          checklist: (st.checklistText || '').split('\n').map(line => line.trim()).filter(Boolean).map(text => ({ text })),
        }));
        const payload = {
          code: fCode.value.trim(),
          name: fName.value.trim(),
          category: fCat.value.trim() || 'Internal R&D',
          team_name: fTeam.value.trim(),
          lead_user_id: fLead.value ? Number(fLead.value) : null,
          start_date: fStart.value || null,
          due_date: fDue.value || null,
          description: fDesc.value.trim(),
          properties,
          subsystems,
          stages: stagesPayload,
        };
        const r = existing ? await patch(`/api/projects/${existing.id}`, payload) : await post('/api/projects', payload);
        toast(existing ? 'Project structure saved' : `Project ${r.project.code} created`, 'ok');
        window.dispatchEvent(new Event('kosha:changed'));
        if (onSaved) onSaved(r.project);
      },
    }],
  });
}

// --------------------------------------------------- orthogonal WBS SVG view
function buildWbsSvg(ov, expandedSubs, onSelectNode) {
  const subs = ov.subsystems || [];
  const p = ov.project;

  const rootW = 210; const rootH = 82;
  const subW = 236; const subH = 98;
  const itemW = 200; const itemH = 42;
  const gapX = 56;
  const subGapY = 22;
  const itemGapY = 8;

  // Measure vertical footprint per subsystem
  const subBlocks = subs.map(sub => {
    const isExp = expandedSubs.has(sub.name);
    const items = sub.top_items || [];
    const shown = isExp ? items : items.slice(0, 3);
    const hasMore = !isExp && items.length > 3;
    const itemSlots = shown.length + (hasMore ? 1 : 0);
    const itemsTotalH = itemSlots > 0 ? itemSlots * itemH + (itemSlots - 1) * itemGapY : 0;
    const hBlock = Math.max(subH, itemsTotalH);
    return { sub, shown, hasMore, moreCount: items.length - 3, hBlock };
  });

  const padX = 24;
  const padY = 24;
  const totalH = subBlocks.length
    ? padY * 2 + subBlocks.reduce((acc, b) => acc + b.hBlock, 0) + (subBlocks.length - 1) * subGapY
    : padY * 2 + rootH + 20;
  const hasAnyItems = subBlocks.some(b => b.shown.length > 0);
  const totalW = padX * 2 + rootW + (subs.length ? gapX + subW : 0) + (hasAnyItems ? gapX + itemW : 0);

  const svg = s('svg', {
    class: 'pt-svg',
    viewBox: `0 0 ${totalW} ${totalH}`,
    width: totalW,
    height: totalH,
    role: 'img',
    'aria-label': `Architecture tree for ${p.code}`,
  });

  // Root node (Level 0)
  const rootX = padX;
  const rootY = Math.round((totalH - rootH) / 2);
  const rootG = s('g', { class: 'pt-node-g pt-node-root', transform: `translate(${rootX},${rootY})` }, [
    s('rect', { class: 'pt-node', width: rootW, height: rootH }),
    s('rect', { class: 'pt-node-accent', width: 4, height: rootH }),
    s('text', { class: 'pt-t-mono', x: 14, y: 22 }, trunc(p.code, 22)),
    s('text', { class: 'pt-t-title', x: 14, y: 40 }, trunc(p.name || 'Project', 24)),
    s('text', { class: 'pt-t-muted', x: 14, y: 57 }, trunc(`${p.stage_gate || 'Active'} · ${ov.completion_pct}% complete`, 28)),
    s('rect', { class: 'pt-bar-track', x: 14, y: 66, width: rootW - 28, height: 6 }),
    s('rect', { class: 'pt-bar-fill', x: 14, y: 66, width: Math.round(((rootW - 28) * ov.completion_pct) / 100), height: 6 }),
  ]);
  rootG.addEventListener('click', () => onSelectNode({ kind: 'root', data: p }));
  svg.appendChild(rootG);

  // Level 1 & Level 2
  let cursorY = padY;
  const rootOutX = rootX + rootW;
  const rootMidY = rootY + rootH / 2;

  for (const blk of subBlocks) {
    const { sub, shown, hasMore, moreCount, hBlock } = blk;
    const sx = padX + rootW + gapX;
    const sy = cursorY + Math.round((hBlock - subH) / 2);
    const midX = rootOutX + Math.round(gapX / 2);
    const sMidY = sy + subH / 2;

    // Orthogonal edge Root -> Subsystem
    svg.appendChild(s('path', {
      class: 'pt-edge',
      d: `M ${rootOutX} ${rootMidY} H ${midX} V ${sMidY} H ${sx}`,
    }));

    const pct = sub.deliverables_total > 0 ? Math.round((100 * sub.deliverables_done) / sub.deliverables_total) : 0;
    const alerts = [
      sub.blocker_pins ? `${sub.blocker_pins} pin` : '',
      sub.active_deviations ? `${sub.active_deviations} dev` : '',
      sub.overdue_count ? `${sub.overdue_count} late` : '',
    ].filter(Boolean).join(' · ');
    const stCls = healthClass(sub.health);

    const sg = s('g', { class: `pt-node-g ${stCls}`, transform: `translate(${sx},${sy})` }, [
      s('rect', { class: 'pt-node', width: subW, height: subH }),
      s('rect', { class: `pt-node-bar ${stCls}`, width: 4, height: subH }),
      s('text', { class: 'pt-t-title', x: 14, y: 21 }, trunc(sub.name, 26)),
      s('text', { class: 'pt-t-muted', x: 14, y: 37 }, trunc(`${sub.lead_name || 'No lead'} · ${sub.member_count} member(s)`, 30)),
      s('text', { class: 'pt-t-small', x: 14, y: 54 }, `Deliv ${sub.deliverables_done}/${sub.deliverables_total} · Rel ${sub.cad_states.released} / Proto ${sub.cad_states.prototyping} / WIP ${sub.cad_states.in_work}`),
      s('rect', { class: 'pt-bar-track', x: 14, y: 64, width: subW - 28, height: 6 }),
      s('rect', { class: `pt-bar-fill ${stCls}`, x: 14, y: 64, width: Math.round(((subW - 28) * pct) / 100), height: 6 }),
      alerts ? s('text', { class: `pt-t-alert ${stCls}`, x: 14, y: 86 }, trunc(alerts, 32)) : s('text', { class: 'pt-t-muted', x: 14, y: 86 }, sub.folder_path ? trunc(sub.folder_path, 32) : 'No linked folder'),
    ]);
    sg.addEventListener('click', () => onSelectNode({ kind: 'subsystem', data: sub }));
    svg.appendChild(sg);

    // Level 2 items
    if (shown.length > 0 || hasMore) {
      const ix = sx + subW + gapX;
      const mid2X = sx + subW + Math.round(gapX / 2);
      const count = shown.length + (hasMore ? 1 : 0);
      const itemsH = count * itemH + (count - 1) * itemGapY;
      let iy = cursorY + Math.round((hBlock - itemsH) / 2);

      shown.forEach(it => {
        const iMidY = iy + itemH / 2;
        svg.appendChild(s('path', {
          class: 'pt-edge pt-edge-thin',
          d: `M ${sx + subW} ${sMidY} H ${mid2X} V ${iMidY} H ${ix}`,
        }));
        const ig = s('g', { class: `pt-node-g ${healthClass(it.state)}`, transform: `translate(${ix},${iy})` }, [
          s('rect', { class: 'pt-node pt-node-sm', width: itemW, height: itemH }),
          s('rect', { class: `pt-node-bar ${healthClass(it.state)}`, width: 3, height: itemH }),
          s('text', { class: 'pt-t-small', x: 10, y: 17 }, trunc(it.label, 30)),
          s('text', { class: 'pt-t-tiny', x: 10, y: 31 }, trunc(`${it.kind === 'file' ? 'CAD/Doc' : 'Deliverable'} · ${it.meta}`, 34)),
        ]);
        ig.addEventListener('click', () => onSelectNode({ kind: 'item', data: it, subsystem: sub }));
        svg.appendChild(ig);
        iy += itemH + itemGapY;
      });

      if (hasMore) {
        const iMidY = iy + itemH / 2;
        svg.appendChild(s('path', {
          class: 'pt-edge pt-edge-thin',
          d: `M ${sx + subW} ${sMidY} H ${mid2X} V ${iMidY} H ${ix}`,
        }));
        const mg = s('g', { class: 'pt-node-g pt-node-more', transform: `translate(${ix},${iy})` }, [
          s('rect', { class: 'pt-node pt-node-sm', width: itemW, height: itemH }),
          s('text', { class: 'pt-t-small', x: itemW / 2, y: 25, 'text-anchor': 'middle' }, `+${moreCount} more items`),
        ]);
        mg.addEventListener('click', () => onSelectNode({ kind: 'expand', name: sub.name }));
        svg.appendChild(mg);
      }
    }

    cursorY += hBlock + subGapY;
  }

  return svg;
}

async function openDeleteProjectDialog(p) {
  let check;
  try {
    check = await get(`/api/projects/${p.id}/delete-check`);
  } catch (e) { fail(e); return; }

  const cnt = check.counts || {};
  if (check.tier === 'blocked') {
    dialog({
      title: `Cannot delete ${p.code}`,
      body: h('div', { class: 'col', style: { gap: '8px' } },
        h('div', { class: 'banner err' }, icon('warn', 16), h('span', null, 'This project is protected and cannot be deleted or scrapped:')),
        h('ul', { class: 'small', style: { margin: 0, paddingLeft: '18px' } },
          (check.blockers || []).map(b => h('li', null, b))),
        h('p', { class: 'small muted', style: { margin: 0 } }, 'Resolve active check-outs first. Projects containing Released files or BOMs must stay for traceability (use Obsolete / Close instead).')),
      actions: [{ label: 'Close', primary: true }],
    });
    return;
  }

  if (check.tier === 'empty') {
    dialog({
      title: `Delete empty project ${p.code}?`,
      body: h('p', { style: { margin: 0 } },
        `Project ${p.code} has no files, BOMs, parts, deliverables, test logs, or inputs. Deleting it moves it to the Recycle Bin and immediately frees code ${p.code} for reuse.`),
      actions: [{ label: 'Cancel' }, {
        label: 'Delete project',
        danger: true,
        onClick: async () => {
          await del(`/api/projects/${p.id}`);
          toast(`Deleted empty project ${p.code} (recoverable in Recycle Bin).`, 'ok');
          window.dispatchEvent(new Event('kosha:changed'));
          location.hash = '#/projects';
        },
      }],
    });
    return;
  }

  await preflightDialog({
    title: `Scrap unreleased project ${p.code}`,
    tier: 'high',
    keyword: p.code,
    danger: true,
    confirmLabel: 'Move to Recycle Bin',
    rationaleLabel: 'Reason (recorded in audit log)',
    rationalePlaceholder: 'Why is this unreleased project being scrapped?',
    consequences: [
      `Moves ${cnt.files || 0} unreleased file(s) safely into the Recycle Bin (recoverable in 1 click)`,
      `Contains ${cnt.boms || 0} draft BOM(s), ${cnt.deliverables || 0} deliverable(s), ${cnt.test_campaigns || 0} test log(s), ${cnt.inputs || 0} input link(s)`,
      `Frees project code ${p.code} for reuse and notifies contributors`,
    ],
    onConfirm: async ({ keyword, rationale }) => {
      const res = await post(`/api/projects/${p.id}/scrap`, {
        confirm_code: keyword,
        reason: rationale,
      });
      showReceipt(`Scrapped ${p.code} (${res.files_to_bin} file(s) moved to Recycle Bin)`, res?.audit_receipt);
      window.dispatchEvent(new Event('kosha:changed'));
      location.hash = '#/projects';
    },
  });
}

// ------------------------------------------------ main one-page tracker view
export async function renderProjectTracker(container, [id], params, { setTitle }) {
  let viewMode = 'tree'; // 'tree' | 'matrix'
  let zoom = 1;
  let selectedStageId = null;
  let drawerNode = null;
  const expandedSubs = new Set();

  const load = async () => {
    const ov = await get(`/api/projects/${id}/overview`);
    const p = ov.project;
    setTitle(p.code);
    const eng = can('engineer');
    const lead = can('approver');
    const stages = ov.stages || [];
    if (selectedStageId && !stages.some(st => st.id === selectedStageId)) selectedStageId = null;
    if (!selectedStageId && stages.length) {
      const act = stages.find(st => st.status === 'active') || stages[0];
      selectedStageId = act.id;
    }
    const selStage = stages.find(st => st.id === selectedStageId) || null;
    const isClosed = ['closed', 'completed', 'archived'].includes(p.status);

    // Header
    const head = h('div', { class: 'pt-head' },
      h('div', { class: 'pt-head-left' },
        h('div', { class: 'small muted' }, h('a', { href: '#/projects' }, 'Projects'), ' › ', p.code),
        h('div', { class: 'row wrap', style: { gap: '8px', alignItems: 'center' } },
          h('h1', { class: 'pt-title' }, h('span', { class: 'mono' }, p.code), ' ', p.name || 'Untitled Project'),
          h('span', { class: 'chip' }, p.category || 'Internal R&D'),
          p.team_name ? h('span', { class: 'chip' }, p.team_name) : null,
          h('span', { class: `chip st-${p.status === 'open' ? 'open' : 'done'}` }, p.status_label),
          h('span', { class: 'pt-pct mono' }, `${ov.completion_pct}%`)),
        p.description ? h('p', { class: 'small muted', style: { margin: '4px 0 0' } }, p.description) : null),
      h('div', { class: 'row wrap', style: { gap: '6px' } },
        p.folder_id ? h('a', { class: 'btn sm', href: `#/files/${p.folder_id}` }, icon('folder', 14), 'Open Working Folder') : null,
        ov.master_bom_id ? h('a', { class: 'btn sm', href: `#/bom/${ov.master_bom_id}` }, icon('bom', 14), 'Master BOM') : null,
        eng ? h('button', { class: 'btn sm', onclick: () => openProjectConfigDialog(p, () => load()) }, icon('edit', 14), 'Edit Structure') : null,
        eng ? h('button', { class: 'btn sm danger ghost', title: 'Delete empty mistake or scrap unreleased project to Recycle Bin', onclick: () => openDeleteProjectDialog(p) }, icon('trash', 14), 'Scrap / Delete…') : null,
        isClosed ? h('a', {
          class: 'btn sm primary',
          href: `/api/projects/${p.id}/review-pack?access_token=${encodeURIComponent(S.token)}`,
          download: '',
        }, icon('download', 14), 'Export Showcase Pack')
          : (eng ? h('button', {
            class: 'btn sm',
            onclick: async () => {
              try { await post(`/api/projects/${p.id}/archive-export`, {}); toast('Archive export recorded', 'ok'); load(); } catch (e) { fail(e); }
            },
          }, icon('download', 14), 'Export Pack') : null)));

    // Custom Stage Pipeline Stepper
    const ribbon = stages.length ? h('div', { class: 'pt-ribbon', role: 'tablist', 'aria-label': 'Project stages' },
      stages.map((st, i) => {
        const active = st.id === selectedStageId;
        return h('button', {
          type: 'button',
          class: `pt-stage-pill ${healthClass(st.status)} ${active ? 'active' : ''}`,
          onclick: () => { selectedStageId = st.id; load(); },
        },
        h('div', { class: 'pt-stage-top' },
          h('span', { class: 'pt-dot' }),
          h('span', { class: 'pt-stage-name' }, `${i + 1}. ${st.name}`)),
        h('div', { class: 'pt-stage-meta' },
          st.target_date ? st.target_date : st.status,
          st.checks_total ? ` · ${st.checks_done}/${st.checks_total} checks` : ''));
      })) : h('div', { class: 'pt-empty-line' },
      h('span', null, 'No custom stages defined yet.'),
      eng ? h('button', { class: 'btn sm', onclick: () => openProjectConfigDialog(p, () => load()) }, 'Configure stages') : null);

    // Center Visualization (Tree or Matrix) + inline Side Drawer
    const vizHost = h('div', { class: 'pt-viz-body' });
    const drawerHost = h('aside', { class: 'pt-drawer', hidden: !drawerNode });

    const renderDrawer = () => {
      if (!drawerNode) { drawerHost.hidden = true; return; }
      drawerHost.hidden = false;
      clear(drawerHost);
      const closeBtn = h('button', { class: 'btn sm ghost icon', title: 'Close drawer', onclick: () => { drawerNode = null; renderDrawer(); } }, icon('x', 14));
      if (drawerNode.kind === 'subsystem') {
        const sub = drawerNode.data;
        drawerHost.append(
          h('div', { class: 'pt-drawer-h' }, h('strong', null, sub.name), closeBtn),
          h('div', { class: 'pt-drawer-b col', style: { gap: '8px' } },
            h('div', { class: 'small muted' }, `${sub.lead_name || 'No lead'} · ${sub.member_count} member(s)`),
            h('div', { class: 'small' }, `Deliverables: ${sub.deliverables_done}/${sub.deliverables_total} · Released: ${sub.cad_states.released}`),
            sub.folder_id ? h('a', { class: 'btn sm', href: `#/files/${sub.folder_id}` }, icon('folder', 14), 'Open in Explorer') : null,
            h('div', { class: 'pt-cfg-h', style: { marginTop: '6px' } }, `Files (${sub.files.length})`),
            sub.files.length ? h('div', { class: 'col', style: { gap: '4px' } }, sub.files.map(f =>
              h('a', { class: 'pt-drawer-link', href: f.href },
                h('span', { class: 'mono small' }, f.part_number || ''),
                h('span', { class: 'small ellipsis' }, f.filename),
                stateChip(f.state)))) : h('div', { class: 'small muted' }, 'No linked files.')));
      } else if (drawerNode.kind === 'item') {
        const it = drawerNode.data;
        drawerHost.append(
          h('div', { class: 'pt-drawer-h' }, h('strong', null, it.label), closeBtn),
          h('div', { class: 'pt-drawer-b col', style: { gap: '8px' } },
            h('div', { class: 'small muted' }, it.meta),
            stateChip(it.state),
            it.href ? h('a', { class: 'btn sm primary', href: it.href }, 'Open record') : null));
      } else {
        drawerHost.append(
          h('div', { class: 'pt-drawer-h' }, h('strong', null, `${p.code} Overview`), closeBtn),
          h('div', { class: 'pt-drawer-b col', style: { gap: '6px' } },
            h('div', { class: 'small' }, `Completion: ${ov.completion_pct}%`),
            h('div', { class: 'small' }, `Subsystems: ${(ov.subsystems || []).length}`),
            h('div', { class: 'small' }, `Parts: ${(ov.items || []).length} · BOMs: ${(ov.boms || []).length}`),
            p.folder_id ? h('a', { class: 'btn sm', href: `#/files/${p.folder_id}` }, 'Open Explorer folder') : null,
            ov.master_bom_id ? h('a', { class: 'btn sm', href: `#/bom/${ov.master_bom_id}` }, 'Open Master BOM') : null));
      }
    };

    const drawViz = () => {
      clear(vizHost);
      if (viewMode === 'tree') {
        const svg = buildWbsSvg(ov, expandedSubs, sel => {
          if (sel.kind === 'expand') {
            expandedSubs.add(sel.name);
            drawViz();
            return;
          }
          drawerNode = sel;
          renderDrawer();
        });
        const stage = h('div', { class: 'pt-svg-stage' },
          h('div', { class: 'pt-svg-zoom', style: { transform: `scale(${zoom})`, transformOrigin: 'top left' } }, svg));
        vizHost.appendChild(stage);
      } else {
        const m = ov.matrix || { rows: [], columns: [], cells: {} };
        if (!m.rows.length || !m.columns.length) {
          vizHost.appendChild(h('div', { class: 'page-pad small muted' }, 'Add both subsystems and stages (via Edit Structure) to view the Stage × Subsystem Matrix.'));
          return;
        }
        vizHost.appendChild(h('div', { class: 'pt-matrix-wrap' },
          h('table', { class: 'tbl pt-matrix' },
            h('thead', null, h('tr', null,
              h('th', null, 'Subsystem'),
              m.columns.map(col => h('th', { class: 'num' }, col.name)))),
            h('tbody', null, m.rows.map(rname => h('tr', null,
              h('td', null, h('strong', null, rname)),
              m.columns.map(col => {
                const cell = m.cells[`${rname}::${col.id}`] || {};
                const hasD = (cell.deliverables_total || 0) > 0;
                const cls = cell.overdue_count > 0 ? 'pt-cell-blocked' : (hasD && cell.deliverables_done === cell.deliverables_total ? 'pt-cell-ok' : hasD ? 'pt-cell-warn' : '');
                return h('td', { class: `num mono small ${cls}` },
                  hasD ? `${cell.deliverables_done}/${cell.deliverables_total}` : (cell.released_count ? `${cell.released_count} rel` : ''));
              })))))));
      }
      renderDrawer();
    };

    const treeBtn = h('button', { type: 'button', 'aria-pressed': String(viewMode === 'tree'), onclick: () => { viewMode = 'tree'; drawViz(); } }, 'Architecture Tree (WBS)');
    const matrixBtn = h('button', { type: 'button', 'aria-pressed': String(viewMode === 'matrix'), onclick: () => { viewMode = 'matrix'; drawViz(); } }, 'Stage × Subsystem Matrix');
    const zoomControls = h('div', { class: 'row', style: { gap: '4px' } },
      h('button', { class: 'btn sm ghost', onclick: () => { zoom = Math.max(0.5, +(zoom - 0.15).toFixed(2)); drawViz(); } }, '−'),
      h('span', { class: 'mono small', style: { minWidth: '42px', textAlign: 'center' } }, `${Math.round(zoom * 100)}%`),
      h('button', { class: 'btn sm ghost', onclick: () => { zoom = Math.min(1.6, +(zoom + 0.15).toFixed(2)); drawViz(); } }, '+'),
      h('button', { class: 'btn sm ghost', onclick: () => { zoom = 1; drawViz(); } }, 'Reset'));
    const syncVizChrome = () => {
      treeBtn.setAttribute('aria-pressed', String(viewMode === 'tree'));
      matrixBtn.setAttribute('aria-pressed', String(viewMode === 'matrix'));
      zoomControls.hidden = viewMode !== 'tree';
      zoomControls.querySelector('span').textContent = `${Math.round(zoom * 100)}%`;
    };
    const origDrawViz = drawViz;
    const drawVizSynced = () => { syncVizChrome(); origDrawViz(); };
    treeBtn.onclick = () => { viewMode = 'tree'; drawVizSynced(); };
    matrixBtn.onclick = () => { viewMode = 'matrix'; drawVizSynced(); };
    const vizToolbar = h('div', { class: 'pt-viz-bar' },
      h('div', { class: 'seg', role: 'group', 'aria-label': 'Visualization mode' }, treeBtn, matrixBtn),
      h('span', { class: 'spacer' }),
      zoomControls);

    const vizCard = h('section', { class: 'pt-viz-card' }, vizToolbar, h('div', { class: 'pt-viz-split' }, vizHost, drawerHost));
    drawVizSynced();

    // Bottom Panel 1: Stage Gate Formal Engineering Sheet + Properties & Close-Out
    const propEntries = Object.entries(p.properties || {});
    const cl = ov.closeout || { all_ok: false, checks: [] };
    const openStageChecks = selStage ? (selStage.checklist || []).filter(item => !item.done) : [];
    const advanceStageBtn = (lead && selStage && selStage.status !== 'completed' && !isClosed)
      ? h('button', {
        class: 'btn primary sm',
        onclick: () => preflightDialog({
          title: `Advance Stage Gate: ${selStage.name}`,
          tier: 'medium',
          confirmLabel: openStageChecks.length ? 'Advance with Override' : 'Advance Stage',
          checkboxLabel: 'I verify readiness criteria to exit this stage gate',
          rationaleLabel: 'Gate decision rationale',
          rationalePlaceholder: openStageChecks.length ? 'Explain why open checklist items are deferred...' : 'Summarize gate review outcome...',
          overrideOption: openStageChecks.length ? {
            label: `Advance with Logged Exception (${openStageChecks.length} open item${openStageChecks.length === 1 ? '' : 's'})`,
            note: 'Permanently tagged [Override] in the Audit Chain.',
          } : null,
          consequences: [
            `Marks "${selStage.name}" completed and activates the next stage`,
            openStageChecks.length ? `${openStageChecks.length} open checklist item(s) will be logged as an Override exception` : 'All configured gate checklist items are satisfied',
            'Decision is permanently recorded in the Audit Chain',
          ],
          onConfirm: async ({ rationale, override }) => {
            const res = await post(`/api/projects/${p.id}/stages/${selStage.id}/advance`, {
              rationale,
              override_open_checks: Boolean(override),
            });
            showReceipt(`Advanced past ${selStage.name}${res?.override ? ' [Override]' : ''}`, res?.audit_receipt);
            load();
          },
        }),
      }, icon('release', 13), 'Advance Stage')
      : null;

    const propsAndGate = formalSheet({
      typeTag: 'STAGE GATE',
      idText: p.code,
      title: selStage ? selStage.name : 'Properties & Close-Out',
      stateEl: selStage ? stateChip(selStage.status === 'completed' ? 'released' : selStage.status === 'active' ? 'in_review' : 'in_work', selStage.status) : null,
      compact: true,
      accountability: [
        { label: 'Project Lead', value: p.lead_name || 'Unassigned', asUser: Boolean(p.lead_name) },
        { label: 'Target Date', value: h('span', { class: 'mono' }, selStage?.target_date || p.due_date || 'Unset') },
        { label: 'Scope / Team', value: p.team_name || p.category || 'Project' },
        { label: 'Audit Record', value: auditCell(ov.audit_receipt) },
      ],
      rationaleTitle: 'Gate Checklist & Properties',
      rationale: h('div', { class: 'col', style: { gap: '8px' } },
        propEntries.length ? h('div', { class: 'pt-props-grid' }, propEntries.map(([k, v]) =>
          h('div', { class: 'pt-prop' }, h('span', { class: 'small muted' }, k), h('span', { class: 'mono small' }, v)))) : null,
        selStage ? h('div', { class: 'col', style: { gap: '5px' } },
          h('div', { class: 'small muted' }, `${selStage.checks_done}/${selStage.checks_total} gate checks done${selStage.target_date ? ` · target ${selStage.target_date}` : ''}`),
          (selStage.checklist || []).length ? selStage.checklist.map(item => h('label', { class: 'row', style: { gap: '8px', alignItems: 'center' } },
            h('input', {
              type: 'checkbox', checked: Boolean(item.done), disabled: !lead, title: lead ? '' : 'Only Leads / Approvers can toggle gate checks',
              onchange: async () => {
                try { await post(`/api/projects/${p.id}/stages/${selStage.id}/checklist/${encodeURIComponent(item.id)}/toggle`, {}); load(); } catch (e) { fail(e); }
              },
            }),
            h('span', { class: 'small' }, item.text),
            item.checked_by ? h('span', { class: 'small muted' }, `(${item.checked_by})`) : null))
            : h('div', { class: 'small muted' }, 'No checklist items configured for this stage.')) : null,
        h('div', { class: 'pt-cfg-sec', style: { marginTop: '4px' } },
          h('div', { class: 'pt-cfg-h' }, `Close-Out Checklist (${cl.checks.filter(c => c.ok).length}/${cl.checks.length})`),
          cl.checks.map(c => h('div', { class: 'row', style: { gap: '6px' } },
            icon(c.ok ? 'check' : 'warn', 14),
            h('span', { class: 'small' }, c.label),
            h('span', { class: 'small muted' }, c.detail))))),
      footerEl: h('div', { class: 'row', style: { gap: '6px', width: '100%' } },
        advanceStageBtn,
        h('span', { class: 'spacer' }),
        eng && !isClosed ? h('button', {
          class: 'btn sm',
          onclick: async () => {
            try { await patch(`/api/projects/${p.id}`, { status: 'completed' }); toast('Project completed', 'ok'); load(); } catch (e) { fail(e); }
          },
        }, 'Complete / Close Project') : null),
    });

    // Bottom Panel 2: Deliverables & Bottlenecks
    const bn = ov.bottlenecks || { overdue_deliverables: [], stale_checkouts: [], long_lead_alerts: [] };
    const bnCount = bn.overdue_deliverables.length + bn.stale_checkouts.length + bn.long_lead_alerts.length;
    const filteredDelivs = selectedStageId ? (ov.deliverables || []).filter(d => !d.stage_id || d.stage_id === selectedStageId) : (ov.deliverables || []);
    const delivPanel = h('section', { class: 'panel' },
      h('div', { class: 'panel-h' },
        h('h2', null, `Deliverables (${filteredDelivs.length})`),
        bnCount > 0 ? h('span', { class: 'chip st-failed', style: { marginLeft: '8px' } }, `${bnCount} bottleneck(s)`) : null,
        h('span', { class: 'spacer' }),
        eng ? h('button', {
          class: 'btn sm',
          onclick: () => {
            const title = h('input', { class: 'input', placeholder: 'Work package title' });
            const sub = h('input', { class: 'input', placeholder: 'Subsystem' });
            const stSel = h('select', { class: 'input' },
              h('option', { value: '' }, 'Any stage'),
              stages.map(st => h('option', { value: String(st.id), selected: st.id === selectedStageId }, st.name)));
            const due = h('input', { class: 'input', type: 'date' });
            dialog({
              title: `Add deliverable to ${p.code}`,
              body: [
                h('div', { class: 'field' }, h('label', null, 'Title'), title),
                h('div', { class: 'form-grid' },
                  h('div', { class: 'field' }, h('label', null, 'Subsystem'), sub),
                  h('div', { class: 'field' }, h('label', null, 'Stage'), stSel),
                  h('div', { class: 'field' }, h('label', null, 'Due date'), due)),
              ],
              actions: [{ label: 'Cancel' }, {
                label: 'Add', primary: true,
                onClick: async () => {
                  await post(`/api/projects/${p.id}/deliverables`, {
                    title: title.value.trim(),
                    subsystem_name: sub.value.trim(),
                    stage_id: stSel.value ? Number(stSel.value) : null,
                    due_date: due.value || null,
                  });
                  toast('Deliverable added', 'ok'); load();
                },
              }],
            });
          },
        }, icon('plus', 14), 'Add deliverable') : null),
      h('div', { class: 'panel-b col', style: { gap: '8px' } },
        filteredDelivs.length ? h('table', { class: 'tbl' },
          h('thead', null, h('tr', null, ['Title', 'Subsystem', 'Stage', 'Assignee', 'Due', 'Status'].map(x => h('th', null, x)))),
          h('tbody', null, filteredDelivs.map(dv => h('tr', null,
            h('td', null, dv.title),
            h('td', { class: 'small muted' }, dv.subsystem_name || ''),
            h('td', { class: 'small muted' }, dv.stage_name || ''),
            h('td', { class: 'small' }, dv.assignee_name ? userChip(dv.assignee_name) : ''),
            h('td', { class: 'mono small nowrap' }, dv.due_date || ''),
            h('td', null, eng ? h('select', {
              class: 'input sm',
              onchange: async e => { try { await patch(`/api/projects/${p.id}/deliverables/${dv.id}`, { status: e.target.value }); load(); } catch (err) { fail(err); } },
            }, [['todo', 'To do'], ['in_progress', 'In progress'], ['review', 'Review'], ['done', 'Done']].map(([v, l]) =>
              h('option', { value: v, selected: dv.status === v }, l))) : dv.status)))))
          : h('div', { class: 'small muted' }, 'No deliverables for this stage yet.')));

    // Bottom Panel 3: Test / Experiment / Flight Log
    const tests = ov.test_campaigns || [];
    const testsPanel = h('section', { class: 'panel' },
      h('div', { class: 'panel-h' }, h('h2', null, `Test / Experiment / Flight Log (${tests.length})`), h('span', { class: 'spacer' }),
        eng ? h('button', {
          class: 'btn sm',
          onclick: () => {
            const title = h('input', { class: 'input', placeholder: 'Test title' });
            const ctype = h('input', { class: 'input', value: 'Test' });
            const stSel = h('select', { class: 'input' },
              h('option', { value: '' }, 'No stage'),
              stages.map(st => h('option', { value: String(st.id), selected: st.id === selectedStageId }, st.name)));
            const bomSel = h('select', { class: 'input' },
              h('option', { value: '' }, 'No BOM snapshot'),
              (ov.boms || []).map(b => h('option', { value: String(b.id) }, `${b.part_number} Rev ${b.revision}`)));
            const outSel = h('select', { class: 'input' }, ['Pass', 'Anomaly', 'Failure'].map(o => h('option', { value: o }, o)));
            const dt = h('input', { class: 'input', type: 'date' });
            const sum = h('textarea', { class: 'input', rows: 2, placeholder: 'Telemetry summary & observations' });
            dialog({
              title: `Log test campaign for ${p.code}`,
              body: [
                h('div', { class: 'field' }, h('label', null, 'Title'), title),
                h('div', { class: 'form-grid' },
                  h('div', { class: 'field' }, h('label', null, 'Type'), ctype),
                  h('div', { class: 'field' }, h('label', null, 'Stage'), stSel),
                  h('div', { class: 'field' }, h('label', null, 'Linked BOM'), bomSel),
                  h('div', { class: 'field' }, h('label', null, 'Outcome'), outSel),
                  h('div', { class: 'field' }, h('label', null, 'Date'), dt)),
                h('div', { class: 'field' }, h('label', null, 'Summary'), sum),
              ],
              actions: [{ label: 'Cancel' }, {
                label: 'Log test', primary: true,
                onClick: async () => {
                  await post(`/api/projects/${p.id}/tests`, {
                    title: title.value.trim(),
                    campaign_type: ctype.value.trim(),
                    stage_id: stSel.value ? Number(stSel.value) : null,
                    bom_id: bomSel.value ? Number(bomSel.value) : null,
                    outcome: outSel.value,
                    conducted_at: dt.value || null,
                    summary: sum.value.trim(),
                  });
                  toast('Test campaign logged', 'ok'); load();
                },
              }],
            });
          },
        }, icon('plus', 14), 'Log test') : null),
      h('div', { class: 'panel-b' },
        tests.length ? h('table', { class: 'tbl' },
          h('thead', null, h('tr', null, ['Date', 'Title', 'Stage', 'Outcome', 'Summary'].map(x => h('th', null, x)))),
          h('tbody', null, tests.map(t => h('tr', null,
            h('td', { class: 'mono small' }, t.conducted_at ? fmtDate(t.conducted_at, false) : ''),
            h('td', null, h('strong', null, t.title)),
            h('td', { class: 'small muted' }, t.stage_name || ''),
            h('td', null, h('span', { class: `chip st-${t.outcome === 'Pass' ? 'released' : t.outcome === 'Failure' ? 'failed' : 'in_review'}` }, t.outcome)),
            h('td', { class: 'small muted' }, t.summary || '')))))
          : h('div', { class: 'small muted' }, 'No test campaigns logged yet.')));

    mount(container, h('div', { class: 'pt-wrap' },
      head,
      ribbon,
      vizCard,
      h('div', { class: 'pt-bottom-grid' }, propsAndGate, delivPanel),
      testsPanel));
  };

  await load();
}
