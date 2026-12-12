"""Ventana sencilla para convertir PDF a Markdown.

Pensada para personas no técnicas: un botón grande, arrastrar y soltar, y un botón para
abrir la carpeta con el resultado.
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .converter import PdfToMarkdown
from .ocr import AUTO, LANG_NAMES, OcrEngine, OcrNotAvailable

try:  # Arrastrar y soltar (opcional)
    from tkinterdnd2 import DND_FILES, TkinterDnD
except Exception:  # pragma: no cover
    TkinterDnD = None
    DND_FILES = None

AUTO_LABEL = "Automático (recomendado)"
BIG_FONT = ("Segoe UI", 16)
MID_FONT = ("Segoe UI", 12)


def open_path(path: Path) -> None:
    if sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


class App:
    def __init__(self, root: tk.Tk, initial_files: list[str]):
        self.root = root
        self.queue: queue.Queue = queue.Queue()
        self.busy = False
        self.last_output: Path | None = None

        root.title(f"PDF a Markdown  (v{__version__})")
        root.geometry("720x560")
        root.minsize(600, 480)

        frame = ttk.Frame(root, padding=20)
        frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Convertir PDF a Markdown", font=("Segoe UI", 22, "bold")).pack(pady=(0, 6))
        hint = "Arrastra aquí tus archivos PDF o pulsa el botón." if TkinterDnD else "Pulsa el botón y elige uno o varios PDF."
        ttk.Label(frame, text=hint, font=MID_FONT).pack(pady=(0, 14))

        style = ttk.Style()
        style.configure("Big.TButton", font=BIG_FONT, padding=12)
        self.choose_btn = ttk.Button(frame, text="📄  Elegir PDF…", style="Big.TButton", command=self.choose)
        self.choose_btn.pack(fill="x", pady=6)

        lang_row = ttk.Frame(frame)
        lang_row.pack(fill="x", pady=(10, 4))
        ttk.Label(lang_row, text="Idioma de los documentos escaneados:", font=MID_FONT).pack(side="left")
        self.lang_var = tk.StringVar(value=AUTO_LABEL)
        self.lang_codes = {AUTO_LABEL: AUTO}
        self.lang_combo = ttk.Combobox(lang_row, textvariable=self.lang_var, state="readonly", width=34, font=MID_FONT)
        self.lang_combo.pack(side="left", padx=8)
        self._load_languages()

        self.progress = ttk.Progressbar(frame, mode="determinate", maximum=100)
        self.progress.pack(fill="x", pady=(14, 4))
        self.status = ttk.Label(frame, text="Esperando un PDF…", font=MID_FONT)
        self.status.pack(anchor="w")

        self.log = tk.Text(frame, height=9, font=("Segoe UI", 11), wrap="word", state="disabled",
                           relief="flat", background="#f4f4f4")
        self.log.pack(fill="both", expand=True, pady=10)

        self.open_btn = ttk.Button(frame, text="📂  Abrir carpeta del resultado", style="Big.TButton",
                                   command=self.open_result, state="disabled")
        self.open_btn.pack(fill="x")

        if TkinterDnD and DND_FILES:
            root.drop_target_register(DND_FILES)  # type: ignore[attr-defined]
            root.dnd_bind("<<Drop>>", self.on_drop)  # type: ignore[attr-defined]

        root.after(100, self.poll)
        if initial_files:
            root.after(300, lambda: self.start(initial_files))

    # ------------------------------------------------------------------
    def _load_languages(self) -> None:
        values = [AUTO_LABEL]
        try:
            langs = OcrEngine().available_languages()
        except OcrNotAvailable as exc:
            langs = []
            self.root.after(500, lambda: self.write(f"⚠ {exc}"))
        for code in langs:
            label = LANG_NAMES.get(code, code)
            self.lang_codes[label] = code
            values.append(label)
        self.lang_combo["values"] = values

    def write(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def choose(self) -> None:
        files = filedialog.askopenfilenames(title="Elige los PDF", filetypes=[("Archivos PDF", "*.pdf")])
        if files:
            self.start(list(files))

    def on_drop(self, event) -> None:
        files = [f for f in self.root.tk.splitlist(event.data) if f.lower().endswith(".pdf")]
        if files:
            self.start(files)
        else:
            messagebox.showinfo("PDF a Markdown", "Solo se pueden convertir archivos PDF.")

    def start(self, files: list[str]) -> None:
        if self.busy:
            messagebox.showinfo("PDF a Markdown", "Espera a que termine la conversión actual.")
            return
        self.busy = True
        self.choose_btn.configure(state="disabled")
        self.open_btn.configure(state="disabled")
        lang = self.lang_codes.get(self.lang_var.get(), AUTO)
        threading.Thread(target=self.worker, args=(files, lang), daemon=True).start()

    def worker(self, files: list[str], lang: str) -> None:
        for n, f in enumerate(files, start=1):
            name = Path(f).name
            self.queue.put(("log", f"▶ Convirtiendo «{name}» ({n} de {len(files)})…"))

            def progress(i: int, total: int, msg: str) -> None:
                if total > 0:
                    self.queue.put(("progress", i * 100 / total))
                self.queue.put(("status", msg))

            try:
                res = PdfToMarkdown(ocr_language=lang, progress=progress).convert(f)
            except Exception as exc:
                self.queue.put(("log", f"✖ No se pudo convertir «{name}»: {exc}"))
                continue
            for w in res.warnings:
                self.queue.put(("log", f"⚠ {w}"))
            extra = f", {res.ocr_pages} escaneadas" if res.ocr_pages else ""
            self.queue.put(("log", f"✔ Listo: {res.pages} páginas, {res.images} imágenes{extra}."))
            self.queue.put(("log", f"   Guardado en: {res.output_dir}"))
            self.queue.put(("output", res.output_dir))
        self.queue.put(("done", None))

    def poll(self) -> None:
        try:
            while True:
                kind, value = self.queue.get_nowait()
                if kind == "log":
                    self.write(value)
                elif kind == "status":
                    self.status.configure(text=value)
                elif kind == "progress":
                    self.progress["value"] = value
                elif kind == "output":
                    self.last_output = value
                elif kind == "done":
                    self.busy = False
                    self.choose_btn.configure(state="normal")
                    self.progress["value"] = 100
                    if self.last_output:
                        self.open_btn.configure(state="normal")
                        self.status.configure(text="¡Terminado! Pulsa «Abrir carpeta del resultado».")
                    else:
                        self.status.configure(text="No se ha podido convertir ningún archivo.")
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def open_result(self) -> None:
        if self.last_output and self.last_output.exists():
            open_path(self.last_output)


def run_gui(initial_files: list[str] | None = None) -> None:
    root = TkinterDnD.Tk() if TkinterDnD else tk.Tk()
    App(root, initial_files or [])
    root.mainloop()
