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
            for (var i = 0; i < segments.Length; i++)
            {
                var seg = segments[i];
                if (string.IsNullOrEmpty(seg)) continue;
                var lower = seg.ToLowerInvariant();
                if (lower.EndsWith("-backups") || lower == ".kosha" || lower == ".git" || lower == "fp-info-cache")
                    return true;
                // Ignore ANSYS/Workbench simulation caches (*_files/dp*)
                if (lower.EndsWith("_files") && i + 1 < segments.Length && segments[i + 1].ToLowerInvariant().StartsWith("dp"))
                    return true;
            }

            var name = Path.GetFileName(norm);
            if (string.IsNullOrEmpty(name)) return true;
            var n = name.ToLowerInvariant();

            if (n == "thumbs.db" || n == ".ds_store" || n == "desktop.ini" || n == "fp-info-cache")
                return true;
            if (n.StartsWith("~$") || n.EndsWith(".tmp") || n.EndsWith(".bak") || n.EndsWith(".lck"))
                return true;
            // Ignore heavy FEA/CFD solver scratch files so multi-GB caches never hit the server
            if (n.EndsWith(".rst") || n.EndsWith(".rth") || n.EndsWith(".cas") || n.EndsWith(".dat") || n.EndsWith(".odb"))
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
