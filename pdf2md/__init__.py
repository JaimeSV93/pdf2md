"""pdf2md: convierte PDF (digitales o escaneados) a Markdown, 100 % local."""

from .converter import ConversionResult, PdfToMarkdown, convert_pdf

__all__ = ["ConversionResult", "PdfToMarkdown", "convert_pdf"]
__version__ = "0.1.0"
