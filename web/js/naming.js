// SPDX-License-Identifier: AGPL-3.0-or-later
// Deterministic Zero-Typing Auto Part Numbering + IntelliSense Part-Naming & Clash Guard widget.
import { h, clear, icon, get, post, debounce } from './core.js';

const PART_CLASSES = ['Part', 'Assembly', 'PCB', 'Schematic'];

function splitExt(filename, fallbackExt = '') {
  const s = String(filename || '').trim();
  const dot = s.lastIndexOf('.');
  if (dot > 0 && dot < s.length - 1) {
    return { stem: s.slice(0, dot), ext: s.slice(dot + 1).toLowerCase() };
  }
  return { stem: s, ext: String(fallbackExt || '').replace(/^\./, '').toLowerCase() };
}

function defaultClassForExt(ext) {
  const e = String(ext || '').toLowerCase();
  if (e === 'sldasm') return 'Assembly';
  if (e === 'kicad_pcb') return 'PCB';
  if (e === 'kicad_sch' || e === 'kicad_pro') return 'Schematic';
  return 'Part';
}

export function createNamingWidget({
  folderId = null,
  ext = '',
  initialName = '',
  showPn = true,
  showLinked = true,
  excludeDocumentId = null,
  label = 'Part name',
} = {}) {
  const parsed = splitExt(initialName, ext);
  const effectiveExt = (ext || parsed.ext || '').replace(/^\./, '').toLowerCase();
  let linkedDocId = null;
  let lastPreview = null;
  let partClass = defaultClassForExt(effectiveExt);

  const pnInput = h('input', {
    class: 'input mono',
    type: 'text',
    placeholder: 'Auto-assigned',
    'aria-label': 'Part number',
  });
  const classSel = h('select', { class: 'input', 'aria-label': 'Part class' },
    PART_CLASSES.map(c => h('option', { value: c, selected: c === partClass }, c)));
  const linkedWrap = h('div', { class: 'field', hidden: true });
  const linkedSel = h('select', { class: 'input', 'aria-label': 'Linked part' });
  const nameInput = h('input', {
    class: 'input',
    type: 'text',
    value: parsed.stem,
    autocomplete: 'off',
    placeholder: 'e.g. Bellcrank Bracket Rear',
    'aria-label': label,
  });
  const previewLine = h('div', { class: 'small mono muted naming-preview' });
  const warnBox = h('div', { class: 'banner warn small naming-warn', hidden: true });
  const suggestBox = h('div', { class: 'naming-suggest', hidden: true });

  const refreshPreview = async () => {
    if (!showPn || !folderId) return;
    try {
      const res = await post('/api/numbering/preview', {
        folder_id: folderId,
        part_class: partClass,
        linked_document_id: linkedDocId,
        ext: effectiveExt,
      });
      lastPreview = res;
      if (res.part_number) pnInput.value = res.part_number;
      updateFormattedPreview();
    } catch (e) { /* keep manual */ }
  };

  const updateFormattedPreview = () => {
    const stem = nameInput.value.trim();
    const pn = showPn ? pnInput.value.trim() : '';
    const dotExt = effectiveExt ? `.${effectiveExt}` : '';
    const cleanStem = pn && stem.toUpperCase().startsWith(pn.toUpperCase())
      ? stem.slice(pn.length).replace(/^[\s\-_:]+/, '')
      : stem;
    const full = [pn, cleanStem].filter(Boolean).join(' ') + dotExt;
    previewLine.textContent = full ? `Preview: ${full}` : '';
  };

  const loadLinkable = async () => {
    if (!showLinked || !folderId || !['slddrw', 'kicad_pcb', 'kicad_sch'].includes(effectiveExt)) return;
    try {
      const r = await get(`/api/numbering/linkable?folder_id=${encodeURIComponent(folderId)}&ext=${encodeURIComponent(effectiveExt)}`);
      const files = r.files || [];
      if (!files.length) return;
      clear(linkedSel);
      linkedSel.appendChild(h('option', { value: '' }, 'Allocate a new sequential PN'));
      for (const f of files) {
        linkedSel.appendChild(h('option', { value: String(f.id) }, `${f.part_number}  ${f.filename}`));
      }
      const useBtn = h('button', {
        type: 'button',
        class: 'btn sm',
        onclick: () => {
          if (!linkedSel.value && files.length) linkedSel.value = String(files[0].id);
          linkedDocId = linkedSel.value ? Number(linkedSel.value) : null;
          refreshPreview();
        },
      }, 'Use Linked Part PN');
      linkedWrap.hidden = false;
      clear(linkedWrap);
      linkedWrap.append(
        h('label', null, 'Shared Base PN'),
        h('div', { class: 'row', style: { gap: '6px' } }, linkedSel, useBtn),
      );
      linkedSel.onchange = () => {
        linkedDocId = linkedSel.value ? Number(linkedSel.value) : null;
        refreshPreview();
      };
    } catch (e) { /* optional */ }
  };

  const renderSuggest = (data) => {
    clear(suggestBox);
    if (data.banned_warning) {
      warnBox.hidden = false;
      clear(warnBox);
      warnBox.append(
        icon('warn', 14),
        h('div', { style: { flex: 1 } },
          h('div', null, data.banned_warning),
          data.sanitized && data.sanitized !== nameInput.value.trim()
            ? h('button', {
                type: 'button',
                class: 'btn sm ghost',
                style: { marginTop: '4px' },
                onclick: () => {
                  const s = splitExt(data.sanitized, effectiveExt);
                  nameInput.value = s.stem;
                  updateFormattedPreview();
                  fetchSuggest();
                },
              }, `Use clean name: ${data.sanitized}`)
            : null),
      );
    } else {
      warnBox.hidden = true;
    }

    const clashes = data.clashes || [];
    const completions = data.completions || [];
    const nouns = data.nouns || [];
    const mods = data.modifiers || [];
    if (!clashes.length && !completions.length && !nouns.length) {
      suggestBox.hidden = true;
      return;
    }

    if (clashes.length) {
      const clashWrap = h('div', { class: 'naming-clash-list' });
      for (const c of clashes.slice(0, 3)) {
        const href = c.document_id ? `#/doc/${c.document_id}` : (c.item_id ? `#/item/${c.item_id}` : '#/files');
        clashWrap.appendChild(h('div', { class: 'naming-clash-row' },
          icon('warn', 13),
          h('span', null, `Similar: ${c.part_number ? c.part_number + ' ' : ''}${c.filename} [${c.state}]`),
          h('a', { href, target: '_self', class: 'small' }, 'Inspect')));
      }
      suggestBox.appendChild(clashWrap);
    }

    if (completions.length) {
      suggestBox.appendChild(h('div', { class: 'naming-sec' }, 'Suggested completions'));
      const row = h('div', { class: 'naming-chips' });
      for (const comp of completions.slice(0, 5)) {
        row.appendChild(h('button', {
          type: 'button',
          class: 'naming-chip',
          onclick: () => {
            nameInput.value = comp.replace(/,\s*/g, ' ');
            updateFormattedPreview();
            nameInput.focus();
          },
        }, comp));
      }
      suggestBox.appendChild(row);
    }

    if (nouns.length || mods.length) {
      suggestBox.appendChild(h('div', { class: 'naming-sec' }, 'Tokens'));
      const row = h('div', { class: 'naming-chips' });
      for (const tok of [...nouns.slice(0, 6), ...mods.slice(0, 5)]) {
        row.appendChild(h('button', {
          type: 'button',
          class: 'naming-chip subtle',
          onclick: () => {
            const cur = nameInput.value.trim();
            nameInput.value = cur ? `${cur} ${tok}` : tok;
            updateFormattedPreview();
            fetchSuggest();
            nameInput.focus();
          },
        }, tok));
      }
      suggestBox.appendChild(row);
    }
    suggestBox.hidden = false;
  };

  const fetchSuggest = debounce(async () => {
    const q = nameInput.value.trim();
    if (!q && !folderId) { suggestBox.hidden = true; return; }
    try {
      const qs = new URLSearchParams();
      if (folderId) qs.set('folder_id', String(folderId));
      qs.set('q', q);
      if (excludeDocumentId) qs.set('exclude_document_id', String(excludeDocumentId));
      const data = await get(`/api/naming/suggest?${qs.toString()}`);
      renderSuggest(data);
    } catch (e) { /* ignore */ }
  }, 160);

  classSel.addEventListener('change', () => {
    partClass = classSel.value;
    linkedDocId = null;
    linkedSel.value = '';
    refreshPreview();
  });
  pnInput.addEventListener('input', updateFormattedPreview);
  nameInput.addEventListener('input', () => { updateFormattedPreview(); fetchSuggest(); });
  nameInput.addEventListener('focus', () => { fetchSuggest(); });

  const el = h('div', { class: 'col naming-widget', style: { gap: '8px' } },
    showPn ? h('div', { class: 'form-grid' },
      h('div', { class: 'field' }, h('label', null, 'Part Number (auto)'), pnInput),
      h('div', { class: 'field' }, h('label', null, 'Part Class'), classSel)) : null,
    showPn ? linkedWrap : null,
    h('div', { class: 'field' }, h('label', null, label), nameInput),
    warnBox,
    suggestBox,
    previewLine,
  );

  if (showPn && folderId) refreshPreview();
  if (showPn && showLinked) loadLinkable();
  updateFormattedPreview();

  const getValue = () => {
    const stem = nameInput.value.trim();
    const pn = showPn ? pnInput.value.trim() : '';
    const dotExt = effectiveExt ? `.${effectiveExt}` : '';
    const cleanStem = pn && stem.toUpperCase().startsWith(pn.toUpperCase())
      ? stem.slice(pn.length).replace(/^[\s\-_:]+/, '')
      : stem;
    const filename = ([pn, cleanStem].filter(Boolean).join(' ') || stem) + dotExt;
    return {
      stem: cleanStem || stem,
      filename,
      partNumber: pn,
      partClass,
      linkedDocumentId: linkedDocId,
      isSharedPn: Boolean(linkedDocId || lastPreview?.shared),
      hasBannedWarning: !warnBox.hidden,
    };
  };

  return { el, input: nameInput, pnInput, getValue, refreshPreview };
}
