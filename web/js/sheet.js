// SPDX-License-Identifier: AGPL-3.0-or-later
// Standardized 4-Zone Formal Engineering Record Sheet (ECO, Deviation, Stage Gate, Released Inspector).
// Hairline 1px grid, zero rounded cards, zero drop-shadows, CSS custom properties only.
import { h, userChip } from './core.js';

export function fmtIsoDateTime(iso) {
  if (!iso) return '';
  const s = String(iso);
  if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(s)) return `${s.slice(0, 10)} ${s.slice(11, 16)}`;
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return s.slice(0, 10);
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s;
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function auditCell(receipt) {
  if (!receipt || !receipt.id) return h('span', { class: 'muted mono small' }, 'None');
  const short = receipt.short_hash || (receipt.hash ? String(receipt.hash).slice(0, 8) : '');
  return h('a', { class: 'fs-audit-link mono', href: '#/admin', title: receipt.hash || '' },
    `Audit #${receipt.id}${short ? ` · ${short}` : ''}`);
}

export function formalSheet({
  typeTag = 'RECORD',
  idText = '',
  title = '',
  stateEl = null,
  stepperEl = null,
  headerActions = null,
  accountability = [], // [{ label, value }] — expected 4 cells
  rationale = null,
  rationaleTitle = 'Engineering Rationale / Departure',
  affected = null,
  affectedTitle = 'Affected Files & Parent Impact',
  approvals = null,
  approvalsTitle = 'Approval & Sign-Off Chain',
  extraSections = [],
  footerEl = null,
  compact = false,
}) {
  const cells = accountability.slice(0, 4).map(c =>
    h('div', { class: 'fs-acct-cell' },
      h('span', { class: 'fs-acct-lbl' }, c.label),
      h('div', { class: 'fs-acct-val' },
        typeof c.value === 'string' && c.asUser ? userChip(c.value) : (c.value ?? ''))));

  return h('div', { class: `fs-sheet ${compact ? 'compact' : ''}` },
    // Zone 1: Document Control Header
    h('div', { class: 'fs-head' },
      h('div', { class: 'fs-head-top' },
        h('span', { class: 'fs-type-tag' }, typeTag),
        idText ? h('span', { class: 'fs-id mono' }, idText) : null,
        h('span', { class: 'fs-title', title }, title),
        stateEl,
        headerActions ? h('div', { class: 'fs-head-act' }, headerActions) : null),
      stepperEl ? h('div', { class: 'fs-stepper-wrap' }, stepperEl) : null),
    // Zone 2: 4-Cell Accountability Strip
    cells.length ? h('div', { class: 'fs-acct' }, cells) : null,
    // Zone 3: Standardized Body Order
    h('div', { class: 'fs-body' },
      rationale !== null ? h('section', { class: 'fs-sec' },
        h('div', { class: 'fs-sec-h' }, '1. ', rationaleTitle),
        h('div', { class: 'fs-sec-b' }, rationale)) : null,
      affected !== null ? h('section', { class: 'fs-sec' },
        h('div', { class: 'fs-sec-h' }, '2. ', affectedTitle),
        h('div', { class: 'fs-sec-b flush' }, affected)) : null,
      approvals !== null ? h('section', { class: 'fs-sec' },
        h('div', { class: 'fs-sec-h' }, '3. ', approvalsTitle),
        h('div', { class: 'fs-sec-b flush' }, approvals)) : null,
      ...extraSections),
    // Zone 4: Pinned Preflight Action Footer
    footerEl ? h('div', { class: 'fs-foot' }, footerEl) : null);
}
