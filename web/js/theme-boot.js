// SPDX-License-Identifier: AGPL-3.0-or-later
// Runs before app.css so the remembered Carbon theme zone (g10 Light default, g90 Slate Dark) paints immediately.
(function () {
  var t = 'light';
  try {
    var raw = localStorage.getItem('kosha.theme');
    if (raw) {
      var v = JSON.parse(raw);
      if (v === 'light' || v === 'dark' || v === 'system' || v === 'contrast') t = v;
    }
    var a = localStorage.getItem('kosha.accent');
    if (a) {
      var av = JSON.parse(a);
      if (av && av !== 'blue') document.documentElement.setAttribute('data-accent', av);
    }
    var z = localStorage.getItem('kosha.textSize');
    if (z) {
      var zv = JSON.parse(z);
      if (zv && zv !== '100') document.documentElement.setAttribute('data-text', String(zv));
    }
  } catch (e) { /* storage unavailable */ }
  document.documentElement.setAttribute('data-theme', t);
  var isDark = t === 'dark' || (t === 'system' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.classList.remove('cds-theme-zone-g10', 'cds-theme-zone-g90');
  document.documentElement.classList.add(isDark ? 'cds-theme-zone-g90' : 'cds-theme-zone-g10');
})();
