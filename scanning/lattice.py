"""Lattice (L2) geometry: turn an L2 period + counts into scan-point centres.

The sample (e.g. REDSOX) is a hexagonal lattice of "L2" structures. With the
reference origin set at the bottom-right corner (source facing +X of the XY
stage), the lattice extends along +Y (rows) and +Z (columns, up). Until the Z
stage is added we hold Z fixed and walk the Y direction only.

All coordinates returned are in *sample* coordinates (relative to the corner
origin); translate to machine coordinates with geometry.ReferenceFrame.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from .geometry import ScanPoint


@dataclass(frozen=True)
class LatticeSite:
    index: int
    iy: int          # row index along Y
    iz: int          # column index along Z
    x_mm: float
    y_mm: float
    z_mm: float

    def as_point(self) -> ScanPoint:
        return ScanPoint(self.index, self.x_mm, self.y_mm)


def lattice_sites(
    period_y_mm: float,
    n_y: int,
    period_z_mm: float = 0.0,
    n_z: int = 1,
    x_mm: float = 0.0,
    y_start_mm: float = 0.0,
    z_start_mm: float = 0.0,
) -> List[LatticeSite]:
    """Generate L2 centre positions.

    period_y_mm / n_y:  spacing and count along Y (e.g. REDSOX ~42).
    period_z_mm / n_z:  spacing and count along Z (e.g. REDSOX ~8). Leave n_z=1
                        while there is no Z stage.
    x_mm:               fixed X (the stage only translates Y for now).
    """
    sites: List[LatticeSite] = []
    idx = 0
    for iz in range(n_z):
        z = z_start_mm + iz * period_z_mm
        for iy in range(n_y):
            y = y_start_mm + iy * period_y_mm
            sites.append(LatticeSite(idx, iy, iz, x_mm, y, z))
            idx += 1
    return sites


def lattice_points(*args, **kwargs) -> List[ScanPoint]:
    """Convenience: lattice_sites(...) reduced to (x, y) ScanPoints for the
    current Y-only translational scan."""
    return [s.as_point() for s in lattice_sites(*args, **kwargs)]
