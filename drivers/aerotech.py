"""Aerotech stage driver using the Automation1 Python API (`automation1`).

Install the SDK that ships with Automation1 (the wheel lives in the Automation1
install dir, typically:
    C:\\Program Files\\Aerotech\\Automation1\\...\\python
    pip install automation1-<ver>-py3-none-any.whl

API surface used here (Automation1 1.x):
    import automation1 as a1
    c = a1.Controller.connect()            # or a1.Controller.connect_usb()
    c.start()
    c.runtime.commands.motion.enable([axis])
    c.runtime.commands.motion.moveabsolute([axis], [pos], [speed])
    c.runtime.commands.motion.waitformotiondone([axis])
    c.runtime.status...                    # position feedback (see _read_position)

If your controller/firmware exposes slightly different command names, adjust the
calls in this file only — nothing above the driver layer changes.
"""
from __future__ import annotations

from typing import Dict, Optional, Sequence

import numpy as np

from .base import AxisLimits, Stage

try:
    import automation1 as a1  # type: ignore
except ImportError:  # keep the module importable on machines without the SDK
    a1 = None


class AerotechStage(Stage):
    def __init__(
        self,
        axis_names: Sequence[str] = ("X", "Y"),
        limits: Optional[Dict[str, AxisLimits]] = None,
        default_speed_mm_s: float = 10.0,
        connect_usb: bool = False,
        controller_host: Optional[str] = None,
    ) -> None:
        """
        axis_names:      controller axis labels to drive, in order.
        limits:          optional soft limits per axis (mm).
        connect_usb:     True -> connect_usb(); False -> connect() (Ethernet/local).
        controller_host: hostname/IP for Ethernet connect(); None = default.
        """
        self._axis_names = tuple(axis_names)
        self._limits = limits or {a: AxisLimits(-1e6, 1e6) for a in self._axis_names}
        self._default_speed = default_speed_mm_s
        self._connect_usb = connect_usb
        self._host = controller_host
        self._c = None  # automation1.Controller

    # ------------------------------------------------------------------ #
    @property
    def axes(self) -> Sequence[str]:
        return self._axis_names

    def is_connected(self) -> bool:
        return self._c is not None

    def connect(self) -> None:
        if a1 is None:
            raise RuntimeError(
                "automation1 SDK not installed. Install the wheel from the "
                "Automation1 install directory."
            )
        if self._c is not None:
            return
        if self._connect_usb:
            self._c = a1.Controller.connect_usb()
        elif self._host:
            self._c = a1.Controller.connect(self._host)
        else:
            self._c = a1.Controller.connect()
        self._c.start()
        for ax in self._axis_names:
            self._c.runtime.commands.motion.enable([ax])

    def disconnect(self) -> None:
        if self._c is None:
            return
        try:
            for ax in self._axis_names:
                self._c.runtime.commands.motion.disable([ax])
        finally:
            try:
                self._c.disconnect()
            except Exception:
                pass
            self._c = None

    # ------------------------------------------------------------------ #
    def move_absolute(self, axis: str, position_mm: float, speed_mm_s: float) -> None:
        self._require(axis)
        lim = self._limits[axis]
        if not (lim.min_mm <= position_mm <= lim.max_mm):
            raise ValueError(
                f"Target {position_mm} mm outside soft limits "
                f"[{lim.min_mm}, {lim.max_mm}] for axis {axis}"
            )
        self._c.runtime.commands.motion.moveabsolute([axis], [position_mm], [speed_mm_s])
        self._c.runtime.commands.motion.waitformotiondone([axis])

    def move_xy(self, x_mm: float, y_mm: float, speed_mm_s: float) -> None:
        """Coordinated 2-axis move (both axes start together)."""
        self._require(self._axis_names[0])
        ax = list(self._axis_names[:2])
        for a, p in zip(ax, (x_mm, y_mm)):
            lim = self._limits[a]
            if not (lim.min_mm <= p <= lim.max_mm):
                raise ValueError(f"Target {p} mm outside soft limits for axis {a}")
        self._c.runtime.commands.motion.moveabsolute(
            ax, [x_mm, y_mm], [speed_mm_s, speed_mm_s]
        )
        self._c.runtime.commands.motion.waitformotiondone(ax)

    def get_position(self, axis: str) -> float:
        self._require(axis)
        return self._read_position(axis)

    def limits(self, axis: str) -> AxisLimits:
        return self._limits[axis]

    # ------------------------------------------------------------------ #
    def _read_position(self, axis: str) -> float:
        """Read program (feedback) position via the status interface.

        Automation1 status config differs across SDK minor versions; this uses
        the common StatusItem path. If it raises on your version, replace with
        the equivalent from your `automation1.status` module.
        """
        cfg = a1.StatusItemConfiguration()
        cfg.axis.add(a1.AxisStatusItem.ProgramPosition, axis)
        results = self._c.runtime.status.get_status_items(cfg)
        return float(results.axis.get(a1.AxisStatusItem.ProgramPosition, axis).value)

    def _require(self, axis: str) -> None:
        if self._c is None:
            raise RuntimeError("AerotechStage not connected")
        if axis not in self._axis_names:
            raise KeyError(f"Unknown axis {axis!r}; known: {self._axis_names}")
