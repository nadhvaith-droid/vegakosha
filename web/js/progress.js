// SPDX-License-Identifier: AGPL-3.0-or-later
// Real Operation Progress Checklist Modal (ONLY for genuine multi-step / network / subprocess jobs).
// Uses crisp square SVG checkbox vectors — zero Unicode checkmarks, zero emojis, zero fake timers.
import { h, mount, icon, fail, toast } from './core.js';

const SVG_NS = 'http://www.w3.org/2000/svg';

function squareCheckboxSvg(status) {
  const wrap = document.createElement('span');
  wrap.className = `op-chk ${status}`;
  wrap.setAttribute('aria-hidden', 'true');
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('width', '14');
  svg.setAttribute('height', '14');
  svg.setAttribute('viewBox', '0 0 14 14');
  const rect = document.createElementNS(SVG_NS, 'rect');
  rect.setAttribute('x', '0.75');
  rect.setAttribute('y', '0.75');
  rect.setAttribute('width', '12.5');
  rect.setAttribute('height', '12.5');
  rect.setAttribute('rx', '1');
  rect.setAttribute('class', 'op-chk-box');
  svg.appendChild(rect);
  if (status === 'done') {
    const p = document.createElementNS(SVG_NS, 'path');
    p.setAttribute('d', 'M3.3 7.2L5.9 9.8L10.7 4.4');
    p.setAttribute('class', 'op-chk-mark');
    svg.appendChild(p);
  } else if (status === 'active') {
    const dot = document.createElementNS(SVG_NS, 'rect');
    dot.setAttribute('x', '4.5');
    dot.setAttribute('y', '4.5');
    dot.setAttribute('width', '5');
    dot.setAttribute('height', '5');
    dot.setAttribute('class', 'op-chk-dot');
    svg.appendChild(dot);
  } else if (status === 'err') {
    const p = document.createElementNS(SVG_NS, 'path');
    p.setAttribute('d', 'M4.2 4.2L9.8 9.8M9.8 4.2L4.2 9.8');
    p.setAttribute('class', 'op-chk-mark');
    svg.appendChild(p);
  }
  wrap.appendChild(svg);
  return wrap;
}

function fmtMb(bytes) {
  if (!bytes || bytes < 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1048576) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1048576).toFixed(2)} MB`;
}

export function openProgressModal({ title = 'Operation in progress', steps = [] } = {}) {
  let done = false;
  const stepStates = steps.map(label => ({ label, status: 'pending', detail: '' }));

  const dlg = h('dialog', { class: 'dlg op-dlg', 'aria-label': title });
  const pctEl = h('span', { class: 'mono small', style: { fontWeight: 600 } }, '0%');
  const metaEl = h('span', { class: 'small muted' }, 'Starting...');
  const barFill = h('div', { class: 'op-bar-fill', style: { width: '0%' } });
  const barWrap = h('div', { class: 'op-bar' }, barFill);
  const listEl = h('ul', { class: 'op-steps' });
  const summaryEl = h('div', { class: 'op-summary', hidden: true });
  const closeBtn = h('button', { type: 'button', class: 'btn primary sm', disabled: true, title: 'Wait for operation to finish' }, 'Close');

  const renderSteps = () => {
    mount(listEl, stepStates.map(st =>
      h('li', { class: `op-step ${st.status}` },
        squareCheckboxSvg(st.status),
        h('div', { class: 'op-step-body' },
          h('span', { class: 'op-step-lbl' }, st.label),
          st.detail ? h('span', { class: 'op-step-det' }, st.detail) : null))));
  };
  renderSteps();

  closeBtn.addEventListener('click', () => { dlg.remove(); });
  dlg.addEventListener('cancel', e => {
    if (!done) e.preventDefault();
    else dlg.remove();
  });

  dlg.append(
    h('div', { class: 'dlg-h' }, h('h2', null, title)),
    h('div', { class: 'dlg-b col', style: { gap: '12px' } },
      h('div', { class: 'col', style: { gap: '6px' } },
        h('div', { class: 'row', style: { justifyContent: 'space-between', alignItems: 'center' } }, metaEl, pctEl),
        barWrap),
      listEl,
      summaryEl),
    h('div', { class: 'dlg-f' }, closeBtn));

  document.body.appendChild(dlg);
  dlg.showModal();

  return {
    setStep(index, status, detail = '') {
      if (!stepStates[index]) return;
      stepStates[index].status = status;
      if (detail !== undefined) stepStates[index].detail = detail;
      renderSteps();
    },
    setProgress(loaded, total, label = '') {
      barWrap.classList.remove('indeterminate');
      const pct = total > 0 ? Math.max(0, Math.min(100, Math.round((100 * loaded) / total))) : 0;
      barFill.style.width = `${pct}%`;
      pctEl.textContent = `${pct}%`;
      metaEl.textContent = label || (total > 0 ? `${fmtMb(loaded)} / ${fmtMb(total)}` : fmtMb(loaded));
    },
    setIndeterminate(label = 'Working...') {
      barWrap.classList.add('indeterminate');
      barFill.style.width = '';
      pctEl.textContent = '';
      metaEl.textContent = label;
    },
    finish(summaryText, receipt = null) {
      done = true;
      barWrap.classList.remove('indeterminate');
      barFill.style.width = '100%';
      pctEl.textContent = '100%';
      metaEl.textContent = 'Completed';
      summaryEl.hidden = false;
      summaryEl.className = 'op-summary ok';
      mount(summaryEl,
        icon('check', 14),
        h('span', null, summaryText),
        receipt?.id ? h('a', { class: 'mono small', style: { marginLeft: 'auto' }, href: '#/admin', onclick: () => dlg.remove() }, `Audit #${receipt.id} · ${receipt.short_hash || ''}`) : null);
      closeBtn.disabled = false;
      closeBtn.title = '';
    },
    fail(message) {
      done = true;
      barWrap.classList.remove('indeterminate');
      metaEl.textContent = 'Failed';
      summaryEl.hidden = false;
      summaryEl.className = 'op-summary err';
      mount(summaryEl, icon('warn', 14), h('span', null, message || 'Operation failed.'));
      closeBtn.disabled = false;
      closeBtn.title = '';
    },
    close() {
      done = true;
      dlg.remove();
    },
  };
}

export async function downloadWithProgress({ title, url, filename, steps }) {
  const stepList = steps || ['Prepare archive on server', 'Stream archive bytes', 'Save file to disk'];
  const ctrl = openProgressModal({ title, steps: stepList });
  ctrl.setStep(0, 'active', 'Requesting archive...');
  ctrl.setIndeterminate('Waiting for server to prepare archive...');
  try {
    const res = await fetch(url);
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try { const j = await res.json(); msg = j.error || msg; } catch (e) { /* ignore */ }
      throw new Error(msg);
    }
    ctrl.setStep(0, 'done', 'Ready');
    ctrl.setStep(1, 'active');
    const total = Number(res.headers.get('content-length') || 0);
    const reader = res.body && res.body.getReader ? res.body.getReader() : null;
    const chunks = [];
    let loaded = 0;
    if (reader) {
      while (true) {
        const { done: eof, value } = await reader.read();
        if (eof) break;
        chunks.push(value);
        loaded += value.byteLength;
        if (total > 0) ctrl.setProgress(loaded, total);
        else ctrl.setIndeterminate(`${fmtMb(loaded)} transferred`);
      }
    } else {
      const buf = await res.arrayBuffer();
      chunks.push(buf);
      loaded = buf.byteLength;
    }
    ctrl.setStep(1, 'done', fmtMb(loaded));
    ctrl.setStep(2, 'active');
    const blob = new Blob(chunks, { type: res.headers.get('content-type') || 'application/zip' });
    const objUrl = URL.createObjectURL(blob);
    const a = h('a', { href: objUrl, download: filename || 'archive.zip' });
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(objUrl), 5000);
    ctrl.setStep(2, 'done', filename || 'archive.zip');
    ctrl.finish(`Saved ${filename || 'archive.zip'} (${fmtMb(loaded)}).`);
    toast(`Downloaded ${filename || 'archive.zip'}`, 'ok');
  } catch (e) {
    ctrl.setStep(1, 'err', e.message);
    ctrl.fail(e.message || 'Download failed.');
    fail(e);
  }
}
