"""Íconos dibujados por el programa (en vez de emojis).

Los emojis de Windows se ven como cuadritos azules pequeños dentro del botón. Estos
íconos son trazos claros y gruesos que contrastan con el fondo oscuro, y cambian de
color cuando el botón está activado (verde) o deshabilitado (gris).
"""
from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

NORMAL = "#f2f4f8"
ACTIVE = "#3dff8a"
DISABLED = "#5b6372"
SIZE = 64   # se dibuja grande y Qt lo reduce: queda nítido en pantallas con escala 125-150 %


def _triangle(p: QPainter, x: float, y: float, w: float, h: float, right: bool = True) -> None:
    pts = [QPointF(x, y), QPointF(x + w, y + h / 2), QPointF(x, y + h)] if right else \
          [QPointF(x + w, y), QPointF(x, y + h / 2), QPointF(x + w, y + h)]
    p.drawPolygon(QPolygonF(pts))


def _loop_arrow(p: QPainter, color: QColor, r: float = 21) -> None:
    """Flecha circular (símbolo de bucle)."""
    c = SIZE / 2
    pen = QPen(color, 6.5, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(c - r, c - r, 2 * r, 2 * r), 40 * 16, 290 * 16)
    # punta de flecha al final del arco (ángulo 40°)
    a = math.radians(40)
    tip = QPointF(c + r * math.cos(a), c - r * math.sin(a))
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPolygon(QPolygonF([QPointF(tip.x() - 12, tip.y() - 6), QPointF(tip.x() + 8, tip.y() - 10),
                             QPointF(tip.x() + 2, tip.y() + 10)]))


def _draw(name: str, color: QColor, p: QPainter) -> None:
    s = SIZE
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    if name == "play":
        _triangle(p, 20, 12, 30, 40)
    elif name == "pause":
        p.drawRoundedRect(QRectF(16, 12, 11, 40), 2, 2)
        p.drawRoundedRect(QRectF(37, 12, 11, 40), 2, 2)
    elif name == "playpause":
        _triangle(p, 6, 14, 26, 36)
        p.drawRoundedRect(QRectF(38, 14, 7, 36), 2, 2)
        p.drawRoundedRect(QRectF(50, 14, 7, 36), 2, 2)
    elif name == "prev":
        p.drawRoundedRect(QRectF(8, 14, 7, 36), 2, 2)
        _triangle(p, 15, 14, 22, 36, right=False)
        _triangle(p, 35, 14, 22, 36, right=False)
    elif name == "next":
        _triangle(p, 7, 14, 22, 36)
        _triangle(p, 27, 14, 22, 36)
        p.drawRoundedRect(QRectF(49, 14, 7, 36), 2, 2)
    elif name in ("loop_song", "loop_list", "loop_system"):
        _loop_arrow(p, color)
        p.setPen(color)
        f = QFont("Segoe UI")
        f.setBold(True)
        if name == "loop_song":
            f.setPixelSize(24)
            p.setFont(f)
            p.drawText(QRectF(0, 0, s, s), Qt.AlignCenter, "1")
        elif name == "loop_list":
            for i in range(3):     # tres renglones = una lista
                p.fillRect(QRectF(23, 23 + i * 7, 18, 3.5), color)
        else:                      # sistema: varias listas
            for dx, dy in ((-5, -5), (5, 5)):
                p.setPen(QPen(color, 3.2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(QRectF(23 + dx, 23 + dy, 14, 14), 2, 2)
    elif name == "edit":
        path = QPainterPath()
        path.moveTo(14, 50)
        path.lineTo(18, 38)
        path.lineTo(42, 14)
        path.lineTo(50, 22)
        path.lineTo(26, 46)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "duplicate":
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(color, 5))
        p.drawRoundedRect(QRectF(12, 20, 26, 30), 3, 3)
        p.drawRoundedRect(QRectF(26, 10, 26, 30), 3, 3)
    elif name == "trash":
        p.drawRoundedRect(QRectF(12, 13, 40, 6), 2, 2)
        p.drawRoundedRect(QRectF(25, 7, 14, 6), 2, 2)
        p.drawRoundedRect(QRectF(16, 22, 32, 34), 3, 3)
    elif name == "up":
        p.drawPolygon(QPolygonF([QPointF(32, 12), QPointF(54, 46), QPointF(10, 46)]))
    elif name == "down":
        p.drawPolygon(QPolygonF([QPointF(10, 18), QPointF(54, 18), QPointF(32, 52)]))
    elif name == "plus":
        p.drawRoundedRect(QRectF(28, 10, 8, 44), 2, 2)
        p.drawRoundedRect(QRectF(10, 28, 44, 8), 2, 2)
    elif name == "save":
        p.drawRoundedRect(QRectF(10, 10, 44, 44), 5, 5)
        p.setBrush(QColor("#1a1e26"))
        p.drawRect(QRectF(19, 10, 22, 14))
        p.drawRoundedRect(QRectF(17, 33, 30, 21), 2, 2)
    elif name in ("back", "forward", "parent"):
        # flecha gruesa: cuerpo + punta
        pen = QPen(color, 7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        if name == "back":
            path.moveTo(50, 32); path.lineTo(16, 32)
            path.moveTo(30, 16); path.lineTo(14, 32); path.lineTo(30, 48)
        elif name == "forward":
            path.moveTo(14, 32); path.lineTo(48, 32)
            path.moveTo(34, 16); path.lineTo(50, 32); path.lineTo(34, 48)
        else:   # carpeta superior
            path.moveTo(32, 52); path.lineTo(32, 16)
            path.moveTo(16, 30); path.lineTo(32, 14); path.lineTo(48, 30)
        p.drawPath(path)
    elif name == "newfolder":
        path = QPainterPath()
        path.moveTo(6, 18); path.lineTo(22, 18); path.lineTo(27, 24); path.lineTo(48, 24)
        path.lineTo(48, 52); path.lineTo(6, 52); path.closeSubpath()
        p.drawPath(path)
        p.setBrush(QColor("#1a1e26"))
        p.drawRoundedRect(QRectF(24, 33, 18, 5), 1, 1)
        p.drawRoundedRect(QRectF(30.5, 27, 5, 17), 1, 1)
    elif name == "listmode":
        for i in range(4):
            p.drawRoundedRect(QRectF(10, 12 + i * 11, 8, 7), 1, 1)
            p.drawRoundedRect(QRectF(22, 13 + i * 11, 32, 5), 1, 1)
    elif name == "detailmode":
        for i in range(4):
            p.drawRoundedRect(QRectF(10, 12 + i * 11, 20, 5), 1, 1)
            p.drawRoundedRect(QRectF(34, 12 + i * 11, 9, 5), 1, 1)
            p.drawRoundedRect(QRectF(46, 12 + i * 11, 9, 5), 1, 1)
    elif name == "folder":
        path = QPainterPath()
        path.moveTo(8, 18)
        path.lineTo(26, 18)
        path.lineTo(31, 24)
        path.lineTo(56, 24)
        path.lineTo(56, 52)
        path.lineTo(8, 52)
        path.closeSubpath()
        p.drawPath(path)


def _pixmap(name: str, color: str) -> QPixmap:
    pm = QPixmap(SIZE, SIZE)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    _draw(name, QColor(color), p)
    p.end()
    return pm


@lru_cache(maxsize=64)
def icon(name: str) -> QIcon:
    ic = QIcon()
    ic.addPixmap(_pixmap(name, NORMAL), QIcon.Normal, QIcon.Off)
    ic.addPixmap(_pixmap(name, ACTIVE), QIcon.Normal, QIcon.On)
    ic.addPixmap(_pixmap(name, ACTIVE), QIcon.Active, QIcon.On)
    ic.addPixmap(_pixmap(name, NORMAL), QIcon.Active, QIcon.Off)
    ic.addPixmap(_pixmap(name, DISABLED), QIcon.Disabled, QIcon.Off)
    return ic
