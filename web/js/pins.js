// SPDX-License-Identifier: AGPL-3.0-or-later
// Interactive spatial review pins for 3D (WebGL STL), 2D (SVG/PDF), and ECAD viewers, plus Explorer Inspector list.
import { h, clear, icon, get, post, patch, del, toast, fail, dialog, can, ago } from './core.js';

const SEV_STYLE = {
  blocker: { bg: '#d93829', fg: '#ffffff', label: 'Blocker' },
  comment: { bg: '#d9822b', fg: '#ffffff', label: 'Comment' },
};

const STATUS_STYLE = {
  open: 'st-review',
  resolved: 'st-in_work',
  verified: 'st-released',
};

export function pinOverlay(stage, tools, det, v, viewType, opts = {}) {
  let disposed = false;
  let placing = false;
  let pins = [];
  let activePinId = opts.initialPinId || null;

  const layer = h('div', {
    style: {
      position: 'absolute', inset: 0, pointerEvents: 'none', overflow: 'hidden', zIndex: 12,
    },
  });
  const cardHost = h('div', {
    style: {
      position: 'absolute', right: '14px', top: '14px', width: '280px', maxHeight: '72%',
      overflow: 'auto', background: 'rgba(20, 26, 34, 0.94)', color: '#e6edf3',
      border: '1px solid #30363d', borderRadius: '8px', padding: '10px', zIndex: 14,
      display: 'none', pointerEvents: 'auto', fontSize: '12px',
    },
  });
  stage.append(layer, cardHost);

  const countChip = h('span', { class: 'chip', style: { marginLeft: '4px' } }, '0');
  const pinBtn = can('engineer') ? h('button', {
    class: 'btn sm',
    title: 'Place a review pin on this view',
    'aria-pressed': 'false',
    onclick: () => {
      placing = !placing;
      pinBtn.setAttribute('aria-pressed', String(placing));
      layer.style.pointerEvents = placing ? 'auto' : 'none';
      layer.style.cursor = placing ? 'crosshair' : '';
      if (placing) toast('Click anywhere on the model/drawing to drop a review pin.', 'info');
    },
  }, icon('info', 14), 'Drop Pin') : null;

  const toggleDrawerBtn = h('button', {
    class: 'btn sm',
    onclick: () => {
      cardHost.style.display = cardHost.style.display === 'none' ? 'block' : 'none';
      renderCard();
    },
  }, 'Pins', countChip);
  tools.append(pinBtn, toggleDrawerBtn);

  function defaultProject(coords) {
    const rect = stage.getBoundingClientRect();
    const nx = Number(coords?.nx ?? coords?.x ?? 0.5);
    const ny = Number(coords?.ny ?? coords?.y ?? 0.5);
    return { x: nx * rect.width, y: ny * rect.height, visible: true };
  }

  function defaultUnproject(clientX, clientY) {
    const rect = stage.getBoundingClientRect();
    return {
      nx: Number(((clientX - rect.left) / Math.max(1, rect.width)).toFixed(4)),
      ny: Number(((clientY - rect.top) / Math.max(1, rect.height)).toFixed(4)),
      page: 1,
    };
  }

  function renderMarkers() {
    if (disposed) return;
    clear(layer);
    const project = opts.project || defaultProject;
    pins.forEach((p, idx) => {
      const pt = project(p.coordinates || {});
      if (!pt || pt.visible === false) return;
      const isDone = p.status !== 'open';
      const st = SEV_STYLE[p.severity] || SEV_STYLE.comment;
      const bg = isDone ? '#2ea043' : st.bg;
      const selected = activePinId === p.id;
      const marker = h('button', {
        type: 'button',
        title: `#${idx + 1} (${p.severity} · ${p.status}): ${p.body}`,
        style: {
          position: 'absolute',
          left: `${pt.x}px`,
          top: `${pt.y}px`,
          transform: 'translate(-50%, -100%)',
          pointerEvents: 'auto',
          width: '24px',
          height: '24px',
          borderRadius: '12px 12px 12px 2px',
          border: selected ? '2px solid #fff' : '1px solid rgba(0,0,0,0.45)',
          background: bg,
          color: '#fff',
          fontSize: '11px',
          fontWeight: 700,
          cursor: 'pointer',
          boxShadow: '0 2px 6px rgba(0,0,0,0.4)',
          padding: 0,
        },
        onclick: ev => {
          ev.stopPropagation();
          activePinId = p.id;
          cardHost.style.display = 'block';
          if (opts.focus) opts.focus(p.coordinates || {});
          renderMarkers();
          renderCard();
        },
      }, String(idx + 1));
      layer.appendChild(marker);
    });
  }

  function renderCard() {
    if (disposed) return;
    clear(cardHost);
    countChip.textContent = String(pins.length);
    const blockers = pins.filter(p => p.severity === 'blocker' && p.status === 'open').length;
    cardHost.appendChild(h('div', { class: 'row', style: { marginBottom: '8px' } },
      h('b', null, `Review Pins (${pins.length})`),
      blockers ? h('span', { class: 'chip st-failed', style: { marginLeft: '6px' } }, `${blockers} blocker`) : null,
      h('span', { class: 'spacer' }),
      h('button', { class: 'btn ghost sm', onclick: () => { cardHost.style.display = 'none'; } }, '×')));
    if (!pins.length) {
      cardHost.appendChild(h('div', { class: 'muted' }, 'No review pins on this version yet.'));
      return;
    }
    pins.forEach((p, idx) => {
      const box = h('div', {
        style: {
          padding: '8px', marginBottom: '6px', borderRadius: '6px',
          background: activePinId === p.id ? '#243040' : '#18212d',
          border: activePinId === p.id ? '1px solid #539bf5' : '1px solid #283548',
        },
      });
      box.append(
        h('div', { class: 'row wrap', style: { gap: '6px', marginBottom: '4px' } },
          h('b', null, `#${idx + 1}`),
          h('span', { class: `chip ${p.severity === 'blocker' ? 'st-failed' : 'st-in_work'}` }, p.severity),
          h('span', { class: `chip ${STATUS_STYLE[p.status] || ''}` }, p.status)),
        h('div', { style: { marginBottom: '4px', lineHeight: 1.4 } }, p.body),
        h('div', { class: 'muted', style: { fontSize: '11px', marginBottom: '6px' } },
          `${p.author_name || 'Engineer'} · ${ago(p.created_at)}`,
          p.assignee_name ? ` · Assigned: ${p.assignee_name}` : '',
          p.due_date ? ` · Due ${p.due_date}` : ''),
        h('div', { class: 'row wrap', style: { gap: '4px' } },
          h('button', {
            class: 'btn sm',
            onclick: () => { activePinId = p.id; if (opts.focus) opts.focus(p.coordinates || {}); renderMarkers(); renderCard(); },
          }, 'Focus'),
          can('engineer') && p.status === 'open' ? h('button', {
            class: 'btn sm',
            onclick: async () => { try { await patch(`/api/pins/${p.id}`, { status: 'resolved' }); await load(); } catch (e) { fail(e); } },
          }, 'Resolve') : null,
          can('engineer') && p.status === 'resolved' ? h('button', {
            class: 'btn sm',
            onclick: async () => { try { await patch(`/api/pins/${p.id}`, { status: 'verified' }); await load(); } catch (e) { fail(e); } },
          }, 'Verify') : null,
          can('engineer') && p.status !== 'open' ? h('button', {
            class: 'btn sm',
            onclick: async () => { try { await patch(`/api/pins/${p.id}`, { status: 'open' }); await load(); } catch (e) { fail(e); } },
          }, 'Reopen') : null));
      cardHost.appendChild(box);
    });
  }

  layer.addEventListener('click', ev => {
    if (!placing) return;
    ev.stopPropagation();
    const unproject = opts.unproject || defaultUnproject;
    const coords = unproject(ev.clientX, ev.clientY);
    placing = false;
    pinBtn?.setAttribute('aria-pressed', 'false');
    layer.style.pointerEvents = 'none';
    layer.style.cursor = '';

    const bodyIn = h('textarea', { class: 'input', rows: 3, placeholder: 'Describe interference, tolerance, routing note…' });
    const sevSel = h('select', { class: 'input' },
      h('option', { value: 'comment' }, 'Comment'),
      h('option', { value: 'blocker' }, 'Blocker (blocks release when enabled)'));
    const dueIn = h('input', { class: 'input', type: 'date' });
    dialog({
      title: `Drop ${viewType.toUpperCase()} Review Pin`,
      body: h('div', { class: 'col', style: { gap: '10px' } },
        h('div', { class: 'field' }, h('label', null, 'Note'), bodyIn),
        h('div', { class: 'form-grid' },
          h('div', { class: 'field' }, h('label', null, 'Severity'), sevSel),
          h('div', { class: 'field' }, h('label', null, 'Due date (optional)'), dueIn))),
      actions: [
        { label: 'Cancel' },
        {
          label: 'Create Pin',
          primary: true,
          onClick: async () => {
            if (!bodyIn.value.trim()) { toast('Write a note for the pin.', 'err'); return false; }
            try {
              const r = await post(`/api/documents/${det.id}/pins`, {
                file_version_id: v.id,
                view_type: viewType,
                coordinates: coords,
                body: bodyIn.value.trim(),
                severity: sevSel.value,
                due_date: dueIn.value,
              });
              activePinId = r.pin.id;
              cardHost.style.display = 'block';
              await load();
              toast('Review pin added', 'ok');
            } catch (e) { fail(e); return false; }
          },
        },
      ],
    });
  });

  async function load() {
    if (disposed) return;
    try {
      const qs = v?.id ? `?file_version_id=${v.id}` : '';
      const r = await get(`/api/documents/${det.id}/pins${qs}`);
      if (disposed) return;
      pins = r.pins || [];
      countChip.textContent = String(pins.length);
      renderMarkers();
      if (cardHost.style.display !== 'none') renderCard();
    } catch { /* ignore */ }
  }

  load();
  return {
    refresh: renderMarkers,
    dispose: () => {
      disposed = true;
      layer.remove();
      cardHost.remove();
    },
  };
}

export function pinsInspectorPanel(doc, { onJump } = {}) {
  const wrap = h('div', { class: 'col', style: { gap: '8px' } }, h('p', { class: 'small muted' }, 'Loading review pins…'));
  const reload = async () => {
    try {
      const r = await get(`/api/documents/${doc.id}/pins`);
      const list = r.pins || [];
      clear(wrap);
      wrap.appendChild(h('div', { class: 'row wrap', style: { gap: '8px' } },
        h('b', null, `Spatial Review Pins (${list.length})`),
        r.open_blockers ? h('span', { class: 'chip st-failed' }, `${r.open_blockers} open blocker`) : null,
        h('span', { class: 'spacer' }),
        onJump ? h('button', { class: 'btn sm', onclick: () => onJump(null) }, icon('cube', 14), 'Open viewer to pin') : null));
      if (!list.length) {
        wrap.appendChild(h('p', { class: 'small muted' }, 'No spatial pins on this file yet. Open the 3D, 2D, or ECAD viewer and click "Drop Pin".'));
        return;
      }
      for (const [idx, p] of list.entries()) {
        wrap.appendChild(h('div', { class: 'panel', style: { padding: '8px' } },
          h('div', { class: 'row wrap', style: { gap: '6px', marginBottom: '4px' } },
            h('b', null, `#${idx + 1}`),
            h('span', { class: 'chip' }, p.view_type.toUpperCase()),
            h('span', { class: `chip ${p.severity === 'blocker' ? 'st-failed' : 'st-in_work'}` }, p.severity),
            h('span', { class: `chip ${STATUS_STYLE[p.status] || ''}` }, p.status),
            h('span', { class: 'small muted' }, `v${p.version}`)),
          h('div', { class: 'small', style: { marginBottom: '4px' } }, p.body),
          h('div', { class: 'row wrap', style: { gap: '6px' } },
            h('span', { class: 'small muted', style: { flex: 1 } }, `${p.author_name || 'Engineer'} · ${ago(p.created_at)}`),
            onJump ? h('button', { class: 'btn sm', onclick: () => onJump(p) }, 'Focus') : null,
            can('engineer') && p.status === 'open' ? h('button', { class: 'btn sm', onclick: async () => { await patch(`/api/pins/${p.id}`, { status: 'resolved' }); await reload(); } }, 'Resolve') : null,
            can('engineer') && p.status === 'resolved' ? h('button', { class: 'btn sm', onclick: async () => { await patch(`/api/pins/${p.id}`, { status: 'verified' }); await reload(); } }, 'Verify') : null,
            can('engineer') && p.status === 'open' ? h('button', { class: 'btn ghost sm', onclick: async () => { await del(`/api/pins/${p.id}`); await reload(); } }, icon('trash', 14)) : null)));
      }
    } catch (e) {
      clear(wrap);
      wrap.appendChild(h('div', { class: 'small sev-error' }, e.message || 'Could not load pins.'));
    }
  };
  reload();
  return wrap;
}
