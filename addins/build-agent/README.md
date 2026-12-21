<!-- SPDX-License-Identifier: Apache-2.0 -->
# Kosha Windows MCAD Build Agent

Polls `POST /api/publish/jobs/claim` (`target_agent=windows_mcad`) from a Windows lab PC running SolidWorks (COM automation via `pywin32`) or FreeCAD headless (`freecadcmd`) to export:

- **Drawing PDF** stamped with `REV · STATE · DATE` watermark
- **STEP AP214** neutral B-Rep model
- **Flat DXF** for sheet-metal parts / drawings
- **STL Mesh** for browser 3D preview

## Usage

```powershell
pip install pywin32 pypdf reportlab
python kosha_build_agent.py --server https://pdm.yourteam.edu --token <SERVICE_TOKEN>
```

Pass `--once` to claim and process a single queued job and exit.
