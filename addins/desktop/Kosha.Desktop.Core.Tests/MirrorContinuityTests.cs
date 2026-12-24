// SPDX-License-Identifier: Apache-2.0
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using Kosha.Desktop.Core;
using NUnit.Framework;

namespace Kosha.Desktop.Core.Tests
{
    [TestFixture]
    public sealed class MirrorContinuityTests
    {
        string tempRoot;
        string workspaceDir;
        string stateDir;
        WorkspaceStateStore store;
        MirrorReconciler reconciler;

        [SetUp]
        public void SetUp()
        {
            tempRoot = Path.Combine(Path.GetTempPath(), "vegakosha_mirror_test_" + Guid.NewGuid().ToString("N"));
            workspaceDir = Path.Combine(tempRoot, "Kosha");
            stateDir = Path.Combine(tempRoot, "AppData_VEGAKosha");
            Directory.CreateDirectory(workspaceDir);
            store = new WorkspaceStateStore(Path.Combine(stateDir, "state.json"));
            reconciler = new MirrorReconciler(workspaceDir, store);
        }

        [TearDown]
        public void TearDown()
        {
            try
            {
                if (Directory.Exists(tempRoot))
                {
                    foreach (var f in Directory.GetFiles(tempRoot, "*", SearchOption.AllDirectories))
                        File.SetAttributes(f, FileAttributes.Normal);
                    Directory.Delete(tempRoot, recursive: true);
                }
            }
            catch (Exception) { }
        }

        [Test]
        public void Zero_Metadata_Inside_Workspace_Root()
        {
            reconciler.ApplyFolderCreated("Chassis/Suspension");
            reconciler.ApplyFileSynced(42, "Chassis/Suspension/Upright.sldprt", Encoding.UTF8.GetBytes("v1"), 1, checkedOutByMe: false);

            Assert.That(Directory.Exists(Path.Combine(workspaceDir, ".kosha")), Is.False);
            Assert.That(File.Exists(Path.Combine(stateDir, "state.json")), Is.True);
        }

        [Test]
        public void Server_To_Disk_Folder_And_ReadOnly_Lock_And_Conflict_Safe_Delete()
        {
            reconciler.ApplyFolderCreated("Aero");
            Assert.That(Directory.Exists(Path.Combine(workspaceDir, "Aero")), Is.True);

            reconciler.ApplyFolderRenamedOrMoved("Aero", "Aerodynamics");
            Assert.That(Directory.Exists(Path.Combine(workspaceDir, "Aero")), Is.False);
            Assert.That(Directory.Exists(Path.Combine(workspaceDir, "Aerodynamics")), Is.True);

            var rel = "Aerodynamics/Wing.sldprt";
            reconciler.ApplyFileSynced(10, rel, Encoding.UTF8.GetBytes("v1-bytes"), 1, checkedOutByMe: false);
            var full = Path.Combine(workspaceDir, "Aerodynamics", "Wing.sldprt");
            Assert.That((File.GetAttributes(full) & FileAttributes.ReadOnly) != 0, Is.True);

            // Check-Out -> writable; Check-In -> ReadOnly again
            reconciler.ApplyLockChanged(rel, checkedOutByMe: true);
            Assert.That((File.GetAttributes(full) & FileAttributes.ReadOnly) == 0, Is.True);
            reconciler.ApplyLockChanged(rel, checkedOutByMe: false);
            Assert.That((File.GetAttributes(full) & FileAttributes.ReadOnly) != 0, Is.True);

            // Unmodified delete removes the file cleanly (returns null conflict path)
            var conflictUnmodified = reconciler.ApplyFileDeleted(rel);
            Assert.That(conflictUnmodified, Is.Null);
            Assert.That(File.Exists(full), Is.False);

            // Modified local file is NEVER silently deleted — preserved as .conflict.<ts>
            reconciler.ApplyFileSynced(10, rel, Encoding.UTF8.GetBytes("v1-bytes"), 1, checkedOutByMe: true);
            File.WriteAllText(full, "locally-edited-unsaved-to-server");
            var conflictModified = reconciler.ApplyFileDeleted(rel);
            Assert.That(conflictModified, Is.Not.Null);
            Assert.That(File.Exists(conflictModified), Is.True);
            Assert.That(File.Exists(full), Is.False);
            var conflicts = Directory.GetFiles(Path.Combine(workspaceDir, "Aerodynamics"), "Wing.conflict.*.sldprt");
            Assert.That(conflicts.Length, Is.EqualTo(1));
        }

        [Test]
        public void TempFileFilter_Ignores_Cad_Ecad_Office_And_Os_Noise()
        {
            Assert.That(TempFileFilter.IsIgnored("Chassis/~$Upright.sldprt"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Chassis/swxJRNL.swj"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Electronics/~board.kicad_pcb.lck"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Electronics/board.kicad_sch-bak"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Electronics/main-backups/board.kicad_pcb"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Electronics/fp-info-cache"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Docs/Thumbs.db"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Docs/.DS_Store"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Projects/PRJ-01/Propulsion/sim.rst"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Projects/PRJ-01/Propulsion/thermal.rth"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Projects/PRJ-01/Airframe/cfd.cas"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Projects/PRJ-01/Airframe/cfd.dat"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Projects/PRJ-01/Airframe/abaqus.odb"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Projects/PRJ-01/Airframe/wing_files/dp0/SYS/MECH/file.rst"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Projects/PRJ-01/Airframe/wing_files/dp1/FFF/Fluent/case.gz"), Is.True);
            Assert.That(TempFileFilter.IsIgnored("Chassis/Upright.sldprt"), Is.False);
            Assert.That(TempFileFilter.IsIgnored("Electronics/BMS.kicad_pcb"), Is.False);
        }

        [Test]
        public void MirrorReconciler_SyncScope_Filters_To_Assigned_Project_Subsystem_And_Common_Library()
        {
            Assert.That(reconciler.IsInSyncScope("Projects/PRJ-01/Avionics/BMS.kicad_pcb"), Is.True);
            reconciler.SetSyncScope(new[] { "Projects/PRJ-01/Avionics", "Common-Library" });
            Assert.That(reconciler.IsInSyncScope("Projects/PRJ-01/Avionics/BMS.kicad_pcb"), Is.True);
            Assert.That(reconciler.IsInSyncScope("Common-Library/Fasteners/M6.sldprt"), Is.True);
            Assert.That(reconciler.IsInSyncScope("Projects/PRJ-02/Propulsion/Nozzle.sldprt"), Is.False);
            Assert.That(reconciler.IsInSyncScope("Projects/PRJ-01/Airframe/Tube.sldprt"), Is.False);

            // Cross-project reference closure writes referenced child ReadOnly at canonical path without widening scope
            var refPath = reconciler.ApplyReferenceClosureFile(99, "Projects/PRJ-A/PayloadBay/Envelope.sldprt", Encoding.UTF8.GetBytes("REF"), 1);
            Assert.That(File.Exists(refPath), Is.True);
            Assert.That((File.GetAttributes(refPath) & FileAttributes.ReadOnly) != 0, Is.True);
            Assert.That(reconciler.IsInSyncScope("Projects/PRJ-A/PayloadBay/UnrelatedPart.sldprt"), Is.False);
        }

        [Test]
        public void Watcher_Detects_New_Design_And_Plans_Dependency_Ordered_Push()
        {
            var received = new List<string>();
            var signal = new ManualResetEventSlim(false);
            using (var watcher = new WorkspaceWatcher(workspaceDir, debounceMs: 80))
            {
                watcher.Changed += paths =>
                {
                    received.AddRange(paths);
                    signal.Set();
                };

                var created = reconciler.CreateFromTemplate("Chassis", "A_Arm.sldprt");
                Assert.That(File.Exists(created), Is.True);
                Assert.That(signal.Wait(TimeSpan.FromSeconds(3)), Is.True);
            }

            Assert.That(received.Any(p => p.EndsWith("A_Arm.sldprt", StringComparison.OrdinalIgnoreCase)), Is.True);

            reconciler.CreateFromTemplate("Chassis", "FrontCorner.sldasm");
            reconciler.CreateFromTemplate("Chassis", "FrontCorner.slddrw");

            var scanned = reconciler.ScanWorkspace();
            Assert.That(scanned.Count, Is.EqualTo(3));
            Assert.That(scanned.All(s => s.Status == "local_only"), Is.True);

            var asm = scanned.First(s => s.FileName == "FrontCorner.sldasm");
            asm.LocalRefs = new List<string> { "A_Arm.sldprt", "UnuploadedHub.sldprt" };
            var plan = MirrorReconciler.PlanPush(scanned);
            Assert.That(plan.Ordered.Select(f => f.FileName).ToArray(),
                Is.EqualTo(new[] { "A_Arm.sldprt", "FrontCorner.sldasm", "FrontCorner.slddrw" }));
            Assert.That(plan.Warnings.Any(w => w.Contains("UnuploadedHub.sldprt")), Is.True);
        }

        [Test]
        public void DesktopCommand_Parses_Surface_Url_And_Shortcut_Flags()
        {
            var tb = DesktopCommand.Parse(new[] { "--surface=taskbar", "--url=http://127.0.0.1:8080" });
            Assert.That(tb.Verb, Is.EqualTo(DesktopVerb.Tray));
            Assert.That(tb.Surface, Is.EqualTo(DesktopSurface.Taskbar));
            Assert.That(tb.Url, Is.EqualTo("http://127.0.0.1:8080"));

            var tr = DesktopCommand.Parse(new[] { "--surface=tray" });
            Assert.That(tr.Surface, Is.EqualTo(DesktopSurface.Tray));

            var sc = DesktopCommand.Parse(new[] { "--shortcut", "--surface=both" });
            Assert.That(sc.Verb, Is.EqualTo(DesktopVerb.Shortcut));
            Assert.That(sc.Surface, Is.EqualTo(DesktopSurface.Both));
            Assert.That(sc.CreateShortcut, Is.True);

            var bad = DesktopCommand.Parse(new[] { "--surface=invalid" });
            Assert.That(bad.Verb, Is.EqualTo(DesktopVerb.Invalid));
        }
    }
}
