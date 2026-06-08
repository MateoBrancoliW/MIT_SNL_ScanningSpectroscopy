"""Mock drivers for offline development/UI testing (no hardware required).

The MockSpectrometer synthesises a spectrum whose peak amplitude depends on the
stage position, so a full hexagon scan produces a realistic-looking map.
"""
from __future__ import annotations

import time
from typing import Dict, Sequence

import numpy as np

from .base import Axis, AxisLimits, Spectrometer, Spectrum, Stage


class MockAxis(Axis):
    """Simulated single-axis positioner (Z, tip, tilt, or yaw)."""

    def __init__(self, name: str, units: str = "deg", move_delay_s: float = 0.0):
        self._name = name
        self._units = units
        self._pos = 0.0
        self._connected = False
        self._move_delay = move_delay_s

    @property
    def name(self) -> str:
        return self._name

    @property
    def units(self) -> str:
        return self._units

    def connect(self) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    def move_absolute(self, position: float) -> None:
        if not self._connected:
            raise RuntimeError(f"MockAxis {self._name!r} not connected")
        if self._move_delay:
            time.sleep(self._move_delay)
        self._pos = position

    def get_position(self) -> float:
        return self._pos


class MockStage(Stage):
    def __init__(self, axis_names: Sequence[str] = ("X", "Y"), move_delay_s: float = 0.0):
        self._axis_names = tuple(axis_names)
        self._pos: Dict[str, float] = {a: 0.0 for a in self._axis_names}
        self._connected = False
        self._move_delay = move_delay_s

    @property
    def axes(self) -> Sequence[str]:
        return self._axis_names

    def connect(self) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    def move_absolute(self, axis: str, position_mm: float, speed_mm_s: float) -> None:
        if not self._connected:
            raise RuntimeError("MockStage not connected")
        if self._move_delay:
            time.sleep(self._move_delay)
        self._pos[axis] = position_mm

    def get_position(self, axis: str) -> float:
        return self._pos[axis]

    def limits(self, axis: str) -> AxisLimits:
        return AxisLimits(-50.0, 50.0)


class MockSpectrometer(Spectrometer):
    def __init__(self, stage: "MockStage | None" = None, n_pixels: int = 2048):
        self._connected = False
        self._integration_us = 10_000
        self._wl = np.linspace(350.0, 1000.0, n_pixels)
        self._stage = stage  # lets intensity depend on position for a fake map

    def connect(self) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    def set_integration_time(self, micros: int) -> None:
        self._integration_us = int(micros)

    def get_wavelengths(self) -> np.ndarray:
        return self._wl

    def acquire(self) -> Spectrum:
        if not self._connected:
            raise RuntimeError("MockSpectrometer not connected")
        # A Gaussian peak at 650 nm; amplitude bumps near a fake feature centre.
        amp = 1000.0
        if self._stage is not None:
            x = self._stage.get_position(self._stage.axes[0])
            y = self._stage.get_position(self._stage.axes[1])
            amp += 4000.0 * np.exp(-((x) ** 2 + (y) ** 2) / (2 * 3.0 ** 2))
        peak = amp * np.exp(-((self._wl - 650.0) ** 2) / (2 * 25.0 ** 2))
        noise = np.random.normal(0, 30, size=self._wl.shape)
        return Spectrum(self._wl, np.maximum(peak + noise + 200.0, 0.0), self._integration_us)
