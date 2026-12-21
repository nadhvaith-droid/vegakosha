// SPDX-License-Identifier: Apache-2.0
using System;
using System.Collections.Generic;
using System.Linq;

namespace Kosha.Desktop.Core
{
    /// <summary>Where VEGAKosha Desktop surfaces in Windows: Taskbar window, System Tray ("Show hidden icons"), or both.</summary>
    public enum DesktopSurface
    {
        Both,
        Taskbar,
        Tray,
    }

    public enum DesktopVerb
    {
        /// <summary>No verb: run the desktop app (window and/or tray icon based on Surface).</summary>
        Tray,
        CheckIn,
        CheckOut,
        Show,
        GetLatest,
        UndoCheckOut,
        /// <summary>Add the Explorer right-click verbs, Start Menu shortcut, and start-up entry for this Windows user.</summary>
        Register,
        /// <summary>Remove them again.</summary>
        Unregister,
        /// <summary>Create or update the Start Menu shortcut only.</summary>
        Shortcut,
        /// <summary>Apply a kosha.remap.v1 JSON manifest to local files and CAD pointers.</summary>
        ApplyRemap,
        /// <summary>Sync protected read-only shared KiCad/CAD library files into the local workspace.</summary>
        SyncLibrary,
        /// <summary>The command line could not be understood; see <see cref="DesktopCommand.Error"/>.</summary>
        Invalid,
    }

    /// <summary>
    /// What Kosha.Desktop.exe was asked to do. Explorer starts it as  Kosha.Desktop.exe checkin "C:\Kosha\Products\Spec.docx".
    /// </summary>
    public sealed class DesktopCommand
    {
        static readonly Dictionary<string, DesktopVerb> Verbs = new Dictionary<string, DesktopVerb>(StringComparer.OrdinalIgnoreCase)
        {
            ["tray"] = DesktopVerb.Tray,
            ["checkin"] = DesktopVerb.CheckIn,
            ["checkout"] = DesktopVerb.CheckOut,
            ["show"] = DesktopVerb.Show,
            ["latest"] = DesktopVerb.GetLatest,
            ["undo"] = DesktopVerb.UndoCheckOut,
            ["register"] = DesktopVerb.Register,
            ["unregister"] = DesktopVerb.Unregister,
            ["shortcut"] = DesktopVerb.Shortcut,
            ["remap"] = DesktopVerb.ApplyRemap,
            ["synclib"] = DesktopVerb.SyncLibrary,
        };

        public DesktopVerb Verb { get; private set; }
        public DesktopSurface Surface { get; private set; } = DesktopSurface.Both;
        public string Url { get; private set; } = "";
        public bool CreateShortcut { get; private set; }
        public string Path { get; private set; } = "";
        public string Error { get; private set; } = "";

        public bool NeedsFile => Verb == DesktopVerb.CheckIn || Verb == DesktopVerb.CheckOut || Verb == DesktopVerb.Show ||
                                 Verb == DesktopVerb.GetLatest || Verb == DesktopVerb.UndoCheckOut || Verb == DesktopVerb.ApplyRemap;

        /// <summary>The word to put on the command line for a verb ("checkin"), as Explorer uses it.</summary>
        public static string ArgumentFor(DesktopVerb verb) => Verbs.First(kv => kv.Value == verb).Key;

        /// <summary>Plain words for a verb, for windows and the activity list.</summary>
        public static string Describe(DesktopVerb verb)
        {
            switch (verb)
            {
                case DesktopVerb.CheckIn: return "Check in";
                case DesktopVerb.CheckOut: return "Check out";
                case DesktopVerb.Show: return "Show in Kosha";
                case DesktopVerb.GetLatest: return "Get latest version";
                case DesktopVerb.UndoCheckOut: return "Undo check-out";
                case DesktopVerb.Register: return "Add to Explorer";
                case DesktopVerb.Unregister: return "Remove from Explorer";
                case DesktopVerb.ApplyRemap: return "Apply reference remap";
                case DesktopVerb.SyncLibrary: return "Sync shared KiCad library";
                default: return "Kosha Desktop";
            }
        }

        public static DesktopCommand Parse(IList<string> args)
        {
            var raw = (args ?? new string[0]).Where(a => !string.IsNullOrWhiteSpace(a)).Select(a => a.Trim()).ToList();
            var surface = DesktopSurface.Both;
            string url = "";
            bool createShortcut = false;
            var positional = new List<string>();

            for (int i = 0; i < raw.Count; i++)
            {
                var a = raw[i];
                if (a.StartsWith("--surface=", StringComparison.OrdinalIgnoreCase) || a.StartsWith("/surface=", StringComparison.OrdinalIgnoreCase))
                {
                    var val = a.Substring(a.IndexOf('=') + 1).Trim();
                    if (!TryParseSurface(val, out surface))
                        return Invalid("Unknown --surface value \"" + val + "\". Use taskbar, tray, or both.");
                    continue;
                }
                if (string.Equals(a, "--surface", StringComparison.OrdinalIgnoreCase))
                {
                    if (i + 1 >= raw.Count || !TryParseSurface(raw[i + 1], out surface))
                        return Invalid("Specify --surface taskbar, tray, or both.");
                    i++;
                    continue;
                }
                if (string.Equals(a, "--taskbar", StringComparison.OrdinalIgnoreCase))
                {
                    surface = DesktopSurface.Taskbar;
                    continue;
                }
                if (string.Equals(a, "--tray", StringComparison.OrdinalIgnoreCase))
                {
                    surface = DesktopSurface.Tray;
                    continue;
                }
                if (string.Equals(a, "--both", StringComparison.OrdinalIgnoreCase))
                {
                    surface = DesktopSurface.Both;
                    continue;
                }
                if (a.StartsWith("--url=", StringComparison.OrdinalIgnoreCase))
                {
                    url = a.Substring(6).Trim().Trim('"');
                    continue;
                }
                if (string.Equals(a, "--shortcut", StringComparison.OrdinalIgnoreCase) || string.Equals(a, "--start-menu", StringComparison.OrdinalIgnoreCase))
                {
                    createShortcut = true;
                    continue;
                }
                positional.Add(a);
            }

            if (positional.Count == 0)
            {
                return new DesktopCommand
                {
                    Verb = createShortcut ? DesktopVerb.Shortcut : DesktopVerb.Tray,
                    Surface = surface,
                    Url = url,
                    CreateShortcut = createShortcut,
                };
            }

            string word = positional[0].TrimStart('-', '/');
            if (!Verbs.TryGetValue(word, out var verb))
                return Invalid("Kosha Desktop does not know the command \"" + positional[0] + "\". Use one of: " + string.Join(", ", Verbs.Keys) + ".");
            var cmd = new DesktopCommand { Verb = verb, Surface = surface, Url = url, CreateShortcut = createShortcut };
            if (!cmd.NeedsFile)
                return positional.Count == 1 ? cmd : Invalid("\"" + word + "\" does not take a file.");
            if (positional.Count < 2)
                return Invalid("Say which file to " + Describe(verb).ToLowerInvariant() + ", for example: Kosha.Desktop.exe " + word + " \"C:\\Kosha\\Products\\Spec.docx\"");
            if (positional.Count > 2)
                return Invalid("Give one file at a time. Put the path in quotes when it has spaces.");
            cmd.Path = positional[1].Trim('"');
            return cmd;
        }

        static bool TryParseSurface(string value, out DesktopSurface surface)
        {
            if (string.Equals(value, "taskbar", StringComparison.OrdinalIgnoreCase)) { surface = DesktopSurface.Taskbar; return true; }
            if (string.Equals(value, "tray", StringComparison.OrdinalIgnoreCase) || string.Equals(value, "hidden", StringComparison.OrdinalIgnoreCase)) { surface = DesktopSurface.Tray; return true; }
            if (string.Equals(value, "both", StringComparison.OrdinalIgnoreCase)) { surface = DesktopSurface.Both; return true; }
            surface = DesktopSurface.Both;
            return false;
        }

        static DesktopCommand Invalid(string error) => new DesktopCommand { Verb = DesktopVerb.Invalid, Error = error };
    }
}
