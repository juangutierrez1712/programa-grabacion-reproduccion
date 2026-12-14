"""Widgets personalizados: medidor de nivel y forma de onda resumida."""
from __future__ import annotations

from typing import Optional

import numpy as np
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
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

    HOTCUE_COLORS = ["#ff3b4e", "#ff8a3d", "#ffd23d", "#3dff8a", "#2fb8ff", "#5b6cff", "#c06bff", "#ff5bd0",
                     # 9-16: tonos distintos para no confundirlos con 1-8
                     "#ff9aa5", "#ffc49a", "#fff09a", "#a8ffcb", "#9adcff", "#a9b2ff", "#dcb0ff", "#ffaee6"]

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
                    p.fillRect(x - 1, 0, 3, 10, QColor(self.HOTCUE_COLORS[i % len(self.HOTCUE_COLORS)]))
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.drawLine(played, 0, played, h)
        else:
            p.setPen(QColor("#4a5160"))
            p.drawText(self.rect(), Qt.AlignCenter, "Sin pista cargada")


class ScaledLevelMeter(QWidget):
    """Medidor estéreo con escala en dBFS (como el de Audacity).

    Barra L arriba, escala en el centro, barra R abajo. Marca de pico retenido
    (se mantiene 1,5 s), línea del umbral de silencio y zona roja desde -3 dBFS.
    """
    MIN_DB = -60.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.levels = [-120.0, -120.0]
        self.holds = [-120.0, -120.0]
        self._hold_age = [0, 0]
        self.threshold_db: Optional[float] = None
        self.setMinimumHeight(62)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_levels(self, l_db: float, r_db: float) -> None:
        for i, v in enumerate((l_db, r_db)):
            self.levels[i] = v if v > self.levels[i] else max(v, self.levels[i] - 1.5)
            if v >= self.holds[i]:
                self.holds[i], self._hold_age[i] = v, 0
            else:
                self._hold_age[i] += 1
                if self._hold_age[i] > 30:          # ~1,5 s a 20 actualizaciones/s
                    self.holds[i] = max(v, self.holds[i] - 0.8)
        self.update()

    def reset(self) -> None:
        self.levels = [-120.0, -120.0]
        self.holds = [-120.0, -120.0]
        self.update()

    def _x(self, db: float, x0: float, w: float) -> float:
        return x0 + max(0.0, min(1.0, (db - self.MIN_DB) / -self.MIN_DB)) * w

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        x0, w = 22.0, W - 30.0
        bar_h = (H - 22) / 2
        ys = [2.0, H - 2 - bar_h]
        grad = QLinearGradient(x0, 0, x0 + w, 0)
        grad.setColorAt(0.0, QColor("#1fd17a"))
        grad.setColorAt(0.80, QColor("#1fd17a"))     # hasta -12 dB: verde
        grad.setColorAt(0.90, QColor("#e5e04a"))     # -6 dB: amarillo
        grad.setColorAt(0.95, QColor("#ff8a3d"))
        grad.setColorAt(1.0, QColor("#ff3b4e"))      # 0 dB: rojo
        f = QFont(self.font())
        f.setPointSize(8)
        p.setFont(f)
        for i, y in enumerate(ys):
            p.fillRect(QRectF(x0, y, w, bar_h), QColor("#1b1f27"))
            p.fillRect(QRectF(x0, y, self._x(self.levels[i], x0, w) - x0, bar_h), grad)
            hx = self._x(self.holds[i], x0, w)
            p.fillRect(QRectF(hx - 1.5, y, 3, bar_h), QColor("#ff3b4e") if self.holds[i] >= -0.1 else QColor("#ffffff"))
            p.setPen(QColor("#9aa3b5"))
            p.drawText(QRectF(0, y, 18, bar_h), Qt.AlignCenter, "LR"[i])
        # escala
        mid_y = ys[0] + bar_h + 2
        for db in range(-60, 1, 6):
            x = self._x(db, x0, w)
            p.setPen(QColor("#6b7385"))
            p.drawLine(int(x), int(mid_y), int(x), int(mid_y + 3))
            p.setPen(QColor("#c8cedb") if db > -60 else QColor("#6b7385"))
            p.drawText(QRectF(x - 16, mid_y + 2, 32, 14), Qt.AlignCenter, str(db))
        if self.threshold_db is not None:
            tx = self._x(self.threshold_db, x0, w)
            p.setPen(QPen(QColor("#8ab4ff"), 1, Qt.DashLine))
            p.drawLine(int(tx), 0, int(tx), H)
