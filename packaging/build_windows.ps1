# Construye Pdf2MD para Windows: ejecutable + Tesseract OCR + idiomas, y el instalador.
# Uso (PowerShell, en la raíz del repositorio):
#   powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
# Requisitos: Python 3.11+ y Tesseract instalado en "C:\Program Files\Tesseract-OCR"
# (en GitHub Actions se instala con choco). Inno Setup 6 es opcional (para el instalador).

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

# Idiomas OCR incluidos (modelos "fast" de tessdata, Apache-2.0)
$Langs = @("osd","eng","spa","fra","deu","ita","por","cat","eus","glg","nld","pol",
           "rus","ukr","ell","tur","ara","heb","chi_sim","chi_tra","jpn","kor","hin")
$Scripts = @("Latin")   # modelo para cualquier idioma con alfabeto latino
$TessdataUrl = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main"

Write-Host "== Instalando dependencias de Python"
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt

Write-Host "== Creando el ejecutable con PyInstaller"
python -m PyInstaller --noconfirm --clean --windowed --name Pdf2MD `
    --collect-all tkinterdnd2 --collect-all pypdfium2 --collect-all pypdfium2_raw `
    --collect-data pdfplumber `
    pdf2md_app.py

$Dist = Join-Path $Root "dist\Pdf2MD"

Write-Host "== Copiando Tesseract OCR"
$TessSrc = "C:\Program Files\Tesseract-OCR"
if (-not (Test-Path "$TessSrc\tesseract.exe")) { throw "No se encuentra Tesseract en $TessSrc" }
$TessDst = Join-Path $Dist "tesseract"
Copy-Item $TessSrc $TessDst -Recurse -Force
Remove-Item "$TessDst\tessdata\*.traineddata" -Force -ErrorAction SilentlyContinue
Remove-Item "$TessDst\unins*" -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force "$TessDst\tessdata\script" | Out-Null

Write-Host "== Descargando idiomas OCR"
foreach ($l in $Langs) {
    Invoke-WebRequest "$TessdataUrl/$l.traineddata" -OutFile "$TessDst\tessdata\$l.traineddata"
}
foreach ($s in $Scripts) {
    Invoke-WebRequest "$TessdataUrl/script/$s.traineddata" -OutFile "$TessDst\tessdata\script\$s.traineddata"
}

Copy-Item "LICENSE" "$Dist\LICENSE.txt"
Copy-Item "packaging\LEEME.txt" "$Dist\LEEME.txt"
Copy-Item "packaging\TERCEROS.txt" "$Dist\TERCEROS.txt"

Write-Host "== Comprobando los idiomas OCR incluidos"
& "$TessDst\tesseract.exe" --list-langs

Write-Host "== Creando ZIP portable"
New-Item -ItemType Directory -Force "salida" | Out-Null
Compress-Archive -Path $Dist -DestinationPath "salida\Pdf2MD-portable.zip" -Force

$Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (Test-Path $Iscc) {
    Write-Host "== Creando instalador"
    & $Iscc "packaging\installer.iss"
} else {
    Write-Host "Inno Setup no está instalado: se omite el instalador (el ZIP sí se ha creado)."
}
Write-Host "== Listo. Archivos en la carpeta 'salida'."
