// SPDX-License-Identifier: Apache-2.0
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;
using Kosha.Client;

namespace Kosha.CadCore.UI
{
    /// <summary>
    /// The Kosha pane shown inside a CAD program. It knows nothing about the CAD program itself:
    /// everything goes through <see cref="CadSession"/> and the host's <see cref="ICadHost"/>.
    /// Every handler catches its own errors, so an exception never reaches the CAD program.
    /// </summary>
    public sealed class KoshaTaskPane : UserControl, IUserPrompts
    {
        static readonly Color Accent = Color.FromArgb(155, 29, 119);     // VEGAKosha Magenta-Plum
        static readonly Color WarnInk = Color.FromArgb(138, 58, 8);

        readonly ITokenProtector protector;
        readonly KoshaSettings settings;
        readonly KoshaApiClient api;
        readonly CadSession session;
        DocumentState state;
        bool busy;

        readonly Panel loginPanel = new Panel { Dock = DockStyle.Fill, AutoScroll = true };
        readonly TextBox serverBox = new TextBox();
        readonly TextBox workspaceBox = new TextBox();
        readonly TextBox userBox = new TextBox();
        readonly TextBox passBox = new TextBox { UseSystemPasswordChar = true };

        readonly Panel docPanel = new Panel { Dock = DockStyle.Fill, AutoScroll = true };
        readonly Label userLabel = new Label { AutoSize = false, Height = 24, ForeColor = Color.DimGray };
        readonly Label fileLabel = new Label { AutoSize = false, Height = 44 };
        readonly Label stateLabel = new Label { AutoSize = false, Height = 68 };
        readonly Label folderLabel = new Label { AutoSize = false, Height = 36, ForeColor = Color.DimGray };
        readonly TextBox pnBox = new TextBox();
        readonly TextBox descBox = new TextBox();
        readonly Label materialLabel = new Label { AutoSize = false, Height = 24 };
        readonly Label warnLabel = new Label { AutoSize = false, Height = 64, ForeColor = WarnInk };
        readonly TextBox commentBox = new TextBox { Multiline = true, Height = 60 };
        readonly CheckBox keepBox = new CheckBox { Text = "Keep checked out", AutoSize = true };
        readonly CheckBox withComponentsBox = new CheckBox { Text = "Also check in new and changed components", AutoSize = true, Checked = true };
        readonly Button checkoutBtn = new Button { Text = "Check out", Height = 36 };
        readonly Button checkinBtn = new Button { Text = "Check in", Height = 36 };
        readonly Button batchBtn = new Button { Text = "Batch tree Check-In / Out…", Height = 34 };
        readonly Button undoBtn = new Button { Text = "Undo check-out", Height = 34 };
        readonly Button latestBtn = new Button { Text = "Get latest version", Height = 34 };
        readonly Button nextPnBtn = new Button { Text = "Next number", Height = 32 };
        readonly Button syncMirrorBtn = new Button { Text = "Sync C:\\Kosha", Height = 34 };
        readonly Button openWebBtn = new Button { Text = "Open in VEGAKosha", Height = 34 };
        readonly float dpiScale = 1f;

        public KoshaTaskPane(ICadHost host, string settingsFile = null, ITokenProtector protector = null)
        {
            this.protector = protector ?? TokenProtectors.ForThisMachine();
            settings = KoshaSettings.Load(settingsFile ?? Path.Combine(KoshaSettings.DefaultFolder, "settings.json"), this.protector);
            api = new KoshaApiClient(settings);
            session = new CadSession(host, api, settings, this);
            try { using (var g = CreateGraphics()) dpiScale = Math.Max(1f, g.DpiY / 96f); } catch (Exception) { dpiScale = 1f; }
            AutoScaleMode = AutoScaleMode.None;
            DoubleBuffered = true;
            Font = new Font("Segoe UI", 9.5f, FontStyle.Regular, GraphicsUnit.Point);
            ApplyTheme(host.Theme);
            BuildLogin();
            BuildDoc();
            Controls.Add(docPanel);
            Controls.Add(loginPanel);
            ShowLogin(string.IsNullOrEmpty(settings.Token));
        }

        int Sc(int px) => (int)Math.Round(px * dpiScale);

        public CadSession Session => session;

        void ApplyTheme(CadTheme theme)
        {
            bool dark = theme == CadTheme.Dark;
            BackColor = dark ? Color.FromArgb(37, 41, 46) : Color.White;
            ForeColor = dark ? Color.FromArgb(232, 234, 237) : Color.FromArgb(22, 25, 29);
        }

        // --------------------------------------------------------------- layout
        int Stack(Control parent, int y, params Control[] items)
        {
            int pad = Sc(10);
            int gap = Sc(6);
            foreach (var c in items)
            {
                if (!c.AutoSize) c.Height = Sc(c.Height);
                c.Left = pad;
                c.Top = y;
                c.Width = Math.Max(Sc(180), parent.ClientSize.Width - pad * 2);
                c.Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Top;
                parent.Controls.Add(c);
                y += c.Height + gap;
            }
            return y;
        }

        static Label Caption(string text) =>
            new Label { Text = text, AutoSize = true, Padding = new Padding(0, 2, 0, 0), Font = new Font("Segoe UI Semibold", 8.5f, FontStyle.Regular, GraphicsUnit.Point) };

        static void Primary(Button b)
        {
            b.BackColor = Accent;
            b.ForeColor = Color.White;
            b.FlatStyle = FlatStyle.Flat;
            b.FlatAppearance.BorderSize = 0;
            b.EnabledChanged += (s, e) =>
            {
                b.BackColor = b.Enabled ? Accent : Color.FromArgb(224, 224, 224);
                b.ForeColor = b.Enabled ? Color.White : Color.FromArgb(110, 110, 110);
            };
        }

        void BuildLogin()
        {
            loginPanel.Width = 300;
            var title = new Label { Text = "VEGAKosha", Height = 30, Font = new Font("Segoe UI Semibold", 13f) };
            var sub = new Label { Text = "Sign in with your VEGAKosha account.", Height = 22, ForeColor = Color.DimGray };
            serverBox.Text = settings.ServerUrl;
            workspaceBox.Text = settings.WorkspaceRoot;
            userBox.Text = settings.Username;
            var signIn = new Button { Text = "Sign in", Height = 34 };
            Primary(signIn);
            signIn.Click += async (s, e) => await Run(SignInAsync);
            passBox.KeyDown += async (s, e) => { if (e.KeyCode == Keys.Enter) await Run(SignInAsync); };
            Stack(loginPanel, 12, title, sub, Caption("Kosha server address"), serverBox, Caption("Local workspace folder"), workspaceBox,
                Caption("User name"), userBox, Caption("Password"), passBox, signIn);
        }

        void BuildDoc()
        {
            docPanel.Width = Sc(300);
            docPanel.AutoScrollMargin = new Size(0, Sc(28));
            fileLabel.Font = new Font("Segoe UI Semibold", 10f, FontStyle.Regular, GraphicsUnit.Point);
            Primary(checkinBtn);
            checkoutBtn.Click += async (s, e) => await Run(async () => { await session.CheckOutAsync(state); await RefreshAsync(); });
            checkinBtn.Click += async (s, e) => await Run(CheckInAsync);
            batchBtn.Click += async (s, e) => await Run(OpenBatchTreeAsync);
            undoBtn.Click += async (s, e) => await Run(async () => { await session.UndoCheckOutAsync(state); await RefreshAsync(); });
            latestBtn.Click += async (s, e) => await Run(async () => { await session.GetLatestAsync(state); await RefreshAsync(); });
            nextPnBtn.Click += async (s, e) => await Run(NextNumberAsync);
            syncMirrorBtn.Click += async (s, e) => await Run(SyncMirrorAsync);
            openWebBtn.Click += (s, e) => SafeOpen(session.WebUrl(state));
            var brandBar = new Label
            {
                Text = "  VEGAKosha PLM",
                Height = 32,
                BackColor = Accent,
                ForeColor = Color.White,
                Font = new Font("Segoe UI Semibold", 9.5f, FontStyle.Regular, GraphicsUnit.Point),
                TextAlign = ContentAlignment.MiddleLeft,
            };

            var quickLinks = new FlowLayoutPanel
            {
                AutoSize = true,
                AutoSizeMode = AutoSizeMode.GrowAndShrink,
                FlowDirection = FlowDirection.LeftToRight,
                WrapContents = true,
                Margin = new Padding(0),
                Padding = new Padding(0, 2, 0, 2),
            };
            LinkLabel QuickLink(string label, string hash)
            {
                var ll = new LinkLabel { Text = label, AutoSize = true, Margin = new Padding(0, 2, 12, 2), LinkColor = Accent, ActiveLinkColor = Accent };
                ll.LinkClicked += (s, e) => OpenRoute(hash);
                return ll;
            }
            quickLinks.Controls.Add(QuickLink("Explorer", "#/files"));
            quickLinks.Controls.Add(QuickLink("BOMs", "#/boms"));
            quickLinks.Controls.Add(QuickLink("ECOs", "#/changes"));
            quickLinks.Controls.Add(QuickLink("Deviations", "#/deviations"));

            var signOut = new LinkLabel { Text = "Sign out", AutoSize = true, Padding = new Padding(0, 4, 0, 12) };
            signOut.LinkClicked += (s, e) => { session.SignOut(); SaveSettings(); ShowLogin(true); };
            Stack(docPanel, Sc(10), brandBar, quickLinks, userLabel, fileLabel, stateLabel, folderLabel,
                Caption("Part number"), pnBox, nextPnBtn, Caption("Description"), descBox, Caption("Material"), materialLabel,
                warnLabel, checkoutBtn, Caption("Comment for this version"), commentBox, keepBox, withComponentsBox, checkinBtn, batchBtn,
                undoBtn, latestBtn, syncMirrorBtn, openWebBtn, signOut);
        }

        void ShowLogin(bool login)
        {
            loginPanel.Visible = login;
            docPanel.Visible = !login;
            if (!login) _ = Run(RefreshAsync);
        }

        void SaveSettings()
        {
            try { settings.Save(protector); }
            catch (Exception ex) when (ex is IOException || ex is UnauthorizedAccessException) { /* settings are a convenience */ }
        }

        static void SafeOpen(string url)
        {
            if (string.IsNullOrWhiteSpace(url)) return;
            _ = OpenInDesktopAppOrBrowserAsync(url);
        }

        static async Task OpenInDesktopAppOrBrowserAsync(string url)
        {
            try
            {
                using (var http = new System.Net.Http.HttpClient { Timeout = TimeSpan.FromMilliseconds(800) })
                {
                    var escaped = url.Replace("\\", "\\\\").Replace("\"", "\\\"");
                    var body = new System.Net.Http.StringContent("{\"url\":\"" + escaped + "\"}", System.Text.Encoding.UTF8, "application/json");
                    var resp = await http.PostAsync("http://127.0.0.1:47321/app/navigate", body).ConfigureAwait(false);
                    if (resp.IsSuccessStatusCode) return;
                }
            }
            catch (Exception)
            {
                // VEGAKosha Desktop not running; fall back to default browser.
            }
            try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
            catch (Exception) { }
        }

        async Task SyncMirrorAsync()
        {
            try
            {
                using (var http = new System.Net.Http.HttpClient { Timeout = TimeSpan.FromSeconds(5) })
                {
                    await http.PostAsync("http://127.0.0.1:47321/workspace/sync", new System.Net.Http.StringContent("{}")).ConfigureAwait(true);
                }
            }
            catch (Exception)
            {
                // VEGAKosha Desktop bridge may not be running; still refresh active document state.
            }
            await RefreshAsync().ConfigureAwait(true);
        }

        /// <summary>Runs one action: busy cursor, no double clicks, every error turned into a calm message.</summary>
        async Task Run(Func<Task> action)
        {
            if (busy) return;
            busy = true;
            Cursor = Cursors.WaitCursor;
            try
            {
                await action();
            }
            catch (KoshaException ex)
            {
                if (ex.IsSignInNeeded) { session.SignOut(); SaveSettings(); ShowLogin(true); }
                MessageBox.Show(this, ex.Message, "Kosha", MessageBoxButtons.OK, ex.Status >= 500 ? MessageBoxIcon.Error : MessageBoxIcon.Warning);
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "Something went wrong in the Kosha add-in: " + ex.Message + Environment.NewLine +
                                      "Your files on this PC were not changed.", "Kosha", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            finally
            {
                Cursor = Cursors.Default;
                busy = false;
            }
        }

        public bool Confirm(string title, string message) =>
            MessageBox.Show(this, message, title, MessageBoxButtons.OKCancel, MessageBoxIcon.Question) == DialogResult.OK;

        // --------------------------------------------------------------- actions
        async Task SignInAsync()
        {
            settings.ServerUrl = serverBox.Text.Trim();
            settings.WorkspaceRoot = workspaceBox.Text.Trim();
            var user = await session.SignInAsync(userBox.Text.Trim(), passBox.Text);
            passBox.Text = "";
            SaveSettings();
            userLabel.Text = "Signed in as " + (user?.FullName ?? settings.Username);
            ShowLogin(false);
        }

        /// <summary>Call when the active document changes or is saved.</summary>
        public void RefreshStatus()
        {
            if (docPanel.Visible) _ = Run(RefreshAsync);
        }

        public void OpenRoute(string hashRoute)
        {
            var baseUrl = string.IsNullOrWhiteSpace(settings.ServerUrl) ? "http://127.0.0.1:8080" : settings.ServerUrl.TrimEnd('/');
            var hash = string.IsNullOrWhiteSpace(hashRoute) ? "#/home" : hashRoute;
            SafeOpen(baseUrl + "/" + hash);
        }

        public void TriggerCheckOut()
        {
            if (!docPanel.Visible) { ShowLogin(true); return; }
            _ = Run(async () => { await RefreshAsync(); await session.CheckOutAsync(state); await RefreshAsync(); });
        }

        public void TriggerCheckIn()
        {
            if (!docPanel.Visible) { ShowLogin(true); return; }
            _ = Run(async () => { await RefreshAsync(); await CheckInAsync(); });
        }

        public void TriggerGetLatest()
        {
            if (!docPanel.Visible) { ShowLogin(true); return; }
            _ = Run(async () => { await RefreshAsync(); await session.GetLatestAsync(state); await RefreshAsync(); });
        }

        public void TriggerSyncMirror()
        {
            _ = Run(SyncMirrorAsync);
        }

        public void TriggerOpenWeb()
        {
            var url = state != null ? session.WebUrl(state) : null;
            if (!string.IsNullOrWhiteSpace(url)) SafeOpen(url);
            else OpenRoute("#/files");
        }

        async Task RefreshAsync()
        {
            state = await session.DescribeAsync(session.Host.ActiveDocument);
            fileLabel.Text = state.Title;
            stateLabel.Text = state.Message;
            folderLabel.Text = state.Folder;
            pnBox.Text = state.PartNumber;
            descBox.Text = state.Description;
            materialLabel.Text = state.Material;
            warnLabel.Text = state.Warning;
            withComponentsBox.Visible = batchBtn.Visible = state.OffersComponents;
            batchBtn.Enabled = state.Document != null && state.Document.IsSaved;
            checkoutBtn.Enabled = state.CanCheckOut;
            checkinBtn.Enabled = state.CanCheckIn;
            undoBtn.Enabled = state.CanUndo;
            latestBtn.Enabled = state.CanGetLatest;
            openWebBtn.Enabled = state.CanOpenInBrowser;
            pnBox.ReadOnly = descBox.ReadOnly = !state.CanCheckIn;
            nextPnBtn.Enabled = state.CanCheckIn;
        }

        async Task CheckInAsync()
        {
            var outcome = await session.CheckInAsync(state, pnBox.Text, descBox.Text, commentBox.Text, keepBox.Checked, withComponentsBox.Checked);
            commentBox.Text = "";
            MessageBox.Show(this, outcome.Summary(), "Kosha", MessageBoxButtons.OK, MessageBoxIcon.Information);
            await RefreshAsync();
        }

        async Task OpenBatchTreeAsync()
        {
            var inspection = await session.BuildBatchTreeAsync(state?.Document);
            using (var dlg = new BatchTreeDialog(inspection))
            {
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                if (dlg.ChosenAction == BatchTreeAction.CheckOut)
                {
                    int n = await session.BatchCheckOutAsync(inspection.Nodes);
                    MessageBox.Show(this, $"Checked out {n} file(s).", "Kosha", MessageBoxButtons.OK, MessageBoxIcon.Information);
                }
                else if (dlg.ChosenAction == BatchTreeAction.CheckIn)
                {
                    var outcome = await session.BatchCheckInAsync(inspection.Nodes, dlg.Comment, dlg.KeepCheckedOut, inspection.VirtualComponents);
                    MessageBox.Show(this, outcome.Summary(), "Kosha", MessageBoxButtons.OK, MessageBoxIcon.Information);
                }
            }
            await RefreshAsync();
        }

        async Task NextNumberAsync()
        {
            string prefix = settings.PartNumberPrefix;
            using (var f = new Form { Text = "Part number prefix", Width = 320, Height = 150, FormBorderStyle = FormBorderStyle.FixedDialog,
                                      StartPosition = FormStartPosition.CenterParent, MinimizeBox = false, MaximizeBox = false })
            {
                var tb = new TextBox { Text = prefix, Left = 12, Top = 14, Width = 280 };
                var ok = new Button { Text = "Get number", Left = 192, Top = 50, Width = 100, DialogResult = DialogResult.OK };
                f.Controls.Add(tb);
                f.Controls.Add(ok);
                f.AcceptButton = ok;
                if (f.ShowDialog(this) != DialogResult.OK) return;
                prefix = tb.Text.Trim();
            }
            pnBox.Text = await session.NextNumberAsync(state?.Document, prefix);
            SaveSettings();
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) api.Dispose();
            base.Dispose(disposing);
        }
    }
}
