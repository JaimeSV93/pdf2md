"""Genera PDFs de prueba (digital, con imagen y pie de foto, tabla, dos columnas y una
página escaneada) usando reportlab. Solo se usa para los tests."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

LOREM = ("Este es un párrafo de ejemplo que sirve para comprobar que las líneas se unen "
         "correctamente en un único párrafo de Markdown. Contiene acentos como canción, "
         "pingüino y añoranza para verificar la codificación del texto extraído.")


def _wrap(c, text, x, y, width, font="Helvetica", size=11, leading=14):
    c.setFont(font, size)
    words, line = text.split(), ""
    for w in words:
        test = (line + " " + w).strip()
        if c.stringWidth(test, font, size) > width:
            c.drawString(x, y, line)
            y -= leading
            line = w
        else:
            line = test
    if line:
        c.drawString(x, y, line)
        y -= leading
    return y


def _header_footer(c, n):
    w, h = A4
    c.setFont("Helvetica", 8)
    c.drawString(50, h - 30, "Informe anual de pruebas")
    c.drawRightString(w - 50, 25, f"Página {n}")


def _chart_image() -> Image.Image:
    img = Image.new("RGB", (400, 250), "white")
    d = ImageDraw.Draw(img)
    for i, hgt in enumerate([80, 150, 120, 200]):
        d.rectangle([40 + i * 90, 230 - hgt, 100 + i * 90, 230], fill=(40 + i * 50, 90, 200))
    return img


def _scan_image(text_lines: list[str]) -> Image.Image:
    img = Image.new("L", (1700, 2200), 255)
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 44)
        big = ImageFont.truetype("DejaVuSans-Bold.ttf", 72)
    except OSError:
        font = big = ImageFont.load_default()
    d.text((150, 150), text_lines[0], font=big, fill=0)
    y = 330
    for t in text_lines[1:]:
        d.text((150, y), t, font=font, fill=0)
        y += 62
    return img.rotate(0.4, fillcolor=255)


def make_sample(path: Path) -> Path:
    w, h = A4
    c = canvas.Canvas(str(path), pagesize=A4)

    # Página 1: títulos, párrafos, lista
    _header_footer(c, 1)
    c.setFont("Helvetica-Bold", 22)
    c.drawString(50, h - 80, "Documento de prueba")
    c.setFont("Helvetica-Bold", 15)
    c.drawString(50, h - 120, "1. Introducción")
    y = _wrap(c, LOREM, 50, h - 145, w - 100)
    y = _wrap(c, "Segundo párrafo, separado del primero por un espacio en blanco mayor.", 50, y - 10, w - 100)
    y -= 10
    for item in ["Primer elemento de la lista", "Segundo elemento de la lista"]:
        c.setFont("Helvetica", 11)
        c.drawString(60, y, "•  " + item)
        y -= 16
    c.showPage()

    # Página 2: imagen con pie de foto y tabla
    _header_footer(c, 2)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(50, h - 80, "2. Resultados")
    buf = io.BytesIO()
    _chart_image().save(buf, format="PNG")
    c.drawImage(ImageReader(io.BytesIO(buf.getvalue())), 100, h - 380, width=320, height=200)
    c.setFont("Helvetica-Oblique", 9)
    c.drawString(100, h - 395, "Figura 1: Ventas por trimestre en 2026.")
    data = [["Trimestre", "Ventas", "Gastos"], ["T1", "100", "80"], ["T2", "150", "90"]]
    x0, ytop, cw, rh = 100, h - 440, 110, 20
    c.setFont("Helvetica", 10)
    for r, row in enumerate(data):
        for col, val in enumerate(row):
            c.drawString(x0 + col * cw + 5, ytop - r * rh - 14, val)
    c.setStrokeColor(colors.black)
    for r in range(len(data) + 1):
        c.line(x0, ytop - r * rh, x0 + cw * 3, ytop - r * rh)
    for col in range(4):
        c.line(x0 + col * cw, ytop, x0 + col * cw, ytop - rh * len(data))
    c.showPage()

    # Página 3: dos columnas
    _header_footer(c, 3)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(50, h - 80, "3. Dos columnas")
    colw = (w - 100 - 30) / 2
    _wrap(c, "COLUMNA IZQUIERDA. " + LOREM, 50, h - 110, colw)
    _wrap(c, "COLUMNA DERECHA. " + LOREM, 50 + colw + 30, h - 110, colw)
    c.showPage()

    # Página 4: escaneada (solo imagen)
    scan = _scan_image([
        "Capítulo escaneado",
        "Este texto proviene de una página escaneada",
        "y debe reconocerse mediante OCR de forma local.",
        "La calidad depende de la resolución del escaneo.",
    ])
    buf = io.BytesIO()
    scan.save(buf, format="PNG")
    c.drawImage(ImageReader(io.BytesIO(buf.getvalue())), 0, 0, width=w, height=h)
    c.showPage()
    c.save()
    return path


if __name__ == "__main__":
    import sys
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "muestra.pdf")
    print(make_sample(out))
