"""Genera el logo de GrabaDeck: grabadeck/assets/icon.png, icon.ico y logo.png.

Idea: un disco de vinilo visto de frente; el anillo exterior va mitad azul
(deck A) y mitad naranja (deck B), y el centro es el punto rojo de REC.

Uso:  pip install cairocffi pillow   y   python tools/make_icon.py
"""
import math
from pathlib import Path

import cairocffi as cairo
from PIL import Image

OUT = Path(__file__).resolve().parent.parent / "grabadeck" / "assets"
A, B, RED = (0x2F / 255, 0xB8 / 255, 1.0), (1.0, 0x8A / 255, 0x3D / 255), (1.0, 0x3B / 255, 0x4E / 255)


def rounded_rect(ctx, x, y, w, h, r):
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()


def draw(size: int) -> cairo.ImageSurface:
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    c = cairo.Context(s)
    c.scale(size / 512, size / 512)
    small = size <= 32

    # fondo: cuadrado redondeado oscuro con degradado
    rounded_rect(c, 8, 8, 496, 496, 112)
    g = cairo.LinearGradient(0, 0, 0, 512)
    g.add_color_stop_rgb(0, 0.13, 0.15, 0.20)
    g.add_color_stop_rgb(1, 0.05, 0.06, 0.08)
    c.set_source(g)
    c.fill()

    cx = cy = 256
    # anillo exterior: deck A (izquierda) y deck B (derecha)
    ring_w = 30 if not small else 44
    r_ring = 196
    c.set_line_width(ring_w)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    gap = 0.20
    c.set_source_rgb(*A)
    c.arc(cx, cy, r_ring, math.pi / 2 + gap, 3 * math.pi / 2 - gap)
    c.stroke()
    c.set_source_rgb(*B)
    c.arc(cx, cy, r_ring, -math.pi / 2 + gap, math.pi / 2 - gap)
    c.stroke()

    # disco de vinilo
    disc_r = 160
    rg = cairo.RadialGradient(cx - 40, cy - 50, 10, cx, cy, disc_r)
    rg.add_color_stop_rgb(0, 0.20, 0.21, 0.25)
    rg.add_color_stop_rgb(1, 0.07, 0.07, 0.09)
    c.arc(cx, cy, disc_r, 0, 2 * math.pi)
    c.set_source(rg)
    c.fill()
    if not small:  # surcos
        c.set_line_width(2.2)
        for r in range(78, 156, 11):
            c.set_source_rgba(1, 1, 1, 0.07)
            c.arc(cx, cy, r, 0, 2 * math.pi)
            c.stroke()
        # brillo
        c.set_line_width(10)
        c.set_source_rgba(1, 1, 1, 0.10)
        c.arc(cx, cy, 128, math.radians(200), math.radians(245))
        c.stroke()
        c.arc(cx, cy, 128, math.radians(20), math.radians(65))
        c.stroke()

    # punto REC (etiqueta central)
    lab_r = 66 if not small else 86
    rg = cairo.RadialGradient(cx - 18, cy - 22, 4, cx, cy, lab_r)
    rg.add_color_stop_rgb(0, 1.0, 0.45, 0.52)
    rg.add_color_stop_rgb(1, *RED)
    c.arc(cx, cy, lab_r, 0, 2 * math.pi)
    c.set_source(rg)
    c.fill()
    # eje
    c.arc(cx, cy, 11 if not small else 16, 0, 2 * math.pi)
    c.set_source_rgb(0.95, 0.95, 0.97)
    c.fill()
    return s


def to_pil(surface: cairo.ImageSurface) -> Image.Image:
    w, h = surface.get_width(), surface.get_height()
    img = Image.frombuffer("RGBA", (w, h), bytes(surface.get_data()), "raw", "BGRA", 0, 1)
    # cairo usa alfa premultiplicado: deshacerlo
    px = img.load()
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if 0 < a < 255:
                px[x, y] = (min(255, r * 255 // a), min(255, g * 255 // a), min(255, b * 255 // a), a)
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = {n: to_pil(draw(n)) for n in sizes}
    images[256].save(OUT / "icon.png")
    for n in (16, 24, 32, 48, 64, 128):          # PNG por tamaño: Qt los usa para la barra de tareas
        images[n].save(OUT / f"icon_{n}.png")
    to_pil(draw(512)).save(OUT / "logo.png")
    images[256].save(OUT / "icon.ico", sizes=[(n, n) for n in sizes],
                     append_images=[images[n] for n in sizes if n != 256])
    print("Iconos escritos en", OUT)


if __name__ == "__main__":
    main()
