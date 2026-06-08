"""Thorlabs Kinesis KCube DC servo axis (KDC101) driver, via pythonnet.

Used for the tip / tilt / yaw rotation mounts (and optionally a Z stage). Each
KCube drives one motor, so one KinesisAxis == one KDC101 serial number.

Setup:
    pip install pythonnet
    # Install Thorlabs Kinesis (provides the Thorlabs.MotionControl.*.dll set),
    # default dir: C:\\Program Files\\Thorlabs\\Kinesis

Positions are in device units (degrees for rotation mounts, mm for linear).
The Kinesis CLI returns System.Decimal; we convert via str()->float.

>>> VERIFY BEFORE FIRST HARDWARE RUN <<<
Exact assembly/class depends on the actuator wired to the KCube. This uses
KCubeDCServo; if you use a different controller (e.g. TCube/Benchtop) swap the
AddReference + Create call. The polling/homing flow is the standard Kinesis
pattern. All Kinesis specifics are isolated to this file.
"""
from __future__ import annotations

import os
from typing import Optional

from .base import Axis

_DEFAULT_KINESIS_DIR = r"C:\Program Files\Thorlabs\Kinesis"
_loaded = False


def _load_kinesis(kinesis_dir: str) -> None:
    """Load the Kinesis .NET assemblies into the CLR (once per process)."""
    global _loaded
    if _loaded:
        return
    import clr  # from pythonnet
    import sys
    if kinesis_dir not in sys.path:
        sys.path.append(kinesis_dir)
    clr.AddReference("Thorlabs.MotionControl.DeviceManagerCLI")
    clr.AddReference("Thorlabs.MotionControl.GenericMotorCLI")
    clr.AddReference("Thorlabs.MotionControl.KCube.DCServoCLI")
    _loaded = True


class KinesisAxis(Axis):
    def __init__(
        self,
        serial_number: str,
        name: str,
        units: str = "deg",
        kinesis_dir: str = _DEFAULT_KINESIS_DIR,
        polling_ms: int = 250,
        default_velocity: Optional[float] = None,
        move_timeout_ms: int = 60_000,
    ) -> None:
        self._serial = str(serial_number)
        self._name = name
        self._units = units
        self._dir = kinesis_dir
        self._polling_ms = polling_ms
        self._default_velocity = default_velocity
        self._timeout = move_timeout_ms
        self._dev = None

    @property
    def name(self) -> str:
        return self._name

    @property
    def units(self) -> str:
        return self._units

    def is_connected(self) -> bool:
        return self._dev is not None

    def connect(self) -> None:
        if self._dev is not None:
            return
        if not os.path.isdir(self._dir):
            raise RuntimeError(
                f"Kinesis directory not found: {self._dir!r}. Install Thorlabs "
                f"Kinesis or pass kinesis_dir=..."
            )
        _load_kinesis(self._dir)
        from Thorlabs.MotionControl.DeviceManagerCLI import DeviceManagerCLI
        from Thorlabs.MotionControl.KCube.DCServoCLI import KCubeDCServo

        DeviceManagerCLI.BuildDeviceList()
        dev = KCubeDCServo.CreateKCubeDCServo(self._serial)
        dev.Connect(self._serial)
        if not dev.IsSettingsInitialized():
            dev.WaitForSettingsInitialized(5000)
        dev.StartPolling(self._polling_ms)
        dev.EnableDevice()
        # Load motor/stage configuration so device units are correct.
        dev.LoadMotorConfiguration(self._serial)
        if self._default_velocity is not None:
            self.set_velocity(self._default_velocity)
        self._dev = dev

    def disconnect(self) -> None:
        if self._dev is None:
            return
        try:
            self._dev.StopPolling()
            self._dev.Disconnect(False)
        except Exception:
            pass
        self._dev = None

    def move_absolute(self, position: float) -> None:
        if self._dev is None:
            raise RuntimeError(f"KinesisAxis {self._name!r} not connected")
        from System import Decimal
        self._dev.MoveTo(Decimal(float(position)), self._timeout)

    def get_position(self) -> float:
        if self._dev is None:
            raise RuntimeError(f"KinesisAxis {self._name!r} not connected")
        return float(str(self._dev.Position))

    def set_velocity(self, speed: float) -> None:
        if self._dev is None:
            return
        from System import Decimal
        params = self._dev.GetVelocityParams()
        params.MaxVelocity = Decimal(float(speed))
        self._dev.SetVelocityParams(params)

    def home(self) -> None:
        if self._dev is None:
            raise RuntimeError(f"KinesisAxis {self._name!r} not connected")
        self._dev.Home(self._timeout)
