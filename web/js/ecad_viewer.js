// SPDX-License-Identifier: AGPL-3.0-or-later
// Self-contained Canvas ECAD viewer (KiCad schematics, KiCad PCBs, Gerber ZIPs)
// with layer toggles, zoom/pan, component search, and RefDes cross-probing.
import { h, clear, icon, fileUrl } from './core.js';
import { pinOverlay } from './pins.js';

function ecadToken(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

const LAYER_TOKEN = {
  'F.Cu': '--ecad-cu-f',
  'B.Cu': '--ecad-cu-b',
  'F.SilkS': '--ecad-silk-f',
  'B.SilkS': '--ecad-silk-b',
  'Edge.Cuts': '--ecad-edge',
  'F.Mask': '--ecad-mask-f',
  'B.Mask': '--ecad-mask-b',
  'Drills': '--ecad-drill',
  'Wires': '--ecad-wire',
  'Symbols': '--ecad-sym',
  'Sheets': '--ecad-sheet',
};

function layerColor(name) {
  if (LAYER_TOKEN[name]) return ecadToken(LAYER_TOKEN[name]);
  if (/^In\d+\.Cu$/i.test(name)) return ecadToken('--ecad-cu-in');
  if (name.startsWith('F.')) return ecadToken('--ecad-cu-f');
  if (name.startsWith('B.')) return ecadToken('--ecad-cu-b');
  return ecadToken('--ecad-muted');
}

export function ecadViewer(stage, tools, det, v, opts = {}) {
  let disposed = false;
  let data = null;
  let selectedRef = '';
  let pinMgr = null;
  const visible = new Set();
  const view = { scale: 1, tx: 0, ty: 0, dragging: false, sx: 0, sy: 0, moved: false };

  const wrap = h('div', { class: 'ecad-wrap' });
  const canvasBox = h('div', { class: 'ecad-canvas-box' });
  const canvas = h('canvas', { class: 'ecad-canvas' });
  const hud = h('div', { class: 'small ecad-hud' }, 'Loading ECAD view…');
  canvasBox.append(canvas, hud);

  const side = h('aside', { class: 'ecad-side' });
  wrap.append(canvasBox, side);
  stage.appendChild(wrap);

  let bc = null;
  try { bc = new BroadcastChannel('kosha-ecad'); } catch { bc = null; }

  const broadcastProbe = (refdes) => {
    if (!refdes) return;
    const payload = { type: 'crossprobe', refdes, documentId: det.id, at: Date.now() };
    try { bc?.postMessage(payload); } catch { /* ignore */ }
    try { localStorage.setItem('kosha:ecad:probe', JSON.stringify(payload)); } catch { /* ignore */ }
    window.dispatchEvent(new CustomEvent('kosha:ecad-probe', { detail: payload }));
  };

  const focusRef = (refdes, emit = false) => {
    selectedRef = (refdes || '').trim();
    if (emit && selectedRef) broadcastProbe(selectedRef);
    const comps = data?.components || [];
    const hit = comps.find(c => (c.refdes || '').toLowerCase() === selectedRef.toLowerCase());
    if (hit) {
      const rect = canvas.getBoundingClientRect();
      const targetScale = Math.max(view.scale, rect.width / 80);
      view.scale = targetScale;
      view.tx = rect.width / 2 - hit.x * view.scale;
      view.ty = rect.height / 2 - hit.y * view.scale;
      hud.textContent = `${hit.refdes}${hit.value ? ` · ${hit.value}` : ''}${hit.footprint ? ` · ${hit.footprint}` : ''}`;
    }
    renderSide();
    draw();
  };

  const onProbeEvent = (msg) => {
    if (!msg || !msg.refdes || msg.documentId === det.id) return;
    const comps = data?.components || [];
    if (comps.some(c => (c.refdes || '').toLowerCase() === String(msg.refdes).toLowerCase())) {
      focusRef(String(msg.refdes), false);
    }
  };
  if (bc) bc.onmessage = ev => onProbeEvent(ev.data);
  const onStorage = ev => {
    if (ev.key === 'kosha:ecad:probe' && ev.newValue) {
      try { onProbeEvent(JSON.parse(ev.newValue)); } catch { /* ignore */ }
    }
  };
  const onWinProbe = ev => onProbeEvent(ev.detail);
  window.addEventListener('storage', onStorage);
  window.addEventListener('kosha:ecad-probe', onWinProbe);

  const fitView = () => {
    if (!data) return;
    const [bx, by, bw, bh] = data.bbox || [0, 0, 100, 60];
    const rect = canvas.getBoundingClientRect();
    const cw = Math.max(100, rect.width);
    const ch = Math.max(100, rect.height);
    const scale = Math.min((cw - 40) / Math.max(1, bw), (ch - 40) / Math.max(1, bh));
    view.scale = Math.max(0.2, scale);
    view.tx = (cw - bw * view.scale) / 2 - bx * view.scale;
    view.ty = (ch - bh * view.scale) / 2 - by * view.scale;
    draw();
  };

  const searchInp = h('input', {
    class: 'input ecad-search', type: 'search', placeholder: 'Search RefDes / MPN…',
    'aria-label': 'Search ECAD components',
  });
  searchInp.addEventListener('input', () => renderSide());

  function renderSide() {
    clear(side);
    if (!data) return;
    const metaRow = h('div', { class: 'ecad-sec' },
      h('div', { style: { fontWeight: 600, marginBottom: '4px' } }, data.kind === 'schematic' ? 'Schematic' : data.kind === 'gerber' ? 'Gerber Fabrication' : 'PCB Layout'),
      data.width_mm ? h('div', { class: 'muted' }, `${data.width_mm} × ${data.height_mm} mm · ${data.net_count || 0} nets`) : null,
      det.pcb_sync?.schematic_newer ? h('div', { class: 'ecad-warn' }, det.pcb_sync.warning || 'Schematic has newer edits than this PCB.') : null);
    side.appendChild(metaRow);

    const layersBox = h('div', { class: 'ecad-sec' },
      h('div', { class: 'muted', style: { marginBottom: '6px', textTransform: 'uppercase', letterSpacing: '0.04em', fontSize: '11px' } }, 'Layers'));
    for (const ly of data.layers || []) {
      const cb = h('input', { type: 'checkbox', checked: visible.has(ly) });
      cb.addEventListener('change', () => {
        if (cb.checked) visible.add(ly); else visible.delete(ly);
        draw();
      });
      layersBox.appendChild(h('label', {
        style: { display: 'flex', alignItems: 'center', gap: '8px', padding: '2px 0', cursor: 'pointer' },
      }, cb, h('span', { style: { width: '10px', height: '10px', borderRadius: '2px', background: layerColor(ly), display: 'inline-block' } }), ly));
    }
    side.appendChild(layersBox);

    const compHead = h('div', { class: 'ecad-sec', style: { paddingBottom: '4px' } },
      h('div', { class: 'muted', style: { marginBottom: '6px', textTransform: 'uppercase', letterSpacing: '0.04em', fontSize: '11px' } }, `Components (${(data.components || []).length})`),
      searchInp);
    const list = h('div', { style: { flex: 1, overflow: 'auto', padding: '4px 8px' } });
    const q = searchInp.value.trim().toLowerCase();
    for (const c of (data.components || []).slice(0, 400)) {
      const hay = `${c.refdes || ''} ${c.value || ''} ${c.footprint || ''} ${c.mpn || ''}`.toLowerCase();
      if (q && !hay.includes(q)) continue;
      const active = selectedRef && (c.refdes || '').toLowerCase() === selectedRef.toLowerCase();
      list.appendChild(h('button', {
        type: 'button',
        class: `ecad-comp ${active ? 'active' : ''}`,
        onclick: () => focusRef(c.refdes, true),
      }, h('span', { class: 'mono ecad-comp-ref' }, c.refdes || '?'),
        h('span', { class: 'ellipsis ecad-comp-val' }, c.value || c.footprint || '')));
    }
    side.append(compHead, list);
  }

  function draw() {
    if (disposed || !data) return;
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.max(1, window.devicePixelRatio || 1);
    const w = Math.max(1, Math.floor(rect.width));
    const hPx = Math.max(1, Math.floor(rect.height));
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(hPx * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(hPx * dpr);
    }
    const ctx = canvas.getContext('2d');
    const cBg = ecadToken('--ecad-bg');
    const cGrid = ecadToken('--ecad-grid');
    const cSheetFill = ecadToken('--ecad-sheet-fill');
    const cInk = ecadToken('--ecad-ink');
    const cInk2 = ecadToken('--ecad-ink-2');
    const cMuted = ecadToken('--ecad-muted');
    const cEdge = ecadToken('--ecad-edge');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = cBg;
    ctx.fillRect(0, 0, w, hPx);

    ctx.save();
    ctx.translate(view.tx, view.ty);
    ctx.scale(view.scale, view.scale);

    // Subtle grid
    const [bx, by, bw, bh] = data.bbox || [0, 0, 100, 60];
    ctx.strokeStyle = cGrid;
    ctx.lineWidth = Math.max(0.05, 1 / view.scale);
    const step = bw > 200 ? 10 : 5;
    for (let gx = Math.floor(bx / step) * step; gx <= bx + bw; gx += step) {
      ctx.beginPath(); ctx.moveTo(gx, by); ctx.lineTo(gx, by + bh); ctx.stroke();
    }
    for (let gy = Math.floor(by / step) * step; gy <= by + bh; gy += step) {
      ctx.beginPath(); ctx.moveTo(bx, gy); ctx.lineTo(bx + bw, gy); ctx.stroke();
    }

    if (data.kind === 'schematic') {
      if (visible.has('Sheets')) {
        ctx.strokeStyle = layerColor('Sheets');
        ctx.fillStyle = cSheetFill;
        ctx.lineWidth = Math.max(0.25, 1.5 / view.scale);
        for (const s of data.sheets || []) {
          ctx.fillRect(s.x, s.y, s.w, s.h);
          ctx.strokeRect(s.x, s.y, s.w, s.h);
          if (view.scale > 1.2) {
            ctx.fillStyle = cInk2;
            ctx.font = `${Math.max(2, 10 / view.scale)}px sans-serif`;
            ctx.fillText(s.name || s.file || 'Sheet', s.x + 1, s.y - 1);
            ctx.fillStyle = cSheetFill;
          }
        }
      }
      if (visible.has('Wires')) {
        ctx.strokeStyle = layerColor('Wires');
        ctx.lineWidth = Math.max(0.3, 1.4 / view.scale);
        ctx.beginPath();
        for (const wr of data.wires || []) {
          ctx.moveTo(wr[0], wr[1]); ctx.lineTo(wr[2], wr[3]);
        }
        ctx.stroke();
      }
      if (visible.has('Symbols')) {
        for (const c of data.components || []) {
          const isSel = selectedRef && (c.refdes || '').toLowerCase() === selectedRef.toLowerCase();
          ctx.strokeStyle = isSel ? cEdge : (c.dnp ? cMuted : layerColor('Symbols'));
          ctx.lineWidth = isSel ? Math.max(0.6, 2.5 / view.scale) : Math.max(0.3, 1.2 / view.scale);
          ctx.strokeRect(c.x - 3, c.y - 2, 6, 4);
          if (view.scale > 1.4) {
            ctx.fillStyle = isSel ? cEdge : cInk;
            ctx.font = `${Math.max(1.8, 10 / view.scale)}px monospace`;
            ctx.fillText(c.refdes || '', c.x - 3, c.y - 2.6);
          }
        }
      }
    } else {
      for (const pr of data.primitives || []) {
        if (!visible.has(pr.layer)) continue;
        ctx.strokeStyle = layerColor(pr.layer);
        ctx.lineWidth = Math.max(0.15, 1.5 / view.scale);
        if (pr.kind === 'line') {
          ctx.beginPath(); ctx.moveTo(pr.x1, pr.y1); ctx.lineTo(pr.x2, pr.y2); ctx.stroke();
        } else if (pr.kind === 'rect') {
          ctx.strokeRect(pr.x1, pr.y1, pr.x2 - pr.x1, pr.y2 - pr.y1);
        } else if (pr.kind === 'circle') {
          ctx.beginPath(); ctx.arc(pr.cx, pr.cy, pr.r, 0, Math.PI * 2); ctx.stroke();
        }
      }
      ctx.lineCap = 'round';
      for (const sg of data.segments || []) {
        if (!visible.has(sg.layer)) continue;
        ctx.strokeStyle = layerColor(sg.layer);
        ctx.lineWidth = Math.max(sg.w || 0.25, 1 / view.scale);
        ctx.beginPath(); ctx.moveTo(sg.x1, sg.y1); ctx.lineTo(sg.x2, sg.y2); ctx.stroke();
      }
      for (const pd of data.pads || []) {
        if (!visible.has(pd.layer)) continue;
        const isSel = selectedRef && (pd.refdes || '').toLowerCase() === selectedRef.toLowerCase();
        ctx.fillStyle = isSel ? cEdge : layerColor(pd.layer);
        ctx.fillRect(pd.x - pd.w / 2, pd.y - pd.h / 2, pd.w, pd.h);
      }
      if (visible.has('Drills')) {
        ctx.fillStyle = layerColor('Drills');
        for (const dr of data.drills || []) {
          ctx.beginPath();
          ctx.arc(dr.x, dr.y, Math.max(0.15, (dr.drill || 0.3) / 2), 0, Math.PI * 2);
          ctx.fill();
        }
      }
      for (const c of data.components || []) {
        const isSel = selectedRef && (c.refdes || '').toLowerCase() === selectedRef.toLowerCase();
        if (!isSel && view.scale < 2.2) continue;
        if (isSel) {
          ctx.strokeStyle = cEdge;
          ctx.lineWidth = Math.max(0.3, 2 / view.scale);
          ctx.beginPath(); ctx.arc(c.x, c.y, 2.5, 0, Math.PI * 2); ctx.stroke();
        }
        ctx.fillStyle = isSel ? cEdge : cInk2;
        ctx.font = `${Math.max(0.8, 10 / view.scale)}px monospace`;
        ctx.fillText(c.refdes || '', c.x + 0.8, c.y - 0.8);
      }
    }
    ctx.restore();
    pinMgr?.refresh();
  }

  canvas.addEventListener('wheel', e => {
    e.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const factor = e.deltaY < 0 ? 1.18 : 1 / 1.18;
    const next = Math.max(0.15, Math.min(80, view.scale * factor));
    const ratio = next / view.scale;
    view.tx = mx - (mx - view.tx) * ratio;
    view.ty = my - (my - view.ty) * ratio;
    view.scale = next;
    draw();
  }, { passive: false });

  canvas.addEventListener('pointerdown', e => {
    view.dragging = true;
    view.moved = false;
    view.sx = e.clientX;
    view.sy = e.clientY;
    canvas.style.cursor = 'grabbing';
  });
  canvas.addEventListener('pointermove', e => {
    if (!view.dragging) return;
    const dx = e.clientX - view.sx;
    const dy = e.clientY - view.sy;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) view.moved = true;
    view.sx = e.clientX;
    view.sy = e.clientY;
    view.tx += dx;
    view.ty += dy;
    draw();
  });
  const onPointerUp = e => {
    if (!view.dragging) return;
    view.dragging = false;
    canvas.style.cursor = 'grab';
    if (!view.moved && data?.components?.length) {
      const rect = canvas.getBoundingClientRect();
      const wx = (e.clientX - rect.left - view.tx) / view.scale;
      const wy = (e.clientY - rect.top - view.ty) / view.scale;
      let best = null, bestD = 1e9;
      const tol = Math.max(2.5, 16 / view.scale);
      for (const c of data.components) {
        const d = Math.hypot((c.x || 0) - wx, (c.y || 0) - wy);
        if (d < tol && d < bestD) { best = c; bestD = d; }
      }
      if (best?.refdes) focusRef(best.refdes, true);
    }
  };
  window.addEventListener('pointerup', onPointerUp);
  window.addEventListener('resize', draw);

  tools.append(
    h('button', { class: 'btn sm', onclick: fitView }, icon('fit', 14), 'Fit'),
    h('button', { class: 'btn sm', onclick: () => { view.scale *= 1.25; draw(); } }, '+'),
    h('button', { class: 'btn sm', onclick: () => { view.scale /= 1.25; draw(); } }, '−'),
  );

  pinMgr = pinOverlay(canvasBox, tools, det, v, 'ecad', {
    initialPinId: opts.pinId,
    project: coords => {
      if (coords?.x == null || coords?.y == null) return { x: 0, y: 0, visible: false };
      return { x: coords.x * view.scale + view.tx, y: coords.y * view.scale + view.ty, visible: true };
    },
    unproject: (cx, cy) => {
      const rect = canvas.getBoundingClientRect();
      return {
        x: Number(((cx - rect.left - view.tx) / view.scale).toFixed(3)),
        y: Number(((cy - rect.top - view.ty) / view.scale).toFixed(3)),
        layers: Array.from(visible),
      };
    },
    focus: coords => {
      if (coords?.x != null && coords?.y != null) {
        const rect = canvas.getBoundingClientRect();
        view.tx = rect.width / 2 - Number(coords.x) * view.scale;
        view.ty = rect.height / 2 - Number(coords.y) * view.scale;
        draw();
      }
    },
  });

  fetch(fileUrl(det.id, 'viewer', v.version))
    .then(r => r.json())
    .then(json => {
      if (disposed) return;
      data = json;
      for (const ly of data.layers || []) visible.add(ly);
      hud.textContent = `${data.title || det.filename} · ${(data.components || []).length} parts · Scroll to zoom, drag to pan, click part to cross-probe`;
      renderSide();
      fitView();
    })
    .catch(() => {
      if (!disposed) hud.textContent = 'Could not load ECAD viewer payload.';
    });

  return () => {
    disposed = true;
    pinMgr?.dispose();
    window.removeEventListener('storage', onStorage);
    window.removeEventListener('kosha:ecad-probe', onWinProbe);
    window.removeEventListener('pointerup', onPointerUp);
    window.removeEventListener('resize', draw);
    try { bc?.close(); } catch { /* ignore */ }
  };
}
