// SPDX-License-Identifier: Apache-2.0
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Security.Cryptography;
using System.Text;

namespace Kosha.Desktop.Core
{
    [DataContract]
    public sealed class TrackedFileState
    {
        [DataMember(Name = "document_id")] public int DocumentId { get; set; }
        [DataMember(Name = "relative_path")] public string RelativePath { get; set; }
        [DataMember(Name = "version")] public int Version { get; set; }
        [DataMember(Name = "sha256")] public string Sha256 { get; set; }
        [DataMember(Name = "checked_out_by_me")] public bool CheckedOutByMe { get; set; }
        [DataMember(Name = "updated_at")] public string UpdatedAt { get; set; }
    }

    [DataContract]
    sealed class WorkspaceStateSnapshot
    {
        [DataMember(Name = "files")] public List<TrackedFileState> Files { get; set; } = new List<TrackedFileState>();
    }

    /// <summary>
    /// Stores all VEGAKosha Desktop mirror metadata strictly under %LOCALAPPDATA%\VEGAKosha\state.json
    /// so zero hidden .kosha folders or metadata files ever appear inside C:\Kosha\.
    /// </summary>
    public sealed class WorkspaceStateStore
    {
        readonly object gate = new object();
        readonly Dictionary<string, TrackedFileState> byPath = new Dictionary<string, TrackedFileState>(StringComparer.OrdinalIgnoreCase);

        public string StateFilePath { get; }

        public WorkspaceStateStore(string stateFilePath = null)
        {
            StateFilePath = string.IsNullOrWhiteSpace(stateFilePath) ? DefaultStatePath : stateFilePath;
            Load();
        }

        public static string DefaultStateFolder => Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "VEGAKosha");

        public static string DefaultStatePath => Path.Combine(DefaultStateFolder, "state.json");

        public static string NormalizeRel(string rel)
        {
            return (rel ?? "").Replace('\\', '/').Trim('/');
        }

        public static string Sha256OfFile(string fullPath)
        {
            using (var sha = SHA256.Create())
            using (var fs = new FileStream(fullPath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
            {
                var hash = sha.ComputeHash(fs);
                var sb = new StringBuilder(hash.Length * 2);
                foreach (var b in hash) sb.Append(b.ToString("x2"));
                return sb.ToString();
            }
        }

        public static string Sha256OfBytes(byte[] bytes)
        {
            using (var sha = SHA256.Create())
            {
                var hash = sha.ComputeHash(bytes ?? Array.Empty<byte>());
                var sb = new StringBuilder(hash.Length * 2);
                foreach (var b in hash) sb.Append(b.ToString("x2"));
                return sb.ToString();
            }
        }

        public TrackedFileState Get(string relativePath)
        {
            var key = NormalizeRel(relativePath);
            lock (gate)
            {
                return byPath.TryGetValue(key, out var st) ? st : null;
            }
        }

        public IReadOnlyList<TrackedFileState> All()
        {
            lock (gate)
            {
                return new List<TrackedFileState>(byPath.Values);
            }
        }

        public void Upsert(TrackedFileState state)
        {
            if (state == null || string.IsNullOrWhiteSpace(state.RelativePath)) return;
            state.RelativePath = NormalizeRel(state.RelativePath);
            state.UpdatedAt = DateTime.UtcNow.ToString("o");
            lock (gate)
            {
                byPath[state.RelativePath] = state;
                SaveLocked();
            }
        }

        public void Remove(string relativePath)
        {
            var key = NormalizeRel(relativePath);
            lock (gate)
            {
                if (byPath.Remove(key)) SaveLocked();
            }
        }

        public void MovePrefix(string oldPrefix, string newPrefix)
        {
            var oldNorm = NormalizeRel(oldPrefix);
            var newNorm = NormalizeRel(newPrefix);
            lock (gate)
            {
                var toMove = new List<TrackedFileState>();
                foreach (var kv in byPath)
                {
                    if (string.Equals(kv.Key, oldNorm, StringComparison.OrdinalIgnoreCase) ||
                        kv.Key.StartsWith(oldNorm + "/", StringComparison.OrdinalIgnoreCase))
                    {
                        toMove.Add(kv.Value);
                    }
                }
                if (toMove.Count == 0) return;
                foreach (var item in toMove)
                {
                    byPath.Remove(item.RelativePath);
                    var suffix = item.RelativePath.Length > oldNorm.Length ? item.RelativePath.Substring(oldNorm.Length) : "";
                    item.RelativePath = NormalizeRel(newNorm + suffix);
                    byPath[item.RelativePath] = item;
                }
                SaveLocked();
            }
        }

        void Load()
        {
            lock (gate)
            {
                byPath.Clear();
                if (!File.Exists(StateFilePath)) return;
                try
                {
                    using (var fs = File.OpenRead(StateFilePath))
                    {
                        var ser = new DataContractJsonSerializer(typeof(WorkspaceStateSnapshot));
                        var snap = ser.ReadObject(fs) as WorkspaceStateSnapshot;
                        if (snap?.Files != null)
                        {
                            foreach (var f in snap.Files)
                            {
                                if (!string.IsNullOrWhiteSpace(f?.RelativePath))
                                    byPath[NormalizeRel(f.RelativePath)] = f;
                            }
                        }
                    }
                }
                catch (Exception)
                {
                    // Corrupt state recovers cleanly on next reconcile
                }
            }
        }

        void SaveLocked()
        {
            var dir = Path.GetDirectoryName(StateFilePath);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            var tmp = StateFilePath + ".tmp";
            var snap = new WorkspaceStateSnapshot { Files = new List<TrackedFileState>(byPath.Values) };
            using (var fs = File.Create(tmp))
            {
                var ser = new DataContractJsonSerializer(typeof(WorkspaceStateSnapshot));
                ser.WriteObject(fs, snap);
            }
            if (File.Exists(StateFilePath)) File.Delete(StateFilePath);
            File.Move(tmp, StateFilePath);
        }
    }
}
