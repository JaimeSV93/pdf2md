# PDF a Markdown (pdf2md)

Convierte documentos PDF a Markdown para que las IAs (ChatGPT, Claude, etc.) los entiendan
mejor. Funciona **sin internet**: los documentos nunca salen del ordenador.

- Títulos, párrafos, listas y tablas.
- Documentos a dos o tres columnas, en el orden de lectura correcto.
- **PDFs escaneados**: reconoce el texto con OCR (Tesseract), en cualquier idioma.
- **Imágenes**: las guarda en una carpeta y las enlaza en el Markdown junto a su pie de foto.
- Quita cabeceras, pies de página y números de página repetidos.
- Pensado para PDFs de hasta unas 200 páginas.

---

## Para usarlo (Windows, sin conocimientos técnicos)

1. Descarga **Instalar-Pdf2MD.exe** desde la página de
   [versiones (Releases)](https://github.com/JaimeSV93/pdf2md/releases) y ábrelo.
   No pide permisos de administrador. Si Windows muestra «Windows protegió su PC»,
   pulsa **Más información → Ejecutar de todas formas** (pasa con programas sin firma digital).
2. Abre **PDF a Markdown** desde el icono del escritorio.
3. **Arrastra** uno o varios PDF a la ventana, o pulsa **Elegir PDF…**.
4. Cuando termine, pulsa **Abrir carpeta del resultado**.

Junto a cada PDF aparece una carpeta `nombre (Markdown)` con:

```
nombre (Markdown)/
├── nombre.md        ← el archivo que hay que darle a la IA
└── imagenes/        ← las imágenes del PDF
```

> Consejo: si el documento escaneado está en un idioma concreto, elígelo en el desplegable
> «Idioma de los documentos escaneados». «Automático» funciona bien en la mayoría de casos.

También hay una versión portable (`Pdf2MD-portable.zip`): se descomprime y se abre `Pdf2MD.exe`.

---

## Para desarrolladores

Requisitos: Python 3.10+ y, para el OCR, [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki).

```bash
pip install -r requirements-dev.txt
python -m pdf2md                       # abre la ventana
python -m pdf2md documento.pdf         # línea de comandos
python -m pdf2md doc.pdf -o salida --idioma spa+eng --forzar-ocr
python -m pytest                       # tests
```

### Cómo funciona

| Paso | Librería (licencia) |
|---|---|
| Texto, fuentes, posiciones y tablas | `pdfplumber` / `pdfminer.six` (MIT) |
| Renderizado de páginas e imágenes | `pypdfium2` (Apache-2.0 / BSD-3) |
| OCR de páginas escaneadas | Tesseract + `pytesseract` (Apache-2.0) |
| Ventana | `tkinter` + `tkinterdnd2` (MIT) |

- **Orden de lectura**: cortes X-Y recursivos sobre las palabras para detectar columnas.
- **Títulos**: por tamaño de letra respecto al texto normal (hasta 4 niveles); las líneas
  sueltas en negrita se marcan en **negrita**.
- **Escaneados**: una página con menos de 25 caracteres reales y una imagen grande se trata
  como escaneada. En modo «Automático», Tesseract detecta el sistema de escritura (latino,
  cirílico, árabe, chino…) y elige el modelo adecuado.
- **Pies de foto**: se busca debajo (o encima) de cada imagen una línea tipo «Figura 3…»,
  «Fig. 2», «Imagen», «Foto», «Tabla», «Figure», «Abbildung»… o, si no, una línea corta en
  cursiva o letra más pequeña pegada a la imagen.
- No usa PyMuPDF ni otras dependencias AGPL, para poder mantener la licencia MIT.

### Crear el ejecutable de Windows

Lo hace GitHub Actions automáticamente (`.github/workflows/build.yml`): en cada cambio se
genera el instalador como artefacto, y al crear una etiqueta `v0.1.0` se publica en Releases.
Para hacerlo a mano en Windows: `powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1`.

### Limitaciones conocidas

- Los gráficos dibujados con vectores (no como imagen) no se extraen como imagen.
- Las tablas sin líneas dibujadas se exportan como texto, no como tabla.
- En páginas escaneadas solo se extrae el texto (no las fotos que contengan).
- Las fórmulas matemáticas se extraen como texto plano.

## Licencia

MIT. Ver [LICENSE](LICENSE) y los componentes de terceros en `packaging/TERCEROS.txt`.
