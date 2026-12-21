// SPDX-License-Identifier: Apache-2.0
using System;
using System.IO;
using System.Security;
using System.Windows.Forms;
using Kosha.Desktop.Core;
using Microsoft.Win32;

namespace Kosha.Desktop
{
    /// <summary>
    /// Writes and removes the Explorer verbs and the start-up entry described by <see cref="ExplorerVerbs"/>, under
    /// HKEY_CURRENT_USER only, so no administrator rights are needed and other users of the PC are not affected.
    /// The registry API treats the "*" key name literally (it is not a wildcard there).
    /// </summary>
    static class Registration
    {
        public static bool Register(string exePath, DesktopSurface surface = DesktopSurface.Both, string url = "")
        {
            try
            {
                foreach (var entry in ExplorerVerbs.Entries(exePath)) Write(entry);
                Write(ExplorerVerbs.StartupEntry(exePath));
                PinWorkspaceToQuickAccess(@"C:\Kosha");
                CreateStartMenuShortcut(exePath, surface, url);
                return true;
            }
            catch (Exception ex) when (ex is UnauthorizedAccessException || ex is SecurityException || ex is IOException)
            {
                MessageBox.Show("VEGAKosha Desktop could not add its commands to the Explorer menu: " + ex.Message, "VEGAKosha Desktop",
                                MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return false;
            }
        }

        public static string StartMenuShortcutPath => Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.Programs),
            "VEGAKosha.lnk");

        /// <summary>Creates a Start Menu shortcut (%APPDATA%\Microsoft\Windows\Start Menu\Programs\VEGAKosha.lnk) pinnable to Start and Taskbar.</summary>
        public static bool CreateStartMenuShortcut(string exePath, DesktopSurface surface = DesktopSurface.Taskbar, string url = "")
        {
            try
            {
                if (string.IsNullOrWhiteSpace(exePath)) return false;
                var shellType = Type.GetTypeFromProgID("WScript.Shell");
                if (shellType == null) return false;
                var lnkPath = StartMenuShortcutPath;
                Directory.CreateDirectory(Path.GetDirectoryName(lnkPath));

                var surfaceArg = surface == DesktopSurface.Tray ? "--surface=tray"
                    : surface == DesktopSurface.Taskbar ? "--surface=taskbar"
                    : "--surface=both";
                var args = string.IsNullOrWhiteSpace(url) ? surfaceArg : $"{surfaceArg} --url=\"{url}\"";

                dynamic shell = Activator.CreateInstance(shellType);
                dynamic shortcut = shell.CreateShortcut(lnkPath);
                shortcut.TargetPath = exePath;
                shortcut.Arguments = args;
                shortcut.WorkingDirectory = Path.GetDirectoryName(exePath) ?? "";
                shortcut.Description = "VEGAKosha PLM Desktop";
                shortcut.IconLocation = exePath + ",0";
                shortcut.Save();
                return true;
            }
            catch (Exception)
            {
                return false;
            }
        }

        public static void RemoveStartMenuShortcut()
        {
            try
            {
                var p = StartMenuShortcutPath;
                if (File.Exists(p)) File.Delete(p);
            }
            catch (Exception) { }
        }

        /// <summary>Pins C:\Kosha to Windows Quick Access so SolidWorks/KiCad/Office Open dialogs land there in one click.</summary>
        public static void PinWorkspaceToQuickAccess(string workspaceRoot)
        {
            try
            {
                if (string.IsNullOrWhiteSpace(workspaceRoot)) return;
                Directory.CreateDirectory(workspaceRoot);
                var shellType = Type.GetTypeFromProgID("Shell.Application");
                if (shellType == null) return;
                dynamic shell = Activator.CreateInstance(shellType);
                dynamic ns = shell.Namespace(workspaceRoot);
                ns?.Self?.InvokeVerb("pintohome");
            }
            catch (Exception)
            {
                // Best-effort shell pin; never block registration
            }
        }

        static void Write(RegistryEntry entry)
        {
            using (var key = Registry.CurrentUser.CreateSubKey(entry.Key))
                key.SetValue(entry.Name, entry.Value, RegistryValueKind.String);
        }

        public static bool Unregister()
        {
            try
            {
                foreach (var key in ExplorerVerbs.VerbKeys) Registry.CurrentUser.DeleteSubKeyTree(key, false);
                using (var run = Registry.CurrentUser.OpenSubKey(ExplorerVerbs.RunKey, true))
                    run?.DeleteValue(ExplorerVerbs.RunValueName, false);
                RemoveStartMenuShortcut();
                return true;
            }
            catch (Exception ex) when (ex is UnauthorizedAccessException || ex is SecurityException || ex is IOException)
            {
                MessageBox.Show("VEGAKosha Desktop could not remove its commands from the Explorer menu: " + ex.Message, "VEGAKosha Desktop",
                                MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return false;
            }
        }
    }
}
