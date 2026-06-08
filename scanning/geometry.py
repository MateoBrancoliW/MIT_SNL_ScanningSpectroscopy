"""Scan-point generation, including hexagon patterns and a 1-D Y line.

Patterns are generated in *sample* coordinates (relative to the lattice origin).
Use a ReferenceFrame to translate them into absolute machine/stage coordinates.
All distances are millimetres.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

import numpy as np


@dataclass(frozen=True)
class ScanPoint:
    index: int
    x_mm: float
    y_mm: float


@dataclass
class ReferenceFrame:
    """Maps sample/lattice coordinates to machine (stage) coordinates.

    `x0_mm`, `y0_mm` are the *machine* coordinates of the sample origin (0, 0) -
    i.e. the spot where the source is aligned with the lattice reference. You set
    this by jogging the stage to that spot and reading its position (or typing it
    in if you measured it manually). After that, scan parameters are entered in
    sample coordinates and translated here.
    """
    x0_mm: float = 0.0
    y0_mm: float = 0.0

    def to_machine(self, x_rel: float, y_rel: float) -> Tuple[float, float]:
        return (self.x0_mm + x_rel, self.y0_mm + y_rel)

    def apply(self, points: List[ScanPoint]) -> List[ScanPoint]:
        """Return a copy of `points` shifted from sample coords into machine coords."""
        return [ScanPoint(p.index, self.x0_mm + p.x_mm, self.y0_mm + p.y_mm) for p in points]


def y_line(
    x_mm: float, y_center_mm: float, length_mm: float, step_mm: float
) -> List[ScanPoint]:
    """1-D scan along Y at fixed X, centred on `y_center_mm`, spanning
    `length_mm` total. Use for a vertical lattice when only X/Y stages are
    available and X is held fixed."""
    n = max(1, int(round(length_mm / step_mm)))
    y0 = y_center_mm - length_mm / 2.0
    return [ScanPoint(i, x_mm, y0 + i * step_mm) for i in range(n + 1)]


def raster_grid(
    x0: float, y0: float, dx: float, dy: float, nx: int, ny: int, snake: bool = True
) -> List[ScanPoint]:
    """Rectangular raster starting at (x0, y0). `snake` reverses alternate rows
    to minimise travel."""
    pts: List[ScanPoint] = []
    i = 0
    for row in range(ny):
        cols = range(nx) if (not snake or row % 2 == 0) else range(nx - 1, -1, -1)
        for col in cols:
            pts.append(ScanPoint(i, x0 + col * dx, y0 + row * dy))
            i += 1
    return pts


def hexagon_region(
    cx: float, cy: float, radius_mm: float, step_mm: float,
    flat_top: bool = True, snake: bool = True,
) -> List[ScanPoint]:
    """Raster grid masked to a regular hexagon of circumradius `radius_mm`
    centred at (cx, cy)."""
    n = int(np.ceil(radius_mm / step_mm))
    raw: List[ScanPoint] = []
    i = 0
    for row in range(-n, n + 1):
        cols = range(-n, n + 1) if (not snake or (row + n) % 2 == 0) else range(n, -n - 1, -1)
        for col in cols:
            x = col * step_mm
            y = row * step_mm
            if _inside_hexagon(x, y, radius_mm, flat_top):
                raw.append(ScanPoint(i, cx + x, cy + y))
                i += 1
    return raw


def hex_lattice(
    cx: float, cy: float, radius_mm: float, pitch_mm: float, flat_top: bool = True
) -> List[ScanPoint]:
    """Hexagonally close-packed points (triangular lattice) within a circle of
    `radius_mm`. Use when you want evenly spaced sampling honouring 6-fold
    symmetry rather than a square grid."""
    pts: List[ScanPoint] = []
    row_h = pitch_mm * np.sqrt(3) / 2.0
    n_rows = int(np.ceil(radius_mm / row_h)) + 1
    n_cols = int(np.ceil(radius_mm / pitch_mm)) + 1
    i = 0
    for r in range(-n_rows, n_rows + 1):
        y = r * row_h
        offset = (pitch_mm / 2.0) if (r % 2) else 0.0
        for c in range(-n_cols, n_cols + 1):
            x = c * pitch_mm + offset
            if x * x + y * y <= radius_mm * radius_mm:
                px, py = (x, y) if flat_top else (y, x)
                pts.append(ScanPoint(i, cx + px, cy + py))
                i += 1
    return pts


def _inside_hexagon(x: float, y: float, radius: float, flat_top: bool) -> bool:
    """Point-in-regular-hexagon test. `radius` = circumradius (centre to vertex).

    A regular hexagon is the intersection of three slabs; the point is inside iff
    its projection onto each of the three edge-normal directions is within the
    apothem `a = radius * sqrt(3)/2`.
    """
    a = np.sqrt(3) / 2.0 * radius
    base = (np.pi / 6) if flat_top else 0.0
    for k in range(3):
        theta = base + k * (np.pi / 3)
        proj = abs(x * np.cos(theta) + y * np.sin(theta))
        if proj > a + 1e-12:
            return False
    return True
