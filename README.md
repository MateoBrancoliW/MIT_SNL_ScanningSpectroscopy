# Scanning Spectroscopy

Vendor-neutral control of a motion stage + spectrometer to run hexagon
pass-through scans, with a live PySide6 UI (spectrum + 2-D map).

Currently integrated:
- **Aerotech Ensemble** stages (Ensemble "UP" controllers) via the **Ensemble C
  Library** (`EnsembleC.dll`, called with `ctypes` — no extra Python deps).
  NOTE: these are Ensemble, *not* Automation1 controllers.
- **Ocean Optics FLAME** spectrometer via **Seabreeze** (`python-seabreeze`)
- **Thorlabs** stage driver stubbed out (Kinesis/.NET via `pythonnet`) — same interface

## Architecture

```
scanning_spectroscopy/
  drivers/
    base.py        Stage + Spectrometer interfaces (the only thing the app depends on)
    aerotech.py    Ensemble C library (EnsembleC.dll) -> Stage
    thorlabs.py    Kinesis -> Stage (stub, fill in your device class)
    ocean_flame.py Seabreeze  -> Spectrometer
    mock.py        Simulated devices for offline UI work
  scanning/
    geometry.py    Scan-point patterns: hexagon region, hex lattice, raster
    engine.py      Threaded scan runner (move -> settle -> acquire -> reduce)
  ui/
    main_window.py PySide6 window with live pyqtgraph plots
  app.py           Entry point
```

Nothing above the `drivers/` layer imports a vendor SDK, so adding a new
stage/spectrometer = one new file implementing the interface.

## Setup (on the machine with the hardware)

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
seabreeze_os_setup          # once, installs FLAME USB drivers (may need admin)
# No Aerotech pip install: the Ensemble driver loads EnsembleC.dll via ctypes.
# Just install the Ensemble software so the DLL exists, and use a Python whose
# bitness matches the DLL (64-bit DLL -> 64-bit Python).
```

## Run

```
python -m scanning_spectroscopy.app --mock   # simulated, no hardware
python -m scanning_spectroscopy.app          # real Aerotech + FLAME
```

Edit `build_devices()` in `app.py` for your axis labels, USB-vs-Ethernet
connection, soft limits, and spectrometer serial.

## Notes / things to verify against your hardware

- `aerotech.py` calls the Ensemble C Library (`EnsembleConnect`,
  `EnsembleMotionEnable`, `EnsembleMotionMoveAbs`, `EnsembleMotionWaitForMotionDone`,
  `EnsembleStatusGetItem`). The ctypes signatures, the `STATUSITEM_POSITION_FEEDBACK`
  code, and the wait-option value are the standard API but should be confirmed
  against `EnsembleCommandInterface.h` in your install before the first real move.
  All DLL specifics are isolated to that one file.
- Prefer not to use the DLL? The Ensemble also speaks an ASCII command protocol
  over Ethernet (TCP); a socket-based `EnsembleAsciiStage` can implement the same
  Stage interface. Ask if you want it.
- The map plots one scalar per point (default = peak intensity). Swap
  `ScanConfig.reducer` to map a band integral, ratio, etc.
- `thorlabs.py` needs the Kinesis device class for your specific stage filled in
  (outline is in `connect()`).
```
