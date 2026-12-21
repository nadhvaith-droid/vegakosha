// SPDX-License-Identifier: Apache-2.0
using System;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using Kosha.Desktop.Core;

namespace Kosha.Desktop
{
    /// <summary>
    /// Kosha.Desktop.exe [--surface=taskbar|tray|both] [--url=http://...]   launch VEGAKosha Desktop (WebView2 container and/or tray)
    /// Kosha.Desktop.exe --shortcut [--surface=taskbar|tray|both]           create Start Menu shortcut pinnable to Start/Taskbar
    /// Kosha.Desktop.exe checkin "file"                                     an Explorer verb: checkin, checkout, show, latest, undo
    /// Kosha.Desktop.exe register | unregister                              add or remove Explorer verbs, Start Menu shortcut, and start-up
    /// </summary>
    static class Program
    {
        [DllImport("shell32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern int SetCurrentProcessExplicitAppUserModelID(string AppID);

        [STAThread]
        static int Main(string[] args)
        {
            try { SetCurrentProcessExplicitAppUserModelID("VEGAKosha.Desktop"); } catch (Exception) { }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
            Application.ThreadException += (s, e) => ShowError(e.Exception);
            try
            {
                var cmd = DesktopCommand.Parse(args);
                var exePath = Environment.ProcessPath ?? Application.ExecutablePath;
                switch (cmd.Verb)
                {
                    case DesktopVerb.Invalid:
                        MessageBox.Show(cmd.Error, "VEGAKosha Desktop", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                        return 2;
                    case DesktopVerb.Register:
                        return Registration.Register(exePath, cmd.Surface, cmd.Url) ? 0 : 1;
                    case DesktopVerb.Unregister:
                        return Registration.Unregister() ? 0 : 1;
                    case DesktopVerb.Shortcut:
                        return Registration.CreateStartMenuShortcut(exePath, cmd.Surface, cmd.Url) ? 0 : 1;
                    case DesktopVerb.Tray:
                        if (cmd.CreateShortcut) Registration.CreateStartMenuShortcut(exePath, cmd.Surface, cmd.Url);
                        return TrayContext.Run(cmd.Surface, cmd.Url);
                    default:
                        using (var app = new DesktopApp())
                        using (var form = new ActionForm(app, cmd.Verb, cmd.Path))
                            Application.Run(form);
                        return 0;
                }
            }
            catch (Exception ex)
            {
                ShowError(ex);
                return 1;
            }
        }

        static void ShowError(Exception ex)
        {
            try
            {
                MessageBox.Show("Something went wrong in VEGAKosha Desktop: " + ex.Message + Environment.NewLine +
                                "Your files on this PC were not changed.", "VEGAKosha Desktop", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            catch (Exception)
            {
                // no way left to tell the user
            }
        }
    }
}
