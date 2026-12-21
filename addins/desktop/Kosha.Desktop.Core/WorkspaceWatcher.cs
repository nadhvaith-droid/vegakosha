// SPDX-License-Identifier: Apache-2.0
using System;
using System.Collections.Generic;
using System.IO;
using System.Threading;

namespace Kosha.Desktop.Core
{
    /// <summary>
    /// Continuous debounced FileSystemWatcher on C:\Kosha\ that ignores CAD/ECAD/Office temp files
    /// and notifies subscribers in &lt;300ms when Local Only or Modified Locally files change.
    /// </summary>
    public sealed class WorkspaceWatcher : IDisposable
    {
        readonly FileSystemWatcher watcher;
        readonly Timer debounceTimer;
        readonly object gate = new object();
        readonly HashSet<string> pending = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        readonly int debounceMs;
        bool disposed;

        public string WorkspaceRoot { get; }

        public event Action<IReadOnlyList<string>> Changed;

        public WorkspaceWatcher(string workspaceRoot, int debounceMs = 250)
        {
            WorkspaceRoot = Path.GetFullPath(workspaceRoot);
            this.debounceMs = Math.Max(50, debounceMs);
            Directory.CreateDirectory(WorkspaceRoot);

            debounceTimer = new Timer(Flush, null, Timeout.Infinite, Timeout.Infinite);
            watcher = new FileSystemWatcher(WorkspaceRoot)
            {
                IncludeSubdirectories = true,
                NotifyFilter = NotifyFilters.FileName | NotifyFilters.DirectoryName | NotifyFilters.LastWrite | NotifyFilters.Size,
                EnableRaisingEvents = true,
            };
            watcher.Created += OnFsEvent;
            watcher.Changed += OnFsEvent;
            watcher.Deleted += OnFsEvent;
            watcher.Renamed += OnRenamed;
        }

        void OnFsEvent(object sender, FileSystemEventArgs e) => Queue(e.FullPath);

        void OnRenamed(object sender, RenamedEventArgs e)
        {
            Queue(e.OldFullPath);
            Queue(e.FullPath);
        }

        void Queue(string fullPath)
        {
            if (disposed || string.IsNullOrWhiteSpace(fullPath)) return;
            var rel = fullPath.StartsWith(WorkspaceRoot, StringComparison.OrdinalIgnoreCase)
                ? WorkspaceStateStore.NormalizeRel(fullPath.Substring(WorkspaceRoot.Length))
                : fullPath;
            if (TempFileFilter.IsIgnored(rel)) return;
            lock (gate)
            {
                if (disposed) return;
                pending.Add(rel);
                debounceTimer.Change(debounceMs, Timeout.Infinite);
            }
        }

        void Flush(object state)
        {
            List<string> batch;
            lock (gate)
            {
                if (disposed || pending.Count == 0) return;
                batch = new List<string>(pending);
                pending.Clear();
            }
            try { Changed?.Invoke(batch); }
            catch (Exception) { /* never crash background watcher thread */ }
        }

        public void Dispose()
        {
            lock (gate)
            {
                if (disposed) return;
                disposed = true;
            }
            watcher.EnableRaisingEvents = false;
            watcher.Dispose();
            debounceTimer.Dispose();
        }
    }
}
