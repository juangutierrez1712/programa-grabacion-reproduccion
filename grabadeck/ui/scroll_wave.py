"""Waveform con zoom desplazable (estilo Serato), con *audio scrubbing*.

* El cabezal (playhead) queda fijo en el centro y la onda se desplaza.
* Arrastrar con el ratón o el trackpad (clic + arrastre) mueve la pista y se
  OYE mientras se arrastra; al soltar sigue sonando si estaba sonando.
* Rueda / desplazamiento con dos dedos: ajuste fino audible (para colocar HOT CUEs exactos).
  Con Shift el paso es mayor. Ctrl + rueda (o los botones +/-) cambia el zoom.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..player.deck import Deck
from .widgets import WaveformOverview

BG = np.array([16, 19, 24], np.uint8)


def fmt_precise(seconds: float) -> str:
    seconds = max(0.0, seconds)
    m, s = divmod(seconds, 60)
    return f"{int(m)}:{s:06.3f}"


class ScrollingWaveform(QWidget):
    ZOOMS = [2, 4, 6, 8, 12, 16, 24, 32]

    def __init__(self, deck: Deck, accent: str, parent=None):
        super().__init__(parent)
        self.deck = deck
        self.accent = QColor(accent)
        self.amp = np.zeros(0, np.float32)
        self.rgb = np.zeros((0, 3), np.uint8)
        self.bps = 150
        self.zoom_i = 3
        self._drag_x = None
        self._drag_t0 = 0.0
        self.setMinimumHeight(46)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip("Arrastra para recorrer la pista escuchándola (scrubbing)\n"
                        "Rueda o 2 dedos: ajuste fino · Shift: más rápido · Ctrl + rueda: zoom")

    @property
    def window_s(self) -> float:
        return float(self.ZOOMS[self.zoom_i])

    def set_data(self, amp: np.ndarray, rgb: np.ndarray, bins_per_s: int) -> None:
        self.amp, self.rgb, self.bps = amp, rgb, bins_per_s
        self.update()

    def clear(self) -> None:
        self.set_data(np.zeros(0, np.float32), np.zeros((0, 3), np.uint8), self.bps)

    def zoom(self, step: int) -> None:
        self.zoom_i = int(np.clip(self.zoom_i + step, 0, len(self.ZOOMS) - 1))
        self.update()

    # ------------------------------------------------------------------ dibujo
    def _center_time(self) -> float:
        d = self.deck
        return (d.scrub_target / d.sr) if d.scrubbing else d.position_s

    def _render_image(self, w: int, h: int, t_center: float) -> QImage:
        img = np.empty((h, w, 4), np.uint8)
        img[..., :3] = BG
        img[..., 3] = 255
        n = self.amp.size
        if n:
            spp = self.window_s / w                       # segundos por píxel
            t = t_center + (np.arange(w + 1) - w / 2) * spp
            b = np.clip((t * self.bps).astype(np.int64), 0, n)
            inside = (t[:-1] >= 0) & (b[:-1] < n)
            lo, hi = b[:-1], np.maximum(b[1:], b[:-1] + 1)
            amp = np.zeros(w, np.float32)
            col = np.zeros((w, 3), np.uint8)
            idx = np.nonzero(inside)[0]
            if idx.size:
                lo_i, hi_i = lo[idx], np.minimum(hi[idx], n)
                if (hi_i - lo_i).max() <= 1:
                    amp[idx] = self.amp[lo_i]
                else:  # varios bloques por píxel: tomar el máximo
                    starts = np.minimum(lo_i, n - 1)
                    m = np.maximum.reduceat(self.amp, starts) if starts.size else amp
                    amp[idx] = np.where(hi_i - lo_i > 1, m[: idx.size], self.amp[starts])
                col[idx] = self.rgb[np.minimum(lo_i, n - 1)]
            mid = (h - 1) / 2
            hh = amp * (h / 2 - 3)
            yy = np.abs(np.arange(h) - mid)[:, None]
            mask = yy <= hh[None, :]
            # más claro en el centro de la onda, más oscuro hacia los bordes (efecto "relieve")
            shade = (1.0 - 0.45 * (yy / (h / 2)))[..., None]
            colored = (col[None, :, :].astype(np.float32) * shade).astype(np.uint8)
            img[..., :3] = np.where(mask[..., None], colored, BG)
            # lo ya reproducido, un poco más tenue
            past = int(w / 2)
            img[:, :past, :3] = (img[:, :past, :3].astype(np.uint16) * 3 // 4).astype(np.uint8)
        qimg = QImage(img.data, w, h, w * 4, QImage.Format_RGBA8888)
        return qimg.copy()

    def paintEvent(self, _):
        w, h = self.width(), self.height()
        p = QPainter(self)
        d = self.deck
        if not d.loaded or self.amp.size == 0:
            p.fillRect(self.rect(), QColor(16, 19, 24))
            p.setPen(QColor("#4a5160"))
            p.drawText(self.rect(), Qt.AlignCenter, "Deck " + "AB"[d.index] + ": sin pista")
            return
        tc = self._center_time()
        p.drawImage(0, 0, self._render_image(w, h, tc))
        x_of = lambda t: w / 2 + (t - tc) * w / self.window_s
        # marcas de segundos
        p.setPen(QPen(QColor(255, 255, 255, 28), 1))
        first = int(tc - self.window_s / 2)
        for sec in range(max(0, first), int(tc + self.window_s / 2) + 1):
            x = x_of(sec)
            p.drawLine(int(x), h - 6, int(x), h)
        # CUE
        cue_t = d.cue_point / d.sr
        xc = x_of(cue_t)
        if 0 <= xc <= w:
            p.setPen(QPen(QColor("#ffffff"), 1, Qt.DashLine))
            p.drawLine(int(xc), 0, int(xc), h)
            p.setBrush(QColor("#ffffff"))
            p.drawPolygon(QPolygonF([QPointF(xc - 6, 0), QPointF(xc + 6, 0), QPointF(xc, 8)]))
        # HOT CUEs
        f = QFont(self.font())
        f.setPointSize(8)
        f.setBold(True)
        p.setFont(f)
        for i, hc in enumerate(d.hotcues):
            if hc is None:
                continue
            x = x_of(hc)
            if -20 <= x <= w + 20:
                c = QColor(WaveformOverview.HOTCUE_COLORS[i % len(WaveformOverview.HOTCUE_COLORS)])
                tag_w = 16 if i < 9 else 22          # etiquetas de dos dígitos (10-16)
                p.setPen(QPen(c, 2))
                p.drawLine(int(x), 0, int(x), h)
                p.fillRect(QRectF(x, 0, tag_w, 14), c)
                p.setPen(QColor("#0b0d10"))
                p.drawText(QRectF(x, 0, tag_w, 14), Qt.AlignCenter, str(i + 1))
        # playhead
        p.setPen(QPen(QColor("#ffffff"), 2))
        p.drawLine(int(w / 2), 0, int(w / 2), h)
        # textos
        p.setPen(QColor(255, 255, 255, 210))
        f.setPointSize(9)
        p.setFont(f)
        p.drawText(QRectF(w / 2 + 6, h - 18, 140, 16), Qt.AlignLeft, fmt_precise(tc))
        p.setPen(self.accent)
        p.drawText(QRectF(6, 2, 30, 16), Qt.AlignLeft, "AB"[d.index])
        p.setPen(QColor(255, 255, 255, 120))
        state = "SCRUB" if d.scrubbing else ""
        p.drawText(QRectF(w - 160, 2, 154, 16), Qt.AlignRight, f"{state}  zoom {self.window_s:g} s")

    # ------------------------------------------------------------------ ratón / trackpad
    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton and self.deck.loaded:
            self.deck.scrub_begin("mouse")
            self._drag_x = ev.position().x()
            self._drag_t0 = self.deck.scrub_target / self.deck.sr
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, ev):
        if self._drag_x is not None:
            dx = ev.position().x() - self._drag_x
            # arrastrar a la izquierda = avanzar (la onda "se lleva" con la mano)
            self.deck.scrub_to(self._drag_t0 - dx * self.window_s / max(1, self.width()))
            self.update()

    def mouseReleaseEvent(self, ev):
        if self._drag_x is not None:
            self._drag_x = None
            self.deck.scrub_end()
            self.setCursor(Qt.OpenHandCursor)

    def wheelEvent(self, ev):
        if not self.deck.loaded:
            return
        delta = ev.angleDelta()
        if ev.modifiers() & Qt.ControlModifier:
            self.zoom(-1 if delta.y() > 0 else 1)
            return
        # trackpad: desplazamiento horizontal o vertical con dos dedos
        steps = (delta.x() if abs(delta.x()) > abs(delta.y()) else -delta.y()) / 120.0
        if steps == 0:
            return
        k = 0.25 if ev.modifiers() & Qt.ShiftModifier else 0.02
        d = self.deck
        if not d.scrubbing:
            d.scrub_begin("wheel")
        d.scrub_by(steps * k * self.window_s / 8)
        ev.accept()
