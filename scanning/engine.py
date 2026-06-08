"""Scan engine: drives a Stage through a list of ScanPoints, acquiring a
Spectrum at each, and reports progress via a callback.

Vendor-neutral — works with any Stage/Spectrometer (real or mock).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable, List, Optional

import numpy as np

from ..drivers.base import Spectrometer, Spectrum, Stage
from .geometry import ScanPoint


@dataclass
class ScanResult:
    point: ScanPoint
    spectrum: Spectrum
    # A scalar reduction of the spectrum used for the 2-D map (e.g. peak height).
    scalar: float


@dataclass
class ScanConfig:
    points: List[ScanPoint]
    speed_mm_s: float = 5.0
    integration_time_us: int = 10_000
    settle_s: float = 0.05  # dwell after move before acquiring
    # Reduces a spectrum to one number for the map. Default: max intensity.
    reducer: Callable[[Spectrum], float] = field(
        default=lambda s: float(np.max(s.intensities))
    )


# Callbacks are invoked from the worker thread.
ProgressCb = Callable[[ScanResult, int, int], None]   # (result, done, total)
DoneCb = Callable[[List[ScanResult]], None]
ErrorCb = Callable[[Exception], None]


class ScanEngine:
    def __init__(self, stage: Stage, spectrometer: Spectrometer) -> None:
        self._stage = stage
        self._spec = spectrometer
        self._thread: Optional[threading.Thread] = None
        self._abort = threading.Event()
        self._results: List[ScanResult] = []

    @property
    def results(self) -> List[ScanResult]:
        return self._results

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def abort(self) -> None:
        self._abort.set()

    def run_async(
        self,
        cfg: ScanConfig,
        on_progress: Optional[ProgressCb] = None,
        on_done: Optional[DoneCb] = None,
        on_error: Optional[ErrorCb] = None,
    ) -> None:
        if self.is_running():
            raise RuntimeError("A scan is already running")
        self._abort.clear()
        self._results = []
        self._thread = threading.Thread(
            target=self._run, args=(cfg, on_progress, on_done, on_error), daemon=True
        )
        self._thread.start()

    def run_blocking(self, cfg: ScanConfig, on_progress: Optional[ProgressCb] = None) -> List[ScanResult]:
        self._abort.clear()
        self._results = []
        self._run(cfg, on_progress, None, None)
        return self._results

    # ------------------------------------------------------------------ #
    def _run(self, cfg, on_progress, on_done, on_error) -> None:
        import time
        try:
            self._spec.set_integration_time(cfg.integration_time_us)
            total = len(cfg.points)
            ax = list(self._stage.axes)
            for k, pt in enumerate(cfg.points):
                if self._abort.is_set():
                    break
                self._stage.move_xy(pt.x_mm, pt.y_mm, cfg.speed_mm_s)
                if cfg.settle_s:
                    time.sleep(cfg.settle_s)
                spec = self._spec.acquire()
                res = ScanResult(pt, spec, cfg.reducer(spec))
                self._results.append(res)
                if on_progress:
                    on_progress(res, k + 1, total)
            if on_done:
                on_done(self._results)
        except Exception as exc:  # surface to caller's thread via callback
            if on_error:
                on_error(exc)
            else:
                raise
