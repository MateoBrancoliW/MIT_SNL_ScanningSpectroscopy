"""PySide6 main window, organised into three tabs:

  Devices : every motion device + spectrometer, with enable toggles, live
            connection indicators, and per-device motion parameters.
  Scan    : choose the scan type and run the guided Normal-Incidence procedure
            (locate corner -> centroid-centre -> normal incidence -> lattice scan).
  Plot    : live spectrum and 2-D map.

Hardware actions (connect, procedures, scans) run on worker threads; results are
marshalled to the GUI thread via Qt signals.
"""
from __future__ import annotations

import threading
from typing import Callable, Dict, List, Optional

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from ..instrument import Instrument
from ..scanning.engine import ScanConfig, ScanEngine, ScanResult
from ..scanning.geometry import ReferenceFrame, ScanPoint
from ..scanning.lattice import lattice_points
from ..scanning import procedures as proc


class _Bridge(QtCore.QObject):
    progress = QtCore.Signal(object, int, int)   # ScanResult, done, total
    done = QtCore.Signal(object)                  # List[ScanResult]
    error = QtCore.Signal(object)                 # Exception
    log = QtCore.Signal(str)                      # status text
    bg_done = QtCore.Signal(str, object)          # tag, result
    bg_error = QtCore.Signal(str, object)         # tag, Exception


def _dot(connected: bool) -> str:
    return "●"  # filled circle; colour set by stylesheet on the label


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, instrument: Instrument):
        super().__init__()
        self.setWindowTitle("Scanning Spectroscopy")
        self.resize(1280, 820)
        self.inst = instrument
        self.frame = ReferenceFrame()
        self.engine: Optional[ScanEngine] = None
        self._results: List[ScanResult] = []
        self._step_idx = 0

        self.bridge = _Bridge()
        self.bridge.progress.connect(self._on_progress)
        self.bridge.done.connect(self._on_done)
        self.bridge.error.connect(self._on_error)
        self.bridge.log.connect(self._set_status)
        self.bridge.bg_done.connect(self._on_bg_done)
        self.bridge.bg_error.connect(self._on_bg_error)

        self.tabs = QtWidgets.QTabWidget()
        self.setCentralWidget(self.tabs)
        self.tabs.addTab(self._build_devices_tab(), "Devices")
        self.tabs.addTab(self._build_scan_tab(), "Scan")
        self.tabs.addTab(self._build_plot_tab(), "Plot")

        self.status = QtWidgets.QLabel("Ready.")
        self.status.setWordWrap(True)
        self.statusBar().addWidget(self.status)

        self._status_timer = QtCore.QTimer(self)
        self._status_timer.timeout.connect(self._refresh_indicators)
        self._status_timer.start(800)
        self._refresh_indicators()

    # ================================================================== #
    # Devices tab
    # ================================================================== #
    def _build_devices_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)

        self._dev_rows: Dict[str, dict] = {}
        grid = QtWidgets.QGridLayout()
        headers = ["", "Device", "Enable", "Status", "Speed", "Integration (us)"]
        for c, h in enumerate(headers):
            lbl = QtWidgets.QLabel(h); lbl.setStyleSheet("font-weight:bold")
            grid.addWidget(lbl, 0, c)

        for r, (role, slot) in enumerate(self.inst.slots.items(), start=1):
            dot = QtWidgets.QLabel(_dot(False))
            grid.addWidget(dot, r, 0)
            grid.addWidget(QtWidgets.QLabel(slot.label), r, 1)

            chk = QtWidgets.QCheckBox()
            chk.setChecked(slot.enabled)
            chk.setEnabled(role != "spec" and slot.present)   # spectrometer always on
            chk.stateChanged.connect(lambda s, rr=role: self._toggle_enable(rr, s))
            grid.addWidget(chk, r, 2)

            state = QtWidgets.QLabel("absent" if not slot.present else "not connected")
            grid.addWidget(state, r, 3)

            speed = None
            for k in ("speed_mm_s", "speed_deg_s"):
                if k in slot.params:
                    speed = _dspin(slot.params[k], 0.001, 1000)
                    speed.valueChanged.connect(lambda val, rr=role, kk=k:
                                               self._set_param(rr, kk, val))
                    grid.addWidget(speed, r, 4)
                    break

            integ = None
            if role == "spec":
                integ = QtWidgets.QSpinBox(); integ.setRange(1, 10_000_000)
                integ.setValue(int(slot.params.get("integration_us", 10_000)))
                integ.valueChanged.connect(lambda val: self._set_param("spec", "integration_us", val))
                grid.addWidget(integ, r, 5)

            self._dev_rows[role] = {"dot": dot, "state": state, "enable": chk}

        v.addLayout(grid)

        btns = QtWidgets.QHBoxLayout()
        self.btn_connect = QtWidgets.QPushButton("Connect enabled devices")
        self.btn_connect.clicked.connect(self._connect_enabled)
        self.btn_disconnect = QtWidgets.QPushButton("Disconnect all")
        self.btn_disconnect.clicked.connect(self._disconnect_all)
        btns.addWidget(self.btn_connect)
        btns.addWidget(self.btn_disconnect)
        btns.addStretch(1)
        v.addLayout(btns)
        v.addStretch(1)
        return w

    def _toggle_enable(self, role: str, state: int) -> None:
        self.inst.slots[role].enabled = bool(state)

    def _set_param(self, role: str, key: str, value) -> None:
        self.inst.slots[role].params[key] = float(value)

    def _connect_enabled(self) -> None:
        def work():
            failed = self.inst.connect_enabled()
            self.inst.apply_motion_params()
            if self.inst.xy is not None and self.inst.spectrometer is not None:
                self.engine = ScanEngine(self.inst.xy, self.inst.spectrometer)
            if failed:
                self.bridge.log.emit("Connected, but some devices failed: " + ", ".join(failed))
            else:
                self.bridge.log.emit("Connected enabled devices.")
        self._run_bg("connect", work)

    def _disconnect_all(self) -> None:
        self.inst.disconnect_all()
        self.engine = None
        self._set_status("Disconnected all devices.")

    def _refresh_indicators(self) -> None:
        for role, row in self._dev_rows.items():
            slot = self.inst.slots[role]
            connected = slot.connected
            row["dot"].setStyleSheet(f"color: {'#2ecc71' if connected else '#e74c3c'}")
            if not slot.present:
                row["state"].setText("absent")
                row["dot"].setStyleSheet("color: #888")
            else:
                err = slot.params.get("_error")
                row["state"].setText("connected" if connected
                                     else (f"error: {err}" if err else "not connected"))

    # ================================================================== #
    # Scan tab
    # ================================================================== #
    def _build_scan_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(w)

        left = QtWidgets.QVBoxLayout()
        h.addLayout(left, 0)

        # Scan-type selector
        type_box = QtWidgets.QGroupBox("Scan type")
        tf = QtWidgets.QVBoxLayout(type_box)
        self.scan_type = QtWidgets.QComboBox()
        self.scan_type.addItem("Normal incidence (translational)")
        self.scan_type.addItem("Tip-tilt-yaw per hex (coming soon)")
        self.scan_type.model().item(1).setEnabled(False)
        tf.addWidget(self.scan_type)
        left.addWidget(type_box)

        # Reference origin
        ref_box = QtWidgets.QGroupBox("Reference origin")
        rf = QtWidgets.QFormLayout(ref_box)
        self.xref = _dspin(0.0, -1000, 1000)
        self.yref = _dspin(0.0, -1000, 1000)
        rf.addRow("X ref (machine mm)", self.xref)
        rf.addRow("Y ref (machine mm)", self.yref)
        left.addWidget(ref_box)

        # Lattice parameters
        lat_box = QtWidgets.QGroupBox("Lattice (L2) parameters")
        lf = QtWidgets.QFormLayout(lat_box)
        self.period_y = _dspin(0.5, 0.0001, 100)
        self.n_y = _ispin(42, 1, 10000)
        self.period_z = _dspin(0.5, 0.0, 100)
        self.n_z = _ispin(1, 1, 10000)
        self.scan_step = _dspin(0.05, 0.0001, 50)
        lf.addRow("L2 period Y (mm)", self.period_y)
        lf.addRow("L2 count Y", self.n_y)
        lf.addRow("L2 period Z (mm)", self.period_z)
        lf.addRow("L2 count Z (Z stage later)", self.n_z)
        lf.addRow("Centroid search step (mm)", self.scan_step)
        left.addWidget(lat_box)
        left.addStretch(1)

        # Wizard
        right = QtWidgets.QVBoxLayout()
        h.addLayout(right, 1)
        self.step_title = QtWidgets.QLabel()
        self.step_title.setStyleSheet("font-size:15px; font-weight:bold")
        self.step_instr = QtWidgets.QLabel()
        self.step_instr.setWordWrap(True)
        self.step_instr.setMinimumHeight(90)
        right.addWidget(self.step_title)
        right.addWidget(self.step_instr)

        nav = QtWidgets.QHBoxLayout()
        self.btn_back = QtWidgets.QPushButton("Back")
        self.btn_back.clicked.connect(self._wizard_back)
        self.btn_action = QtWidgets.QPushButton("Action")
        self.btn_action.clicked.connect(self._wizard_action)
        self.btn_next = QtWidgets.QPushButton("Next")
        self.btn_next.clicked.connect(self._wizard_next)
        nav.addWidget(self.btn_back)
        nav.addWidget(self.btn_action)
        nav.addWidget(self.btn_next)
        right.addLayout(nav)

        self.btn_abort = QtWidgets.QPushButton("Abort scan")
        self.btn_abort.clicked.connect(lambda: self.engine and self.engine.abort())
        self.btn_abort.setEnabled(False)
        right.addWidget(self.btn_abort)

        self.progress = QtWidgets.QProgressBar()
        right.addWidget(self.progress)

        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        right.addWidget(self.log, 1)

        self._show_step()
        return w

    @property
    def _steps(self):
        return proc.NORMAL_INCIDENCE_STEPS

    def _show_step(self) -> None:
        step = self._steps[self._step_idx]
        self.step_title.setText(step.title)
        self.step_instr.setText(step.instruction)
        self.btn_back.setEnabled(self._step_idx > 0)
        self.btn_next.setEnabled(self._step_idx < len(self._steps) - 1)
        if step.key == "corner":
            self.btn_action.setText("Capture corner")
            self.btn_action.setVisible(True)
        elif step.key == "lattice":
            self.btn_action.setText("Start lattice scan")
            self.btn_action.setVisible(True)
        elif not step.manual:
            self.btn_action.setText("Run")
            self.btn_action.setVisible(True)
        else:
            self.btn_action.setVisible(False)
        missing = [r for r in step.requires_roles
                   if not self.inst.slots.get(r) or not self.inst.slots[r].connected]
        if missing:
            self._append_log(f"[{step.key}] needs connected: {', '.join(missing)}")

    def _wizard_back(self) -> None:
        self._step_idx = max(0, self._step_idx - 1)
        self._show_step()

    def _wizard_next(self) -> None:
        self._step_idx = min(len(self._steps) - 1, self._step_idx + 1)
        self._show_step()

    def _wizard_action(self) -> None:
        step = self._steps[self._step_idx]
        if step.key == "corner":
            self._capture_corner()
        elif step.key == "center":
            self._run_centroid()
        elif step.key == "normal":
            self._run_normal()
        elif step.key == "lattice":
            self._start_lattice_scan()

    def _capture_corner(self) -> None:
        stage = self.inst.xy
        if stage is None or not stage.is_connected():
            self._set_status("Connect the XY stage first.")
            return
        try:
            ax = list(stage.axes)
            x, y = stage.get_position(ax[0]), stage.get_position(ax[1])
            self.xref.setValue(x); self.yref.setValue(y)
            self._append_log(f"Corner captured: reference origin = ({x:.4f}, {y:.4f}) mm")
        except Exception as exc:
            self._set_status(f"Could not read position: {exc}")

    def _run_centroid(self) -> None:
        self.frame = ReferenceFrame(self.xref.value(), self.yref.value())
        speed = self.inst.slots["xy"].params.get("speed_mm_s", 5.0)
        step = self.scan_step.value()
        mx, my = self.frame.to_machine(0.0, 0.0)
        def work():
            self.bridge.log.emit("Centroid centering: scanning Y across hexagon...")
            x_c, y_c = proc.centroid_center_y(
                self.inst, x_fixed_mm=mx, y_guess_mm=my,
                search_mm=max(step * 10, self.period_y.value()),
                step_mm=step, speed_mm_s=speed)
            return (x_c, y_c)
        self._run_bg("center", work)

    def _run_normal(self) -> None:
        roles = ("tip", "tilt", "yaw")
        if not all(self.inst.slots[r].connected for r in roles):
            self._set_status("Enable + connect tip/tilt/yaw before this step.")
            return
        def work():
            self.bridge.log.emit("Finding normal incidence: sweeping tip/tilt/yaw...")
            return proc.find_normal_incidence(self.inst)
        self._run_bg("normal", work)

    def _build_lattice_points(self) -> List[ScanPoint]:
        self.frame = ReferenceFrame(self.xref.value(), self.yref.value())
        pts = lattice_points(
            period_y_mm=self.period_y.value(), n_y=self.n_y.value(),
            period_z_mm=self.period_z.value(), n_z=self.n_z.value(),
            x_mm=0.0, y_start_mm=0.0, z_start_mm=0.0)
        return self.frame.apply(pts)

    def _start_lattice_scan(self) -> None:
        if self.engine is None:
            self._set_status("Connect the XY stage and spectrometer first.")
            return
        if self.engine.is_running():
            return
        points = self._build_lattice_points()
        cfg = ScanConfig(
            points=points,
            speed_mm_s=self.inst.slots["xy"].params.get("speed_mm_s", 5.0),
            integration_time_us=int(self.inst.slots["spec"].params.get("integration_us", 10_000)),
            settle_s=0.05)
        self._results = []
        self.map_scatter.clear()
        self.progress.setMaximum(len(points)); self.progress.setValue(0)
        self.btn_abort.setEnabled(True)
        self._append_log(f"Starting lattice scan: {len(points)} L2 sites.")
        self.engine.run_async(
            cfg,
            on_progress=lambda res, d, t: self.bridge.progress.emit(res, d, t),
            on_done=lambda results: self.bridge.done.emit(results),
            on_error=lambda exc: self.bridge.error.emit(exc))

    # ================================================================== #
    # Plot tab
    # ================================================================== #
    def _build_plot_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        self.spec_plot = pg.PlotWidget(title="Live spectrum")
        self.spec_plot.setLabel("bottom", "Wavelength", units="nm")
        self.spec_plot.setLabel("left", "Intensity", units="counts")
        self.spec_curve = self.spec_plot.plot([], [], pen=pg.mkPen(width=1))
        v.addWidget(self.spec_plot, 1)

        self.map_widget = pg.PlotWidget(title="Scan map (scalar per L2)")
        self.map_widget.setLabel("bottom", "X", units="mm")
        self.map_widget.setLabel("left", "Y", units="mm")
        self.map_widget.setAspectLocked(True)
        self.map_scatter = pg.ScatterPlotItem(size=12, pen=None)
        self.map_widget.addItem(self.map_scatter)
        self._cmap = pg.colormap.get("viridis")
        v.addWidget(self.map_widget, 1)
        return w

    # ================================================================== #
    # Worker-thread plumbing
    # ================================================================== #
    def _run_bg(self, tag: str, fn: Callable[[], object]) -> None:
        def runner():
            try:
                res = fn()
                self.bridge.bg_done.emit(tag, res)
            except Exception as exc:
                self.bridge.bg_error.emit(tag, exc)
        threading.Thread(target=runner, daemon=True).start()

    @QtCore.Slot(str, object)
    def _on_bg_done(self, tag: str, result) -> None:
        if tag == "center" and result is not None:
            self._append_log(f"Centroid found at machine (x, y) = "
                             f"({result[0]:.4f}, {result[1]:.4f}) mm")
        elif tag == "normal" and result:
            angles = ", ".join(f"{k}={v:.3f} deg" for k, v in result.items())
            self._append_log(f"Normal incidence: {angles}")
        elif tag == "connect":
            self._refresh_indicators()
        self._refresh_indicators()

    @QtCore.Slot(str, object)
    def _on_bg_error(self, tag: str, exc) -> None:
        self._append_log(f"[{tag}] error: {exc}")

    @QtCore.Slot(object, int, int)
    def _on_progress(self, res: ScanResult, done: int, total: int) -> None:
        self._results.append(res)
        sp = res.spectrum
        self.spec_curve.setData(sp.wavelengths, sp.intensities)
        self.progress.setMaximum(total); self.progress.setValue(done)
        self._redraw_map()
        self._set_status(f"L2 {done}/{total}  scalar={res.scalar:.1f}")

    @QtCore.Slot(object)
    def _on_done(self, results: List[ScanResult]) -> None:
        self.btn_abort.setEnabled(False)
        self._append_log(f"Scan complete: {len(results)} L2 sites.")

    @QtCore.Slot(object)
    def _on_error(self, exc) -> None:
        self.btn_abort.setEnabled(False)
        self._append_log(f"Scan error: {exc}")

    def _redraw_map(self) -> None:
        if not self._results:
            return
        xs = np.array([r.point.x_mm for r in self._results])
        ys = np.array([r.point.y_mm for r in self._results])
        vals = np.array([r.scalar for r in self._results])
        lo, hi = float(vals.min()), float(vals.max())
        norm = (vals - lo) / (hi - lo) if hi > lo else np.zeros_like(vals)
        colors = self._cmap.map(norm, mode="qcolor")
        self.map_scatter.setData([{"pos": (x, y), "brush": c, "size": 12}
                                  for x, y, c in zip(xs, ys, colors)])

    # ------------------------------------------------------------------ #
    def _set_status(self, text: str) -> None:
        self.status.setText(text)
        self._append_log(text)

    def _append_log(self, text: str) -> None:
        self.log.appendPlainText(text)


def _dspin(value: float, lo: float, hi: float) -> QtWidgets.QDoubleSpinBox:
    s = QtWidgets.QDoubleSpinBox(); s.setDecimals(4); s.setRange(lo, hi); s.setValue(value)
    return s


def _ispin(value: int, lo: int, hi: int) -> QtWidgets.QSpinBox:
    s = QtWidgets.QSpinBox(); s.setRange(lo, hi); s.setValue(value)
    return s
