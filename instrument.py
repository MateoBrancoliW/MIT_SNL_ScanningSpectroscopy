"""Instrument: aggregates every motion device + the spectrometer into one object
the UI and scan procedures talk to.

Roles:
    "xy"   -> Stage     (Aerotech Ensemble, X/Y)
    "z"    -> Axis      (Z stage, optional / future)
    "tip"  -> Axis      (Kinesis KCube DC servo, deg)
    "tilt" -> Axis      (Kinesis KCube DC servo, deg)
    "yaw"  -> Axis      (Kinesis KCube DC servo, deg)
    "spec" -> Spectrometer (Ocean Optics FLAME)

Each device sits in a DeviceSlot that also carries an `enabled` toggle (the user
"toggles the stages on" before a scan) and free-form motion `params` (speed,
accel, ...). Connection status is just `slot.device.is_connected()` surfaced to
the UI so the user can see at a glance what's live.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .drivers.base import Axis, Spectrometer, Stage


@dataclass
class DeviceSlot:
    role: str                      # "xy", "z", "tip", "tilt", "yaw", "spec"
    label: str                     # human label for the UI
    device: object                 # Stage | Axis | Spectrometer | None
    enabled: bool = True           # include in this scan?
    params: Dict[str, float] = field(default_factory=dict)  # speed/accel/integ...

    @property
    def present(self) -> bool:
        return self.device is not None

    @property
    def connected(self) -> bool:
        return bool(self.device is not None and self.device.is_connected())

    def connect(self) -> None:
        if self.device is not None and not self.device.is_connected():
            self.device.connect()

    def disconnect(self) -> None:
        if self.device is not None and self.device.is_connected():
            self.device.disconnect()


class Instrument:
    def __init__(
        self,
        xy: Optional[Stage] = None,
        z: Optional[Axis] = None,
        tip: Optional[Axis] = None,
        tilt: Optional[Axis] = None,
        yaw: Optional[Axis] = None,
        spectrometer: Optional[Spectrometer] = None,
    ) -> None:
        self.slots: Dict[str, DeviceSlot] = {}
        self._add("xy", "XY stage (Aerotech Ensemble)", xy,
                  params={"speed_mm_s": 5.0, "accel_mm_s2": 50.0})
        self._add("z", "Z stage", z, enabled=False,
                  params={"speed_mm_s": 2.0})
        self._add("tip", "Tip (Kinesis)", tip, enabled=False,
                  params={"speed_deg_s": 5.0})
        self._add("tilt", "Tilt (Kinesis)", tilt, enabled=False,
                  params={"speed_deg_s": 5.0})
        self._add("yaw", "Yaw (Kinesis)", yaw, enabled=False,
                  params={"speed_deg_s": 5.0})
        self._add("spec", "Spectrometer (Ocean FLAME)", spectrometer,
                  params={"integration_us": 10_000.0})

    def _add(self, role, label, device, enabled=True, params=None) -> None:
        self.slots[role] = DeviceSlot(role, label, device, enabled=enabled,
                                      params=params or {})

    # ------------------------------------------------------------------ #
    @property
    def xy(self) -> Optional[Stage]:
        return self.slots["xy"].device

    @property
    def spectrometer(self) -> Optional[Spectrometer]:
        return self.slots["spec"].device

    def axis(self, role: str) -> Optional[Axis]:
        return self.slots[role].device

    def status(self) -> Dict[str, bool]:
        """role -> connected? (only for present devices)."""
        return {r: s.connected for r, s in self.slots.items() if s.present}

    def enabled_motion_roles(self) -> List[str]:
        return [r for r, s in self.slots.items()
                if r != "spec" and s.present and s.enabled]

    def connect_enabled(self) -> List[str]:
        """Connect every present+enabled device (plus the spectrometer). Returns
        roles that failed, with the exception stored on the slot."""
        failed: List[str] = []
        for role, slot in self.slots.items():
            if not slot.present:
                continue
            if role != "spec" and not slot.enabled:
                continue
            try:
                slot.connect()
            except Exception as exc:  # keep going; report per-device in UI
                slot.params["_error"] = str(exc)
                failed.append(role)
        return failed

    def disconnect_all(self) -> None:
        for slot in self.slots.values():
            try:
                slot.disconnect()
            except Exception:
                pass

    def apply_motion_params(self) -> None:
        """Push per-device velocity params down to connected axes/stage."""
        for role in ("z", "tip", "tilt", "yaw"):
            slot = self.slots[role]
            if slot.connected and isinstance(slot.device, Axis):
                spd = slot.params.get("speed_deg_s") or slot.params.get("speed_mm_s")
                if spd is not None:
                    try:
                        slot.device.set_velocity(float(spd))
                    except Exception:
                        pass
