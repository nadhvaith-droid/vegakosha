// SPDX-License-Identifier: Apache-2.0
using System.Collections.Generic;
using Newtonsoft.Json;

namespace Kosha.Client
{
    public sealed class UserInfo
    {
        [JsonProperty("id")] public int Id { get; set; }
        [JsonProperty("username")] public string Username { get; set; }
        [JsonProperty("full_name")] public string FullName { get; set; }
        [JsonProperty("role")] public string Role { get; set; }
    }

    public sealed class ActionCheck
    {
        [JsonProperty("ok")] public bool Ok { get; set; }
        [JsonProperty("why")] public string Why { get; set; }
    }

    public sealed class LocalCacheInfo
    {
        [JsonProperty("file_version_id")] public int? FileVersionId { get; set; }
        [JsonProperty("local_version")] public int LocalVersion { get; set; }
        [JsonProperty("server_version_id")] public int? ServerVersionId { get; set; }
        [JsonProperty("server_version")] public int ServerVersion { get; set; }
        [JsonProperty("machine_name")] public string MachineName { get; set; }
        [JsonProperty("local_path")] public string LocalPath { get; set; }
        [JsonProperty("stale")] public bool Stale { get; set; }
        [JsonProperty("stale_label")] public string StaleLabel { get; set; }
        [JsonProperty("backup_pending")] public bool BackupPending { get; set; }
    }

    /// <summary>What Kosha knows about one file (GET /api/addin/status and the check-in/out replies).</summary>
    public sealed class DocStatus
    {
        [JsonProperty("exists")] public bool Exists { get; set; } = true;
        [JsonProperty("id")] public int Id { get; set; }
        [JsonProperty("file_uuid")] public string FileUuid { get; set; }
        [JsonProperty("folder_id")] public int FolderId { get; set; }
        [JsonProperty("filename")] public string FileName { get; set; }
        [JsonProperty("part_number")] public string PartNumber { get; set; }
        [JsonProperty("description")] public string Description { get; set; }
        [JsonProperty("revision")] public string Revision { get; set; }
        [JsonProperty("state")] public string State { get; set; }
        [JsonProperty("state_label")] public string StateLabel { get; set; }
        [JsonProperty("version")] public int Version { get; set; }
        [JsonProperty("latest_version_id")] public int? LatestVersionId { get; set; }
        [JsonProperty("checked_out_by")] public int? CheckedOutBy { get; set; }
        [JsonProperty("checked_out_name")] public string CheckedOutName { get; set; }
        [JsonProperty("locked_at")] public string LockedAt { get; set; }
        [JsonProperty("lock_reason")] public string LockReason { get; set; }
        [JsonProperty("machine_name")] public string MachineName { get; set; }
        [JsonProperty("latest_sha")] public string LatestSha { get; set; }
        [JsonProperty("local_cache")] public LocalCacheInfo LocalCache { get; set; }
        [JsonProperty("actions")] public Dictionary<string, ActionCheck> Actions { get; set; } = new Dictionary<string, ActionCheck>();
        [JsonProperty("bom")] public object Bom { get; set; }

        public ActionCheck Action(string name) =>
            Actions != null && Actions.TryGetValue(name, out var a) && a != null ? a : new ActionCheck { Ok = false, Why = "" };
    }

    /// <summary>One Kosha folder (GET /api/folders). The root folder, "Kosha", has no parent.</summary>
    public sealed class FolderInfo
    {
        [JsonProperty("id")] public int Id { get; set; }
        [JsonProperty("parent_id")] public int? ParentId { get; set; }
        [JsonProperty("name")] public string Name { get; set; }
    }

    public sealed class SimilarPart
    {
        [JsonProperty("id")] public int Id { get; set; }
        [JsonProperty("part_number")] public string PartNumber { get; set; }
        [JsonProperty("description")] public string Description { get; set; }
        [JsonProperty("score")] public double Score { get; set; }
    }

    /// <summary>One line of an assembly's structure, as the server turns it into the engineering BOM.</summary>
    public sealed class StructureLine
    {
        [JsonProperty("file")] public string File { get; set; }
        [JsonProperty("configuration")] public string Configuration { get; set; } = "";
        [JsonProperty("part_number")] public string PartNumber { get; set; }
        [JsonProperty("description")] public string Description { get; set; }
        [JsonProperty("material")] public string Material { get; set; } = "";
        [JsonProperty("qty")] public int Quantity { get; set; } = 1;
        [JsonProperty("virtual")] public bool IsVirtual { get; set; }
    }

    /// <summary>Everything sent with one check-in.</summary>
    public sealed class CheckinRequest
    {
        public string Folder { get; set; }
        public string FileName { get; set; }
        public byte[] File { get; set; }
        public Dictionary<string, string> Properties { get; set; } = new Dictionary<string, string>();
        public List<StructureLine> Structure { get; set; }
        public byte[] PreviewPng { get; set; }
        public byte[] MeshStl { get; set; }
        public string Comment { get; set; } = "";
        public bool KeepCheckedOut { get; set; }
        public string Configuration { get; set; } = "";
        public string Source { get; set; } = "cad-addin";
        public string LockReason { get; set; } = "";
        public string MachineName { get; set; } = "";
        public string LocalPath { get; set; } = "";
    }

    public sealed class RemapReferenceEntry
    {
        [JsonProperty("old_filename")] public string OldFileName { get; set; } = "";
        [JsonProperty("new_filename")] public string NewFileName { get; set; } = "";
        [JsonProperty("old_path")] public string OldPath { get; set; } = "";
        [JsonProperty("new_path")] public string NewPath { get; set; } = "";
        [JsonProperty("ref_type")] public string RefType { get; set; } = "";
        [JsonProperty("configuration_name")] public string ConfigurationName { get; set; } = "";
    }

    public sealed class RemapFileEntry
    {
        [JsonProperty("old_filename")] public string OldFileName { get; set; } = "";
        [JsonProperty("new_filename")] public string NewFileName { get; set; } = "";
        [JsonProperty("old_path")] public string OldPath { get; set; } = "";
        [JsonProperty("new_path")] public string NewPath { get; set; } = "";
        [JsonProperty("references")] public List<RemapReferenceEntry> References { get; set; } = new List<RemapReferenceEntry>();
    }

    /// <summary>Reference-remapping manifest emitted by copy-tree or safe rename/move.</summary>
    public sealed class RemapManifest
    {
        [JsonProperty("schema")] public string Schema { get; set; } = "kosha.remap.v1";
        [JsonProperty("operation")] public string Operation { get; set; } = "";
        [JsonProperty("old_path")] public string OldPath { get; set; } = "";
        [JsonProperty("new_path")] public string NewPath { get; set; } = "";
        [JsonProperty("files")] public List<RemapFileEntry> Files { get; set; } = new List<RemapFileEntry>();
        [JsonProperty("affected_parents")] public List<RemapFileEntry> AffectedParents { get; set; } = new List<RemapFileEntry>();
    }

    public sealed class LibrarySyncFile
    {
        [JsonProperty("document_id")] public int DocumentId { get; set; }
        [JsonProperty("version_id")] public int VersionId { get; set; }
        [JsonProperty("version")] public int Version { get; set; }
        [JsonProperty("revision")] public string Revision { get; set; } = "";
        [JsonProperty("filename")] public string FileName { get; set; } = "";
        [JsonProperty("rel_path")] public string RelPath { get; set; } = "";
        [JsonProperty("folder_rel")] public string FolderRel { get; set; } = "";
        [JsonProperty("blob_sha")] public string BlobSha { get; set; } = "";
        [JsonProperty("size")] public long Size { get; set; }
    }

    /// <summary>Manifest of read-only shared library files returned by /api/libraries/sync-manifest.</summary>
    public sealed class LibrarySyncManifest
    {
        [JsonProperty("folder_path")] public string FolderPath { get; set; } = "Libraries/KiCad";
        [JsonProperty("read_only")] public bool ReadOnly { get; set; } = true;
        [JsonProperty("files")] public List<LibrarySyncFile> Files { get; set; } = new List<LibrarySyncFile>();
    }
}
