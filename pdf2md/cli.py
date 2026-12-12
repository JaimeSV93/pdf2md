"""Uso por línea de comandos:

    python -m pdf2md documento.pdf [otro.pdf ...] [-o carpeta] [--idioma auto|spa|eng|...]

Sin argumentos abre la ventana gráfica.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .converter import PdfToMarkdown
from .ocr import AUTO


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or getattr(sys, "frozen", False):
        # Sin argumentos, doble clic o PDF arrastrado sobre el .exe -> ventana gráfica
        from .gui import run_gui
        run_gui([a for a in argv if a.lower().endswith(".pdf")])
        return 0

    parser = argparse.ArgumentParser(prog="pdf2md", description="Convierte PDF a Markdown (100 % local).")
    parser.add_argument("pdfs", nargs="+", help="Archivo(s) PDF")
    parser.add_argument("-o", "--salida", help="Carpeta de salida (solo con un PDF)")
    parser.add_argument("--idioma", default=AUTO,
                        help="Idioma del OCR: 'auto' (por defecto) o códigos de Tesseract como spa, eng, spa+eng")
    parser.add_argument("--sin-imagenes", action="store_true", help="No extraer imágenes")
    parser.add_argument("--forzar-ocr", action="store_true", help="Hacer OCR en todas las páginas")
    args = parser.parse_args(argv)

    if args.salida and len(args.pdfs) > 1:
        parser.error("--salida solo se puede usar con un único PDF")

    def progress(i: int, n: int, msg: str) -> None:
        print(f"  {msg}", file=sys.stderr)

    status = 0
    for pdf in args.pdfs:
        print(f"Convirtiendo {pdf}…", file=sys.stderr)
        try:
            conv = PdfToMarkdown(ocr_language=args.idioma, extract_images=not args.sin_imagenes,
                                 force_ocr=args.forzar_ocr, progress=progress)
            res = conv.convert(Path(pdf), args.salida)
        except Exception as exc:
            print(f"ERROR con {pdf}: {exc}", file=sys.stderr)
            status = 1
            continue
        for w in res.warnings:
            print(f"AVISO: {w}", file=sys.stderr)
        print(f"Listo: {res.markdown_path} ({res.pages} páginas, {res.images} imágenes, "
              f"{res.ocr_pages} con OCR)")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
