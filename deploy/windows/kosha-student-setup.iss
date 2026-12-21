; SPDX-License-Identifier: AGPL-3.0-or-later
; VEGAKosha Student Engineering Edition — Single-Click Windows Installer
; Bundles VEGAKosha Desktop + SolidWorks Add-in + Explorer Context Menus + SolidWorks COM registration.

#define MyAppName "VEGAKosha PLM Student Client"
#define MyAppVersion "0.5.0"
#define MyAppPublisher "VEGAKosha Contributors"

[Setup]
AppId={{7A9A2D6B-6F41-4A1E-B6C2-58B3A2C70F19}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\VEGAKosha
DefaultGroupName=VEGAKosha
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\artifacts
OutputBaseFilename=Kosha-Student-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "explorer_verbs"; Description: "Register Windows Explorer Check-in / Check-out context menus & tray startup"; Flags: checkedonce
Name: "solidworks_com"; Description: "Register VEGAKosha SolidWorks Add-in (requires Administrator if registering HKLM)"; Flags: unchecked

[Files]
Source: "..\..\artifacts\Kosha.Desktop\*"; DestDir: "{app}\desktop"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\artifacts\Kosha.SolidWorks\*"; DestDir: "{app}\solidworks"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\addins\solidworks\register.bat"; DestDir: "{app}\solidworks"; Flags: ignoreversion
Source: "..\..\addins\solidworks\unregister.bat"; DestDir: "{app}\solidworks"; Flags: ignoreversion

[Icons]
Name: "{group}\VEGAKosha Desktop"; Filename: "{app}\desktop\Kosha.Desktop.exe"

[Run]
Filename: "{app}\desktop\Kosha.Desktop.exe"; Parameters: "--register"; Tasks: explorer_verbs; Flags: runhidden nowait
Filename: "{dotnet4064}\RegAsm.exe"; Parameters: "/codebase ""{app}\solidworks\Kosha.SolidWorks.dll"""; Tasks: solidworks_com; Flags: runhidden waituntilterminated

[UninstallRun]
Filename: "{app}\desktop\Kosha.Desktop.exe"; Parameters: "--unregister"; Flags: runhidden
Filename: "{dotnet4064}\RegAsm.exe"; Parameters: "/unregister ""{app}\solidworks\Kosha.SolidWorks.dll"""; Tasks: solidworks_com; Flags: runhidden waituntilterminated
