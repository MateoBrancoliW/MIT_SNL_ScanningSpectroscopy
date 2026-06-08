"""PySide6 main window: connect devices, configure a hexagon scan, run it, and
watch the live spectrum and 2-D map.

Plotting uses pyqtgraph for fast live updates. Scan callbacks arrive on a worker
thread, so results are marshalled back to the GUI thread via a Qt signal.
"""
from __future__ import annotations

from typing import List, Optional

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ..drivers.base import Spectrometer, Stage
from ..scanning.engine import ScanConfig, ScanEngine, ScanResult
from ..scanning.geometry import ScanPoint, hex_lattice, hexagon_region, raster_grid


class _Bridge(QtCore.QObject):
    """Thread-safe relay from scan worker -> GUI thread."""
    progress = QtCore.Signal(object, int, int)  # ScanResult, done, total
    done = QtCore.Signal(object)                 # List[ScanResult]
    error = QtCore.Signal(object)                # Exception


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, stage: Stage, spectrometer: Spectrometer):
        super().__init__()
        self.setWindowTitle("Scanning Spectroscopy")
        self.resize(1200, 720)

        self._stage = stage
        self._spec = spectrometer
        self._engine = ScanEngine(stage, spectrometer)
        self._bridge = _Bridge()
        self._bridge.progress.connect(self._on_progress)
        self._bridge.done.connect(self._on_done)
        self._bridge.error.connect(self._on_error)

        self._build_ui()

    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QHBoxLayout(central)

        # ---- Left: controls ----
        controls = QtWidgets.QVBoxLayout()
        root.addLayout(controls, 0)

        self.btn_connect = QtWidgets.QPushButton("Connect devices")
        self.btn_connect.clicked.connect(self._toggle_connect)
        controls.addWidget(self.btn_connect)

        form = QtWidgets.QFormLayout()
        self.pattern = QtWidgets.QComboBox()
        self.pattern.addItems(["Hexagon region (grid)", "Hexagon lattice", "Rectangular raster"])
        self.cx = _dspin(0.0, -100, 100)
        self.cy = _dspin(0.0, -100, 100)
        self.radius = _dspin(2.0, 0.01, 100)
        self.step = _dspin(0.1, 0.001, 50)
        self.speed = _dspin(5.0, 0.01, 100)
        self.integ = QtWidgets.QSpinBox(); self.integ.setRange(1, 10_000_000); self.integ.setValue(10_000)
        self.settle = _dspin(0.05, 0.0, 10)
        form.addRow("Pattern", self.pattern)
        form.addRow("Centre X (mm)", self.cx)
        form.addRow("Centre Y (mm)", self.cy)
        form.addRow("Radius (mm)", self.radius)
        form.addRow("Step / pitch (mm)", self.step)
        form.addRow("Speed (mm/s)", self.speed)
        form.addRow("Integration (us)", self.integ)
        form.addRow("Settle (s)", self.settle)
        controls.addLayout(form)

        self.btn_start = QtWidgets.QPushButton("Start scan")
        self.btn_start.clicked.connect(self._start_scan)
        self.btn_start.setEnabled(False)
        self.btn_abort = QtWidgets.QPushButton("Abort")
        self.btn_abort.clicked.connect(self._engine.abort)
        self.btn_abort.setEnabled(False)
        controls.addWidget(self.btn_start)
        controls.addWidget(self.btn_abort)

        self.progress_bar = QtWidgets.QProgressBar()
        controls.addWidget(self.progress_bar)
        self.status = QtWidgets.QLabel("Not connected.")
        self.status.setWordWrap(True)
        controls.addWidget(self.status)
        controls.addStretch(1)

        # ---- Right: plots ----
        plots = QtWidgets.QVBoxLayout()
        root.addLayout(plots, 1)

        self.spec_plot = pg.PlotWidget(title="Live spectrum")
        self.spec_plot.setLabel("bottom", "Wavelength", units="nm")
        self.spec_plot.setLabel("left", "Intensity", units="counts")
        self.spec_curve = self.spec_plot.plot([], [], pen=pg.mkPen(width=1))
        plots.addWidget(self.spec_plot, 1)

        self.map_widget = pg.PlotWidget(title="Scan map (scalar per point)")
        self.map_widget.setLabel("bottom", "X", units="mm")
        self.map_widget.setLabel("left", "Y", units="mm")
        self.map_widget.setAspectLocked(True)
        self.map_scatter = pg.ScatterPlotItem(size=12, pen=None)
        self.map_widget.addItem(self.map_scatter)
        self._cmap = pg.colormap.get("viridis")
        plots.addWidget(self.map_widget, 1)

        self._results: List[ScanResult] = []

    # ------------------------------------------------------------------ #
    def _toggle_connect(self) -> None:
        try:
            if self._stage.is_connected() or self._spec.is_connected():
                self._engine.abort()
                self._stage.disconnect()
                self._spec.disconnect()
                self.btn_connect.setText("Connect devices")
                self.btn_start.setEnabled(False)
                self.status.setText("Disconnected.")
            else:
                self.status.setText("Connecting...")
                QtWidgets.QApplication.processEvents()
                self._stage.connect()
                self._spec.connect()
                self.btn_connect.setText("Disconnect")
                self.btn_start.setEnabled(True)
                self.status.setText(f"Connected. Axes: {', '.join(self._stage.axes)}")
        except Exception as exc:
            self.status.setText(f"Connection error: {exc}")

    def _build_points(self) -> List[ScanPoint]:
        cx, cy = self.cx.value(), self.cy.value()
        r, step = self.radius.value(), self.step.value()
        idx = self.pattern.currentIndex()
        if idx == 0:
            return hexagon_region(cx, cy, r, step)
        if idx == 1:
            return hex_lattice(cx, cy, r, step)
        n = max(1, int(round(2 * r / step)))
        return raster_grid(cx - r, cy - r, step, step, n, n)

    def _start_scan(self) -> None:
        if self._engine.is_running():
            return
        points = self._build_points()
        if not points:
            self.status.setText("No scan points generated — check radius/step.")
            return
        cfg = ScanConfig(
            points=points,
            speed_mm_s=self.speed.value(),
            integration_time_us=self.integ.value(),
            settle_s=self.settle.value(),
        )
        self._results = []
        self.map_scatter.clear()
        self.progress_bar.setValue(0)
        self.btn_start.setEnabled(False)
        self.btn_abort.setEnabled(True)
        self.btn_connect.setEnabled(False)
        self.status.setText(f"Scanning {len(points)} points...")
        self._engine.run_async(
            cfg,
            on_progress=lambda res, d, t: self._bridge.progress.emit(res, d, t),
            on_done=lambda results: self._bridge.done.emit(results),
            on_error=lambda exc: self._bridge.error.emit(exc),
        )

    # ---- GUI-thread slots ----
    @QtCore.Slot(object, int, int)
    def _on_progress(self, res: ScanResult, done: int, total: int) -> None:
        self._results.append(res)
        sp = res.spectrum
        self.spec_curve.setData(sp.wavelengths, sp.intensities)
        self.progress_bar.setMaximum(total)
        self.progress_bar.setValue(done)
        self._redraw_map()
        self.status.setText(f"Point {done}/{total}  scalar={res.scalar:.1f}")

    @QtCore.Slot(object)
    def _on_done(self, results: List[ScanResult]) -> None:
        self.btn_start.setEnabled(True)
        self.btn_abort.setEnabled(False)
        self.btn_connect.setEnabled(True)
        self.status.setText(f"Scan complete: {len(results)} points.")

    @QtCore.Slot(object)
    def _on_error(self, exc: Exception) -> None:
        self.btn_start.setEnabled(True)
        self.btn_abort.setEnabled(False)
        self.btn_connect.setEnabled(True)
        self.status.setText(f"Scan error: {exc}")

    def _redraw_map(self) -> None:
        if not self._results:
            return
        xs = np.array([r.point.x_mm for r in self._results])
        ys = np.array([r.point.y_mm for r in self._results])
        vals = np.array([r.scalar for r in self._results])
        lo, hi = float(vals.min()), float(vals.max())
        norm = (vals - lo) / (hi - lo) if hi > lo else np.zeros_like(vals)
        colors = self._cmap.map(norm, mode="qcolor")
        spots = [
            {"pos": (x, y), "brush": c, "size": 12}
            for x, y, c in zip(xs, ys, colors)
        ]
        self.map_scatter.setData(spots)


def _dspin(value: float, lo: float, hi: float) -> QtWidgets.QDoubleSpinBox:
    s = QtWidgets.QDoubleSpinBox()
    s.setDecimals(4)
    s.setRange(lo, hi)
    s.setValue(value)
    return s
