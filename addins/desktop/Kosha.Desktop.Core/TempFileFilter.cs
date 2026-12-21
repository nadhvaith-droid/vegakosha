// SPDX-License-Identifier: Apache-2.0
using System;
using System.IO;

namespace Kosha.Desktop.Core
{
    /// <summary>
    /// Filters CAD, ECAD, Office, and OS temporary/lock files so C:\Kosha\ watchers and sync never pick up noise.
    /// </summary>
    public static class TempFileFilter
    {
        public static bool IsIgnored(string relativeOrFullPath)
        {
            if (string.IsNullOrWhiteSpace(relativeOrFullPath)) return true;
            var norm = relativeOrFullPath.Replace('\\', '/').Trim('/');
            if (string.IsNullOrEmpty(norm)) return true;

            var segments = norm.Split('/');
            foreach (var seg in segments)
            {
                if (string.IsNullOrEmpty(seg)) continue;
                var lower = seg.ToLowerInvariant();
                if (lower.EndsWith("-backups") || lower == ".kosha" || lower == ".git" || lower == "fp-info-cache")
                    return true;
            }

            var name = Path.GetFileName(norm);
            if (string.IsNullOrEmpty(name)) return true;
            var n = name.ToLowerInvariant();

            if (n == "thumbs.db" || n == ".ds_store" || n == "desktop.ini" || n == "fp-info-cache")
                return true;
            if (n.StartsWith("~$") || n.EndsWith(".tmp") || n.EndsWith(".bak") || n.EndsWith(".lck"))
                return true;
            if (n.StartsWith("swxjrnl."))
                return true;
            if (n.StartsWith("~") && n.EndsWith(".lck"))
                return true;
            if (n.Contains(".kicad_") && n.EndsWith("-bak"))
                return true;

            return false;
        }
    }
}
