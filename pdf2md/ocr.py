"""OCR con Tesseract (Apache 2.0), 100 % local.

Busca Tesseract en este orden:
1. Carpeta ``tesseract`` junto al ejecutable (versión empaquetada para Windows).
2. Carpeta ``tesseract`` en la raíz del proyecto (útil para desarrollo).
3. Rutas de instalación habituales en Windows.
4. El PATH del sistema.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

try:
    import pytesseract
except ImportError:  # pragma: no cover - dependencia obligatoria en requirements
    pytesseract = None

AUTO = "auto"

# Idioma(s) a usar según el sistema de escritura detectado por Tesseract (OSD).
SCRIPT_TO_LANGS = {
    "Latin": ["script/Latin", "spa", "eng"],
    "Cyrillic": ["rus", "ukr", "script/Cyrillic"],
    "Greek": ["ell", "script/Greek"],
    "Arabic": ["ara", "script/Arabic"],
    "Hebrew": ["heb", "script/Hebrew"],
    "Han": ["chi_sim", "chi_tra", "script/HanS"],
    "Japanese": ["jpn", "script/Japanese"],
    "Katakana": ["jpn", "script/Japanese"],
    "Hiragana": ["jpn", "script/Japanese"],
    "Hangul": ["kor", "script/Hangul"],
    "Devanagari": ["hin", "script/Devanagari"],
    "Thai": ["tha", "script/Thai"],
}

# Nombres legibles para el desplegable de la interfaz.
LANG_NAMES = {
    "script/Latin": "Alfabeto latino (español, inglés, francés…)",
    "spa": "Español",
    "eng": "Inglés",
    "fra": "Francés",
    "deu": "Alemán",
    "ita": "Italiano",
    "por": "Portugués",
    "cat": "Catalán",
    "eus": "Euskera",
    "glg": "Gallego",
    "nld": "Neerlandés",
    "pol": "Polaco",
    "rus": "Ruso",
    "ukr": "Ucraniano",
    "ell": "Griego",
    "tur": "Turco",
    "ara": "Árabe",
    "heb": "Hebreo",
    "chi_sim": "Chino simplificado",
    "chi_tra": "Chino tradicional",
    "jpn": "Japonés",
    "kor": "Coreano",
    "hin": "Hindi",
}


class OcrNotAvailable(RuntimeError):
    pass


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def find_tesseract() -> str | None:
    candidates = [
        _app_dir() / "tesseract" / "tesseract.exe",
        _app_dir() / "tesseract" / "tesseract",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tesseract.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tesseract-OCR" / "tesseract.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Tesseract-OCR" / "tesseract.exe",
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return shutil.which("tesseract")


@dataclass
class OcrLine:
    text: str
    x0: float
    top: float
    x1: float
    bottom: float
    conf: float
    block: int = 0
    para: tuple = (0, 0)


class OcrEngine:
    def __init__(self, language: str = AUTO):
        if pytesseract is None:
            raise OcrNotAvailable("Falta el paquete 'pytesseract'.")
        exe = find_tesseract()
        if not exe:
            raise OcrNotAvailable(
                "No se ha encontrado Tesseract OCR. Los PDF escaneados no se podrán leer."
            )
        pytesseract.pytesseract.tesseract_cmd = exe
        tessdata = Path(exe).parent / "tessdata"
        if tessdata.is_dir() and "TESSDATA_PREFIX" not in os.environ:
            os.environ["TESSDATA_PREFIX"] = str(tessdata)
        self.exe = exe
        self.language = language
        try:
            self.installed = set(pytesseract.get_languages(config=""))
        except Exception as exc:  # pragma: no cover
            raise OcrNotAvailable(f"Tesseract no funciona correctamente: {exc}") from exc
        self.installed.discard("")
        self.default = self._first_available(["script/Latin", "spa", "eng"]) or (
            sorted(self.installed - {"osd"})[0] if self.installed - {"osd"} else "eng"
        )

    # ------------------------------------------------------------------
    def _first_available(self, langs: list[str]) -> str | None:
        for lang in langs:
            if lang in self.installed:
                return lang
        return None

    def _detect_lang(self, image) -> str:
        if "osd" not in self.installed:
            return self.default
        try:
            osd = pytesseract.image_to_osd(image, output_type=pytesseract.Output.DICT)
            script = osd.get("script", "")
        except Exception:
            return self.default
        options = SCRIPT_TO_LANGS.get(script, [f"script/{script}"])
        chosen = [lang for lang in options if lang in self.installed and not lang.startswith("script/")]
        script_model = next((lang for lang in options if lang.startswith("script/") and lang in self.installed), None)
        if script == "Latin" and script_model:
            return script_model
        if chosen:
            return "+".join(chosen[:2])
        return script_model or self.default

    def available_languages(self) -> list[str]:
        return sorted(self.installed - {"osd"})

    def read_page(self, image, scale: float) -> list[OcrLine]:
        """Devuelve las líneas de texto de una imagen de página.

        ``scale`` = píxeles por punto PDF, para devolver coordenadas en puntos.
        """
        lang = self._detect_lang(image) if self.language == AUTO else self.language
        data = pytesseract.image_to_data(
            image, lang=lang, config="--psm 3", output_type=pytesseract.Output.DICT
        )
        groups: dict[tuple, list[int]] = {}
        for i, word in enumerate(data["text"]):
            if not word or not word.strip():
                continue
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError):
                conf = -1
            if conf < 0:
                continue
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            groups.setdefault(key, []).append(i)
        lines: list[OcrLine] = []
        for key, idxs in groups.items():  # Tesseract ya los da en orden de lectura
            words = [data["text"][i].strip() for i in idxs]
            x0 = min(data["left"][i] for i in idxs)
            top = min(data["top"][i] for i in idxs)
            x1 = max(data["left"][i] + data["width"][i] for i in idxs)
            bottom = max(data["top"][i] + data["height"][i] for i in idxs)
            conf = sum(float(data["conf"][i]) for i in idxs) / len(idxs)
            lines.append(
                OcrLine(" ".join(words), x0 / scale, top / scale, x1 / scale, bottom / scale, conf,
                        block=key[0], para=key[:2])
            )
        return lines
