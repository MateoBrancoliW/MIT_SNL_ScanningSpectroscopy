"""Guided procedures for the Normal-Incidence scan.

The Scan tab walks the user through these steps, showing the instruction text and
running the automatic ones. Steps:

  1) corner   (manual) - locate the bottom-right corner of the lattice from the
                          source's perspective (facing +X of the XY stage) and
                          capture it as the reference origin.
  2a) center  (auto)   - centre the source on a hexagon by finding the
                          intensity-plateau centroid.
  2b) normal  (auto)   - tip/tilt/yaw at that position to find the 0-incidence
                          angle (requires tip/tilt/yaw enabled).
  3) lattice  (manual) - enter the L2 period and counts, then run the scan.

The auto routines take an Instrument and a "reducer" that turns a Spectrum into a
scalar (signal). They are intentionally simple first passes to iterate on with
real hardware.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np

from ..drivers.base import Spectrum
from ..instrument import Instrument


@dataclass(frozen=True)
class WizardStep:
    key: str
    title: str
    instruction: str
    manual: bool                 # True: user acts then clicks Next; False: auto-run
    requires_roles: Tuple[str, ...] = ()   # motion roles that must be enabled


NORMAL_INCIDENCE_STEPS: List[WizardStep] = [
    WizardStep(
        "corner", "1. Locate bottom-right corner",
        "Jog the XY stage so the source views the BOTTOM-RIGHT corner of the "
        "lattice, from the source's perspective (facing the +X axis of the XY "
        "stage). When aligned, click 'Capture corner' to store this position as "
        "the reference origin.",
        manual=True, requires_roles=("xy",),
    ),
    WizardStep(
        "center", "2a. Centre on a hexagon (centroid)",
        "Finding the hexagon centre: the app scans a few points across the "
        "structure and computes the intensity-plateau centroid, then moves the "
        "source there. Click 'Run' to start.",
        manual=False, requires_roles=("xy",),
    ),
    WizardStep(
        "normal", "2b. Find normal incidence (tip/tilt/yaw)",
        "Determining the 0-incidence angle: the app sweeps tip/tilt/yaw at this "
        "hexagon and maximises signal. Click 'Run' to start. (Requires the "
        "tip/tilt/yaw Kinesis axes enabled.)",
        manual=False, requires_roles=("tip", "tilt", "yaw"),
    ),
    WizardStep(
        "lattice", "3. Lattice parameters + scan",
        "Enter the L2 period and the number of L2s along Y (and Z once the Z "
        "stage is added), then start the scan. Example REDSOX: ~42 along Y, ~8 "
        "along Z (set manually).",
        manual=True, requires_roles=("xy",),
    ),
]


Reducer = Callable[[Spectrum], float]


def _default_reducer(s: Spectrum) -> float:
    return float(np.max(s.intensities))


def centroid_center_y(
    inst: Instrument,
    x_fixed_mm: float,
    y_guess_mm: float,
    search_mm: float,
    step_mm: float,
    speed_mm_s: float,
    reducer: Reducer = _default_reducer,
) -> Tuple[float, float]:
    """Scan Y across the hexagon at fixed X, return the intensity-weighted
    centroid (x_fixed, y_centroid) in the same coordinates as the inputs.

    Y-only for now (vertical lattice, X held fixed). Extend to X/Z later.
    """
    stage = inst.xy
    spec = inst.spectrometer
    if stage is None or spec is None:
        raise RuntimeError("centroid_center_y needs the XY stage and spectrometer.")
    n = max(1, int(round(search_mm / step_mm)))
    ys = [y_guess_mm - search_mm / 2.0 + i * step_mm for i in range(n + 1)]
    weights = []
    for y in ys:
        stage.move_xy(x_fixed_mm, y, speed_mm_s)
        weights.append(reducer(spec.acquire()))
    w = np.asarray(weights, dtype=float)
    ys_arr = np.asarray(ys, dtype=float)
    # Plateau centroid: weight by signal above the noise floor (min).
    w = np.clip(w - w.min(), 0, None)
    if w.sum() <= 0:
        y_c = float(y_guess_mm)
    else:
        y_c = float((ys_arr * w).sum() / w.sum())
    stage.move_xy(x_fixed_mm, y_c, speed_mm_s)
    return (x_fixed_mm, y_c)


def find_normal_incidence(
    inst: Instrument,
    ranges_deg: Optional[Dict[str, float]] = None,
    step_deg: float = 0.5,
    reducer: Reducer = _default_reducer,
) -> Dict[str, float]:
    """Sweep tip/tilt/yaw (one axis at a time, coordinate-descent) to maximise
    signal; return the angle per axis that defines 0-incidence.

    First-pass routine: a single coordinate-descent pass. Refine with real
    hardware (multi-pass, finer steps, fitting the peak).
    """
    spec = inst.spectrometer
    if spec is None:
        raise RuntimeError("find_normal_incidence needs the spectrometer.")
    ranges = ranges_deg or {"tip": 5.0, "tilt": 5.0, "yaw": 5.0}
    result: Dict[str, float] = {}
    for role in ("tip", "tilt", "yaw"):
        axis = inst.axis(role)
        if axis is None or not axis.is_connected():
            continue
        center = axis.get_position()
        rng = ranges.get(role, 5.0)
        if isinstance(rng, (tuple, list)):  # (lo, hi) offsets about current pos
            lo, hi = float(rng[0]), float(rng[1])
        else:                               # single span, centred on current pos
            lo, hi = -float(rng) / 2.0, float(rng) / 2.0
        n = max(1, int(round((hi - lo) / step_deg)))
        angles = [center + lo + i * step_deg for i in range(n + 1)]
        best_a, best_s = center, -np.inf
        for a in angles:
            axis.move_absolute(a)
            s = reducer(spec.acquire())
            if s > best_s:
                best_s, best_a = s, a
        axis.move_absolute(best_a)
        result[role] = best_a
    return result
