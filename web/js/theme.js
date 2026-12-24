// SPDX-License-Identifier: AGPL-3.0-or-later
// Themes of the web client: Soft Light (Carbon g10, default), Slate Dark (Carbon g90), Same as computer, High contrast.
import { S, h, post, store, dialog, fail } from './core.js';
import { lookSection } from './workbench.js';

export const THEMES = [
  ['light', 'Drafting Light', 'Matte architectural drafting paper for daytime engineering.'],
  ['dark', 'Drafting Graphite', 'Balanced mid-dark graphite matching Drafting Light contrast.'],
];
const KNOWN = new Set(THEMES.map(t => t[0]));

export const themeLabel = key => (THEMES.find(t => t[0] === key) || THEMES[0])[1];

export function isDarkTheme(theme = currentTheme()) {
  if (theme === 'dark') return true;
  if (theme === 'light' || theme === 'contrast') return false;
  return Boolean(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
}

// Hard-default to Precision Light unless the user explicitly chose another theme.
export function currentTheme() {
  const explicit = (() => {
    try { return localStorage.getItem('kosha.theme_explicit') === '1'; } catch (e) { return false; }
  })();
  if (explicit) {
    try {
      const saved = JSON.parse(localStorage.getItem('kosha.theme') || 'null');
      if (KNOWN.has(saved)) return saved;
    } catch (e) { /* ignore */ }
    const own = S.user && S.user.ui_theme;
    if (KNOWN.has(own)) return own;
  }
  return 'light';
}

export function applyTheme(theme, isExplicit = false) {
  const t = KNOWN.has(theme) ? theme : 'light';
  const root = document.documentElement;
  root.setAttribute('data-theme', t);
  const dark = isDarkTheme(t);
  root.classList.remove('cds-theme-zone-g10', 'cds-theme-zone-g90');
  root.classList.add(dark ? 'cds-theme-zone-g90' : 'cds-theme-zone-g10');
  if (isExplicit) {
    try { localStorage.setItem('kosha.theme_explicit', '1'); } catch (e) { /* ignore */ }
    store('theme', t);
  }
  // Sync all mounted AG Grid containers immediately
  for (const el of document.querySelectorAll('.ag-theme-balham, .ag-theme-balham-dark')) {
    el.classList.toggle('ag-theme-balham-dark', dark);
    el.classList.toggle('ag-theme-balham', !dark);
  }
  window.dispatchEvent(new CustomEvent('kosha:theme', { detail: { theme: t, dark } }));
  return t;
}

export function themeDialog() {
  const chosen = currentTheme();
  const opts = THEMES.map(([key, label, hint]) => {
    const input = h('input', { type: 'radio', name: 'theme', value: key, checked: key === chosen });
    input.addEventListener('change', async () => {
      if (!input.checked) return;
      applyTheme(key, true);
      const before = S.user.ui_theme;
      S.user.ui_theme = key;
      try { await post('/api/auth/theme', { theme: key }); } catch (e) {
        S.user.ui_theme = before;
        fail(new Error(`The theme changed in this browser, but could not be saved with your account: ${e.message}`));
      }
    });
    return h('label', { class: 'check' }, input, h('span', null, h('b', null, label), h('small', null, hint)));
  });
  dialog({ title: 'Theme', body: [
    h('div', { class: 'theme-opts', role: 'radiogroup', 'aria-label': 'Theme' }, opts),
    lookSection(),
    h('p', { class: 'muted small', style: { margin: 0 } }, 'Saved with your account across computers and browsers.')],
  actions: [{ label: 'Done', primary: true }] });
}
