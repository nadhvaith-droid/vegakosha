// SPDX-License-Identifier: AGPL-3.0-or-later
import { S, h, mount, icon, logo, api, get, post, toast, fail, initials, logout, contextMenu, closeMenu, store, can } from './core.js';
import { renderHome } from './home.js?v=20261206l';
import { renderExplorer } from './explorer.js?v=20261221a';
import { startBridge, syncAuthToDesktop, fetchDesktopAuth, shouldProbeDesktopBridge } from './bridge.js?v=20261224b';
import { closeViewer } from './viewer.js';
import { renderDoc, renderItem } from './docpage.js';
import { renderBoms, renderBom } from './bom.js?v=20261206h';
import { renderChanges, renderChange } from './changes.js?v=20261206l';
import { renderRequests, renderRequest, delegateDialog } from './ecr.js';
import { renderBin } from './recyclebin.js';
import { renderShares, renderShareOutside } from './share.js';
import { renderBomView, renderMachines } from './bomviews.js';
import { renderTransmittals } from './transmittals.js';
import { renderAdmin, renderSearch } from './admin.js?v=20261221a';
import { renderLibrary } from './library.js?v=20261206h';
import { renderDeviations, renderDeviation } from './deviations.js?v=20261206h';
import { notificationBell } from './notifications.js?v=20261206h';
import { renderInputs, renderInput, renderProjects } from './inputs.js?v=20261206h';
import { renderProjectTracker } from './project_tracker.js';
import { applyTheme, currentTheme, isDarkTheme, themeDialog, themeLabel } from './theme.js?v=20261206h';
import { providerChoices, finishSso, ssoErrorText, renderInvitePage } from './signin.js';
import { renderAsk, askEntry } from './ai.js';
import { loadWorkbench, openPalette, pinStrip, recordRecent, setScreens } from './workbench.js';
import { loadLocale, t } from './locale.js';
import { helpDialog, languageDialog } from './help.js';
import { renderShop } from './shop.js';
import { maybeStartTour, startTour } from './tour.js';

const NAV_KEY = { home: 'nav.home', kosha: 'nav.explorer', inputs: 'nav.inputs', boms: 'nav.boms', changes: 'nav.changes',
  deviations: 'nav.deviations', library: 'nav.library', projects: 'nav.my_projects' };
const NAV = [
  ['home', 'Home', 'home', '#/home'],
  ['kosha', 'Explorer', 'kosha', '#/files'],
  ['inputs', 'Inputs', 'layers', '#/inputs'],
  ['boms', 'BOMs', 'bom', '#/boms'],
  ['changes', 'Changes', 'change', '#/changes'],
  ['deviations', 'Deviations', 'warn', '#/deviations'],
  ['library', 'Library', 'grid', '#/library'],
];

// a vendor account sees only its projects and their parts and files
const VENDOR_NAV = [['projects', 'My projects', 'layers', '#/projects']];
const VENDOR_ROUTES = new Set(['projects', 'project', 'item', 'doc', 'search']);
const isVendor = () => S.user && S.user.kind === 'vendor';
const homeRoute = () => (isVendor() ? '#/projects' : '#/home');

const ROUTES = [
  [/^#\/home$/, 'home', () => renderHome],
  [/^#\/files(?:\/(\d+))?$/, 'kosha', () => renderExplorer],
  [/^#\/doc\/(\d+)$/, 'kosha', () => renderDoc],
  [/^#\/bin$/, 'kosha', () => renderBin],
  [/^#\/shares$/, 'kosha', () => renderShares],
  [/^#\/transmittals$/, 'kosha', () => renderTransmittals],
  [/^#\/item\/(\d+)$/, 'boms', () => renderItem],
  [/^#\/boms$/, 'boms', () => renderBoms],
  [/^#\/bom\/(\d+)$/, 'boms', () => renderBom],
  [/^#\/bom-view\/(\d+)$/, 'boms', () => renderBomView],
  [/^#\/machines$/, 'boms', () => renderMachines],
  [/^#\/changes$/, 'changes', () => renderChanges],
  [/^#\/change\/(\d+)$/, 'changes', () => renderChange],
  [/^#\/ecrs$/, 'changes', () => renderRequests],
  [/^#\/ecr\/(\d+)$/, 'changes', () => renderRequest],
  [/^#\/deviations$/, 'deviations', () => renderDeviations],
  [/^#\/deviation\/(\d+)$/, 'deviations', () => renderDeviation],
  [/^#\/library$/, 'library', () => renderLibrary],
  [/^#\/admin$/, 'admin', () => renderAdmin],
  [/^#\/search$/, 'search', () => renderSearch],
  [/^#\/inputs$/, 'inputs', () => renderInputs],
  [/^#\/input\/(\d+)$/, 'inputs', () => renderInput],
  [/^#\/projects$/, 'home', () => renderProjects],
  [/^#\/project\/(\d+)$/, 'home', () => renderProjectTracker],
  [/^#\/ask$/, 'search', () => renderAsk],
  [/^#\/shop$/, 'search', () => renderShop],
];

const root = document.getElementById('app');
let shell = null;
let cleanup = null;
let routeSeq = 0;
let currentKey = 'home';
const rejectedDesktopTokens = new Set();
let lastDesktopToken = '';

// Every view mounts inside the app shell.

function buildShell() {
  const rail = h('nav', { class: 'rail', 'aria-label': 'Main' },
    h('div', { class: 'logo' }, logo(24), h('span', { class: 'logo-name' }, 'VEGAKosha')));
  const links = {};
  for (const [key, label, ic, href] of (isVendor() ? VENDOR_NAV : NAV)) {
    const badge = h('span', { class: 'badge', hidden: true });
    const a = h('a', { href, title: t(NAV_KEY[key], label) }, icon(ic, 18), h('span', null, t(NAV_KEY[key], label)), badge);
    links[key] = { a, badge };
    rail.appendChild(a);
  }
  rail.appendChild(h('div', { class: 'spacer' }));
  if (S.user.role === 'admin' || S.user.role === 'approver') {
    const a = h('a', { href: '#/admin', title: t('nav.admin', 'Admin') }, icon('admin', 18), h('span', null, t('nav.admin', 'Admin')));
    links.admin = { a };
    rail.appendChild(a);
  }

  const titleEl = h('div', { class: 'title' });
  const q = h('input', {
    type: 'search',
    id: 'global-search',
    placeholder: t('top.search', 'Search parts, files, ECOs, or jump to view…'),
    autocomplete: 'off',
  });
  q.addEventListener('keydown', e => {
    if (e.key === 'Enter' && q.value.trim()) location.hash = `#/search?q=${encodeURIComponent(q.value.trim())}`;
  });
  const omniBtn = h('button', {
    type: 'button',
    class: 'omni-kbd',
    id: 'go-to',
    title: t('top.go_to_hint', 'Command palette: jump to any screen, part, file, or view (Ctrl K)'),
    onclick: openPalette,
  }, 'Ctrl K');

  const syncThemeBtn = (theme = currentTheme()) => {
    const dark = isDarkTheme(theme);
    themeBtn.setAttribute('aria-label', dark ? 'Switch to Drafting Light' : 'Switch to Drafting Graphite');
    themeBtn.title = dark ? 'Switch to Drafting Light' : 'Switch to Drafting Graphite';
    themeBtn.innerHTML = '';
    themeBtn.appendChild(icon(dark ? 'sun' : 'moon', 16));
  };
  const themeBtn = h('button', {
    class: 'btn ghost icon',
    type: 'button',
    id: 'theme-toggle',
    onclick: async () => {
      const next = isDarkTheme(currentTheme()) ? 'light' : 'dark';
      applyTheme(next, true);
      syncThemeBtn(next);
      if (S.user) {
        S.user.ui_theme = next;
        try { await post('/api/auth/theme', { theme: next }); } catch (e) { /* keep local */ }
      }
    },
  });
  syncThemeBtn(currentTheme());

  const avatar = h('button', { class: 'avatar', 'aria-label': 'Account menu', title: S.user.full_name }, initials(S.user.full_name));
  avatar.addEventListener('click', () => {
    const r = avatar.getBoundingClientRect();
    contextMenu(r.right - 240, r.bottom + 6, [
      { label: `${S.user.full_name} (${S.user.role})`, icon: 'users', disabled: true },
      '-',
      { label: t('menu.notifications', 'My notifications'), icon: 'bell', run: () => import('./notify.js').then(m => m.myNotifications()) },
      ...(can('approver') && S.features?.standin_delegation ? [{ label: t('menu.standin', 'Stand-in while I am away'), icon: 'users', run: delegateDialog }] : []),
      { label: `${t('menu.theme', 'Theme')}: ${themeLabel(currentTheme())}`, icon: 'theme', run: themeDialog },
      { label: t('menu.language', 'Language'), icon: 'info', run: languageDialog },
      ...(isVendor() ? [] : [{ label: t('menu.tour', 'Take the tour'), icon: 'play', run: () => startTour().catch(fail) }]),
      { label: t('menu.password', 'Change password'), icon: 'checkout', run: changePassword },
      ...(can('engineer') && S.user.kind !== 'vendor' ? [{ label: t('menu.shares', 'My share links'), icon: 'link', run: () => { location.hash = '#/shares'; } }, ...(S.features?.transmittals ? [{ label: t('menu.transmittals', 'Transmittals'), icon: 'external', run: () => { location.hash = '#/transmittals'; } }] : [])] : []),
      { label: t('menu.twostep', 'Two-step sign-in'), icon: 'checkin', run: () => import('./twostep.js').then(m => m.twoStepDialog()).catch(fail) },
      { label: t('menu.signout', 'Sign out'), icon: 'logout', run: () => logout() },
    ]);
  });

  const top = h('header', { class: 'topbar' },
    titleEl,
    h('div', { class: 'search' },
      h('label', { for: 'global-search', class: 'sr-only' }, 'Search VEGAKosha'),
      icon('search', 15),
      q,
      omniBtn),
    askEntry(q),
    h('div', { class: 'topbar-right' },
      themeBtn,
      h('button', { class: 'btn ghost icon', id: 'help-btn', 'aria-label': t('top.help', 'Keyboard shortcuts & help (? / F1)'), title: t('top.help', 'Keyboard shortcuts & help (? / F1)'), onclick: () => helpDialog(currentKey) }, icon('help', 16)),
      notificationBell(),
      avatar));

  const page = h('main', { class: 'page', id: 'page', tabindex: '-1' });
  const app = h('div', { class: 'app' }, rail, h('div', { class: 'main' }, top, page, pinStrip()));
  mount(root, app);
  shell = { links, titleEl, page, q };
  refreshBadges();
  const list = (isVendor() ? VENDOR_NAV : NAV).map(([key, label, ic, href]) => [t(NAV_KEY[key], label), ic, href]);
  if (S.user.role === 'admin' || S.user.role === 'approver') list.push([t('nav.admin', 'Admin'), 'admin', '#/admin']);
  if (can('engineer') && !isVendor()) list.push(
    ...(S.features?.transmittals ? [['Transmittals', 'external', '#/transmittals']] : []),
    ['My share links', 'link', '#/shares'],
    ...(S.features?.ecrs ? [['Change requests', 'change', '#/ecrs']] : []),
    ['Projects', 'layers', '#/projects'],
    ['Recycle bin', 'trash', '#/bin']);
  if (!isVendor()) list.push([t('shop.title', 'Shop view'), 'qr', '#/shop']);
  setScreens(list);
  maybeStartTour();
}

// The workbench (language, favourites) and the locale load before the shell is drawn, so its words are right at once.
let shellPromise = null;
async function ensureShell() {
  if (shell) return;
  if (!shellPromise) {
    shellPromise = (async () => { await loadWorkbench(); await loadLocale(); if (!shell) buildShell(); })()
      .finally(() => { shellPromise = null; });
  }
  await shellPromise;
}

async function refreshBadges() {
  if (!shell || isVendor()) return;
  try {
    const d = await api('GET', '/api/dashboard', undefined, { background: true });
    const set = (key, n) => { const l = shell.links[key]; if (l && l.badge) { l.badge.hidden = !n; l.badge.textContent = n; } };
    set('changes', d.approvals.length);
    set('home', d.checked_out.length);
    set('deviations', (await get('/api/deviations/summary')).waiting_for_me);
  } catch (e) { /* ignore */ }
}
setInterval(refreshBadges, 60000);
window.addEventListener('kosha:changed', () => setTimeout(refreshBadges, 300));

// Live updates: one server-sent events connection per tab. Only event names and record ids arrive; when something
// another person did touches the page on screen, a bar offers to refresh it (the page is never redrawn under the
// user's hands).
let live = null;
let liveRetry = null;
const LIST_PAGES = new Set(['home', 'files', 'boms', 'changes', 'ecrs', 'deviations', 'inputs', 'projects']);
const PAGE_ID = { doc: 'document_id', item: 'item_id', bom: 'bom_id', change: 'change_id', ecr: 'change_request_id',
  deviation: 'deviation_id' };

function touchesPage(ev) {
  const [, page, id] = (location.hash || '').split('?')[0].match(/^#\/(\w+)(?:\/(\d+))?/) || [];
  if (!page) return false;
  if (LIST_PAGES.has(page) && !id) return true;
  if (page === 'files') return true;
  const key = PAGE_ID[page];
  return Boolean(key && id && String(ev[key]) === id);
}

function liveBar() {
  if (!shell || shell.page.querySelector('.live-bar')) return;
  const bar = h('div', { class: 'banner info live-bar', role: 'status' },
    h('span', null, 'Someone else changed something on this page.'),
    h('button', { class: 'btn sm', onClick: () => { bar.remove(); route(); } }, 'Refresh'),
    h('button', { class: 'btn sm ghost', title: 'Keep what is on screen', onClick: () => bar.remove() }, 'Not now'));
  shell.page.prepend(bar);
}

function startLive() {
  if ((live && live.readyState !== EventSource.CLOSED) || !S.token || isVendor() || typeof EventSource === 'undefined') return;
  live = new EventSource(`/api/events/stream?access_token=${encodeURIComponent(S.token)}`);
  window.koshaLive = live;
  const onEvent = e => {
    let ev = {};
    try { ev = JSON.parse(e.data); } catch (err) { return; }
    if (S.user && ev.user_id === S.user.id) return;        // this person's own actions already refreshed the page
    window.dispatchEvent(new CustomEvent('kosha:live', { detail: ev }));
    window.dispatchEvent(new Event('kosha:changed'));
    if (touchesPage(ev) && !document.querySelector('dialog[open]')) liveBar();
  };
  for (const name of LIVE_EVENTS) live.addEventListener(name, onEvent);
  live.onerror = () => {
    if (live && live.readyState === EventSource.CLOSED) {     // refused (signed out, server restarting): try later
      live = null; window.koshaLive = null;
      clearTimeout(liveRetry);
      if (S.token) liveRetry = setTimeout(startLive, 60000);
    }
  };
}
const LIVE_EVENTS = ['item.created', 'item.updated', 'file.checked_in', 'file.checked_out', 'file.undo_checkout',
  'file.renamed', 'file.moved', 'file.deleted', 'folder.created', 'folder.renamed', 'folder.moved', 'folder.deleted',
  'copy_tree.completed', 'revision.released', 'revision.obsoleted', 'bom.released', 'ecr.raised', 'eco.submitted',
  'eco.approved', 'eco.implemented', 'deviation.approved', 'comment.added'];

export function setTitle(t) { if (shell) shell.titleEl.textContent = t; document.title = `${t} | VEGAKosha`; recordRecent(location.hash, t); }

function changePassword() {
  import('./core.js').then(({ dialog, h: hh, post: pp, toast: tt }) => {
    const cur = hh('input', { class: 'input', type: 'password', autocomplete: 'current-password' });
    const nw = hh('input', { class: 'input', type: 'password', autocomplete: 'new-password' });
    dialog({ title: 'Change password', body: [hh('div', { class: 'field' }, hh('label', null, 'Current password'), cur),
      hh('div', { class: 'field' }, hh('label', null, 'New password'), nw, hh('span', { class: 'hint' }, 'At least 10 characters. Not your user name and not a common password. You stay signed in here; VEGAKosha signs you out everywhere else.'))],
    actions: [{ label: 'Cancel' }, { label: 'Change', primary: true, onClick: async () => {
      const r = await pp('/api/auth/password', { current: cur.value, new: nw.value });
      if (r.token) { S.token = r.token; localStorage.setItem('kosha.token', r.token); }
      tt('Password changed. Other sessions were signed out.', 'ok');
    } }] });
  });
}

function signedIn(r) {
  S.token = r.token; S.user = r.user;
  S.features = r.features || {};
  S.defaultTheme = r.default_theme || 'system';
  rejectedDesktopTokens.delete(r.token);
  sessionStorage.removeItem('kosha.signed_out');
  applyTheme(currentTheme());
  localStorage.setItem('kosha.token', r.token);
  syncAuthToDesktop(r.user?.username, r.token);
  shell = null;
  location.hash = store('lastRoute') && store('lastRoute') !== '#/login' && !isVendor() ? store('lastRoute') : homeRoute();
  route();
}

function renderLogin(message = '') {
  shell = null;
  const user = h('input', { class: 'input', id: 'u', autocomplete: 'username', required: true });
  const pw = h('input', { class: 'input', id: 'p', type: 'password', autocomplete: 'current-password', required: true });
  const shown = message || (sessionStorage.getItem('kosha.expired') ? 'Your session ended. Please sign in again.' : '');
  const err = h('div', { class: 'banner err', role: 'alert', hidden: !shown }, shown ? icon('warn') : null, shown ? h('span', null, shown) : null);
  sessionStorage.removeItem('kosha.expired');
  const btn = h('button', { class: 'btn primary login-submit', type: 'submit' }, 'Sign in');
  const subtitle = h('p', { class: 'muted login-subtitle' }, 'Use the account your VEGAKosha administrator gave you.');
  const choices = h('div', { class: 'col', style: { gap: '16px' }, hidden: true });
  const pwToggle = h('button', {
    class: 'pw-toggle', type: 'button', 'aria-label': 'Show password', 'aria-pressed': 'false',
    onclick: () => {
      const show = pw.type === 'password';
      pw.type = show ? 'text' : 'password';
      pwToggle.textContent = show ? 'Hide' : 'Show';
      pwToggle.setAttribute('aria-pressed', String(show));
      pwToggle.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
    },
  }, 'Show');
  const form = h('form', { novalidate: true },
    h('div', null, h('h1', { class: 'login-title' }, 'Sign in'), subtitle),
    err,
    choices,
    h('div', { class: 'field' }, h('label', { for: 'u' }, 'User name'), user),
    h('div', { class: 'field' }, h('label', { for: 'p' }, 'Password'), h('div', { class: 'pw-wrap' }, pw, pwToggle)),
    btn);
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const username = user.value.trim();
    if (!username || !pw.value) {
      err.hidden = false;
      mount(err, icon('warn'), h('span', null, 'Enter both your user name and password.'));
      (!username ? user : pw).focus();
      return;
    }
    btn.disabled = true;
    btn.textContent = 'Signing in…';
    try {
      const r = await api('POST', '/api/auth/login', { username, password: pw.value });
      if (r.two_step) {          // the password was right; now the code from the phone
        const m = await import('./twostep.js');
        m.secondStep(form.parentElement, r, ans => { signedIn(ans); if (ans.recovery_codes) m.recoveryDialog(ans.recovery_codes); });
        return;
      }
      signedIn(r);
    } catch (ex) {
      let msg = ex.message;
      if (ex.code === 'sign_in_paused' && ex.data && ex.data.retry_at) {
        const at = new Date(ex.data.retry_at).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
        msg = `${msg} (You can try again at ${at}.)`;
      }
      err.hidden = false; mount(err, icon('warn'), h('span', null, msg));
    } finally {
      btn.disabled = false;
      btn.textContent = 'Sign in';
    }
  });
  const isDark = document.documentElement.classList.contains('cds-theme-zone-g90');
  mount(root, h('div', { class: 'login' },
    h('div', { class: 'login-card' },
      h('div', { class: 'login-brand' },
        h('img', { class: 'login-logo', src: isDark ? '/static/brand/kosha-logo-dark.svg?v=20261206h' : '/static/brand/kosha-logo-primary.svg?v=20261206h', alt: 'VEGAKosha', width: 168, height: 40 }),
        h('span', { class: 'wordmark' }, 'PLM')),
      form,
      h('div', { class: 'login-foot' },
        'VEGAKosha PLM · ',
        h('a', { href: '/privacy', target: '_blank', rel: 'noopener' }, 'Privacy'),
        ' · ',
        h('a', { href: '/terms', target: '_blank', rel: 'noopener' }, 'Terms')))));
  providerChoices(choices, subtitle);
  setTimeout(() => user.focus(), 50);
}

// Back from a redirect sign-in (OpenID Connect): the server put a one-time ticket, or why it failed, in the address.
async function returnFromSso(hash) {
  const ticket = hash.match(/^#\/sso\/([\w-]+)$/);
  const failed = hash.match(/^#\/sso-error\/(\w+)$/);
  if (!ticket && !failed) return false;
  history.replaceState(null, '', '#/login');      // the ticket works once; keep it out of the history
  if (failed) {
    if (S.token) { toast(ssoErrorText(failed[1]), 'err'); location.hash = '#/home'; } else renderLogin(ssoErrorText(failed[1]));
    return true;
  }
  try {
    signedIn(await finishSso(ticket[1]));
  } catch (e) {
    if (S.token) { toast(e.message, 'err'); location.hash = '#/home'; } else renderLogin(e.message);
  }
  return true;
}

async function route() {
  closeMenu();
  closeViewer();
  document.querySelectorAll('dialog[open]').forEach(d => { d.close(); d.remove(); });
  const hash = location.hash || '#/home';
  if (await returnFromSso(hash)) return;
  if (hash.startsWith('#/invite/')) {
    shell = null;
    await renderInvitePage(root, hash.slice(9).split('?')[0], signedIn);
    return;
  }
  if (hash.startsWith('#/share/')) {          // a share link opened by someone outside the company: no sign-in
    shell = null;
    await renderShareOutside(root, hash.slice(8).split('?')[0]);
    return;
  }
  // changing the hash routes again and draws the sign-in form then; drawing it here as well made it appear twice,
  // and what someone typed into the first one was lost
  if (!S.token && !sessionStorage.getItem('kosha.signed_out')) {
    const desktopAuth = await fetchDesktopAuth();
    if (desktopAuth && desktopAuth.token && !rejectedDesktopTokens.has(desktopAuth.token)) {
      S.token = desktopAuth.token;
      lastDesktopToken = desktopAuth.token;
      localStorage.setItem('kosha.token', desktopAuth.token);
    }
  }
  if (!S.token) { document.getElementById('tour')?.remove(); if (hash !== '#/login') location.hash = '#/login'; else renderLogin(); return; }
  if (hash === '#/login') { location.hash = homeRoute(); return; }
  if (!S.user) {
    const tokenUsed = S.token;
    try {
      const me = await get('/api/auth/me');
      S.user = me.user;
      S.features = me.features || {};
      S.defaultTheme = me.default_theme || 'system';
      applyTheme(currentTheme());    // the account's choice wins over the one remembered in this browser
      syncAuthToDesktop(S.user?.username, S.token);
    } catch (e) {
      if (tokenUsed) {
        rejectedDesktopTokens.add(tokenUsed);
        if (tokenUsed === lastDesktopToken && shouldProbeDesktopBridge()) {
          fetch('http://127.0.0.1:47321/auth/signout', { method: 'POST', mode: 'cors', keepalive: true }).catch(() => {});
        }
      }
      if (!S.token) {
        if (location.hash === '#/login') renderLogin();
        else location.hash = '#/login';
      }
      return;
    }
  }
  await ensureShell();
  startLive();
  startBridge();
  const [path, query] = hash.split('?');
  if (isVendor() && !VENDOR_ROUTES.has((path.match(/^#\/(\w+)/) || [])[1])) { location.hash = '#/projects'; return; }
  const params = Object.fromEntries(new URLSearchParams(query || ''));
  for (const [re, key, loader] of ROUTES) {
    const m = path.match(re);
    if (!m) continue;
    const prevKey = currentKey;
    const prevCleanup = cleanup;
    const prevViews = [...shell.page.querySelectorAll(':scope > .route-view')];
    for (const [k, l] of Object.entries(shell.links)) l.a.classList.toggle('active', k === key);
    currentKey = path.startsWith('#/shop') ? 'shop' : key;
    store('lastRoute', hash);

    const seq = ++routeSeq;
    const sameModule = prevKey === key && prevViews.length > 0;
    if (sameModule) {
      cleanup = null;
      if (typeof prevCleanup === 'function') { try { prevCleanup(); } catch (e) { /* ignore */ } }
    }

    const container = h('div', { class: sameModule ? 'route-view' : 'route-view route-staging' });
    if (sameModule) {
      mount(shell.page, container);
      shell.page.scrollTop = 0;
    } else {
      shell.page.appendChild(container);
    }

    try {
      const done = await loader()(container, m.slice(1), params, { setTitle });
      if (seq === routeSeq) {
        if (!sameModule) {
          if (typeof prevCleanup === 'function') { try { prevCleanup(); } catch (e) { /* ignore */ } }
          for (const pv of prevViews) pv.remove();
          container.classList.remove('route-staging');
          shell.page.scrollTop = 0;
        }
        cleanup = done;
      } else {
        container.remove();
        if (typeof done === 'function') { try { done(); } catch (e) { /* ignore */ } }
      }
    } catch (e) {
      container.remove();
      if (seq === routeSeq) fail(e);
    }
    return;
  }
  location.hash = '#/home';
}

window.addEventListener('hashchange', route);
document.addEventListener('keydown', e => {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 'k' || e.key === 'K') && shell && S.wb) {
    e.preventDefault(); openPalette(); return;
  }
  if (e.key === 'F1' && shell) { e.preventDefault(); helpDialog(currentKey); return; }
  if (e.key === '?' && shell && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) {
    e.preventDefault(); helpDialog(currentKey); return;
  }
  if (e.key === '/' && shell && !['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) {
    e.preventDefault(); shell.q.focus(); shell.q.select();
  }
});
route();
export { refreshBadges, toast };
