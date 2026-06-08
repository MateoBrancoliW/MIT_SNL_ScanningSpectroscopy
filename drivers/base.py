"""Hardware abstraction layer.

Defines vendor-agnostic interfaces so the scan engine and UI never import a
vendor SDK directly. Concrete drivers (Aerotech/Automation1, Thorlabs/Kinesis,
Ocean Optics/Seabreeze) implement these.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Sequence

import numpy as np


# --------------------------------------------------------------------------- #
# Stages
# --------------------------------------------------------------------------- #
@dataclass
class AxisLimits:
    """Soft travel limits for one axis, in millimetres."""
    min_mm: float
    max_mm: float


class Stage(ABC):
    """A motion stage with one or more linear axes.

    Positions are in millimetres, speeds in millimetres/second. Axis names are
    strings ("X", "Y", ...) so callers stay vendor-neutral.
    """

    @property
    @abstractmethod
    def axes(self) -> Sequence[str]:
        """Ordered axis names exposed by this stage."""

    @abstractmethod
    def connect(self) -> None:
        """Open the connection and prepare axes for motion (enable/home if needed)."""

    @abstractmethod
    def disconnect(self) -> None:
        """Disable axes and release the connection. Safe to call when not connected."""

    @abstractmethod
    def is_connected(self) -> bool:
        ...

    @abstractmethod
    def move_absolute(self, axis: str, position_mm: float, speed_mm_s: float) -> None:
        """Command an absolute move. Should block until the axis reports in-position."""

    @abstractmethod
    def get_position(self, axis: str) -> float:
        """Current commanded/feedback position of an axis, in millimetres."""

    @abstractmethod
    def limits(self, axis: str) -> AxisLimits:
        ...

    # Convenience -------------------------------------------------------------
    def move_xy(self, x_mm: float, y_mm: float, speed_mm_s: float) -> None:
        """Move the first two axes to (x, y). Override for true coordinated motion."""
        ax = list(self.axes)
        self.move_absolute(ax[0], x_mm, speed_mm_s)
        self.move_absolute(ax[1], y_mm, speed_mm_s)

    def __enter__(self) -> "Stage":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.disconnect()


# --------------------------------------------------------------------------- #
# Spectrometers
# --------------------------------------------------------------------------- #
@dataclass
class Spectrum:
    """A single acquisition.

    wavelengths and intensities are equal-length 1-D arrays; wavelengths in nm.
    """
    wavelengths: np.ndarray
    intensities: np.ndarray
    integration_time_us: int

    def __post_init__(self) -> None:
        if self.wavelengths.shape != self.intensities.shape:
            raise ValueError("wavelengths and intensities must have the same shape")


class Spectrometer(ABC):
    """A point-detector spectrometer."""

    @abstractmethod
    def connect(self) -> None:
        ...

    @abstractmethod
    def disconnect(self) -> None:
        ...

    @abstractmethod
    def is_connected(self) -> bool:
        ...

    @abstractmethod
    def set_integration_time(self, micros: int) -> None:
        """Set integration time in microseconds."""

    @abstractmethod
    def get_wavelengths(self) -> np.ndarray:
        """Per-pixel wavelength axis in nm (constant for a given device)."""

    @abstractmethod
    def acquire(self) -> Spectrum:
        """Block for one integration and return the spectrum."""

    def __enter__(self) -> "Spectrometer":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.disconnect()
