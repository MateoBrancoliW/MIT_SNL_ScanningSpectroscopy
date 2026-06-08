"""Entry point. Run on the machine with the hardware attached:

    python -m scanning_spectroscopy.app                 # real hardware
    python -m scanning_spectroscopy.app --mock           # no hardware, simulated

Real-hardware notes:
  * Aerotech Ensemble: edit the AerotechEnsembleStage(...) call for your axis
    labels, axis indices, EnsembleC.dll path, and soft limits.
  * Kinesis tip/tilt/yaw: edit the serial numbers below to match your KCube DC
    controllers (KDC101). These slots are disabled by default in the Instrument;
    the user toggles them on in the Devices tab before a scan.
  * Ocean FLAME: pass serial_number=... if you have more than one spectrometer.
"""
from __future__ import annotations

import argparse
import sys

from .instrument import Instrument


def build_instrument(use_mock: bool) -> Instrument:
    if use_mock:
        from .drivers.mock import MockAxis, MockSpectrometer, MockStage

        stage = MockStage(("X", "Y"), move_delay_s=0.01)
        spec = MockSpectrometer(stage=stage)
        return Instrument(
            xy=stage,
            z=MockAxis("Z", units="mm", move_delay_s=0.005),
            tip=MockAxis("Tip", units="deg", move_delay_s=0.005),
            tilt=MockAxis("Tilt", units="deg", move_delay_s=0.005),
            yaw=MockAxis("Yaw", units="deg", move_delay_s=0.005),
            spectrometer=spec,
        )

    from .drivers.aerotech import AerotechEnsembleStage
    from .drivers.base import AxisLimits
    from .drivers.kinesis import KinesisAxis
    from .drivers.ocean_flame import OceanFlameSpectrometer

    stage = AerotechEnsembleStage(
        axis_names=("X", "Y"),
        axis_indices={"X": 0, "Y": 1},     # map to your Ensemble axis indices
        limits={"X": AxisLimits(-25, 25), "Y": AxisLimits(-25, 25)},
        # dll_path=r"C:\Program Files (x86)\Aerotech\Ensemble\CLibrary\Bin64\EnsembleC.dll",
    )
    # >>> EDIT serial numbers to match your KCube DC controllers <<<
    tip = KinesisAxis(serial_number="27000001", name="Tip")
    tilt = KinesisAxis(serial_number="27000002", name="Tilt")
    yaw = KinesisAxis(serial_number="27000003", name="Yaw")
    spec = OceanFlameSpectrometer(integration_time_us=10_000)
    return Instrument(
        xy=stage,
        tip=tip,
        tilt=tilt,
        yaw=yaw,
        spectrometer=spec,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Scanning spectroscopy UI")
    parser.add_argument("--mock", action="store_true", help="use simulated devices")
    args = parser.parse_args()

    from PySide6 import QtWidgets

    from .ui.main_window import MainWindow

    instrument = build_instrument(args.mock)
    app = QtWidgets.QApplication(sys.argv)
    win = MainWindow(instrument)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
