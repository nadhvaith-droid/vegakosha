// SPDX-License-Identifier: AGPL-3.0-or-later
// Sign-in page extras: "Sign in with ..." buttons for redirect providers (OpenID Connect) and the round trip back.
import { h, api } from './core.js';

const SSO_ERRORS = {
  expired: 'This sign-in has expired or was started in another browser window. Nothing was changed. Please try again.',
  unavailable: 'This way of signing in is not available right now. Sign in with your user name and password, or ask your VEGAKosha administrator.',
  busy: 'Too many sign-ins were started from your network address. Wait a few minutes and try again.',
};

export function ssoErrorText(code) {
  return SSO_ERRORS[code] || SSO_ERRORS.unavailable;
}

// Fill `box` with a button per redirect provider and say whose passwords the form accepts.
export async function providerChoices(box, subtitle) {
  let r;
  try { r = await api('GET', '/api/auth/providers', undefined, { background: true }); } catch (e) { return; }
  if (r.directory_passwords && r.directory_passwords.length) {
    subtitle.textContent = `Use your ${r.directory_passwords.join(' or ')} user name and password, or the VEGAKosha account your administrator gave you.`;
  }
  if (!r.redirect || !r.redirect.length) return;
  box.hidden = false;
  box.append(
    h('div', { class: 'sso' }, r.redirect.map(p => h('a', { class: 'btn', href: `/api/auth/sso/${encodeURIComponent(p.id)}/start` }, `Sign in with ${p.label}`))),
    h('div', { class: 'or' }, 'or use your user name and password'));
}

// Redeem the one-time ticket the server put in the address after a redirect sign-in.
export function finishSso(ticket) {
  return api('POST', '/api/auth/sso/finish', { ticket });
}

// Render freshman recruit invite page (#/invite/<token>).
export async function renderInvitePage(root, token, onSignedIn) {
  const { mount } = await import('./core.js');
  let info;
  try {
    info = await api('GET', `/api/invites/preview?token=${encodeURIComponent(token)}`, undefined, { background: true });
  } catch {
    info = { valid: false };
  }
  let providers = [];
  try {
    providers = (await api('GET', '/api/auth/providers', undefined, { background: true })).redirect || [];
  } catch { /* ignore */ }

  if (!info.valid) {
    mount(root, h('div', { class: 'login' },
      h('div', { class: 'login-card' },
        h('h1', { class: 'login-title' }, 'Invite link expired'),
        h('p', { class: 'muted' }, 'This invite token is invalid, revoked, or has reached its use limit. Ask your subsystem lead for a new link.'),
        h('a', { class: 'btn primary', href: '#/login' }, 'Back to sign in'))));
    return;
  }

  const user = h('input', { class: 'input', autocomplete: 'username', required: true });
  const name = h('input', { class: 'input', placeholder: 'Full name' });
  const email = h('input', { class: 'input', type: 'email', placeholder: 'student@university.edu' });
  const pw = h('input', { class: 'input', type: 'password', autocomplete: 'new-password', required: true });
  const err = h('div', { class: 'banner err', hidden: true });
  const form = h('form', {
    onsubmit: async e => {
      e.preventDefault();
      err.hidden = true;
      try {
        const res = await api('POST', '/api/invites/accept', {
          token, username: user.value.trim(), full_name: name.value.trim(),
          email: email.value.trim(), password: pw.value,
        });
        onSignedIn(res);
      } catch (ex) {
        err.textContent = ex.message || 'Could not create account.';
        err.hidden = false;
      }
    },
  },
    h('h1', { class: 'login-title' }, 'Join team on VEGAKosha'),
    h('p', { class: 'muted' }, `${info.label} · Role: ${info.role} (${info.remaining_uses} spot(s) remaining)`),
    providers.length ? h('div', { class: 'sso', style: { marginBottom: '12px' } },
      providers.map(p => h('a', {
        class: 'btn primary',
        href: `/api/auth/sso/${encodeURIComponent(p.id)}/start?invite=${encodeURIComponent(token)}`,
      }, `Join with ${p.label}`)),
      h('div', { class: 'or' }, 'or create a local account')) : null,
    err,
    h('div', { class: 'field' }, h('label', null, 'Full name'), name),
    h('div', { class: 'field' }, h('label', null, 'Email'), email),
    h('div', { class: 'field' }, h('label', null, 'Username'), user),
    h('div', { class: 'field' }, h('label', null, 'Password'), pw),
    h('button', { class: 'btn primary login-submit', type: 'submit' }, 'Join VEGAKosha'));

  mount(root, h('div', { class: 'login' }, h('div', { class: 'login-card' }, form)));
}
