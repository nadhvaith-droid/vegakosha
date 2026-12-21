# VEGAKosha Desktop

> **Note:** While branded as **VEGAKosha Desktop**, the compiled executable (`Kosha.Desktop.exe`), roaming settings path (`%APPDATA%\Kosha\settings.json`), DPAPI entropy (`"Kosha.Client.Token.v1"`), local CAD mirror (`C:\Kosha\`), and mutex names keep their upstream `kosha` identifiers for production and SolidWorks compatibility. See [`DEPLOYMENT_ARCHITECTURE_AND_RULES.md`](DEPLOYMENT_ARCHITECTURE_AND_RULES.md#4-kosha-vs-vegakosha-naming-conflicts-registry).

**VEGAKosha Desktop** (.NET 8 WinForms + WebView2) gives Windows engineers a native desktop app shell, a system-tray utility, Explorer context-menu commands, and a real-time **1:1 mirror** between the VEGAKosha UI and `C:\Kosha\`.

## Key Capabilities

1. **Native WebView2 App Container (`AppWindow.cs`):**
   - Hosts `https://pdm.teamvega.space` (or any `--url=...` server) in a pinnable Windows taskbar/Start Menu window with DPI-aware 16:10 minimum dimensions (`1120×700`).
   - Supports deep links from the SolidWorks COM add-in (`/app/navigate`) so clicking links in SolidWorks opens directly inside the desktop app instead of launching extra browser tabs.
2. **Coupled Single Sign-In (`127.0.0.1:47321` Local Bridge):**
   - Signing in once in WebView2 or a browser populates `%APPDATA%\Kosha\settings.json` (DPAPI-protected with entropy `"Kosha.Client.Token.v1"`), authenticating the Desktop tray/sync bridge **and** the SolidWorks Task Pane simultaneously.
   - Bridge CORS permits `https://pdm.teamvega.space` (plus `localhost`/`127.0.0.1`) with `Access-Control-Allow-Private-Network: true`.
3. **Strict 1:1 Mirror Invariant (`C:\Kosha\` == Kosha Explorer):**
   - Zero hidden `.kosha` folders inside `C:\Kosha\` — `WorkspaceStateStore` and the WebView2 user-data profile live inside `%LOCALAPPDATA%\VEGAKosha\`.
   - **`MirrorReconciler`** listens continuously to `/api/events/stream` and mirrors folder/file creates, renames, moves, and deletes to `C:\Kosha\`. Unsaved local edits are never silently deleted.
   - **Windows `ReadOnly` lock toggling:** Unlocked synced files are `ReadOnly` on disk; checking out makes them writable; checking in re-applies `ReadOnly`.
   - **`WorkspaceWatcher` + `TempFileFilter`** watches `C:\Kosha\` and pushes debounced updates over `ws://127.0.0.1:47321/workspace/events` (`<1s` latency), filtering out SolidWorks/KiCad temp and lock noise (`~$*.sld*`, `*.tmp`, `swxJRNL.*`, `~*.lck`, `*.kicad_*-bak`, `*-backups/**`, `fp-info-cache`, `Thumbs.db`).
4. **Template Creation & App Launching:**
   - `+ New Design` calls `POST http://127.0.0.1:47321/workspace/create-from-template`, writes the template directly into `C:\Kosha\<CurrentFolder>\`, and opens it immediately in SolidWorks / KiCad / Word / Excel.
   - `Open in App` pulls the latest copy if stale and launches the native app directly.
   - Optional Sandbox sync places active sandboxes under `C:\Kosha\_Sandboxes\<SandboxName>\`.

## Command-Line Flags

| Flag | Purpose |
| --- | --- |
| `--surface=taskbar\|tray\|both` | Controls taskbar app window, system-tray icon, or both (default for Start Menu shortcut: `both`). |
| `--url=<origin>` | Target server URL (production: `https://pdm.teamvega.space`). |
| `--shortcut` | Creates/updates the Start Menu shortcut with the specified `--surface` and `--url` flags. |

## Build & Configure Shortcut (Windows)

```powershell
# Build Release binary
dotnet build addins/desktop/Kosha.Desktop/Kosha.Desktop.csproj -c Release

# Create/update Start Menu shortcut pointing at production
.\addins\desktop\Kosha.Desktop\bin\Release\net8.0-windows\Kosha.Desktop.exe --shortcut --surface=both --url=https://pdm.teamvega.space

# Launch desktop app connected to production
.\addins\desktop\Kosha.Desktop\bin\Release\net8.0-windows\Kosha.Desktop.exe --surface=both --url=https://pdm.teamvega.space
```

## Explorer Right-Click Commands & Safety

Right-clicking a file inside `C:\Kosha\` provides **Check in**, **Check out**, **Show in VEGAKosha**, and **Get latest version**:
- Replaced files are backed up in `%LOCALAPPDATA%\Kosha\replaced-files`.
- Downloads verify SHA-256 checksums and swap atomically so crashes never leave half-written files.

## Tests & Source Layout

| Path | Description |
| --- | --- |
| `addins/desktop/Kosha.Desktop.Core` | Cross-platform `netstandard2.0` sync/mirror/bridge logic (`WorkspaceStateStore`, `MirrorReconciler`, `WorkspaceWatcher`, `TempFileFilter`, `LocalBridgeServer`). |
| `addins/desktop/Kosha.Desktop.Core.Tests` | NUnit unit tests (`dotnet test addins/desktop/Kosha.Desktop.Core.Tests`). |
| `addins/desktop/Kosha.Desktop` | Windows .NET 8 WinForms + WebView2 host (`AppWindow.cs`, tray icon, shell verbs). |
