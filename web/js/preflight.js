// SPDX-License-Identifier: AGPL-3.0-or-later
// Tier 3 Proportional Friction: Preflight Impact Summaries, Sign-Off Checkboxes, Typed Confirmation,
// and Transaction Receipt Toasts (zero fake progress bars, zero raw colour literals).
import { h, icon, toast, fail } from './core.js';

export function showReceipt(summary, receipt) {
  if (receipt && receipt.id) {
    const hash = receipt.short_hash || (receipt.hash ? String(receipt.hash).slice(0, 8) : '');
    const text = hash ? `${summary} · Audit #${receipt.id} · ${hash}` : `${summary} · Audit #${receipt.id}`;
    toast(text, 'ok', { label: 'Audit log', run: () => { location.hash = '#/admin'; } });
  } else {
    toast(summary, 'ok');
  }
}

export function preflightDialog(opts = {}) {
  const {
    title = 'Confirm action',
    consequences = [],
    tier = 'medium', // 'medium' | 'high'
    checkboxLabel = 'I verify geometry, BOM, and references for this action',
    keyword = '',
    rationaleLabel = tier === 'high' ? 'Reason (recorded in audit log)' : 'Release / decision rationale',
    rationalePlaceholder = 'Enter a concise engineering rationale...',
    requireRationale = true,
    overrideOption = null, // { label, note }
    extraBody = null,
    confirmLabel = 'Confirm',
    danger = tier === 'high',
    onConfirm = async () => {},
  } = opts;

  return new Promise(resolve => {
    let settled = false;
    const finish = val => {
      if (settled) return;
      settled = true;
      dlg.remove();
      resolve(val);
    };

    const dlg = h('dialog', { class: 'dlg pf-dlg', 'aria-label': title });
    const list = consequences.length
      ? h('div', { class: 'pf-box' },
        h('div', { class: 'pf-box-h' }, icon(danger ? 'warn' : 'info', 14), h('span', null, 'Preflight Impact Summary')),
        h('ul', { class: 'pf-list' }, consequences.map(c => h('li', null, icon('chevR', 12, 'pf-li-ic'), h('span', null, c)))))
      : null;

    const cb = tier === 'medium' && checkboxLabel ? h('input', { type: 'checkbox', id: 'pf-signoff' }) : null;
    const ovCb = overrideOption ? h('input', { type: 'checkbox', id: 'pf-override' }) : null;
    const kwInp = tier === 'high' && keyword
      ? h('input', { class: 'input mono', id: 'pf-kw', placeholder: keyword, autocomplete: 'off', spellcheck: 'false' })
      : null;
    const ratInp = h('textarea', { class: 'input', id: 'pf-rat', rows: 2, placeholder: rationalePlaceholder });

    const confirmBtn = h('button', {
      type: 'button',
      class: `btn ${danger ? 'danger' : 'primary'}`,
      disabled: true,
    }, confirmLabel);

    const cancelBtn = h('button', {
      type: 'button',
      class: 'btn',
      onclick: () => finish(false),
    }, 'Cancel');

    const updateState = () => {
      const reasons = [];
      if (cb && !cb.checked) reasons.push('Tick the verification sign-off checkbox');
      if (ovCb && !ovCb.checked) reasons.push('Tick the logged exception override checkbox');
      if (kwInp && kwInp.value.trim().toUpperCase() !== keyword.toUpperCase()) {
        reasons.push(`Type "${keyword}" exactly to confirm`);
      }
      if (requireRationale && !ratInp.value.trim()) {
        reasons.push('Enter a non-empty rationale');
      }
      confirmBtn.disabled = reasons.length > 0;
      confirmBtn.title = reasons.length ? reasons.join(' · ') : '';
    };

    if (cb) cb.addEventListener('change', updateState);
    if (ovCb) ovCb.addEventListener('change', updateState);
    if (kwInp) kwInp.addEventListener('input', updateState);
    ratInp.addEventListener('input', updateState);

    confirmBtn.addEventListener('click', async () => {
      if (confirmBtn.disabled) return;
      confirmBtn.disabled = true;
      const payload = {
        rationale: ratInp.value.trim(),
        verified: cb ? cb.checked : false,
        override: ovCb ? ovCb.checked : false,
        keyword: kwInp ? kwInp.value.trim() : '',
      };
      try {
        const res = await onConfirm(payload);
        if (res === false) {
          updateState();
          return;
        }
        finish(res === undefined ? payload : res);
      } catch (e) {
        fail(e);
        updateState();
      }
    });

    dlg.addEventListener('cancel', e => { e.preventDefault(); finish(false); });

    dlg.append(
      h('div', { class: 'dlg-h' },
        h('h2', null, title),
        h('span', { class: `pf-tier ${tier === 'high' ? 'high' : 'med'}` }, tier === 'high' ? 'HIGH CONSEQUENCE' : 'SIGN-OFF REQUIRED'),
        h('button', { type: 'button', class: 'btn ghost icon', 'aria-label': 'Close', onclick: () => finish(false) }, icon('x', 15))),
      h('div', { class: 'dlg-b col', style: { gap: '10px' } },
        list,
        extraBody || null,
        ovCb ? h('label', { class: 'pf-check warn', for: 'pf-override' },
          ovCb,
          h('div', { class: 'col', style: { gap: '2px' } },
            h('strong', { class: 'small' }, overrideOption.label),
            overrideOption.note ? h('span', { class: 'small muted' }, overrideOption.note) : null)) : null,
        cb ? h('label', { class: 'pf-check', for: 'pf-signoff' }, cb, h('span', { class: 'small' }, checkboxLabel)) : null,
        kwInp ? h('div', { class: 'field' },
          h('label', { for: 'pf-kw' }, 'Type ', h('span', { class: 'mono', style: { color: 'var(--ink)' } }, keyword), ' to confirm'),
          kwInp) : null,
        h('div', { class: 'field' },
          h('label', { for: 'pf-rat' }, rationaleLabel),
          ratInp)),
      h('div', { class: 'dlg-f' }, cancelBtn, confirmBtn));

    document.body.appendChild(dlg);
    dlg.showModal();
    updateState();
    setTimeout(() => (kwInp || cb || ratInp).focus(), 20);
  });
}
