"""Entry point. Run on the machine with the hardware attached:

    python -m scanning_spectroscopy.app                 # real hardware
    python -m scanning_spectroscopy.app --mock           # no hardware, simulated

Real-hardware notes:
  * Aerotech: edit the AerotechStage(...) call for your axis labels / connection
    (USB vs Ethernet) and soft limits.
  * Ocean FLAME: pass serial_number=... if you have more than one spectrometer.
"""
from __future__ import annotations

import argparse
import sys


def build_devices(use_mock: bool):
    if use_mock:
        from .drivers.mock import MockSpectrometer, MockStage
        stage = MockStage(("X", "Y"), move_delay_s=0.01)
        spec = MockSpectrometer(stage=stage)
        return stage, spec

    from .drivers.aerotech import AerotechStage
    from .drivers.base import AxisLimits
    from .drivers.ocean_flame import OceanFlameSpectrometer

    stage = AerotechStage(
        axis_names=("X", "Y"),
        limits={"X": AxisLimits(-25, 25), "Y": AxisLimits(-25, 25)},
        connect_usb=False,            # set True for USB; or pass controller_host=...
    )
    spec = OceanFlameSpectrometer(integration_time_us=10_000)
    return stage, spec


def main() -> int:
    parser = argparse.ArgumentParser(description="Scanning spectroscopy UI")
    parser.add_argument("--mock", action="store_true", help="use simulated devices")
    args = parser.parse_args()

    from PySide6 import QtWidgets

    from .ui.main_window import MainWindow

    stage, spec = build_devices(args.mock)
    app = QtWidgets.QApplication(sys.argv)
    win = MainWindow(stage, spec)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
