import shutil
from pathlib import Path

import pytest

from pdf2md import convert_pdf
from pdf2md.ocr import find_tesseract

from make_samples import make_sample


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("pdf")
    pdf = make_sample(tmp / "muestra.pdf")
    res = convert_pdf(pdf)
    return res, res.markdown_path.read_text(encoding="utf-8")


def test_titles_and_paragraphs(result):
    _, md = result
    assert "# Documento de prueba" in md
    assert "## 1. Introducción" in md
    assert "pingüino y añoranza" in md
    assert "- Primer elemento de la lista" in md


def test_headers_and_page_numbers_removed(result):
    _, md = result
    assert "Informe anual de pruebas" not in md
    assert "Página 2\n" not in md.replace("<!-- Página 2 -->", "")


def test_image_with_caption(result):
    res, md = result
    assert res.images == 1
    assert "![Figura 1: Ventas por trimestre en 2026.](imagenes/pagina-002-imagen-01.png)" in md
    assert (res.output_dir / "imagenes" / "pagina-002-imagen-01.png").is_file()


def test_table(result):
    _, md = result
    assert "| Trimestre | Ventas | Gastos |" in md
    assert "| T2 | 150 | 90 |" in md


def test_two_columns_in_order(result):
    _, md = result
    left = md.index("COLUMNA IZQUIERDA")
    right = md.index("COLUMNA DERECHA")
    assert left < right
    # La columna izquierda debe quedar entera antes de la derecha
    assert "codificación del texto extraído." in md[left:right]


@pytest.mark.skipif(find_tesseract() is None, reason="Tesseract no instalado")
def test_ocr_scanned_page(result):
    res, md = result
    assert res.ocr_pages == 1
    assert "página escaneada" in md
    assert "OCR" in md
