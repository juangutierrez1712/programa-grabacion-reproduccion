"""Widgets personalizados: medidor de nivel y forma de onda resumida."""
from __future__ import annotations

from typing import Optional

import numpy as np
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget


class LevelMeter(QWidget):
    """Medidor estéreo horizontal en dBFS (-60 .. 0)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.levels = [-120.0, -120.0]
        self.peaks = [-120.0, -120.0]
        self.threshold_db: Optional[float] = None
        self.setMinimumHeight(34)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_levels(self, l_db: float, r_db: float) -> None:
        for i, v in enumerate((l_db, r_db)):
            self.levels[i] = v if v > self.levels[i] else self.levels[i] - 1.5
            self.peaks[i] = max(v, self.peaks[i] - 0.4)
        self.update()

    def reset(self) -> None:
        self.levels = [-120.0, -120.0]
        self.peaks = [-120.0, -120.0]
        self.update()

    def _x(self, db: float, w: float) -> float:
        return max(0.0, min(1.0, (db + 60.0) / 60.0)) * w

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        bar_h = (h - 6) / 2
        grad = QLinearGradient(0, 0, w, 0)
        grad.setColorAt(0.0, QColor("#1fd17a"))
        grad.setColorAt(0.75, QColor("#e5e04a"))
        grad.setColorAt(1.0, QColor("#ff3b4e"))
        for i in range(2):
            y = 2 + i * (bar_h + 2)
            p.fillRect(QRectF(0, y, w, bar_h), QColor("#1b1f27"))
            p.fillRect(QRectF(0, y, self._x(self.levels[i], w), bar_h), grad)
            px = self._x(self.peaks[i], w)
            p.fillRect(QRectF(px - 1, y, 2, bar_h), QColor("#ffffff"))
        if self.threshold_db is not None:
            tx = self._x(self.threshold_db, w)
            p.setPen(QPen(QColor("#8ab4ff"), 1, Qt.DashLine))
            p.drawLine(int(tx), 0, int(tx), h)


class WaveformOverview(QWidget):
    """Forma de onda completa con cabezal, CUE y HOT CUEs. Clic para saltar."""
    seek_requested = Signal(float)   # fracción 0..1

    HOTCUE_COLORS = ["#ff3b4e", "#ff8a3d", "#ffd23d", "#3dff8a", "#2fb8ff", "#5b6cff", "#c06bff", "#ff5bd0"]

    def __init__(self, accent: str, parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.peaks = np.zeros(0, dtype=np.float32)
        self.progress = 0.0
        self.cue = None
        self.hotcues: list = []
        self.setMinimumHeight(64)
        self.setCursor(Qt.PointingHandCursor)

    def set_peaks(self, peaks: np.ndarray) -> None:
        self.peaks = peaks
        self.update()

    def set_markers(self, progress: float, cue, hotcues) -> None:
        self.progress, self.cue, self.hotcues = progress, cue, hotcues
        self.update()

    def mousePressEvent(self, ev):
        if self.peaks.size and ev.button() == Qt.LeftButton:
            self.seek_requested.emit(max(0.0, min(1.0, ev.position().x() / max(1, self.width()))))

    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#101318"))
        mid = h / 2
        if self.peaks.size:
            n = self.peaks.size
            played = int(self.progress * w)
            dim = QColor(self.accent)
            dim.setAlpha(110)
            for x in range(w):
                v = float(self.peaks[min(n - 1, int(x * n / w))])
                hh = v * (h / 2 - 2)
                p.setPen(dim if x < played else self.accent)
                p.drawLine(x, int(mid - hh), x, int(mid + hh))
            if self.cue is not None:
                p.setPen(QPen(QColor("#ffffff"), 1, Qt.DotLine))
                cx = int(self.cue * w)
                p.drawLine(cx, 0, cx, h)
            for i, hc in enumerate(self.hotcues):
                if hc is not None:
                    x = int(hc * w)
                    p.fillRect(x - 1, 0, 3, 10, QColor(self.HOTCUE_COLORS[i % 8]))
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.drawLine(played, 0, played, h)
        else:
            p.setPen(QColor("#4a5160"))
            p.drawText(self.rect(), Qt.AlignCenter, "Sin pista cargada")
