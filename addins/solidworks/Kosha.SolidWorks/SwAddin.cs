// SPDX-License-Identifier: Apache-2.0
using System;
using System.IO;
using System.Runtime.InteropServices;
using Kosha.CadCore.UI;
using Microsoft.Win32;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;
using SolidWorks.Interop.swpublished;

namespace Kosha.SolidWorks
{
    /// <summary>
    /// SolidWorks add-in entry point. Registers a branded "VEGAKosha" Task Pane and a "VEGAKosha" CommandManager ribbon tab.
    /// Register with:  RegAsm.exe /codebase Kosha.SolidWorks.dll  (see register.bat)
    /// </summary>
    [ComVisible(true)]
    [Guid("6B1E2C34-7D0A-4C55-9F3E-2B8A51C7D901")]
    [ProgId("Kosha.SolidWorks")]
    public class SwAddin : ISwAddin
    {
        const int CmdGroupId = 47321;

        ISldWorks app;
        ICommandManager cmdMgr;
        TaskpaneView pane;
        KoshaTaskPane control;
        int addinCookie;

        public bool ConnectToSW(object ThisSW, int Cookie)
        {
            app = (ISldWorks)ThisSW;
            addinCookie = Cookie;
            app.SetAddinCallbackInfo2(0, this, Cookie);
            try
            {
                string dir = Path.GetDirectoryName(typeof(SwAddin).Assembly.Location) ?? "";
                string[] hiDpiIcons =
                {
                    Path.Combine(dir, "kosha_tp_20.png"),
                    Path.Combine(dir, "kosha_tp_32.png"),
                    Path.Combine(dir, "kosha_tp_40.png"),
                    Path.Combine(dir, "kosha_tp_64.png"),
                    Path.Combine(dir, "kosha_tp_96.png"),
                    Path.Combine(dir, "kosha_tp_128.png"),
                };
                bool hasHiDpi = true;
                foreach (var p in hiDpiIcons) if (!File.Exists(p)) { hasHiDpi = false; break; }
                if (hasHiDpi)
                {
                    try { pane = app.CreateTaskpaneView3(hiDpiIcons, "VEGAKosha"); }
                    catch (Exception) { pane = null; }
                }
                if (pane == null)
                {
                    string icon = Path.Combine(dir, "kosha.bmp");
                    pane = app.CreateTaskpaneView2(File.Exists(icon) ? icon : "", "VEGAKosha");
                }
                control = new KoshaTaskPane(new SolidWorksHost(app));
                control.CreateControl();
                pane.DisplayWindowFromHandlex64(control.Handle.ToInt64());

                BuildCommandManager(dir);

                var events = (SldWorks)app;
                events.ActiveDocChangeNotify += OnActiveDocChange;
                events.FileOpenPostNotify += OnFileOpen;
            }
            catch (Exception ex)
            {
                System.Windows.Forms.MessageBox.Show("VEGAKosha add-in could not start: " + ex.Message, "VEGAKosha");
                return false;
            }
            return true;
        }

        void BuildCommandManager(string dir)
        {
            try
            {
                cmdMgr = app.GetCommandManager(addinCookie);
                if (cmdMgr == null) return;

                int errors = 0;
                var grp = cmdMgr.CreateCommandGroup2(
                    CmdGroupId,
                    "VEGAKosha",
                    "VEGAKosha PLM commands",
                    "Check out, check in, sync C:\\Kosha, and open VEGAKosha",
                    -1,
                    true,
                    ref errors);
                if (grp == null) return;

                string[] mainHiDpi =
                {
                    Path.Combine(dir, "kosha_tp_20.png"),
                    Path.Combine(dir, "kosha_tp_32.png"),
                    Path.Combine(dir, "kosha_tp_40.png"),
                    Path.Combine(dir, "kosha_tp_64.png"),
                    Path.Combine(dir, "kosha_tp_96.png"),
                    Path.Combine(dir, "kosha_tp_128.png"),
                };
                string[] stripHiDpi =
                {
                    Path.Combine(dir, "kosha_cmd_strip_20.png"),
                    Path.Combine(dir, "kosha_cmd_strip_32.png"),
                    Path.Combine(dir, "kosha_cmd_strip_40.png"),
                    Path.Combine(dir, "kosha_cmd_strip_64.png"),
                    Path.Combine(dir, "kosha_cmd_strip_96.png"),
                    Path.Combine(dir, "kosha_cmd_strip_128.png"),
                };
                bool hasMainHiDpi = true;
                foreach (var p in mainHiDpi) if (!File.Exists(p)) { hasMainHiDpi = false; break; }
                bool hasStripHiDpi = true;
                foreach (var p in stripHiDpi) if (!File.Exists(p)) { hasStripHiDpi = false; break; }

                string main20 = Path.Combine(dir, "kosha_20.bmp");
                string main32 = Path.Combine(dir, "kosha_32.bmp");
                string strip20 = Path.Combine(dir, "kosha_strip_20.bmp");
                string strip32 = Path.Combine(dir, "kosha_strip_32.bmp");
                if (hasMainHiDpi)
                    grp.MainIconList = mainHiDpi;
                else if (File.Exists(main20) && File.Exists(main32))
                    grp.MainIconList = new[] { main20, main32 };
                if (hasStripHiDpi)
                    grp.IconList = stripHiDpi;
                else if (File.Exists(strip20) && File.Exists(strip32))
                    grp.IconList = new[] { strip20, strip32 };

                int opt = (int)(swCommandItemType_e.swMenuItem | swCommandItemType_e.swToolbarItem);
                int iOut = grp.AddCommandItem2("Check Out", -1, "Check out the active document from VEGAKosha", "Check Out", 0, "OnCmdCheckOut", "OnCmdEnable", 1, opt);
                int iIn = grp.AddCommandItem2("Check In", -1, "Check in the active document to VEGAKosha", "Check In", 1, "OnCmdCheckIn", "OnCmdEnable", 2, opt);
                int iLat = grp.AddCommandItem2("Get Latest", -1, "Download the latest version from VEGAKosha", "Get Latest", 2, "OnCmdGetLatest", "OnCmdEnable", 3, opt);
                int iSync = grp.AddCommandItem2("Sync C:\\Kosha", -1, "Sync local C:\\Kosha workspace with VEGAKosha Desktop", "Sync C:\\Kosha", 3, "OnCmdSyncMirror", "OnCmdAlwaysEnable", 4, opt);
                int iOpen = grp.AddCommandItem2("Open VEGAKosha", -1, "Open this file or Explorer in VEGAKosha", "Open VEGAKosha", 4, "OnCmdOpenWeb", "OnCmdAlwaysEnable", 5, opt);

                grp.HasToolbar = true;
                grp.HasMenu = true;
                grp.Activate();

                int[] docTypes =
                {
                    (int)swDocumentTypes_e.swDocPART,
                    (int)swDocumentTypes_e.swDocASSEMBLY,
                    (int)swDocumentTypes_e.swDocDRAWING,
                };
                int[] cmdIds =
                {
                    grp.get_CommandID(iOut),
                    grp.get_CommandID(iIn),
                    grp.get_CommandID(iLat),
                    grp.get_CommandID(iSync),
                    grp.get_CommandID(iOpen),
                };
                int[] textStyles =
                {
                    (int)swCommandTabButtonTextDisplay_e.swCommandTabButton_TextBelow,
                    (int)swCommandTabButtonTextDisplay_e.swCommandTabButton_TextBelow,
                    (int)swCommandTabButtonTextDisplay_e.swCommandTabButton_TextBelow,
                    (int)swCommandTabButtonTextDisplay_e.swCommandTabButton_TextBelow,
                    (int)swCommandTabButtonTextDisplay_e.swCommandTabButton_TextBelow,
                };

                foreach (int dt in docTypes)
                {
                    // Remove any persisted tab from prior SolidWorks sessions so CommandTabBoxes never accumulate
                    var existing = cmdMgr.GetCommandTab(dt, "VEGAKosha");
                    if (existing != null)
                    {
                        cmdMgr.RemoveCommandTab(existing);
                        SafeRelease(existing);
                    }
                    var tab = cmdMgr.AddCommandTab(dt, "VEGAKosha");
                    if (tab == null) continue;
                    var box = tab.AddCommandTabBox();
                    box?.AddCommands(cmdIds, textStyles);
                    SafeRelease(box);
                    SafeRelease(tab);
                }
                SafeRelease(grp);
            }
            catch (Exception)
            {
                // CommandManager tab is a convenience; Task Pane still works even if ribbon creation fails.
            }
        }

        static void SafeRelease(object comObj)
        {
            if (comObj == null) return;
            try
            {
                if (Marshal.IsComObject(comObj)) Marshal.FinalReleaseComObject(comObj);
            }
            catch (Exception) { }
        }

        // ------------------------------------------------------------ CommandManager callbacks
        public void OnCmdCheckOut() { control?.TriggerCheckOut(); }
        public void OnCmdCheckIn() { control?.TriggerCheckIn(); }
        public void OnCmdGetLatest() { control?.TriggerGetLatest(); }
        public void OnCmdSyncMirror() { control?.TriggerSyncMirror(); }
        public void OnCmdOpenWeb() { control?.TriggerOpenWeb(); }
        public int OnCmdEnable() => app?.ActiveDoc != null ? 1 : 0;
        public int OnCmdAlwaysEnable() => 1;

        int OnActiveDocChange()
        {
            if (control != null) control.RefreshStatus();
            return 0;
        }

        int OnFileOpen(string fileName)
        {
            if (control != null) control.RefreshStatus();
            return 0;
        }

        public bool DisconnectFromSW()
        {
            try
            {
                if (cmdMgr != null)
                {
                    int[] docTypes =
                    {
                        (int)swDocumentTypes_e.swDocPART,
                        (int)swDocumentTypes_e.swDocASSEMBLY,
                        (int)swDocumentTypes_e.swDocDRAWING,
                    };
                    foreach (int dt in docTypes)
                    {
                        var tab = cmdMgr.GetCommandTab(dt, "VEGAKosha");
                        if (tab != null)
                        {
                            cmdMgr.RemoveCommandTab(tab);
                            SafeRelease(tab);
                        }
                    }
                    cmdMgr.RemoveCommandGroup2(CmdGroupId, true);
                }
            }
            catch (Exception) { }
            try
            {
                if (app is SldWorks events)
                {
                    events.ActiveDocChangeNotify -= OnActiveDocChange;
                    events.FileOpenPostNotify -= OnFileOpen;
                }
            }
            catch (Exception) { }
            try { if (pane != null) pane.DeleteView(); } catch (Exception) { }
            try { if (control != null) control.Dispose(); } catch (Exception) { }

            SafeRelease(pane);
            SafeRelease(cmdMgr);
            SafeRelease(app);

            pane = null;
            cmdMgr = null;
            control = null;
            app = null;

            GC.Collect();
            GC.WaitForPendingFinalizers();
            GC.Collect();
            GC.WaitForPendingFinalizers();
            return true;
        }

        // ------------------------------------------------------------ COM registration
        [ComRegisterFunction]
        public static void Register(Type t)
        {
            string key = @"SOFTWARE\SolidWorks\Addins\{" + t.GUID.ToString() + "}";
            using (var k = Registry.LocalMachine.CreateSubKey(key))
            {
                k.SetValue(null, 1);
                k.SetValue("Title", "VEGAKosha");
                k.SetValue("Description", "Check in/out, revisions and BOMs with the VEGAKosha PLM server");
            }
            using (var k = Registry.CurrentUser.CreateSubKey(@"Software\SolidWorks\AddInsStartup\{" + t.GUID.ToString() + "}"))
            {
                k.SetValue(null, 1, RegistryValueKind.DWord);
            }
        }

        [ComUnregisterFunction]
        public static void Unregister(Type t)
        {
            try { Registry.LocalMachine.DeleteSubKey(@"SOFTWARE\SolidWorks\Addins\{" + t.GUID.ToString() + "}", false); } catch (Exception) { }
            try { Registry.CurrentUser.DeleteSubKey(@"Software\SolidWorks\AddInsStartup\{" + t.GUID.ToString() + "}", false); } catch (Exception) { }
        }
    }
}
