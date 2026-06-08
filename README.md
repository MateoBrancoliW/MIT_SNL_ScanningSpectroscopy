# Scanning Spectroscopy

Vendor-neutral control of a motion stage + spectrometer to run hexagon
pass-through scans, with a live PySide6 UI (spectrum + 2-D map).

Currently integrated:
- **Aerotech** stages via the **Automation1** Python API (`automation1`)
- **Ocean Optics FLAME** spectrometer via **Seabreeze** (`python-seabreeze`)
- **Thorlabs** stage driver stubbed out (Kinesis/.NET via `pythonnet`) — same interface

## Architecture

```
scanning_spectroscopy/
  drivers/
    base.py        Stage + Spectrometer interfaces (the only thing the app depends on)
    aerotech.py    Automation1 -> Stage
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
# Install the automation1 wheel from your Automation1 install dir:
pip install "C:\Program Files\Aerotech\Automation1\...\python\automation1-<ver>-py3-none-any.whl"
```

## Run

```
python -m scanning_spectroscopy.app --mock   # simulated, no hardware
python -m scanning_spectroscopy.app          # real Aerotech + FLAME
```

Edit `build_devices()` in `app.py` for your axis labels, USB-vs-Ethernet
connection, soft limits, and spectrometer serial.

## Notes / things to verify against your hardware

- `aerotech.py` uses `Controller.connect()` / `moveabsolute` / `waitformotiondone`
  and reads `ProgramPosition` via the status interface. Command/status names can
  vary across Automation1 SDK minor versions — adjust in that file only.
- The map plots one scalar per point (default = peak intensity). Swap
  `ScanConfig.reducer` to map a band integral, ratio, etc.
- `thorlabs.py` needs the Kinesis device class for your specific stage filled in
  (outline is in `connect()`).
```
