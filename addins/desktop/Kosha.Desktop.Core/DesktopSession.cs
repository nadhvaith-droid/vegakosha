// SPDX-License-Identifier: Apache-2.0
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using Kosha.CadCore;
using Kosha.Client;

namespace Kosha.Desktop.Core
{
    /// <summary>What Kosha knows about one file on this PC, in plain words, and what can be done with it now.</summary>
    public sealed class FileState
    {
        public string Path { get; set; } = "";
        public string FileName => System.IO.Path.GetFileName(Path ?? "");

        /// <summary>The Kosha folder ("Kosha/Products/Mixers"), or null when the file is not in a sub-folder of the workspace.</summary>
        public string Folder { get; set; }

        public DocStatus Status { get; set; }
        public bool IsInKosha => Status != null && Status.Exists;
        public bool CheckedOutToMe { get; set; }

        /// <summary>The file on this PC is not the same as the latest version in Kosha.</summary>
        public bool LocalDiffers { get; set; }

        public bool Stale { get; set; }
        public string StaleLabel { get; set; } = "";
        public int LocalVersion { get; set; }
        public string LockReason { get; set; } = "";
        public string LockMachine { get; set; } = "";
        public bool BackupPending { get; set; }
        public bool CanCheckIn { get; set; }
        public bool CanCheckOut { get; set; }
        public bool CanGetLatest { get; set; }
        public bool CanUndo { get; set; }
        public bool CanForceUndo { get; set; }
        public string Message { get; set; } = "";

        /// <summary>Why the file cannot be checked in now; empty when it can.</summary>
        public string CheckInBlocked { get; set; } = "";
    }

    public sealed class CheckInResult
    {
        public DocStatus Status { get; set; }
        public string Folder { get; set; } = "";
        public bool IsNew { get; set; }

        /// <summary>Kosha already had exactly this content, so no new version was made.</summary>
        public bool Unchanged { get; set; }

        public bool KeptCheckedOut { get; set; }

        public string Summary()
        {
            var s = Status ?? new DocStatus();
            string msg = IsNew
                ? string.Format(CultureInfo.InvariantCulture, "Added {0} to {1} as revision {2}, version {3}.", s.FileName, Folder, s.Revision, s.Version)
                : Unchanged
                    ? string.Format(CultureInfo.InvariantCulture, "Kosha already had this exact content of {0}, so no new version was made.", s.FileName)
                    : string.Format(CultureInfo.InvariantCulture, "Checked in {0} as version {1} of revision {2} in {3}.", s.FileName, s.Version, s.Revision, Folder);
            return msg + (KeptCheckedOut ? " It stays checked out to you."
                                         : " The file on this PC is read-only until you check it out again.");
        }
    }

    public sealed class GetLatestResult
    {
        public DocStatus Status { get; set; }
        public bool AlreadyLatest { get; set; }
        public bool Cancelled { get; set; }

        /// <summary>Where the previous copy on this PC was kept, or null.</summary>
        public string KeptCopy { get; set; }
    }

    public sealed class CheckOutResult
    {
        public DocStatus Status { get; set; }
        public bool Cancelled { get; set; }

        /// <summary>The copy on this PC was replaced with the latest version first; the old one is in <see cref="KeptCopy"/>.</summary>
        public bool GotLatest { get; set; }

        public string KeptCopy { get; set; }
    }

    public enum LocalCopy { Same, Changed, Missing, NoPlace }

    /// <summary>A file checked out to the user, for the tray's sync status list.</summary>
    public sealed class SyncRow
    {
        public DocStatus Status { get; set; }
        public string KoshaFolder { get; set; } = "";

        /// <summary>Where the file belongs in the workspace, or null when it has no place there.</summary>
        public string LocalPath { get; set; }

        public LocalCopy Local { get; set; }
        public string FileName => Status?.FileName ?? "";

        public string Describe()
        {
            switch (Local)
            {
                case LocalCopy.Changed: return "Changed on this PC: check it in when you are done";
                case LocalCopy.Same: return "Same as in Kosha: no changes yet";
                case LocalCopy.Missing: return "Not on this PC (expected in " + LocalPath + ")";
                default: return "Not in a workspace folder: open it in Kosha";
            }
        }
    }

    /// <summary>
    /// Kosha for plain files (Office documents, PDFs, images ...): check in, check out, get latest, undo, show.
    /// The workspace folder decides the Kosha folder, exactly as in the CAD add-ins. Nothing on this PC is lost:
    /// a replaced file is kept in <see cref="KeepFolder"/>, and every failure leaves the file as it was.
    /// Call it from the UI thread: awaits resume there, so the prompts can show windows.
    /// </summary>
    public sealed class DesktopSession
    {
        /// <summary>Stored with every version checked in from here.</summary>
        public const string SourceName = "Kosha Desktop";

        readonly KoshaApiClient api;
        readonly KoshaSettings settings;
        readonly IUserPrompts prompts;
        UserInfo me;

        public DesktopSession(KoshaApiClient api, KoshaSettings settings, IUserPrompts prompts)
        {
            this.api = api ?? throw new ArgumentNullException(nameof(api));
            this.settings = settings ?? throw new ArgumentNullException(nameof(settings));
            this.prompts = prompts ?? throw new ArgumentNullException(nameof(prompts));
        }

        public KoshaSettings Settings => settings;
        public bool IsSignedIn => !string.IsNullOrEmpty(settings.Token);
        public UserInfo User => me;
        public string KeepFolder { get; set; } = LocalFiles.DefaultKeepFolder;
        public string HomeUrl => settings.ServerUrl.TrimEnd('/') + "/";

        public string WebUrl(DocStatus s) =>
            settings.ServerUrl.TrimEnd('/') + (s != null && s.Exists && s.Id > 0 ? "/#/doc/" + s.Id.ToString(CultureInfo.InvariantCulture) : "/");

        public async Task<UserInfo> SignInAsync(string username, string password)
        {
            me = await api.SignInAsync(username, password);
            return me;
        }

        public async Task<UserInfo> WhoAmIAsync()
        {
            if (me == null) me = await api.MeAsync();
            return me;
        }

        public void SignOut()
        {
            settings.Token = "";
            me = null;
        }

        // ------------------------------------------------------------------ status
        public async Task<FileState> DescribeAsync(string path)
        {
            RequireFile(path);
            var st = new FileState { Path = path, Folder = settings.KoshaFolderFor(path) };
            if (st.Folder == null)
            {
                st.Message = st.CheckInBlocked = OutsideWorkspace(path);
                return st;
            }
            st.Status = await api.StatusAsync(st.Folder, st.FileName);
            if (!st.Status.Exists)
            {
                st.Message = "Not in Kosha yet. Check it in to add it to " + st.Folder + ".";
                st.CanCheckIn = true;
                return st;
            }
            var user = await WhoAmIAsync();
            var s = st.Status;
            st.CheckedOutToMe = s.CheckedOutBy.HasValue && user != null && s.CheckedOutBy.Value == user.Id;
            st.LocalDiffers = LocalDiffers(path, s.LatestSha);
            st.LockReason = s.LockReason ?? "";
            st.LockMachine = s.MachineName ?? "";
            if (s.LocalCache != null)
            {
                st.Stale = s.LocalCache.Stale;
                st.StaleLabel = s.LocalCache.StaleLabel ?? "";
                st.LocalVersion = s.LocalCache.LocalVersion;
                st.BackupPending = s.LocalCache.BackupPending;
            }
            string who = s.CheckedOutBy == null ? "not checked out"
                       : st.CheckedOutToMe ? "checked out to you"
                       : "checked out by " + (string.IsNullOrEmpty(s.CheckedOutName) ? "someone else" : s.CheckedOutName);
            if (s.CheckedOutBy != null && (!string.IsNullOrEmpty(st.LockMachine) || !string.IsNullOrEmpty(st.LockReason)))
                who += " [" + string.Join(" — ", new[] { st.LockMachine, st.LockReason }.Where(x => !string.IsNullOrEmpty(x))) + "]";
            st.Message = string.Format(CultureInfo.InvariantCulture, "In Kosha: revision {0}, {1}, version {2}, {3}.",
                                       s.Revision, s.StateLabel, s.Version, who) +
                         (st.Stale && !string.IsNullOrEmpty(st.StaleLabel)
                             ? " " + st.StaleLabel + "."
                             : (st.LocalDiffers ? " Your copy is different from the latest version." : ""));
            var checkout = s.Action("checkout");
            var forceUndo = s.Action("force_undo_checkout");
            st.CanCheckOut = !st.CheckedOutToMe && checkout.Ok;
            st.CanCheckIn = st.CheckedOutToMe;
            st.CanUndo = st.CheckedOutToMe;
            st.CanForceUndo = forceUndo.Ok;
            st.CanGetLatest = st.LocalDiffers || st.Stale;
            if (!st.CanCheckIn)
            {
                st.CheckInBlocked = s.CheckedOutBy != null
                    ? st.FileName + " is " + who + ", so you cannot check it in. Nothing was changed."
                    : checkout.Ok
                        ? st.FileName + " is already in Kosha and is not checked out to you. Check it out first " +
                          "(right-click › Check out from Kosha), make your changes, then check it in. Nothing was changed."
                        : st.FileName + " is already in Kosha and cannot be changed now: " + (checkout.Why ?? "") + " Nothing was changed.";
            }
            return st;
        }

        string OutsideWorkspace(string path)
        {
            string root = settings.WorkspaceRoot ?? "";
            return System.IO.Path.GetFileName(path) + " is not in a sub-folder of your Kosha workspace (" + root + "). " +
                   "The sub-folder a file is in decides its Kosha folder: move or copy the file into one, for example " +
                   System.IO.Path.Combine(root, "Products") + ", and try again. Nothing was changed.";
        }

        static void RequireFile(string path)
        {
            if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
                throw new KoshaException("The file " + path + " was not found. It may have been moved or renamed. Nothing was changed.", 0, "file_missing");
        }

        static bool LocalDiffers(string path, string latestSha)
        {
            if (string.IsNullOrEmpty(latestSha) || !File.Exists(path)) return false;
            try { return !string.Equals(KoshaApiClient.Sha256File(path), latestSha, StringComparison.OrdinalIgnoreCase); }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException) { return false; }
        }

        /// <summary>The file's bytes, also while a program such as Word has it open.</summary>
        static byte[] ReadShared(string path)
        {
            try
            {
                using (var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                using (var ms = new MemoryStream())
                {
                    fs.CopyTo(ms);
                    return ms.ToArray();
                }
            }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException)
            {
                throw new KoshaException(System.IO.Path.GetFileName(path) + " could not be read (" + ex.Message + "). If another program " +
                                         "has it open, save and close it there, then try again. Nothing was checked in.", 0, "file_in_use");
            }
        }

        // ----------------------------------------------------------------- actions
        /// <summary>Adds a new file to Kosha, or checks in a new version of a file checked out to you. No CAD data is sent.</summary>
        public async Task<CheckInResult> CheckInAsync(string path, string comment, bool keepCheckedOut)
        {
            var st = await DescribeAsync(path);
            if (!st.CanCheckIn)
                throw new KoshaException(st.CheckInBlocked, 0, st.Folder == null ? "outside_workspace" : "not_checked_out");
            byte[] bytes = ReadShared(path);
            int before = st.IsInKosha ? st.Status.Version : 0;
            var result = await api.CheckInAsync(new CheckinRequest
            {
                Folder = st.Folder,
                FileName = st.FileName,
                File = bytes,
                Properties = new Dictionary<string, string>(),
                Comment = comment ?? "",
                KeepCheckedOut = keepCheckedOut,
                Source = SourceName,
                LockReason = st.LockReason ?? "",
                MachineName = api.MachineName ?? "",
                LocalPath = path,
            });
            LocalFiles.SetReadOnly(path, !keepCheckedOut);
            return new CheckInResult
            {
                Status = result,
                Folder = st.Folder,
                IsNew = !st.IsInKosha,
                Unchanged = st.IsInKosha && result != null && result.Version == before,
                KeptCheckedOut = keepCheckedOut,
            };
        }

        /// <summary>
        /// Locks the file in Kosha for you and makes it writable. When your copy is not the latest version, it is first
        /// replaced with the latest one (after asking; your copy is kept), so you never edit an old version by mistake.
        /// </summary>
        public Task<CheckOutResult> CheckOutAsync(string path) => CheckOutAsync(path, "");

        public async Task<CheckOutResult> CheckOutAsync(string path, string lockReason)
        {
            var st = await DescribeAsync(path);
            RequireInKosha(st);
            if (st.CheckedOutToMe)
            {
                LocalFiles.SetReadOnly(path, false);
                return new CheckOutResult { Status = st.Status };
            }
            var checkout = st.Status.Action("checkout");
            if (!checkout.Ok)
                throw new KoshaException(st.FileName + " cannot be checked out: " + (checkout.Why ?? "") + " Nothing was changed.", 409, "cannot_check_out");
            var outcome = new CheckOutResult();
            if (st.LocalDiffers)
            {
                if (!prompts.Confirm("Check out", "Your copy of " + st.FileName + " is not the latest version in Kosha (revision " + st.Status.Revision +
                                                  ", version " + st.Status.Version.ToString(CultureInfo.InvariantCulture) + "). Kosha Desktop will replace it " +
                                                  "with the latest version and then check it out. Your copy is kept in " + KeepFolder + "."))
                    return new CheckOutResult { Status = st.Status, Cancelled = true };
                outcome.KeptCopy = (await ReplaceWithLatestAsync(st, writable: false)).KeptCopy;
                outcome.GotLatest = true;
            }
            outcome.Status = await api.CheckOutAsync(st.Folder, st.FileName, lockReason ?? "");
            LocalFiles.SetReadOnly(path, false);
            return outcome;
        }

        /// <summary>Replaces the copy on this PC with the latest version in Kosha, after asking. The old copy is kept.</summary>
        public async Task<GetLatestResult> GetLatestAsync(string path)
        {
            var st = await DescribeAsync(path);
            RequireInKosha(st);
            if (!st.LocalDiffers && !st.Stale) return new GetLatestResult { Status = st.Status, AlreadyLatest = true };
            string question = st.CheckedOutToMe
                ? st.FileName + " is checked out to you. Replacing it puts aside the changes you made on this PC since your last check-in " +
                  "(they are kept in " + KeepFolder + ") and keeps the file checked out. Replace it with the latest version?"
                : "Replace your copy of " + st.FileName + " with the latest version in Kosha (revision " + st.Status.Revision + ", version " +
                  st.Status.Version.ToString(CultureInfo.InvariantCulture) + ")? Your copy is kept in " + KeepFolder + ".";
            if (!prompts.Confirm("Get latest version", question)) return new GetLatestResult { Status = st.Status, Cancelled = true };
            return await ReplaceWithLatestAsync(st, writable: st.CheckedOutToMe);
        }

        /// <summary>Downloads a specific server version onto this PC, keeping the previous local copy in <see cref="KeepFolder"/>.</summary>
        public async Task<GetLatestResult> GetVersionAsync(string path, int version)
        {
            var st = await DescribeAsync(path);
            RequireInKosha(st);
            byte[] bytes = await api.DownloadVersionAsync(st.Status.Id, version);
            string kept;
            try
            {
                kept = LocalFiles.ReplaceKeepingOld(st.Path, bytes, KeepFolder);
            }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException)
            {
                throw new KoshaException(st.FileName + " could not be replaced (" + ex.Message + ").", 0, "file_in_use");
            }
            LocalFiles.SetReadOnly(st.Path, !st.CheckedOutToMe);
            await api.RecordLocalVersionAsync(st.Status.Id, null, version, st.Path, backupPending: false);
            return new GetLatestResult { Status = st.Status, KeptCopy = kept };
        }

        /// <summary>Force-unlocks a file checked out by another user (requires subsystem lead or admin).</summary>
        public async Task<bool> ForceUndoCheckOutAsync(string path, bool keepLocalBackup = true, string reason = "")
        {
            var st = await DescribeAsync(path);
            RequireInKosha(st);
            if (!st.CanForceUndo && !st.CheckedOutToMe)
                throw new KoshaException("Force-unlocking another person's lock requires a subsystem lead or admin.", 403, "forbidden");
            await api.ForceUndoCheckOutAsync(st.Status.Id, keepLocalBackup, reason);
            if (st.CheckedOutToMe && !string.IsNullOrEmpty(path)) LocalFiles.SetReadOnly(path, true);
            return true;
        }

        /// <summary>When another user force-unlocked this file with Keep Backup enabled, preserves the unsaved local copy into <see cref="KeepFolder"/>.</summary>
        public async Task<string> PreserveDisplacedBackupAsync(string path)
        {
            var st = await DescribeAsync(path);
            RequireInKosha(st);
            if (!st.BackupPending || !File.Exists(path)) return null;
            Directory.CreateDirectory(KeepFolder);
            string backup = System.IO.Path.Combine(KeepFolder, DateTime.Now.ToString("yyyyMMdd-HHmmss") + "_backup_" + st.FileName);
            File.Copy(path, backup, overwrite: true);
            LocalFiles.SetReadOnly(path, true);
            await api.RecordLocalVersionAsync(st.Status.Id, st.Status.LatestVersionId, st.Status.Version, path, backupPending: false);
            return backup;
        }

        async Task<GetLatestResult> ReplaceWithLatestAsync(FileState st, bool writable)
        {
            byte[] bytes = await api.DownloadAsync(st.Status.Id, st.Status.LatestSha);   // checked against its fingerprint first
            string kept;
            try
            {
                kept = LocalFiles.ReplaceKeepingOld(st.Path, bytes, KeepFolder);
            }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException)
            {
                throw new KoshaException(st.FileName + " could not be replaced (" + ex.Message + "). If it is open in another program, close it " +
                                         "there and try again. Your file was not changed.", 0, "file_in_use");
            }
            LocalFiles.SetReadOnly(st.Path, !writable);
            return new GetLatestResult { Status = st.Status, KeptCopy = kept };
        }

        /// <summary>Unlocks a file checked out to you without checking it in. Your changes stay in the file on this PC.</summary>
        public async Task<bool> UndoCheckOutAsync(string path)
        {
            var st = await DescribeAsync(path);
            RequireInKosha(st);
            if (!st.CheckedOutToMe)
                throw new KoshaException(st.FileName + " is not checked out to you. Nothing was changed.", 409, "not_checked_out");
            return await UndoAsync(st.Status, path);
        }

        /// <summary>Undo check-out from the sync status list, also for a file that is not on this PC.</summary>
        public Task<bool> UndoCheckOutAsync(SyncRow row) => UndoAsync(row.Status, row.LocalPath);

        async Task<bool> UndoAsync(DocStatus status, string localPath)
        {
            if (!prompts.Confirm("Undo check-out", "Unlock " + status.FileName + " without checking it in? Your changes stay in the file on " +
                                                   "this PC, but Kosha keeps the last checked-in version."))
                return false;
            await api.UndoCheckOutAsync(status.Id);
            if (!string.IsNullOrEmpty(localPath)) LocalFiles.SetReadOnly(localPath, true);
            return true;
        }

        /// <summary>The page of the file in Kosha's web client.</summary>
        public async Task<string> WebUrlForAsync(string path)
        {
            var st = await DescribeAsync(path);
            RequireInKosha(st);
            return WebUrl(st.Status);
        }

        void RequireInKosha(FileState st)
        {
            if (st.Folder == null) throw new KoshaException(OutsideWorkspace(st.Path), 0, "outside_workspace");
            if (!st.IsInKosha)
                throw new KoshaException(st.FileName + " is not in Kosha yet. Use Check in to Kosha to add it to " + st.Folder + ". Nothing was changed.",
                                         404, "not_in_kosha");
        }

        // ------------------------------------------------------------- sync status
        /// <summary>The files checked out to you, with the state of the copy on this PC (at most 100).</summary>
        public async Task<List<SyncRow>> CheckedOutToMeAsync()
        {
            var docs = await api.CheckedOutToMeAsync();
            var paths = WorkspaceMap.FolderPaths(await api.FoldersAsync());
            var rows = new List<SyncRow>();
            foreach (var d in docs.Take(100))
            {
                string folder = paths.TryGetValue(d.FolderId, out var p) ? p : "";
                var row = new SyncRow { Status = d, KoshaFolder = folder, LocalPath = WorkspaceMap.LocalPathFor(settings, folder, d.FileName) };
                if (row.LocalPath == null) row.Local = LocalCopy.NoPlace;
                else if (!File.Exists(row.LocalPath)) row.Local = LocalCopy.Missing;
                else
                {
                    var s = await api.StatusAsync(folder, d.FileName);   // the list has no fingerprints
                    row.Local = LocalDiffers(row.LocalPath, s.LatestSha) ? LocalCopy.Changed : LocalCopy.Same;
                }
                rows.Add(row);
            }
            return rows;
        }

        /// <summary>
        /// Execute a server remapping manifest in the local workspace: relocates local copies for rename/move and invokes
        /// an optional CAD pointer-update callback (parentPath, oldChildPath, newChildPath) -&gt; updated.
        /// </summary>
        public int ApplyRemapManifest(RemapManifest manifest, Func<string, string, string, bool> replaceRef = null)
        {
            if (manifest == null || string.IsNullOrWhiteSpace(settings.WorkspaceRoot)) return 0;
            string ws = settings.WorkspaceRoot.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            string LocalPath(string rel) => string.IsNullOrWhiteSpace(rel)
                ? ""
                : Path.Combine(ws, rel.Replace('/', Path.DirectorySeparatorChar));

            int count = 0;
            if (string.Equals(manifest.Operation, "rename_move", StringComparison.OrdinalIgnoreCase))
            {
                string oldFile = LocalPath(manifest.OldPath);
                string newFile = LocalPath(manifest.NewPath);
                if (!string.IsNullOrEmpty(oldFile) && !string.IsNullOrEmpty(newFile) && File.Exists(oldFile) && !File.Exists(newFile))
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(newFile));
                    bool ro = (File.GetAttributes(oldFile) & FileAttributes.ReadOnly) != 0;
                    if (ro) File.SetAttributes(oldFile, FileAttributes.Normal);
                    File.Move(oldFile, newFile);
                    if (ro) File.SetAttributes(newFile, FileAttributes.ReadOnly);
                    count++;
                }
                if (replaceRef != null)
                {
                    foreach (var p in manifest.AffectedParents ?? new List<RemapFileEntry>())
                    {
                        string pPath = LocalPath(string.IsNullOrEmpty(p.OldPath) ? p.NewPath : p.OldPath);
                        if (!string.IsNullOrEmpty(pPath) && replaceRef(pPath, oldFile, newFile))
                            count++;
                    }
                }
                return count;
            }

            foreach (var f in manifest.Files ?? new List<RemapFileEntry>())
            {
                string parentPath = LocalPath(f.NewPath);
                foreach (var r in f.References ?? new List<RemapReferenceEntry>())
                {
                    if (replaceRef != null && replaceRef(parentPath, LocalPath(r.OldPath), LocalPath(r.NewPath)))
                        count++;
                }
            }
            return count;
        }

        public sealed class LibrarySyncOutcome
        {
            public int Total { get; set; }
            public int Updated { get; set; }
            public string FolderPath { get; set; } = "";
        }

        /// <summary>
        /// Downloads the protected read-only shared library folder (default Libraries/KiCad) into the local workspace
        /// and marks every local library file read-only so teammates cannot accidentally overwrite shared parts.
        /// </summary>
        public async Task<LibrarySyncOutcome> SyncLibraryAsync(string libraryFolder = "Libraries/KiCad", CancellationToken ct = default)
        {
            var manifest = await api.GetLibrarySyncManifestAsync(libraryFolder, ct).ConfigureAwait(false);
            var files = manifest?.Files ?? new List<LibrarySyncFile>();
            int updated = 0;
            foreach (var f in files)
            {
                string folderKey = "Kosha/" + (string.IsNullOrEmpty(f.FolderRel) ? manifest.FolderPath : f.FolderRel).TrimStart('/');
                string localPath = WorkspaceMap.LocalPathFor(settings, folderKey, f.FileName);
                if (string.IsNullOrEmpty(localPath)) continue;
                bool needsDownload = !File.Exists(localPath) || !string.Equals(KoshaApiClient.Sha256File(localPath), f.BlobSha, StringComparison.OrdinalIgnoreCase);
                if (needsDownload)
                {
                    var bytes = await api.DownloadVersionAsync(f.DocumentId, f.Version, f.BlobSha, ct).ConfigureAwait(false);
                    Directory.CreateDirectory(Path.GetDirectoryName(localPath));
                    if (File.Exists(localPath)) LocalFiles.SetReadOnly(localPath, false);
                    File.WriteAllBytes(localPath, bytes);
                    updated++;
                }
                LocalFiles.SetReadOnly(localPath, true);
            }
            return new LibrarySyncOutcome { Total = files.Count, Updated = updated, FolderPath = manifest?.FolderPath ?? libraryFolder };
        }
    }
}
