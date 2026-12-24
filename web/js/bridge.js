// SPDX-License-Identifier: AGPL-3.0-or-later
// Live localhost bridge to VEGAKosha Desktop (127.0.0.1:47321) for 1:1 C:\Kosha\ mirror continuity.

const HTTP_BASE = 'http://127.0.0.1:47321';
const WS_URL = 'ws://127.0.0.1:47321/workspace/events';
const BRIDGE_FLAG = 'kosha.desktop_bridge';

export function shouldProbeDesktopBridge() {
  if (typeof window !== 'undefined' && window.chrome?.webview) return true;
  try { return localStorage.getItem(BRIDGE_FLAG) === '1'; } catch (e) { return false; }
}

function setBridgeFlag(on) {
  try {
    if (on) localStorage.setItem(BRIDGE_FLAG, '1');
    else localStorage.removeItem(BRIDGE_FLAG);
  } catch (e) { /* ignore */ }
}

const state = {
  connected: false,
  workspaceRoot: 'C:\\Kosha',
  files: [],
  ws: null,
  retryTimer: null,
  started: false,
};

function normRel(p) {
  return (p || '').replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
}

function emit() {
  window.dispatchEvent(new CustomEvent('kosha:local-changed', {
    detail: { connected: state.connected, workspaceRoot: state.workspaceRoot, files: state.files },
  }));
}

async function fetchStatus() {
  try {
    const res = await fetch(`${HTTP_BASE}/workspace/status`, { mode: 'cors' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    state.connected = !!data.connected;
    state.workspaceRoot = data.workspace_root || 'C:\\Kosha';
    state.files = Array.isArray(data.files) ? data.files : [];
    setBridgeFlag(true);
    emit();
    return true;
  } catch (e) {
    setBridgeFlag(false);
    if (state.connected) {
      state.connected = false;
      state.files = [];
      emit();
    }
    return false;
  }
}

function connectWs() {
  if (typeof WebSocket === 'undefined') return;
  if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) return;
  try {
    const ws = new WebSocket(WS_URL);
    state.ws = ws;
    ws.onopen = () => {
      state.connected = true;
      emit();
    };
    ws.onmessage = ev => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === 'workspace_changed') {
          state.connected = true;
          if (msg.workspace_root) state.workspaceRoot = msg.workspace_root;
          if (Array.isArray(msg.files)) state.files = msg.files;
          emit();
        }
      } catch (e) { /* ignore malformed frame */ }
    };
    ws.onclose = () => {
      state.ws = null;
      if (state.connected) {
        state.connected = false;
        emit();
      }
      clearTimeout(state.retryTimer);
      state.retryTimer = setTimeout(() => {
        fetchStatus().then(ok => { if (ok) connectWs(); });
      }, 8000);
    };
    ws.onerror = () => {
      try { ws.close(); } catch (e) { /* ignore */ }
    };
  } catch (e) { /* ignore */ }
}

export function startBridge(force = false) {
  if (!force && !shouldProbeDesktopBridge()) return;
  if (state.started && !force) return;
  state.started = true;
  fetchStatus().then(ok => {
    if (ok) connectWs();
    else {
      state.started = false;
    }
  });
}

export function isBridgeConnected() {
  return state.connected;
}

export function getWorkspaceRoot() {
  return state.workspaceRoot;
}

export function allLocalFiles() {
  return state.files;
}

export function allDirtyLocalFiles() {
  return state.files.filter(f => f.status === 'local_only' || f.status === 'modified_locally');
}

export function localFilesForFolder(folderRelPath) {
  const target = normRel(folderRelPath).toLowerCase();
  return state.files.filter(f => normRel(f.folder_path).toLowerCase() === target);
}

export function localStatusFor(relPath) {
  const target = normRel(relPath).toLowerCase();
  return state.files.find(f => normRel(f.relative_path).toLowerCase() === target) || null;
}

export async function syncNow() {
  const res = await fetch(`${HTTP_BASE}/workspace/sync`, {
    method: 'POST',
    mode: 'cors',
    headers: { 'Content-Type': 'application/json' },
    body: '{}',
  });
  if (!res.ok) throw new Error(`Sync failed (${res.status})`);
  await fetchStatus();
  return res.json();
}

export async function createFromTemplate(folderPath, filename, open = true) {
  const res = await fetch(`${HTTP_BASE}/workspace/create-from-template`, {
    method: 'POST',
    mode: 'cors',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ folder_path: normRel(folderPath), filename, open }),
  });
  const data = await res.json();
  if (!res.ok || !data.ok) throw new Error(data.error || 'Could not create file from template');
  await fetchStatus();
  return data;
}

export async function openInApp(relativePath, writable = false) {
  const res = await fetch(`${HTTP_BASE}/workspace/open`, {
    method: 'POST',
    mode: 'cors',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ relative_path: normRel(relativePath), writable }),
  });
  const data = await res.json();
  if (!res.ok || !data.ok) throw new Error(data.error || 'Could not open local file');
  return data;
}

export async function readLocalFile(relativePath, filename) {
  const res = await fetch(`${HTTP_BASE}/workspace/file?path=${encodeURIComponent(normRel(relativePath))}`, { mode: 'cors' });
  if (!res.ok) throw new Error(`Could not read ${relativePath} from local workspace`);
  const blob = await res.blob();
  return new File([blob], filename || relativePath.split('/').pop() || 'file');
}

export async function markSynced(relativePath, documentId, versionNum = 1, writable = false) {
  const res = await fetch(`${HTTP_BASE}/workspace/mark-synced`, {
    method: 'POST',
    mode: 'cors',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ relative_path: normRel(relativePath), document_id: documentId, version_num: versionNum, writable }),
  });
  if (!res.ok) return false;
  await fetchStatus();
  return true;
}

export async function syncSandboxToDisk(manifest, token) {
  const res = await fetch(`${HTTP_BASE}/workspace/sync-sandbox`, {
    method: 'POST',
    mode: 'cors',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      relative_root: manifest.relative_root,
      server_url: window.location.origin,
      token,
      files: manifest.files || [],
    }),
  });
  const data = await res.json();
  if (!res.ok || !data.ok) throw new Error(data.error || 'Could not sync sandbox');
  await fetchStatus();
  return data;
}

export async function syncAuthToDesktop(username, token) {
  if (!token || !shouldProbeDesktopBridge()) return false;
  try {
    const res = await fetch(`${HTTP_BASE}/auth/sync`, {
      method: 'POST',
      mode: 'cors',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        server_url: window.location.origin,
        username: username || '',
        token,
      }),
    });
    if (res.ok) setBridgeFlag(true);
    return res.ok;
  } catch (e) {
    return false;
  }
}

export async function fetchDesktopAuth() {
  if (!shouldProbeDesktopBridge()) return null;
  try {
    const res = await fetch(`${HTTP_BASE}/auth/session`, { mode: 'cors' });
    if (!res.ok) return null;
    const data = await res.json();
    setBridgeFlag(true);
    if (!data.signed_in || !data.token) return null;
    const srv = (data.server_url || '').replace(/\/+$/, '').toLowerCase();
    const cur = window.location.origin.replace(/\/+$/, '').toLowerCase();
    if (srv && srv !== cur) return null;
    return data;
  } catch (e) {
    setBridgeFlag(false);
    return null;
  }
}
