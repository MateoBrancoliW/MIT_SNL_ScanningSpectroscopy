"""Ocean Optics FLAME spectrometer driver using python-seabreeze.

Install:
    pip install seabreeze
    seabreeze_os_setup            # installs USB drivers (run once, may need admin)

API used (seabreeze.spectrometers):
    from seabreeze.spectrometers import Spectrometer
    spec = Spectrometer.from_first_available()   # or Spectrometer.from_serial_number(sn)
    spec.integration_time_micros(us)
    spec.wavelengths()      -> np.ndarray (nm)
    spec.intensities()      -> np.ndarray (counts)
"""
from __future__ import annotations

from typing import Optional

import numpy as np

from .base import Spectrometer, Spectrum

try:
    from seabreeze.spectrometers import Spectrometer as _SBSpectrometer  # type: ignore
except ImportError:
    _SBSpectrometer = None


class OceanFlameSpectrometer(Spectrometer):
    def __init__(
        self,
        serial_number: Optional[str] = None,
        integration_time_us: int = 10_000,
        correct_dark_counts: bool = False,
        correct_nonlinearity: bool = False,
    ) -> None:
        self._serial = serial_number
        self._integration_us = int(integration_time_us)
        self._correct_dark = correct_dark_counts
        self._correct_nl = correct_nonlinearity
        self._spec = None
        self._wavelengths: Optional[np.ndarray] = None

    def is_connected(self) -> bool:
        return self._spec is not None

    def connect(self) -> None:
        if _SBSpectrometer is None:
            raise RuntimeError(
                "seabreeze not installed. `pip install seabreeze` and run "
                "`seabreeze_os_setup` to install USB drivers."
            )
        if self._spec is not None:
            return
        if self._serial:
            self._spec = _SBSpectrometer.from_serial_number(self._serial)
        else:
            self._spec = _SBSpectrometer.from_first_available()
        self._spec.integration_time_micros(self._integration_us)
        self._wavelengths = np.asarray(self._spec.wavelengths(), dtype=float)

    def disconnect(self) -> None:
        if self._spec is None:
            return
        try:
            self._spec.close()
        except Exception:
            pass
        self._spec = None

    def set_integration_time(self, micros: int) -> None:
        self._integration_us = int(micros)
        if self._spec is not None:
            self._spec.integration_time_micros(self._integration_us)

    def get_wavelengths(self) -> np.ndarray:
        if self._wavelengths is None:
            raise RuntimeError("OceanFlameSpectrometer not connected")
        return self._wavelengths

    def acquire(self) -> Spectrum:
        if self._spec is None:
            raise RuntimeError("OceanFlameSpectrometer not connected")
        intensities = np.asarray(
            self._spec.intensities(
                correct_dark_counts=self._correct_dark,
                correct_nonlinearity=self._correct_nl,
            ),
            dtype=float,
        )
        return Spectrum(
            wavelengths=self._wavelengths,
            intensities=intensities,
            integration_time_us=self._integration_us,
        )
