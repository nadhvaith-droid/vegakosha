// SPDX-License-Identifier: Apache-2.0
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Kosha.Desktop.Core;

namespace Kosha.Desktop
{
    /// <summary>
    /// Localhost HTTP + WebSocket bridge (127.0.0.1:47321) and continuous server SSE mirror listener.
    /// Bridges VEGAKosha Web Explorer directly to C:\Kosha\ and native design apps (SolidWorks, KiCad, Word, Excel).
    /// </summary>
    sealed class LocalBridgeServer : IDisposable
    {
        public const int DefaultPort = 47321;

        readonly DesktopApp app;
        readonly WorkspaceStateStore stateStore;
        readonly MirrorReconciler reconciler;
        readonly WorkspaceWatcher watcher;
        readonly HttpListener listener;
        readonly CancellationTokenSource cts = new CancellationTokenSource();
        readonly ConcurrentDictionary<Guid, WebSocket> sockets = new ConcurrentDictionary<Guid, WebSocket>();
        readonly HttpClient sseHttp = new HttpClient { Timeout = Timeout.InfiniteTimeSpan };

        public LocalBridgeServer(DesktopApp app, int port = DefaultPort)
        {
            this.app = app;
            var root = string.IsNullOrWhiteSpace(app.Settings.WorkspaceRoot) ? @"C:\Kosha" : app.Settings.WorkspaceRoot;
            Directory.CreateDirectory(root);
            stateStore = new WorkspaceStateStore();
            reconciler = new MirrorReconciler(root, stateStore);
            watcher = new WorkspaceWatcher(root, debounceMs: 250);
            watcher.Changed += OnDiskChanged;

            listener = new HttpListener();
            listener.Prefixes.Add($"http://127.0.0.1:{port}/");
            try
            {
                listener.Start();
                _ = Task.Run(() => AcceptLoopAsync(cts.Token));
            }
            catch (Exception)
            {
                // Port already in use by another instance
            }
            _ = Task.Run(() => ServerSseLoopAsync(cts.Token));
        }

        void OnDiskChanged(IReadOnlyList<string> paths)
        {
            BroadcastWorkspaceUpdate("disk_changed", paths);
        }

        void BroadcastWorkspaceUpdate(string reason, IEnumerable<string> paths = null)
        {
            try
            {
                var files = reconciler.ScanWorkspace();
                var payload = JsonSerializer.Serialize(new
                {
                    type = "workspace_changed",
                    reason,
                    workspace_root = reconciler.WorkspaceRoot,
                    changed_paths = paths?.ToArray() ?? Array.Empty<string>(),
                    files = files.Select(f => new
                    {
                        relative_path = f.RelativePath,
                        full_path = f.FullPath,
                        filename = f.FileName,
                        folder_path = f.FolderRelativePath,
                        status = f.Status,
                        document_id = f.DocumentId,
                        size_bytes = f.SizeBytes,
                        modified_utc = f.ModifiedUtc,
                    }),
                });
                var bytes = Encoding.UTF8.GetBytes(payload);
                foreach (var kv in sockets.ToArray())
                {
                    if (kv.Value.State != WebSocketState.Open)
                    {
                        sockets.TryRemove(kv.Key, out _);
                        continue;
                    }
                    _ = kv.Value.SendAsync(new ArraySegment<byte>(bytes), WebSocketMessageType.Text, true, cts.Token)
                        .ContinueWith(t => { if (t.IsFaulted) sockets.TryRemove(kv.Key, out _); });
                }
            }
            catch (Exception) { }
        }

        async Task AcceptLoopAsync(CancellationToken ct)
        {
            while (!ct.IsCancellationRequested && listener.IsListening)
            {
                HttpListenerContext ctx;
                try { ctx = await listener.GetContextAsync().ConfigureAwait(false); }
                catch (Exception) { break; }
                _ = Task.Run(() => HandleContextAsync(ctx, ct));
            }
        }

        async Task HandleContextAsync(HttpListenerContext ctx, CancellationToken ct)
        {
            var req = ctx.Request;
            var res = ctx.Response;
            AddCors(req, res);

            if (string.Equals(req.HttpMethod, "OPTIONS", StringComparison.OrdinalIgnoreCase))
            {
                res.StatusCode = 204;
                res.Close();
                return;
            }

            var path = (req.Url?.AbsolutePath ?? "/").TrimEnd('/').ToLowerInvariant();
            try
            {
                if (path == "/workspace/events" && req.IsWebSocketRequest)
                {
                    var wsCtx = await ctx.AcceptWebSocketAsync(null).ConfigureAwait(false);
                    var id = Guid.NewGuid();
                    sockets[id] = wsCtx.WebSocket;
                    BroadcastWorkspaceUpdate("connected");
                    await KeepSocketOpenAsync(id, wsCtx.WebSocket, ct).ConfigureAwait(false);
                    return;
                }

                if (path == "/app/navigate" && req.HttpMethod == "POST")
                {
                    using var doc = await JsonDocument.ParseAsync(req.InputStream, cancellationToken: ct).ConfigureAwait(false);
                    var url = doc.RootElement.TryGetProperty("url", out var u) ? u.GetString() : "";
                    app.OnNavigateRequested?.Invoke(url ?? "");
                    await WriteJsonAsync(res, 200, new { ok = true, url }).ConfigureAwait(false);
                    return;
                }

                if (path == "/auth/session" && req.HttpMethod == "GET")
                {
                    app.ReloadSettings();
                    var signedIn = !string.IsNullOrWhiteSpace(app.Settings.Token);
                    await WriteJsonAsync(res, 200, new
                    {
                        signed_in = signedIn,
                        server_url = app.Settings.ServerUrl ?? "",
                        username = app.Settings.Username ?? "",
                        token = signedIn ? app.Settings.Token : "",
                    }).ConfigureAwait(false);
                    return;
                }

                if (path == "/auth/sync" && req.HttpMethod == "POST")
                {
                    using var doc = await JsonDocument.ParseAsync(req.InputStream, cancellationToken: ct).ConfigureAwait(false);
                    var root = doc.RootElement;
                    var srv = root.TryGetProperty("server_url", out var su) ? su.GetString() : "";
                    var user = root.TryGetProperty("username", out var un) ? un.GetString() : "";
                    var tok = root.TryGetProperty("token", out var tk) ? tk.GetString() : "";
                    if (string.IsNullOrWhiteSpace(tok))
                    {
                        await WriteJsonAsync(res, 400, new { ok = false, error = "token required" }).ConfigureAwait(false);
                        return;
                    }
                    if (!string.IsNullOrWhiteSpace(srv)) app.Settings.ServerUrl = srv.Trim().TrimEnd('/');
                    if (!string.IsNullOrWhiteSpace(user)) app.Settings.Username = user.Trim();
                    app.Settings.Token = tok.Trim();
                    app.SaveSettings();
                    await WriteJsonAsync(res, 200, new { ok = true, username = app.Settings.Username }).ConfigureAwait(false);
                    return;
                }

                if (path == "/auth/signout" && req.HttpMethod == "POST")
                {
                    app.Session.SignOut();
                    app.SaveSettings();
                    await WriteJsonAsync(res, 200, new { ok = true }).ConfigureAwait(false);
                    return;
                }

                if (path == "/workspace/status" && req.HttpMethod == "GET")
                {
                    var files = reconciler.ScanWorkspace();
                    await WriteJsonAsync(res, 200, new
                    {
                        connected = true,
                        workspace_root = reconciler.WorkspaceRoot,
                        state_dir = WorkspaceStateStore.DefaultStateFolder,
                        files = files.Select(f => new
                        {
                            relative_path = f.RelativePath,
                            full_path = f.FullPath,
                            filename = f.FileName,
                            folder_path = f.FolderRelativePath,
                            status = f.Status,
                            document_id = f.DocumentId,
                            size_bytes = f.SizeBytes,
                            modified_utc = f.ModifiedUtc,
                        }),
                    }).ConfigureAwait(false);
                    return;
                }

                if (path == "/workspace/create-from-template" && req.HttpMethod == "POST")
                {
                    using var doc = await JsonDocument.ParseAsync(req.InputStream, cancellationToken: ct).ConfigureAwait(false);
                    var root = doc.RootElement;
                    var folder = root.TryGetProperty("folder_path", out var fp) ? fp.GetString() : "";
                    var fileName = root.TryGetProperty("filename", out var fn) ? fn.GetString() : "";
                    var openApp = !root.TryGetProperty("open", out var op) || op.GetBoolean();
                    var full = reconciler.CreateFromTemplate(folder, fileName);
                    if (openApp) LaunchNativeApp(full);
                    BroadcastWorkspaceUpdate("template_created", new[] { WorkspaceStateStore.NormalizeRel(full.Substring(reconciler.WorkspaceRoot.Length)) });
                    await WriteJsonAsync(res, 200, new { ok = true, full_path = full, relative_path = WorkspaceStateStore.NormalizeRel(full.Substring(reconciler.WorkspaceRoot.Length)) }).ConfigureAwait(false);
                    return;
                }

                if (path == "/workspace/open" && req.HttpMethod == "POST")
                {
                    using var doc = await JsonDocument.ParseAsync(req.InputStream, cancellationToken: ct).ConfigureAwait(false);
                    var root = doc.RootElement;
                    var relPath = root.TryGetProperty("relative_path", out var rp) ? rp.GetString() : "";
                    var writable = root.TryGetProperty("writable", out var wr) && wr.GetBoolean();
                    var full = reconciler.ResolveLocalPath(relPath);
                    if (!File.Exists(full))
                    {
                        await WriteJsonAsync(res, 404, new { ok = false, error = "Local file not synced yet. Pull or check out first.", full_path = full }).ConfigureAwait(false);
                        return;
                    }
                    MirrorReconciler.SetReadOnly(full, !writable);
                    LaunchNativeApp(full);
                    await WriteJsonAsync(res, 200, new { ok = true, full_path = full, read_only = !writable }).ConfigureAwait(false);
                    return;
                }

                if (path == "/workspace/sync" && req.HttpMethod == "POST")
                {
                    BroadcastWorkspaceUpdate("manual_sync");
                    await WriteJsonAsync(res, 200, new { ok = true, workspace_root = reconciler.WorkspaceRoot }).ConfigureAwait(false);
                    return;
                }

                if (path == "/workspace/file" && req.HttpMethod == "GET")
                {
                    var relPath = req.QueryString["path"] ?? "";
                    var full = reconciler.ResolveLocalPath(relPath);
                    if (!File.Exists(full))
                    {
                        await WriteJsonAsync(res, 404, new { ok = false, error = "File not found in C:\\Kosha" }).ConfigureAwait(false);
                        return;
                    }
                    var data = File.ReadAllBytes(full);
                    res.StatusCode = 200;
                    res.ContentType = "application/octet-stream";
                    res.ContentLength64 = data.Length;
                    await res.OutputStream.WriteAsync(data, 0, data.Length).ConfigureAwait(false);
                    res.Close();
                    return;
                }

                if (path == "/workspace/mark-synced" && req.HttpMethod == "POST")
                {
                    using var doc = await JsonDocument.ParseAsync(req.InputStream, cancellationToken: ct).ConfigureAwait(false);
                    var root = doc.RootElement;
                    var relPath = root.TryGetProperty("relative_path", out var rp) ? rp.GetString() : "";
                    var docId = root.TryGetProperty("document_id", out var di) ? di.GetInt32() : 0;
                    var verNum = root.TryGetProperty("version_num", out var vn) ? vn.GetInt32() : 1;
                    var writable = root.TryGetProperty("writable", out var wr) && wr.GetBoolean();
                    var full = reconciler.ResolveLocalPath(relPath);
                    if (File.Exists(full))
                    {
                        var bytes = File.ReadAllBytes(full);
                        reconciler.ApplyFileSynced(docId, relPath, bytes, verNum, writable);
                    }
                    BroadcastWorkspaceUpdate("marked_synced", new[] { relPath });
                    await WriteJsonAsync(res, 200, new { ok = true }).ConfigureAwait(false);
                    return;
                }

                if (path == "/workspace/sync-sandbox" && req.HttpMethod == "POST")
                {
                    using var doc = await JsonDocument.ParseAsync(req.InputStream, cancellationToken: ct).ConfigureAwait(false);
                    var root = doc.RootElement;
                    var relRoot = root.TryGetProperty("relative_root", out var rr) ? rr.GetString() : "";
                    var serverUrl = (root.TryGetProperty("server_url", out var su) ? su.GetString() : app.Settings.ServerUrl) ?? "";
                    var token = (root.TryGetProperty("token", out var tk) ? tk.GetString() : app.Settings.Token) ?? "";
                    serverUrl = serverUrl.TrimEnd('/');
                    if (string.IsNullOrWhiteSpace(relRoot))
                    {
                        await WriteJsonAsync(res, 400, new { ok = false, error = "relative_root required" }).ConfigureAwait(false);
                        return;
                    }
                    reconciler.ApplyFolderCreated(relRoot);
                    int synced = 0;
                    if (root.TryGetProperty("files", out var filesEl) && filesEl.ValueKind == JsonValueKind.Array)
                    {
                        using var dl = new HttpClient { Timeout = TimeSpan.FromMinutes(2) };
                        if (!string.IsNullOrEmpty(token))
                            dl.DefaultRequestHeaders.Authorization = new System.Net.Http.Headers.AuthenticationHeaderValue("Bearer", token);
                        foreach (var f in filesEl.EnumerateArray())
                        {
                            var fRel = f.TryGetProperty("relative_path", out var frp) ? frp.GetString() : "";
                            var docId = f.TryGetProperty("document_id", out var fdi) ? fdi.GetInt32() : 0;
                            var verId = f.TryGetProperty("version_id", out var fvi) ? fvi.GetInt32() : 0;
                            if (string.IsNullOrWhiteSpace(fRel) || docId <= 0) continue;
                            var dlUrl = verId > 0
                                ? $"{serverUrl}/api/documents/{docId}/versions/{verId}/download"
                                : $"{serverUrl}/api/documents/{docId}/download";
                            try
                            {
                                var bytes = await dl.GetByteArrayAsync(dlUrl).ConfigureAwait(false);
                                reconciler.ApplyFileSynced(docId, fRel, bytes, verId, checkedOutByMe: true);
                                synced++;
                            }
                            catch (Exception) { }
                        }
                    }
                    BroadcastWorkspaceUpdate("sandbox_synced", new[] { relRoot });
                    await WriteJsonAsync(res, 200, new { ok = true, relative_root = relRoot, synced }).ConfigureAwait(false);
                    return;
                }

                await WriteJsonAsync(res, 404, new { error = "Unknown bridge endpoint" }).ConfigureAwait(false);
            }
            catch (Exception ex)
            {
                try { await WriteJsonAsync(res, 500, new { error = ex.Message }).ConfigureAwait(false); }
                catch (Exception) { }
            }
        }

        async Task KeepSocketOpenAsync(Guid id, WebSocket ws, CancellationToken ct)
        {
            var buf = new byte[1024];
            try
            {
                while (ws.State == WebSocketState.Open && !ct.IsCancellationRequested)
                {
                    var r = await ws.ReceiveAsync(new ArraySegment<byte>(buf), ct).ConfigureAwait(false);
                    if (r.MessageType == WebSocketMessageType.Close) break;
                }
            }
            catch (Exception) { }
            finally
            {
                sockets.TryRemove(id, out _);
                try { ws.Dispose(); } catch (Exception) { }
            }
        }

        async Task ServerSseLoopAsync(CancellationToken ct)
        {
            while (!ct.IsCancellationRequested)
            {
                try
                {
                    var url = (app.Settings.ServerUrl ?? "").TrimEnd('/');
                    var tok = app.Settings.Token ?? "";
                    if (string.IsNullOrEmpty(url) || string.IsNullOrEmpty(tok))
                    {
                        await Task.Delay(5000, ct).ConfigureAwait(false);
                        continue;
                    }
                    using var resp = await sseHttp.GetAsync($"{url}/api/events/stream?access_token={Uri.EscapeDataString(tok)}", HttpCompletionOption.ResponseHeadersRead, ct).ConfigureAwait(false);
                    if (!resp.IsSuccessStatusCode)
                    {
                        await Task.Delay(10000, ct).ConfigureAwait(false);
                        continue;
                    }
                    using var stream = await resp.Content.ReadAsStreamAsync(ct).ConfigureAwait(false);
                    using var reader = new StreamReader(stream, Encoding.UTF8);
                    string curEvent = null;
                    while (!ct.IsCancellationRequested)
                    {
                        var line = await reader.ReadLineAsync().ConfigureAwait(false);
                        if (line == null) break;
                        if (line.StartsWith("event:")) curEvent = line.Substring(6).Trim();
                        else if (line.StartsWith("data:") && !string.IsNullOrEmpty(curEvent))
                        {
                            HandleServerEvent(curEvent, line.Substring(5).Trim());
                            curEvent = null;
                        }
                    }
                }
                catch (OperationCanceledException) { break; }
                catch (Exception)
                {
                    try { await Task.Delay(5000, ct).ConfigureAwait(false); } catch (Exception) { break; }
                }
            }
        }

        void HandleServerEvent(string evName, string json)
        {
            try
            {
                using var doc = JsonDocument.Parse(json);
                var r = doc.RootElement;
                string Str(string k) => r.TryGetProperty(k, out var v) ? v.GetString() : "";

                if (evName == "folder.created")
                    reconciler.ApplyFolderCreated(Str("path"));
                else if (evName == "folder.renamed" || evName == "folder.moved")
                    reconciler.ApplyFolderRenamedOrMoved(Str("old_path"), Str("new_path"));
                else if (evName == "folder.deleted")
                    reconciler.ApplyFolderDeleted(Str("path"));
                else if (evName == "file.renamed" || evName == "file.moved")
                    reconciler.ApplyFileRenamedOrMoved(Str("old_path"), Str("new_path"));
                else if (evName == "file.deleted")
                    reconciler.ApplyFileDeleted(Str("path"));
                else if (evName == "file.undo_checkout" || evName == "file.checked_in")
                    reconciler.ApplyLockChanged(Str("path"), false);
                else if (evName == "file.checked_out")
                {
                    var by = Str("by");
                    var me = app.Settings.Username ?? "";
                    var mine = !string.IsNullOrEmpty(me) && string.Equals(by, me, StringComparison.OrdinalIgnoreCase);
                    reconciler.ApplyLockChanged(Str("path"), mine);
                }

                BroadcastWorkspaceUpdate(evName);
            }
            catch (Exception) { }
        }

        static void LaunchNativeApp(string fullPath)
        {
            try { Process.Start(new ProcessStartInfo(fullPath) { UseShellExecute = true }); }
            catch (Exception) { }
        }

        void AddCors(HttpListenerRequest req, HttpListenerResponse res)
        {
            var origin = req.Headers["Origin"];
            if (string.IsNullOrEmpty(origin)) return;
            var allowed = origin.StartsWith("http://127.0.0.1", StringComparison.OrdinalIgnoreCase)
                || origin.StartsWith("http://localhost", StringComparison.OrdinalIgnoreCase)
                || origin.Equals("https://pdm.teamvega.space", StringComparison.OrdinalIgnoreCase);
            if (!allowed && !string.IsNullOrWhiteSpace(app.Settings.ServerUrl)
                && Uri.TryCreate(app.Settings.ServerUrl, UriKind.Absolute, out var srvUri))
            {
                var srvOrigin = srvUri.GetLeftPart(UriPartial.Authority);
                allowed = origin.Equals(srvOrigin, StringComparison.OrdinalIgnoreCase);
            }
            if (allowed)
            {
                res.Headers["Access-Control-Allow-Origin"] = origin;
                res.Headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS";
                res.Headers["Access-Control-Allow-Headers"] = "Content-Type";
                res.Headers["Access-Control-Allow-Private-Network"] = "true";
            }
        }

        static async Task WriteJsonAsync(HttpListenerResponse res, int status, object data)
        {
            var bytes = Encoding.UTF8.GetBytes(JsonSerializer.Serialize(data));
            res.StatusCode = status;
            res.ContentType = "application/json; charset=utf-8";
            res.ContentLength64 = bytes.Length;
            await res.OutputStream.WriteAsync(bytes, 0, bytes.Length).ConfigureAwait(false);
            res.Close();
        }

        public void Dispose()
        {
            cts.Cancel();
            watcher.Dispose();
            try { listener.Stop(); listener.Close(); } catch (Exception) { }
            foreach (var ws in sockets.Values) { try { ws.Dispose(); } catch (Exception) { } }
            sseHttp.Dispose();
            cts.Dispose();
        }
    }
}
