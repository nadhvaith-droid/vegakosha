<!-- SPDX-License-Identifier: Apache-2.0 -->
# Mixed-CAD Export Bridges

Lightweight export-and-checkin bridges for teammates working outside SolidWorks:

- **FreeCAD** (`freecad/KoshaPDM.FCMacro`): Exports active Part/Assembly to STEP + STL + structure JSON and checks in to `/api/addin/checkin`.
- **Onshape** (`onshape/onshape_to_kosha.py`): Pulls Assembly BOM + STEP export via Onshape REST API and checks into Kosha.
- **Fusion 360** (`fusion360/KoshaExportBridge.py`): Exports root component to STEP + STL + component structure and checks into Kosha.
