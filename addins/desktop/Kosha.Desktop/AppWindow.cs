// SPDX-License-Identifier: Apache-2.0
using System;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;
using Kosha.Desktop.Core;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Kosha.Desktop
{
    /// <summary>
    /// Lightweight native WebView2 container window for VEGAKosha.
    /// Reuses Windows' built-in Edge WebView2 runtime (zero bundled Chromium) and keeps user data under %LOCALAPPDATA%\VEGAKosha\WebView2.
    /// </summary>
    sealed class AppWindow : Form
    {
        readonly string initialUrl;
        readonly bool hideOnClose;
        readonly WebView2 webView = new WebView2 { Dock = DockStyle.Fill };
        bool allowExit;

        const int MinLogicalWidth = 1120;
        const int MinLogicalHeight = 700; // 16:10 engineering workstation minimum
        const double TargetAspect = 16.0 / 10.0;

        public AppWindow(string url, DesktopSurface surface)
        {
            initialUrl = string.IsNullOrWhiteSpace(url) ? "http://127.0.0.1:8080" : url.Trim();
            hideOnClose = surface == DesktopSurface.Both || surface == DesktopSurface.Tray;

            AutoScaleMode = AutoScaleMode.Dpi;
            Text = "VEGAKosha";
            Icon = KoshaIcon.Tray();
            StartPosition = FormStartPosition.CenterScreen;
            ShowInTaskbar = surface != DesktopSurface.Tray;

            ApplySizingForCurrentScreen();

            Controls.Add(webView);
            Shown += async (s, e) => await InitWebViewAsync();
        }

        void ApplySizingForCurrentScreen()
        {
            var wa = Screen.FromPoint(Cursor.Position).WorkingArea;
            double scale = Math.Max(1.0, DeviceDpi / 96.0);

            int minW = Math.Min((int)Math.Round(MinLogicalWidth * scale), Math.Max(800, wa.Width - 40));
            int minH = Math.Min((int)Math.Round(MinLogicalHeight * scale), Math.Max(500, wa.Height - 40));
            MinimumSize = new Size(minW, minH);

            // Pick a clean 16:10 initial window fitting ~84% of the active monitor's working area
            int targetH = Math.Min((int)Math.Round(900 * scale), (int)Math.Round(wa.Height * 0.84));
            int targetW = (int)Math.Round(targetH * TargetAspect);
            if (targetW > (int)Math.Round(wa.Width * 0.88))
            {
                targetW = (int)Math.Round(wa.Width * 0.88);
                targetH = (int)Math.Round(targetW / TargetAspect);
            }

            Size = new Size(Math.Max(minW, targetW), Math.Max(minH, targetH));
        }

        public void ForceClose()
        {
            allowExit = true;
            Close();
        }

        public void BringToFrontAndShow(bool showInTaskbar = true)
        {
            ShowInTaskbar = showInTaskbar;
            if (!Visible) Show();
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            Activate();
            BringToFront();
        }

        public void NavigateTo(string url)
        {
            if (string.IsNullOrWhiteSpace(url)) return;
            try
            {
                if (webView?.CoreWebView2 != null)
                {
                    webView.CoreWebView2.Navigate(url);
                }
            }
            catch (Exception) { }
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (!allowExit && hideOnClose && e.CloseReason == CloseReason.UserClosing)
            {
                e.Cancel = true;
                Hide();
                return;
            }
            base.OnFormClosing(e);
        }

        async Task InitWebViewAsync()
        {
            try
            {
                var userDataDir = Path.Combine(WorkspaceStateStore.DefaultStateFolder, "WebView2");
                Directory.CreateDirectory(userDataDir);
                var env = await CoreWebView2Environment.CreateAsync(null, userDataDir);
                await webView.EnsureCoreWebView2Async(env);

                var core = webView.CoreWebView2;
                core.Settings.IsStatusBarEnabled = false;
                core.Settings.AreDefaultContextMenusEnabled = true;
                core.Settings.AreDevToolsEnabled = true;

                core.DocumentTitleChanged += (s, e) =>
                {
                    if (!IsDisposed && !string.IsNullOrWhiteSpace(core.DocumentTitle))
                        Text = core.DocumentTitle;
                };

                core.NewWindowRequested += (s, e) =>
                {
                    e.Handled = true;
                    if (Uri.TryCreate(e.Uri, UriKind.Absolute, out var target) &&
                        Uri.TryCreate(initialUrl, UriKind.Absolute, out var home) &&
                        string.Equals(target.Authority, home.Authority, StringComparison.OrdinalIgnoreCase))
                    {
                        core.Navigate(e.Uri);
                    }
                    else
                    {
                        DesktopApp.OpenInBrowser(e.Uri);
                    }
                };

                core.Navigate(initialUrl);
            }
            catch (Exception ex)
            {
                Controls.Remove(webView);
                var panel = new Panel { Dock = DockStyle.Fill, Padding = new Padding(32) };
                var lbl = new Label
                {
                    AutoSize = false,
                    Dock = DockStyle.Top,
                    Height = 72,
                    Text = "WebView2 runtime could not initialize (" + ex.Message + ").\nYou can still open VEGAKosha in your browser:",
                };
                var btn = new Button { Text = "Open " + initialUrl + " in Browser", Width = 280, Height = 36, Top = 84, Left = 32 };
                btn.Click += (s, e) => DesktopApp.OpenInBrowser(initialUrl);
                panel.Controls.Add(btn);
                panel.Controls.Add(lbl);
                Controls.Add(panel);
            }
        }
    }
}
