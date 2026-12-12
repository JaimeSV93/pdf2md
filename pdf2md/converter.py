"""Conversión de PDF a Markdown.

Flujo:
1. Primera pasada, página a página: se extraen líneas de texto (o se hace OCR si la
   página es escaneada), tablas e imágenes. Las imágenes se guardan en disco.
2. Se calculan estadísticas del documento (tamaño de letra del cuerpo, cabeceras y pies
   de página repetidos).
3. Segunda pasada: se ordena cada página en orden de lectura (con soporte básico de
   dos columnas), se detectan títulos, listas, párrafos y pies de foto, y se escribe
   el Markdown.
"""

from __future__ import annotations

import hashlib
import io
import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pdfplumber
import pypdfium2 as pdfium

from .ocr import AUTO, OcrEngine, OcrNotAvailable

ProgressFn = Callable[[int, int, str], None]

IMAGE_DPI = 200
OCR_DPI = 300
MIN_IMAGE_PT = 36  # imágenes menores de ~1,3 cm se consideran iconos/adornos
SCANNED_MAX_CHARS = 25  # una página con menos caracteres reales se trata como escaneada

CAPTION_RE = re.compile(
    r"^\s*(fig(?:ura|ure)?|fig\.|imagen|image|img|foto(?:graf[ií]a)?|photo|"
    r"ilustraci[oó]n|illustration|gr[aá]fic[oa]|graph|chart|diagrama|diagram|esquema|"
    r"mapa|map|tabla|table|cuadro|l[aá]mina|abbildung|abb|bild|tableau|immagine|"
    r"tabella|рис|рисунок|таблица|图|圖|表|図)\s*\.?\s*"
    r"(\d+(?:[.\-]\d+)*|[IVXLC]+\b|[:.\-–])",
    re.IGNORECASE,
)
BULLET_RE = re.compile(r"^\s*([•●▪◦○■□➢►✓✔·\-–—*])\s+(.*)$")
NUMBERED_RE = re.compile(r"^\s*(\(?\d{1,3}[.)]|\(?[a-z][)])\s+(.*)$")
CJK_RE = re.compile(r"[　-鿿가-힯＀-￯]")
SENTENCE_END = (".", "!", "?", ":", "。", "！", "？", "…", '"', "”", "»")


@dataclass
class Line:
    text: str
    x0: float
    top: float
    x1: float
    bottom: float
    size: float
    bold: bool = False
    italic: bool = False
    ocr: bool = False
    used: bool = False
    region: int = 0          # zona de lectura (columna/bloque) a la que pertenece
    para: tuple | None = None  # párrafo según el OCR

    @property
    def height(self) -> float:
        return self.bottom - self.top


@dataclass
class Block:
    """Elemento atómico: tabla o imagen."""

    kind: str  # "table" | "image"
    x0: float
    top: float
    x1: float
    bottom: float
    md: str = ""
    image_path: str = ""
    caption: str = ""
    region: int = 0


@dataclass
class PageData:
    number: int
    width: float
    height: float
    lines: list[Line] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    items: list = field(default_factory=list)  # líneas y bloques en orden de lectura
    ocr: bool = False


@dataclass
class ConversionResult:
    markdown_path: Path
    output_dir: Path
    pages: int
    images: int
    ocr_pages: int
    warnings: list[str]


# ----------------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------------

def _is_bold(fontname: str) -> bool:
    f = fontname.lower()
    return any(k in f for k in ("bold", "black", "heavy", "semibold", "demi"))


def _is_italic(fontname: str) -> bool:
    f = fontname.lower()
    return "italic" in f or "oblique" in f


def _clean(text: str) -> str:
    # Glifos sin mapeo Unicode: al inicio de línea suelen ser viñetas.
    text = re.sub(r"^\s*\(cid:\d+\)", "•", text)
    text = re.sub(r"\(cid:\d+\)", "", text)
    text = text.replace("­", "").replace("ﬁ", "fi").replace("ﬂ", "fl")
    return re.sub(r"\s+", " ", text).strip()


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _inside(x: float, y: float, b) -> bool:
    return b[0] - 1 <= x <= b[2] + 1 and b[1] - 1 <= y <= b[3] + 1


def _md_escape_cell(text: str | None) -> str:
    if text is None:
        return ""
    return _clean(str(text)).replace("|", "\\|")


def _table_to_md(rows: list[list[str | None]]) -> str:
    rows = [r for r in rows if r and any(c not in (None, "") for c in r)]
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    norm = [[_md_escape_cell(c) for c in r] + [""] * (ncols - len(r)) for r in rows]
    header, body = norm[0], norm[1:]
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * ncols]
    out += ["| " + " | ".join(r) + " |" for r in body]
    return "\n".join(out)


def _join(prev: str, nxt: str) -> str:
    if not prev:
        return nxt
    if prev.endswith("-") and len(prev) > 1 and prev[-2].isalpha() and nxt[:1].islower():
        return prev[:-1] + nxt
    if CJK_RE.search(prev[-1:]) and CJK_RE.search(nxt[:1]):
        return prev + nxt
    return prev + " " + nxt


def _escape_line_start(text: str) -> str:
    if text.startswith(("#", ">", "|")):
        return "\\" + text
    return text


class _Box:
    __slots__ = ("x0", "top", "x1", "bottom", "payload")

    def __init__(self, x0, top, x1, bottom, payload):
        self.x0, self.top, self.x1, self.bottom, self.payload = x0, top, x1, bottom, payload


def _rows(boxes: list[_Box]) -> int:
    if any(isinstance(b.payload, Block) for b in boxes):
        return 99
    tops = sorted(b.top for b in boxes)
    n, last = 0, None
    for t in tops:
        if last is None or t - last > 2:
            n += 1
        last = t
    return n


def _gaps(intervals: list[tuple[float, float]], min_gap: float) -> list[tuple[float, float]]:
    intervals.sort()
    gaps = []
    end = intervals[0][1]
    for a, b in intervals[1:]:
        if a - end >= min_gap:
            gaps.append((end, a))
        end = max(end, b)
    return gaps


def _xy_cut(boxes: list[_Box], min_gutter: float, min_side: float, depth: int = 0,
            col: tuple = ()) -> list[tuple[tuple, list[_Box]]]:
    """Divide recursivamente la página en zonas en orden de lectura.

    Primero busca columnas (franjas verticales vacías); si no hay, corta en
    horizontal por los mayores huecos. Devuelve pares (columna, cajas).
    """
    if len(boxes) <= 1 or depth > 80:
        return [(col, boxes)] if boxes else []
    for g0, g1 in _gaps([(b.x0, b.x1) for b in boxes], min_gutter):
        cut = (g0 + g1) / 2
        left = [b for b in boxes if b.x1 <= cut]
        right = [b for b in boxes if b.x0 >= cut]
        lw = max(b.x1 for b in left) - min(b.x0 for b in left)
        rw = max(b.x1 for b in right) - min(b.x0 for b in right)
        if lw >= min_side and rw >= min_side and _rows(left) >= 2 and _rows(right) >= 2:
            return (_xy_cut(left, min_gutter, min_side, depth + 1, col + (0,))
                    + _xy_cut(right, min_gutter, min_side, depth + 1, col + (1,)))
    hgaps = _gaps([(b.top, b.bottom) for b in boxes], 0.1)
    if not hgaps:
        return [(col, boxes)]
    biggest = max(b - a for a, b in hgaps)
    cuts = [(a + b) / 2 for a, b in hgaps if (b - a) >= biggest * 0.85]
    bands: list[list[_Box]] = [[] for _ in range(len(cuts) + 1)]
    for b in boxes:
        idx = sum(1 for c in cuts if b.top >= c)
        bands[idx].append(b)
    if sum(1 for band in bands if band) <= 1:
        return [(col, boxes)]
    out: list[tuple[tuple, list[_Box]]] = []
    for band in bands:
        if band:
            out.extend(_xy_cut(band, min_gutter, min_side, depth + 1, col))
    return out


# ----------------------------------------------------------------------------
# Conversor
# ----------------------------------------------------------------------------

class PdfToMarkdown:
    def __init__(self, ocr_language: str = AUTO, extract_images: bool = True,
                 force_ocr: bool = False, progress: ProgressFn | None = None):
        self.ocr_language = ocr_language
        self.extract_images = extract_images
        self.force_ocr = force_ocr
        self.progress = progress or (lambda i, n, msg: None)
        self._ocr: OcrEngine | None = None
        self._ocr_error: str | None = None
        self.warnings: list[str] = []

    # -------------------------------------------------------------- OCR lazy
    def _get_ocr(self) -> OcrEngine | None:
        if self._ocr is None and self._ocr_error is None:
            try:
                self._ocr = OcrEngine(self.ocr_language)
            except OcrNotAvailable as exc:
                self._ocr_error = str(exc)
                self.warnings.append(self._ocr_error)
        return self._ocr

    # ----------------------------------------------------------------- main
    def convert(self, pdf_path: str | Path, output_dir: str | Path | None = None) -> ConversionResult:
        pdf_path = Path(pdf_path)
        if output_dir is None:
            output_dir = pdf_path.with_name(f"{pdf_path.stem} (Markdown)")
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        img_dir = output_dir / "imagenes"

        pages: list[PageData] = []
        saved_images: dict[str, str] = {}  # hash -> nombre de archivo
        try:
            plumber = pdfplumber.open(pdf_path)
        except Exception as exc:
            raise RuntimeError(f"No se pudo abrir el PDF (¿está dañado o protegido con contraseña?): {exc}") from exc
        pdfium_doc = pdfium.PdfDocument(str(pdf_path))
        try:
            total = len(plumber.pages)
            for i, page in enumerate(plumber.pages):
                self.progress(i, total, f"Leyendo página {i + 1} de {total}")
                pdata = self._read_page(page, pdfium_doc[i], i + 1, img_dir, saved_images)
                pages.append(pdata)
                page.flush_cache()
                if hasattr(page, "close"):
                    page.close()
        finally:
            plumber.close()
            pdfium_doc.close()

        self.progress(total, total, "Escribiendo el Markdown…")
        md = self._build_markdown(pages, pdf_path.name)
        md_path = output_dir / f"{pdf_path.stem}.md"
        md_path.write_text(md, encoding="utf-8")
        self.progress(total, total, "¡Terminado!")
        return ConversionResult(
            markdown_path=md_path,
            output_dir=output_dir,
            pages=total,
            images=len(saved_images),
            ocr_pages=sum(1 for p in pages if p.ocr),
            warnings=self.warnings,
        )

    # ------------------------------------------------------------ pass 1
    def _read_page(self, page, pdfium_page, number: int, img_dir: Path,
                   saved: dict[str, str]) -> PageData:
        pdata = PageData(number, float(page.width), float(page.height))
        x_off, y_off = float(page.bbox[0]), float(page.bbox[1])

        real_chars = [c for c in page.chars if c.get("text", "").strip()]
        page_area = pdata.width * pdata.height
        img_area = sum(
            _overlap(im["x0"] - x_off, im["x1"] - x_off, 0, pdata.width)
            * _overlap(im["top"] - y_off, im["bottom"] - y_off, 0, pdata.height)
            for im in page.images
        )
        scanned = self.force_ocr or (
            len(real_chars) < SCANNED_MAX_CHARS and (img_area > 0.3 * page_area or not real_chars)
        )

        if scanned:
            ocr = self._get_ocr()
            if ocr is not None:
                self.progress(number - 1, -1, f"Reconociendo texto (OCR) de la página {number}…")
                scale = OCR_DPI / 72
                image = pdfium_page.render(scale=scale).to_pil()
                for ol in ocr.read_page(image, scale):
                    text = _clean(ol.text)
                    if text:
                        pdata.lines.append(Line(text, ol.x0, ol.top, ol.x1, ol.bottom,
                                                size=ol.bottom - ol.top, ocr=True,
                                                region=ol.block, para=ol.para))
                pdata.items = list(pdata.lines)
                pdata.ocr = True
                return pdata
            # Sin OCR: seguimos con lo poco que haya (y avisamos una vez).

        # --- Tablas (solo tablas con líneas dibujadas, para evitar falsos positivos)
        table_bboxes = []
        try:
            tables = page.find_tables()
        except Exception:
            tables = []
        for t in tables:
            rows = t.extract()
            if len(rows) < 2 or max((len(r) for r in rows), default=0) < 2:
                continue
            md = _table_to_md(rows)
            if not md:
                continue
            x0, top, x1, bottom = t.bbox
            bbox = (x0 - x_off, top - y_off, x1 - x_off, bottom - y_off)
            table_bboxes.append(bbox)
            pdata.blocks.append(Block("table", *bbox, md=md))

        # --- Texto (se descarta el texto girado, p. ej. marcas laterales verticales)
        upright = [c for c in real_chars if c.get("upright", True)]
        if real_chars and len(upright) >= 0.5 * len(real_chars) and len(upright) < len(real_chars):
            page = page.filter(lambda o: o.get("object_type") != "char" or o.get("upright", True))
        words = page.extract_words(extra_attrs=["size", "fontname"], keep_blank_chars=False,
                                   x_tolerance=2, y_tolerance=3)
        words = [w for w in words if not any(
            _inside((w["x0"] + w["x1"]) / 2 - x_off, (w["top"] + w["bottom"]) / 2 - y_off, b)
            for b in table_bboxes)]
        for w in words:
            w["x0"] -= x_off; w["x1"] -= x_off
            w["top"] -= y_off; w["bottom"] -= y_off

        # --- Imágenes
        if self.extract_images and page.images:
            self._extract_images(page, pdfium_page, pdata, img_dir, saved, bool(real_chars))

        # --- Orden de lectura (columnas) mediante cortes X-Y
        boxes = [_Box(w["x0"], w["top"], w["x1"], w["bottom"], w) for w in words]
        boxes += [_Box(b.x0, b.top, b.x1, b.bottom, b) for b in pdata.blocks]
        sizes = sorted(w["size"] for w in words) or [10.0]
        median = sizes[len(sizes) // 2]
        leaves = _xy_cut(boxes, min_gutter=max(6.0, 0.7 * median),
                         min_side=max(40.0, 0.12 * pdata.width))
        region_ids: dict[tuple, int] = {}
        last_col = None
        for col, leaf in leaves:
            if col != last_col:
                region_ids[col] = len(region_ids) + 1  # nueva zona cada vez que cambia la columna
                last_col = col
            region = region_ids[col]
            leaf_words = [b.payload for b in leaf if isinstance(b.payload, dict)]
            leaf_blocks = [b.payload for b in leaf if isinstance(b.payload, Block)]
            lines = self._words_to_lines(leaf_words)
            for item in lines + leaf_blocks:
                item.region = region
            pdata.lines.extend(lines)
            pdata.items.extend(sorted(lines + leaf_blocks, key=lambda it: (it.top, it.x0)))
        return pdata

    @staticmethod
    def _words_to_lines(words: list[dict]) -> list[Line]:
        words = sorted(words, key=lambda w: (round(w["top"]), w["x0"]))
        rows: list[list[dict]] = []
        for w in words:
            placed = False
            for row in reversed(rows[-3:]):
                ref = row[0]
                tol = max(2.0, min(ref["size"], w["size"]) * 0.45)
                if abs(w["top"] - ref["top"]) <= tol or abs(w["bottom"] - ref["bottom"]) <= tol:
                    row.append(w)
                    placed = True
                    break
            if not placed:
                rows.append([w])
        lines: list[Line] = []
        for row in rows:
            row.sort(key=lambda w: w["x0"])
            segment: list[dict] = [row[0]]
            segments = [segment]
            for prev, w in zip(row, row[1:]):
                gap = w["x0"] - prev["x1"]
                if gap > max(1.6 * max(prev["size"], w["size"]), 14):
                    segment = [w]
                    segments.append(segment)
                else:
                    segment.append(w)
            for seg in segments:
                text = _clean(" ".join(w["text"] for w in seg))
                if not text:
                    continue
                sizes = [w["size"] for w in seg for _ in w["text"]]
                bold_chars = sum(len(w["text"]) for w in seg if _is_bold(w["fontname"]))
                italic_chars = sum(len(w["text"]) for w in seg if _is_italic(w["fontname"]))
                n = max(1, sum(len(w["text"]) for w in seg))
                lines.append(Line(
                    text=text,
                    x0=min(w["x0"] for w in seg),
                    top=min(w["top"] for w in seg),
                    x1=max(w["x1"] for w in seg),
                    bottom=max(w["bottom"] for w in seg),
                    size=round(statistics.median(sizes), 1),
                    bold=bold_chars / n > 0.6,
                    italic=italic_chars / n > 0.6,
                ))
        lines.sort(key=lambda ln: (ln.top, ln.x0))
        return lines

    def _extract_images(self, page, pdfium_page, pdata: PageData, img_dir: Path,
                        saved: dict[str, str], has_text: bool) -> None:
        x_off, y_off = float(page.bbox[0]), float(page.bbox[1])
        boxes = []
        for im in page.images:
            x0 = max(0.0, im["x0"] - x_off)
            x1 = min(pdata.width, im["x1"] - x_off)
            top = max(0.0, im["top"] - y_off)
            bottom = min(pdata.height, im["bottom"] - y_off)
            w, h = x1 - x0, bottom - top
            if w < MIN_IMAGE_PT or h < MIN_IMAGE_PT:
                continue
            if has_text and w * h > 0.9 * pdata.width * pdata.height:
                continue  # fondo de página
            # Fusionar imágenes casi idénticas en posición (p. ej. imagen + máscara)
            if any(abs(b[0] - x0) < 2 and abs(b[1] - top) < 2 and abs(b[2] - x1) < 2 and abs(b[3] - bottom) < 2
                   for b in boxes):
                continue
            boxes.append((x0, top, x1, bottom))
        if not boxes:
            return
        scale = IMAGE_DPI / 72
        rendered = pdfium_page.render(scale=scale).to_pil()
        img_dir.mkdir(parents=True, exist_ok=True)
        for idx, (x0, top, x1, bottom) in enumerate(boxes, start=1):
            crop = rendered.crop((int(x0 * scale), int(top * scale),
                                  int(x1 * scale), int(bottom * scale)))
            if crop.mode not in ("RGB", "L"):
                crop = crop.convert("RGB")
            photo = crop.getcolors(maxcolors=4096) is None
            buf = io.BytesIO()
            if photo:
                crop.save(buf, format="JPEG", quality=88)
                ext = "jpg"
            else:
                crop.save(buf, format="PNG", optimize=True)
                ext = "png"
            data = buf.getvalue()
            digest = hashlib.sha1(data).hexdigest()
            if digest in saved:
                name = saved[digest]
            else:
                name = f"pagina-{pdata.number:03d}-imagen-{idx:02d}.{ext}"
                (img_dir / name).write_bytes(data)
                saved[digest] = name
            pdata.blocks.append(Block("image", x0, top, x1, bottom, image_path=f"imagenes/{name}"))

    # ------------------------------------------------------------ pass 2
    def _build_markdown(self, pages: list[PageData], source_name: str) -> str:
        body_digital = self._body_size([ln for p in pages if not p.ocr for ln in p.lines])
        body_ocr = self._body_size([ln for p in pages if p.ocr for ln in p.lines])
        heading_levels = {
            False: self._heading_levels([ln for p in pages if not p.ocr for ln in p.lines], body_digital, 1.15),
            True: self._heading_levels([ln for p in pages if p.ocr for ln in p.lines], body_ocr, 1.35),
        }
        bodies = {False: body_digital, True: body_ocr}
        self._remove_headers_footers(pages)

        out: list[str] = [f"<!-- Convertido con pdf2md desde «{source_name}» ({len(pages)} páginas) -->", ""]
        paragraph: list[str] = []   # párrafo abierto (puede continuar en la página siguiente)
        last_line: Line | None = None
        pending_marker: list[str] = []  # marcador de página a escribir tras el párrafo abierto

        para_bold = [False]  # el párrafo abierto es una única línea en negrita

        def flush():
            nonlocal paragraph
            if paragraph:
                text = paragraph[0]
                if para_bold[0] and len(text) < 200 and not text.startswith(("#", "- ")) \
                        and not NUMBERED_RE.match(text):
                    text = f"**{text}**"
                out.append(text)
                out.append("")
                paragraph = []
            para_bold[0] = False
            if pending_marker:
                out.append(pending_marker.pop())
                out.append("")

        for p in pages:
            body = bodies[p.ocr] or 10.0
            levels = heading_levels[p.ocr]
            self._attach_captions(p, body)
            items = self._reading_order(p)

            # ¿Continúa el párrafo de la página anterior?
            first_text = next((it for it in items if isinstance(it, Line)), None)
            continues = (
                paragraph and first_text is not None and items and items[0] is first_text
                and last_line is not None and abs(first_text.size - last_line.size) < 0.6
                and not paragraph[0].rstrip().endswith(SENTENCE_END)
                and first_text.text[:1].islower()
            )
            if continues:
                pending_marker.append(f"<!-- Página {p.number} -->")
            else:
                flush()
                out.append(f"<!-- Página {p.number} -->")
                out.append("")

            right_edge: dict[int, float] = {}
            for it in items:
                if isinstance(it, Line):
                    right_edge[it.region] = max(right_edge.get(it.region, 0), it.x1)

            prev: Line | None = last_line if continues else None
            for it in items:
                if isinstance(it, Block):
                    flush(); prev = None
                    if it.kind == "table":
                        out += [it.md, ""]
                    else:
                        alt = it.caption or f"Imagen de la página {p.number}"
                        out.append(f"![{alt.replace('[', '(').replace(']', ')')}]({it.image_path})")
                        if it.caption:
                            out.append(f"*{it.caption}*")
                        out.append("")
                    continue

                ln = it
                level = levels.get(round(ln.size, 1)) if len(ln.text) < 160 else None
                if level and ln.size >= body * (1.35 if ln.ocr else 1.15):
                    # Título: fusionar con la línea anterior si es el mismo título partido
                    if prev is not None and paragraph and paragraph[0].startswith("#") and \
                            abs(prev.size - ln.size) < 0.3 and ln.top - prev.bottom < ln.size * 0.8:
                        paragraph[0] = _join(paragraph[0], ln.text)
                    else:
                        flush()
                        paragraph = ["#" * level + " " + ln.text]
                    prev = ln
                    continue

                bullet = BULLET_RE.match(ln.text)
                number = NUMBERED_RE.match(ln.text)
                if bullet or number:
                    flush()
                    paragraph = [f"- {bullet.group(2)}" if bullet else f"{number.group(1)} {number.group(2)}"]
                    prev = ln
                    continue

                new_para = True
                if prev is not None and paragraph and not paragraph[0].startswith("#"):
                    gap = ln.top - prev.bottom
                    same_size = abs(ln.size - prev.size) < 0.6 or (ln.ocr and abs(ln.size - prev.size) < prev.size * 0.35)
                    prev_short = prev.x1 < right_edge.get(prev.region, prev.x1) - 3 * max(prev.size, 6)
                    ended = paragraph[0].rstrip().endswith(SENTENCE_END) and prev_short
                    is_list = paragraph[0].startswith("- ") or NUMBERED_RE.match(paragraph[0])
                    if ln.ocr and prev.ocr and ln.para is not None:
                        new_para = ln.para != prev.para
                    elif para_bold[0] != (ln.bold and not ln.ocr) and len(paragraph[0]) < 200 \
                            and (para_bold[0] or not prev_short):
                        new_para = True  # subtítulo en negrita del mismo tamaño que el texto
                    elif ln.region != prev.region:
                        # Salto de columna: continúa si la frase no había terminado
                        new_para = not (same_size and not paragraph[0].rstrip().endswith(SENTENCE_END)
                                        and ln.text[:1].islower())
                    elif is_list:
                        new_para = not ((ln.x0 > prev.x0 - 1 or not prev_short)
                                        and -2 < gap < prev.size * 0.9 and same_size)
                    else:
                        new_para = not (same_size and -2 < gap < max(prev.size, 6) * 0.9 and not ended)
                if new_para:
                    flush()
                    text = _escape_line_start(ln.text)
                    paragraph = [text]
                    para_bold[0] = ln.bold and not ln.ocr
                else:
                    paragraph[0] = _join(paragraph[0], ln.text)
                    para_bold[0] = para_bold[0] and ln.bold
                prev = ln

            last_line = prev

        flush()
        text = "\n".join(out)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip() + "\n"

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _body_size(lines: list[Line]) -> float:
        if not lines:
            return 0.0
        counter: Counter = Counter()
        for ln in lines:
            counter[round(ln.size, 0 if ln.ocr else 1)] += len(ln.text)
        return float(counter.most_common(1)[0][0])

    @staticmethod
    def _heading_levels(lines: list[Line], body: float, factor: float) -> dict[float, int]:
        if not lines or not body:
            return {}
        sizes: Counter = Counter()
        for ln in lines:
            if ln.size >= body * factor and len(ln.text) < 160:
                sizes[round(ln.size, 1)] += 1
        # Agrupar tamaños muy parecidos (OCR) y asignar niveles 1..4
        distinct = sorted(sizes, reverse=True)
        levels: dict[float, int] = {}
        level = 0
        last = None
        for s in distinct:
            if last is None or last - s > max(0.5, s * 0.08):
                level += 1
                last = s
            levels[s] = min(level, 4)
        return levels

    @staticmethod
    def _remove_headers_footers(pages: list[PageData]) -> None:
        if len(pages) < 3:
            for p in pages:
                for ln in p.lines:
                    if re.fullmatch(r"(p[aá]g(ina)?\.?\s*|page\s*)?\d{1,4}(\s*(/|de|of)\s*\d{1,4})?", ln.text, re.I) \
                            and (ln.top < p.height * 0.08 or ln.bottom > p.height * 0.92):
                        ln.used = True
            return
        counts: Counter = Counter()
        keyed = []
        for p in pages:
            seen = set()
            for ln in p.lines:
                if ln.top < p.height * 0.09 or ln.bottom > p.height * 0.91:
                    key = re.sub(r"\d+", "#", ln.text.lower()).strip()
                    keyed.append((p, ln, key))
                    if key not in seen:
                        counts[key] += 1
                        seen.add(key)
        threshold = max(3, int(len(pages) * 0.4))
        remove = {id(ln) for p, ln, key in keyed
                  if counts[key] >= threshold or re.fullmatch(r"[-–\s]*#[-–\s]*", key)
                  or re.fullmatch(r"(p[aá]g(ina)?\.?\s*|page\s*)?#(\s*(/|de|of)\s*#)?", key)}
        for p in pages:
            for ln in p.lines:
                if id(ln) in remove:
                    ln.used = True

    @staticmethod
    def _attach_captions(p: PageData, body: float) -> None:
        for blk in (b for b in p.blocks if b.kind == "image"):
            width = blk.x1 - blk.x0
            ex0, ex1 = blk.x0 - width * 0.2, blk.x1 + width * 0.2
            near = [ln for ln in p.lines if not ln.used and _overlap(ln.x0, ln.x1, ex0, ex1) > 0
                    and ln.x0 >= ex0 - 5 and ln.x1 <= ex1 + 5]
            below = sorted((ln for ln in near if -3 <= ln.top - blk.bottom <= 45), key=lambda ln: ln.top)
            above = sorted((ln for ln in near if -3 <= blk.top - ln.bottom <= 45), key=lambda ln: -ln.bottom)
            first = None
            direction = 1
            for cand in below[:2]:
                if CAPTION_RE.match(cand.text):
                    first = cand
                    break
            if first is None:
                for cand in above[:2]:
                    if CAPTION_RE.match(cand.text):
                        first, direction = cand, -1
                        break
            if first is None and below:
                c = below[0]
                if c.top - blk.bottom <= 14 and len(c.text) < 200 and (c.italic or c.size < body * 0.95):
                    first = c
            if first is None:
                continue
            caption_lines = [first]
            if direction == 1:
                for ln in below:
                    if ln is first or ln.top <= first.top:
                        continue
                    last = caption_lines[-1]
                    if len(caption_lines) < 4 and abs(ln.size - last.size) < 0.6 and ln.top - last.bottom < last.size * 0.8:
                        caption_lines.append(ln)
                    else:
                        break
            text = ""
            for ln in caption_lines:
                ln.used = True
                text = _join(text, ln.text)
            blk.caption = text

    @staticmethod
    def _reading_order(p: PageData) -> list:
        return [it for it in p.items if not (isinstance(it, Line) and it.used)]


def convert_pdf(pdf_path: str | Path, output_dir: str | Path | None = None, **kwargs) -> ConversionResult:
    return PdfToMarkdown(**kwargs).convert(pdf_path, output_dir)
