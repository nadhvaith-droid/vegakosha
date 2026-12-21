// SPDX-License-Identifier: Apache-2.0
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Windows.Forms;

namespace Kosha.CadCore.UI
{
    public enum BatchTreeAction { Cancel, CheckIn, CheckOut }

    /// <summary>
    /// Batch Assembly Tree Check-In / Check-Out dialog listing dirty sub-parts, drawings, configurations,
    /// and any unsaved virtual components in a single window.
    /// </summary>
    public sealed class BatchTreeDialog : Form
    {
        readonly ListView list = new ListView
        {
            View = View.Details,
            CheckBoxes = true,
            FullRowSelect = true,
            GridLines = true,
            Dock = DockStyle.Fill,
        };
        readonly TextBox commentBox = new TextBox { Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Top };
        readonly CheckBox keepBox = new CheckBox { Text = "Keep root assembly checked out", AutoSize = true };
        readonly List<CadSession.BatchTreeNode> nodes;

        public BatchTreeAction ChosenAction { get; private set; } = BatchTreeAction.Cancel;
        public string Comment => commentBox.Text.Trim();
        public bool KeepCheckedOut => keepBox.Checked;

        public BatchTreeDialog(CadSession.BatchTreeInspection inspection)
        {
            nodes = inspection?.Nodes ?? new List<CadSession.BatchTreeNode>();
            var virtuals = inspection?.VirtualComponents ?? new List<string>();

            Text = "Kosha Batch Assembly Tree Check-In / Check-Out";
            Width = 760;
            Height = 460;
            StartPosition = FormStartPosition.CenterParent;
            MinimumSize = new Size(560, 340);

            list.Columns.Add("File", 230);
            list.Columns.Add("Config", 110);
            list.Columns.Add("Status", 180);
            list.Columns.Add("Folder", 210);

            foreach (var n in nodes)
            {
                var item = new ListViewItem(n.FileName + (n.IsRoot ? " (Root)" : "")) { Checked = n.Selected, Tag = n };
                item.SubItems.Add(n.Configuration);
                item.SubItems.Add(n.StatusText);
                item.SubItems.Add(n.KoshaFolder);
                if (n.CheckedOutByOther) item.ForeColor = Color.Firebrick;
                else if (n.IsDirty || !n.ExistsInKosha) item.ForeColor = Color.DarkBlue;
                list.Items.Add(item);
            }

            list.ItemChecked += (s, e) =>
            {
                if (e.Item?.Tag is CadSession.BatchTreeNode node)
                {
                    if (node.CheckedOutByOther && e.Item.Checked) e.Item.Checked = false;
                    else node.Selected = e.Item.Checked;
                }
            };

            if (virtuals.Count > 0)
            {
                var warn = new Label
                {
                    Dock = DockStyle.Top,
                    Height = 38,
                    Padding = new Padding(8),
                    BackColor = Color.FromArgb(255, 240, 224),
                    ForeColor = Color.FromArgb(148, 52, 12),
                    Text = "Virtual Components detected (" + string.Join(", ", virtuals.Take(5)) +
                           ") — save externally before check-in/release.",
                };
                Controls.Add(warn);
            }

            var bottom = new Panel { Dock = DockStyle.Bottom, Height = 86, Padding = new Padding(10) };
            var lblComment = new Label { Text = "Comment:", Left = 10, Top = 11, Width = 64, Height = 20 };
            commentBox.Left = 78; commentBox.Top = 8; commentBox.Width = 390;
            keepBox.Left = 482; keepBox.Top = 10;

            var btnOut = new Button { Text = "Batch Check Out", Left = 10, Top = 44, Width = 140, Height = 30 };
            var btnIn = new Button { Text = "Batch Check In", Left = 160, Top = 44, Width = 140, Height = 30 };
            var btnCancel = new Button { Text = "Close", Left = 650, Top = 44, Width = 80, Height = 30, DialogResult = DialogResult.Cancel };

            btnOut.Click += (s, e) => { ChosenAction = BatchTreeAction.CheckOut; DialogResult = DialogResult.OK; Close(); };
            btnIn.Click += (s, e) => { ChosenAction = BatchTreeAction.CheckIn; DialogResult = DialogResult.OK; Close(); };
            btnIn.Enabled = virtuals.Count == 0 && nodes.Any(x => !x.CheckedOutByOther);

            bottom.Controls.AddRange(new Control[] { lblComment, commentBox, keepBox, btnOut, btnIn, btnCancel });
            Controls.Add(list);
            Controls.Add(bottom);
        }
    }
}
