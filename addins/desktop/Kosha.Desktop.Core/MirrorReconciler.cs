// SPDX-License-Identifier: Apache-2.0
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace Kosha.Desktop.Core
{
    public sealed class LocalWorkspaceFile
    {
        public string RelativePath { get; set; }
        public string FullPath { get; set; }
        public string FileName { get; set; }
        public string FolderRelativePath { get; set; }
        public string Status { get; set; } // "local_only" | "modified_locally"
        public int DocumentId { get; set; }
        public long SizeBytes { get; set; }
        public string ModifiedUtc { get; set; }
        public List<string> LocalRefs { get; set; } = new List<string>();
    }

    public sealed class PushPlan
    {
        public List<LocalWorkspaceFile> Ordered { get; } = new List<LocalWorkspaceFile>();
        public List<string> Warnings { get; } = new List<string>();
    }

    /// <summary>
    /// Enforces the strict 1:1 mirror invariant between VEGAKosha Explorer and C:\Kosha\,
    /// manages Windows ReadOnly attributes, handles safe deletion with .conflict preservation,
    /// template creation, workspace scanning, and dependency-ordered push planning.
    /// </summary>
    public sealed class MirrorReconciler
    {
        public string WorkspaceRoot { get; }
        public WorkspaceStateStore State { get; }
        public HashSet<string> AllowedSyncPrefixes { get; } = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        public MirrorReconciler(string workspaceRoot, WorkspaceStateStore state)
        {
            WorkspaceRoot = Path.GetFullPath(workspaceRoot);
            State = state ?? throw new ArgumentNullException(nameof(state));
        }

        public void SetSyncScope(IEnumerable<string> relativePrefixes)
        {
            AllowedSyncPrefixes.Clear();
            if (relativePrefixes == null) return;
            foreach (var p in relativePrefixes)
            {
                var norm = WorkspaceStateStore.NormalizeRel(p).Trim('/');
                if (!string.IsNullOrEmpty(norm)) AllowedSyncPrefixes.Add(norm);
            }
        }

        public bool IsInSyncScope(string relativePath)
        {
            if (AllowedSyncPrefixes.Count == 0) return true; // unset => full sync (backward-compatible)
            var norm = WorkspaceStateStore.NormalizeRel(relativePath).Trim('/');
            if (string.IsNullOrEmpty(norm)) return true;
            foreach (var prefix in AllowedSyncPrefixes)
            {
                if (norm.Equals(prefix, StringComparison.OrdinalIgnoreCase) ||
                    norm.StartsWith(prefix + "/", StringComparison.OrdinalIgnoreCase))
                    return true;
            }
            return false;
        }

        public string ResolveLocalPath(string relativePath)
        {
            var norm = WorkspaceStateStore.NormalizeRel(relativePath);
            var parts = norm.Split(new[] { '/' }, StringSplitOptions.RemoveEmptyEntries);
            if (parts.Any(p => p == "." || p == ".."))
                throw new ArgumentException("Invalid relative path: " + relativePath);
            var full = Path.GetFullPath(Path.Combine(new[] { WorkspaceRoot }.Concat(parts).ToArray()));
            if (!full.StartsWith(WorkspaceRoot, StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("Path escapes workspace root: " + relativePath);
            return full;
        }

        public string ApplyFolderCreated(string relativePath)
        {
            var full = ResolveLocalPath(relativePath);
            Directory.CreateDirectory(full);
            return full;
        }

        public void ApplyFolderRenamedOrMoved(string oldRelPath, string newRelPath)
        {
            var oldFull = ResolveLocalPath(oldRelPath);
            var newFull = ResolveLocalPath(newRelPath);
            var parent = Path.GetDirectoryName(newFull);
            if (!string.IsNullOrEmpty(parent)) Directory.CreateDirectory(parent);
            if (Directory.Exists(oldFull) && !Directory.Exists(newFull))
            {
                Directory.Move(oldFull, newFull);
            }
            else if (!Directory.Exists(newFull))
            {
                Directory.CreateDirectory(newFull);
            }
            State.MovePrefix(oldRelPath, newRelPath);
        }

        public void ApplyFolderDeleted(string relativePath)
        {
            var full = ResolveLocalPath(relativePath);
            if (!Directory.Exists(full)) return;
            // Only remove empty folder so unsaved local files are never lost
            if (!Directory.EnumerateFileSystemEntries(full).Any())
                Directory.Delete(full, false);
        }

        public string ApplyFileSynced(int documentId, string relativePath, byte[] bytes, int version, bool checkedOutByMe)
        {
            var full = ResolveLocalPath(relativePath);
            var dir = Path.GetDirectoryName(full);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            if (File.Exists(full)) SetReadOnly(full, false);
            File.WriteAllBytes(full, bytes ?? Array.Empty<byte>());
            SetReadOnly(full, !checkedOutByMe);
            State.Upsert(new TrackedFileState
            {
                DocumentId = documentId,
                RelativePath = relativePath,
                Version = version,
                Sha256 = WorkspaceStateStore.Sha256OfBytes(bytes),
                CheckedOutByMe = checkedOutByMe,
            });
            return full;
        }

        /// <summary>
        /// Sync a cross-project or /Common-Library referenced child file strictly ReadOnly at its canonical
        /// C:\Kosha\... path even if outside AllowedSyncPrefixes, so CAD assemblies open with intact references.
        /// </summary>
        public string ApplyReferenceClosureFile(int documentId, string relativePath, byte[] bytes, int version)
        {
            return ApplyFileSynced(documentId, relativePath, bytes, version, checkedOutByMe: false);
        }

        public void ApplyLockChanged(string relativePath, bool checkedOutByMe)
        {
            var full = ResolveLocalPath(relativePath);
            if (File.Exists(full)) SetReadOnly(full, !checkedOutByMe);
            var existing = State.Get(relativePath);
            if (existing != null)
            {
                existing.CheckedOutByMe = checkedOutByMe;
                State.Upsert(existing);
            }
        }

        public void ApplyFileRenamedOrMoved(string oldRelPath, string newRelPath)
        {
            var oldFull = ResolveLocalPath(oldRelPath);
            var newFull = ResolveLocalPath(newRelPath);
            var dir = Path.GetDirectoryName(newFull);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            if (File.Exists(oldFull))
            {
                var wasRo = (File.GetAttributes(oldFull) & FileAttributes.ReadOnly) != 0;
                if (wasRo) SetReadOnly(oldFull, false);
                if (File.Exists(newFull))
                {
                    SetReadOnly(newFull, false);
                    File.Delete(newFull);
                }
                File.Move(oldFull, newFull);
                if (wasRo) SetReadOnly(newFull, true);
            }
            State.MovePrefix(oldRelPath, newRelPath);
        }

        /// <summary>
        /// Deletes a local file ONLY when unmodified compared to its synced SHA-256.
        /// If modified locally, preserves unsaved work as &lt;stem&gt;.conflict.&lt;ts&gt;&lt;ext&gt;.
        /// </summary>
        public string ApplyFileDeleted(string relativePath)
        {
            var full = ResolveLocalPath(relativePath);
            var tracked = State.Get(relativePath);
            if (!File.Exists(full))
            {
                State.Remove(relativePath);
                return null;
            }
            bool modified = false;
            if (tracked != null && !string.IsNullOrEmpty(tracked.Sha256))
            {
                var curHash = WorkspaceStateStore.Sha256OfFile(full);
                modified = !string.Equals(curHash, tracked.Sha256, StringComparison.OrdinalIgnoreCase);
            }
            else
            {
                modified = true; // Untracked local file: never delete silently
            }

            SetReadOnly(full, false);
            if (!modified)
            {
                File.Delete(full);
                State.Remove(relativePath);
                return null;
            }

            var dir = Path.GetDirectoryName(full) ?? WorkspaceRoot;
            var stem = Path.GetFileNameWithoutExtension(full);
            var ext = Path.GetExtension(full);
            var conflictName = $"{stem}.conflict.{DateTime.UtcNow:yyyyMMddHHmmss}{ext}";
            var conflictFull = Path.Combine(dir, conflictName);
            File.Move(full, conflictFull);
            State.Remove(relativePath);
            return conflictFull;
        }

        public string CreateFromTemplate(string relativeFolder, string fileName, byte[] templateBytes = null)
        {
            if (string.IsNullOrWhiteSpace(fileName)) throw new ArgumentException("File name is required.");
            var rel = string.IsNullOrWhiteSpace(relativeFolder)
                ? fileName.Trim()
                : WorkspaceStateStore.NormalizeRel(relativeFolder) + "/" + fileName.Trim();
            var full = ResolveLocalPath(rel);
            var dir = Path.GetDirectoryName(full);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            if (File.Exists(full)) throw new IOException("A file with that name already exists in this folder.");
            var data = templateBytes != null && templateBytes.Length > 0 ? templateBytes : BuildStarterBytes(fileName);
            File.WriteAllBytes(full, data);
            SetReadOnly(full, false);
            return full;
        }

        public List<LocalWorkspaceFile> ScanWorkspace()
        {
            var result = new List<LocalWorkspaceFile>();
            if (!Directory.Exists(WorkspaceRoot)) return result;

            foreach (var full in Directory.EnumerateFiles(WorkspaceRoot, "*", SearchOption.AllDirectories))
            {
                var rel = WorkspaceStateStore.NormalizeRel(full.Substring(WorkspaceRoot.Length));
                if (TempFileFilter.IsIgnored(rel)) continue;
                var tracked = State.Get(rel);
                var info = new FileInfo(full);
                var folderRel = WorkspaceStateStore.NormalizeRel(Path.GetDirectoryName(rel) ?? "");

                if (tracked == null)
                {
                    result.Add(new LocalWorkspaceFile
                    {
                        RelativePath = rel,
                        FullPath = full,
                        FileName = info.Name,
                        FolderRelativePath = folderRel,
                        Status = "local_only",
                        DocumentId = 0,
                        SizeBytes = info.Length,
                        ModifiedUtc = info.LastWriteTimeUtc.ToString("o"),
                    });
                }
                else
                {
                    var curHash = WorkspaceStateStore.Sha256OfFile(full);
                    if (!string.Equals(curHash, tracked.Sha256, StringComparison.OrdinalIgnoreCase))
                    {
                        result.Add(new LocalWorkspaceFile
                        {
                            RelativePath = rel,
                            FullPath = full,
                            FileName = info.Name,
                            FolderRelativePath = folderRel,
                            Status = "modified_locally",
                            DocumentId = tracked.DocumentId,
                            SizeBytes = info.Length,
                            ModifiedUtc = info.LastWriteTimeUtc.ToString("o"),
                        });
                    }
                }
            }
            return result;
        }

        public static PushPlan PlanPush(IEnumerable<LocalWorkspaceFile> files, IEnumerable<string> knownServerFileNames = null)
        {
            var list = (files ?? Enumerable.Empty<LocalWorkspaceFile>()).ToList();
            var plan = new PushPlan();
            int Tier(string name)
            {
                var ext = (Path.GetExtension(name ?? "") ?? "").TrimStart('.').ToLowerInvariant();
                if (ext == "slddrw" || ext == "dxf" || ext == "pdf") return 2;
                if (ext == "sldasm" || ext == "kicad_pcb") return 1;
                return 0;
            }

            plan.Ordered.AddRange(list
                .OrderBy(f => Tier(f.FileName))
                .ThenBy(f => f.FileName, StringComparer.OrdinalIgnoreCase));

            var uploading = new HashSet<string>(list.Select(f => f.FileName ?? ""), StringComparer.OrdinalIgnoreCase);
            var onServer = new HashSet<string>(knownServerFileNames ?? Enumerable.Empty<string>(), StringComparer.OrdinalIgnoreCase);

            foreach (var f in plan.Ordered)
            {
                if (f.LocalRefs == null) continue;
                foreach (var child in f.LocalRefs)
                {
                    if (string.IsNullOrWhiteSpace(child)) continue;
                    if (!uploading.Contains(child) && !onServer.Contains(child))
                    {
                        plan.Warnings.Add($"{f.FileName} references un-uploaded Local Only child '{child}'. Include '{child}' in the push.");
                    }
                }
            }
            return plan;
        }

        public static void SetReadOnly(string fullPath, bool readOnly)
        {
            var attrs = File.GetAttributes(fullPath);
            if (readOnly) File.SetAttributes(fullPath, attrs | FileAttributes.ReadOnly);
            else File.SetAttributes(fullPath, attrs & ~FileAttributes.ReadOnly);
        }

        static byte[] BuildStarterBytes(string fileName)
        {
            var ext = (Path.GetExtension(fileName) ?? "").TrimStart('.').ToLowerInvariant();
            var stem = Path.GetFileNameWithoutExtension(fileName);
            if (ext == "kicad_pro")
                return Encoding.UTF8.GetBytes("{\n  \"meta\": { \"filename\": \"" + fileName + "\", \"version\": 1 },\n  \"board\": { \"design_settings\": {} }\n}\n");
            if (ext == "kicad_sch")
                return Encoding.UTF8.GetBytes("(kicad_sch (version 20231120) (generator \"vegakosha\")\n  (title_block (title \"" + stem + "\"))\n)\n");
            if (ext == "kicad_pcb")
                return Encoding.UTF8.GetBytes("(kicad_pcb (version 20231120) (generator \"vegakosha\")\n  (general (thickness 1.6))\n  (layers (0 \"F.Cu\" signal) (31 \"B.Cu\" signal) (44 \"Edge.Cuts\" user))\n)\n");
            return Encoding.UTF8.GetBytes($"VEGAKosha Starter Template: {fileName}\nCreated: {DateTime.UtcNow:o}\n");
        }
    }
}
