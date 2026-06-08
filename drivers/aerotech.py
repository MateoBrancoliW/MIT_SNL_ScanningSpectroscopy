"""Aerotech **Ensemble** stage driver (ctypes wrapper around EnsembleC.dll).

The XY stages run on Ensemble "UP" controllers. Ensemble is Aerotech's older
line and does NOT use the `automation1` Python package - it ships a C library:

    EnsembleC.dll      typically C:\\Program Files (x86)\\Aerotech\\Ensemble\\CLibrary\\Bin64\\
    header             ...\\Ensemble\\CLibrary\\Include\\EnsembleCommandInterface.h

This driver loads that DLL and exposes the same Stage interface as the rest of
the app, so the scan engine and UI are unchanged.

>>> VERIFY BEFORE FIRST HARDWARE RUN <<<
The function signatures in `_declare_signatures()` and the status-item / axismask
codes below are the standard Ensemble C Library API, but Aerotech has revised
small details across releases. Open `EnsembleCommandInterface.h` from YOUR install
and confirm: (1) argument types, (2) the position-feedback STATUSITEM code,
(3) whether your build is 32- or 64-bit (pick the matching Bin32/Bin64 DLL and a
matching Python). Everything DLL-specific is isolated to this file.

Alternative: Ensemble also supports an ASCII command interface over Ethernet
(TCP). If you'd rather not deal with the DLL, that path is simpler - ask and a
socket-based EnsembleAsciiStage can be dropped in behind the same interface.
"""
from __future__ import annotations

import ctypes
import os
from typing import Dict, Optional, Sequence

from .base import AxisLimits, Stage

# Default 64-bit DLL location for a standard Ensemble install. Override via the
# `dll_path` constructor arg if yours differs.
_DEFAULT_DLL = r"C:\Program Files (x86)\Aerotech\Ensemble\CLibrary\Bin64\EnsembleC.dll"

# Status item code for position feedback. CONFIRM against your header.
STATUSITEM_POSITION_FEEDBACK = 0


def _axis_mask(index: int) -> int:
    """Ensemble axis bitmask: bit i = axis index i. X=0 -> 0x01, Y=1 -> 0x02."""
    return 1 << index


class _EnsembleError(RuntimeError):
    pass


class AerotechEnsembleStage(Stage):
    def __init__(
        self,
        axis_names: Sequence[str] = ("X", "Y"),
        axis_indices: Optional[Dict[str, int]] = None,
        limits: Optional[Dict[str, AxisLimits]] = None,
        default_speed_mm_s: float = 10.0,
        dll_path: str = _DEFAULT_DLL,
        home_on_connect: bool = False,
    ) -> None:
        """
        axis_names:   logical names used by the app, e.g. ("X", "Y").
        axis_indices: name -> Ensemble axis index (0-based). Defaults to 0,1,...
        limits:       soft travel limits per axis (mm).
        home_on_connect: home each axis after enabling (only if safe to do so).
        """
        self._axis_names = tuple(axis_names)
        self._axis_index = axis_indices or {n: i for i, n in enumerate(self._axis_names)}
        self._limits = limits or {a: AxisLimits(-1e6, 1e6) for a in self._axis_names}
        self._default_speed = default_speed_mm_s
        self._dll_path = dll_path
        self._home = home_on_connect
        self._lib: Optional[ctypes.CDLL] = None
        self._handle = ctypes.c_void_p(None)  # EnsembleHandle for the controller

    # ------------------------------------------------------------------ #
    @property
    def axes(self) -> Sequence[str]:
        return self._axis_names

    def is_connected(self) -> bool:
        return bool(self._handle)

    def connect(self) -> None:
        if self.is_connected():
            return
        if not os.path.exists(self._dll_path):
            raise _EnsembleError(
                f"EnsembleC.dll not found at {self._dll_path!r}. Point dll_path at "
                f"your Ensemble CLibrary\\Bin64 (or Bin32) folder."
            )
        self._lib = ctypes.WinDLL(self._dll_path)
        self._declare_signatures()

        # BOOL EnsembleConnect(EnsembleHandle** handles, int* count); handle[0] is controller.
        handles = ctypes.POINTER(ctypes.c_void_p)()
        count = ctypes.c_int(0)
        self._check(self._lib.EnsembleConnect(ctypes.byref(handles), ctypes.byref(count)),
                    "EnsembleConnect")
        if count.value < 1:
            raise _EnsembleError("EnsembleConnect reported no controllers.")
        self._handle = ctypes.c_void_p(handles[0])

        mask = self._all_mask()
        self._check(self._lib.EnsembleMotionEnable(self._handle, mask), "EnsembleMotionEnable")
        if self._home:
            self._check(self._lib.EnsembleMotionHome(self._handle, mask), "EnsembleMotionHome")
            self._wait(mask)

    def disconnect(self) -> None:
        if self._lib is None or not self._handle:
            return
        try:
            self._lib.EnsembleMotionDisable(self._handle, self._all_mask())
        except Exception:
            pass
        try:
            self._lib.EnsembleDisconnect(self._handle)  # BOOL EnsembleDisconnect(EnsembleHandle)
        except Exception:
            pass
        self._handle = ctypes.c_void_p(None)

    # ------------------------------------------------------------------ #
    def move_absolute(self, axis: str, position_mm: float, speed_mm_s: float) -> None:
        self._require(axis)
        self._check_limits(axis, position_mm)
        mask = _axis_mask(self._axis_index[axis])
        pos = (ctypes.c_double * 1)(position_mm)
        spd = (ctypes.c_double * 1)(speed_mm_s)
        # BOOL EnsembleMotionMoveAbs(handle, AXISMASK, double* positions, double* speeds)
        self._check(self._lib.EnsembleMotionMoveAbs(self._handle, mask, pos, spd),
                    "EnsembleMotionMoveAbs")
        self._wait(mask)

    def move_xy(self, x_mm: float, y_mm: float, speed_mm_s: float) -> None:
        ax = self._axis_names[:2]
        for a, p in zip(ax, (x_mm, y_mm)):
            self._require(a)
            self._check_limits(a, p)
        i0, i1 = self._axis_index[ax[0]], self._axis_index[ax[1]]
        mask = _axis_mask(i0) | _axis_mask(i1)
        # Positions/speeds arrays are ordered by ascending axis index.
        order = sorted(((i0, x_mm), (i1, y_mm)))
        pos = (ctypes.c_double * 2)(*[p for _, p in order])
        spd = (ctypes.c_double * 2)(speed_mm_s, speed_mm_s)
        self._check(self._lib.EnsembleMotionMoveAbs(self._handle, mask, pos, spd),
                    "EnsembleMotionMoveAbs")
        self._wait(mask)

    def get_position(self, axis: str) -> float:
        self._require(axis)
        idx = self._axis_index[axis]
        value = ctypes.c_double(0.0)
        # BOOL EnsembleStatusGetItem(handle, AXISINDEX axis, STATUSITEM item, int extra, double* value)
        self._check(
            self._lib.EnsembleStatusGetItem(
                self._handle, idx, STATUSITEM_POSITION_FEEDBACK, 0, ctypes.byref(value)
            ),
            "EnsembleStatusGetItem",
        )
        return float(value.value)

    def limits(self, axis: str) -> AxisLimits:
        return self._limits[axis]

    # ------------------------------------------------------------------ #
    def _declare_signatures(self) -> None:
        lib = self._lib
        c_dbl_p = ctypes.POINTER(ctypes.c_double)
        H = ctypes.c_void_p
        MASK = ctypes.c_int
        lib.EnsembleConnect.argtypes = [ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)),
                                        ctypes.POINTER(ctypes.c_int)]
        lib.EnsembleConnect.restype = ctypes.c_int
        lib.EnsembleDisconnect.argtypes = [H]
        lib.EnsembleDisconnect.restype = ctypes.c_int
        lib.EnsembleMotionEnable.argtypes = [H, MASK]
        lib.EnsembleMotionEnable.restype = ctypes.c_int
        lib.EnsembleMotionDisable.argtypes = [H, MASK]
        lib.EnsembleMotionDisable.restype = ctypes.c_int
        lib.EnsembleMotionHome.argtypes = [H, MASK]
        lib.EnsembleMotionHome.restype = ctypes.c_int
        lib.EnsembleMotionMoveAbs.argtypes = [H, MASK, c_dbl_p, c_dbl_p]
        lib.EnsembleMotionMoveAbs.restype = ctypes.c_int
        # BOOL EnsembleMotionWaitForMotionDone(handle, AXISMASK, WAITOPTION, double timeout, BOOL* done)
        lib.EnsembleMotionWaitForMotionDone.argtypes = [H, MASK, ctypes.c_int, ctypes.c_double,
                                                        ctypes.POINTER(ctypes.c_int)]
        lib.EnsembleMotionWaitForMotionDone.restype = ctypes.c_int
        lib.EnsembleStatusGetItem.argtypes = [H, ctypes.c_int, ctypes.c_int, ctypes.c_int, c_dbl_p]
        lib.EnsembleStatusGetItem.restype = ctypes.c_int
        lib.EnsembleGetLastError.restype = ctypes.c_int
        lib.EnsembleGetLastErrorString.argtypes = [ctypes.c_char_p, ctypes.c_int]
        lib.EnsembleGetLastErrorString.restype = ctypes.c_int

    def _all_mask(self) -> int:
        m = 0
        for a in self._axis_names:
            m |= _axis_mask(self._axis_index[a])
        return m

    def _wait(self, mask: int, timeout_s: float = 60.0) -> None:
        done = ctypes.c_int(0)
        # WAITOPTION 1 = in-position. Confirm in your header.
        self._check(
            self._lib.EnsembleMotionWaitForMotionDone(self._handle, mask, 1, timeout_s,
                                                      ctypes.byref(done)),
            "EnsembleMotionWaitForMotionDone",
        )

    def _check(self, ok: int, fn: str) -> None:
        if ok:
            return
        raise _EnsembleError(f"{fn} failed: {self._last_error_string()}")

    def _last_error_string(self) -> str:
        try:
            buf = ctypes.create_string_buffer(256)
            self._lib.EnsembleGetLastErrorString(buf, len(buf))
            code = self._lib.EnsembleGetLastError()
            return f"[{code}] {buf.value.decode(errors='replace')}"
        except Exception:
            return "unknown error (EnsembleGetLastError unavailable)"

    def _check_limits(self, axis: str, pos: float) -> None:
        lim = self._limits[axis]
        if not (lim.min_mm <= pos <= lim.max_mm):
            raise ValueError(
                f"Target {pos} mm outside soft limits [{lim.min_mm}, {lim.max_mm}] for {axis}"
            )

    def _require(self, axis: str) -> None:
        if not self.is_connected():
            raise _EnsembleError("AerotechEnsembleStage not connected")
        if axis not in self._axis_names:
            raise KeyError(f"Unknown axis {axis!r}; known: {self._axis_names}")


# Backwards-compatible alias.
AerotechStage = AerotechEnsembleStage
