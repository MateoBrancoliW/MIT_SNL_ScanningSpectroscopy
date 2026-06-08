"""Thorlabs stage driver (stub) using the Kinesis .NET API via pythonnet.

Project scope includes Thorlabs stages alongside Aerotech. This is a working
skeleton: fill in the device-type-specific class for your hardware (e.g.
KCube/TCube DC servo, BBD/BSC benchtop). The Stage interface is already
satisfied so the scan engine and UI treat it identically to AerotechStage.

Setup:
    pip install pythonnet
    # Install Thorlabs Kinesis (provides the Thorlabs.MotionControl.*.dll set)
    # Default DLL dir: C:\\Program Files\\Thorlabs\\Kinesis
"""
from __future__ import annotations

from typing import Dict, Optional, Sequence

from .base import AxisLimits, Stage


class ThorlabsStage(Stage):
    def __init__(
        self,
        serials: Optional[Dict[str, str]] = None,
        kinesis_path: str = r"C:\Program Files\Thorlabs\Kinesis",
        default_speed_mm_s: float = 2.0,
        limits: Optional[Dict[str, AxisLimits]] = None,
    ) -> None:
        """serials maps axis name -> Kinesis serial number string, e.g.
        {"X": "27261234", "Y": "27261235"}.
        """
        self._serials = serials or {}
        self._kinesis_path = kinesis_path
        self._default_speed = default_speed_mm_s
        self._axis_names = tuple(self._serials.keys())
        self._limits = limits or {a: AxisLimits(0.0, 25.0) for a in self._axis_names}
        self._devices: Dict[str, object] = {}
        self._connected = False

    @property
    def axes(self) -> Sequence[str]:
        return self._axis_names

    def is_connected(self) -> bool:
        return self._connected

    def connect(self) -> None:
        # Implementation outline (uncomment + adapt for your device class):
        #
        # import clr, sys
        # sys.path.append(self._kinesis_path)
        # clr.AddReference("Thorlabs.MotionControl.DeviceManagerCLI")
        # clr.AddReference("Thorlabs.MotionControl.GenericMotorCLI")
        # clr.AddReference("Thorlabs.MotionControl.KCube.DCServoCLI")
        # from Thorlabs.MotionControl.DeviceManagerCLI import DeviceManagerCLI
        # from Thorlabs.MotionControl.KCube.DCServoCLI import KCubeDCServo
        # DeviceManagerCLI.BuildDeviceList()
        # for ax, sn in self._serials.items():
        #     dev = KCubeDCServo.CreateKCubeDCServo(sn)
        #     dev.Connect(sn); dev.StartPolling(250); dev.EnableDevice()
        #     dev.LoadMotorConfiguration(sn)
        #     self._devices[ax] = dev
        # self._connected = True
        raise NotImplementedError(
            "ThorlabsStage.connect: wire up the Kinesis device class for your "
            "hardware (see the commented outline in this method)."
        )

    def disconnect(self) -> None:
        for dev in self._devices.values():
            try:
                dev.StopPolling()
                dev.Disconnect(False)
            except Exception:
                pass
        self._devices.clear()
        self._connected = False

    def move_absolute(self, axis: str, position_mm: float, speed_mm_s: float) -> None:
        # from System import Decimal
        # self._devices[axis].MoveTo(Decimal(position_mm), 60000)
        raise NotImplementedError

    def get_position(self, axis: str) -> float:
        # return float(str(self._devices[axis].Position))
        raise NotImplementedError

    def limits(self, axis: str) -> AxisLimits:
        return self._limits[axis]
