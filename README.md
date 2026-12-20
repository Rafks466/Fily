# Fily

Ultra-fast, 100% offline Windows desktop file converter & quick-editor with a circular frosted-glass radial pie-menu (modeled after Filee UI).

## Features
- **Sub-300ms Radial Pie-Menu** — Frameless translucent 8-wedge donut wheel rendered with PyQt6 `QPainter`, lazy imports so heavy libraries only load inside background `QThread` workers.
- **Full Offline Conversion Matrix**:
  - **PDF**: `PNG`, `JPG`, `WEBP`, `TIFF`, `DOCX`, `XLSX` (table extraction), `PPTX` (full-slide images), `TXT`, `MD`, `HTML`, `RTF`, `DOC` (via Word/LibreOffice), Merge PDFs, Split Pages, Compress PDF.
  - **Word / Text (`DOCX`, `DOC`, `TXT`, `RTF`, `MD`, `HTML`)**: `PDF`, `TXT`, `DOCX`, `MD`, `HTML`, `RTF`, `PNG`, `JPG`.
  - **Spreadsheets (`XLSX`, `CSV`)**: `PDF`, `CSV`, `XLSX`, `TXT`, `HTML`, `PNG`.
  - **Presentations (`PPTX`)**: `PDF`, `PNG`, `JPG`, `TXT`, `WEBP`, `HTML`.
  - **Images (`PNG`, `JPG`, `WEBP`, `BMP`, `TIFF`, `GIF`, `ICO`)**: Compress, Crop, Highlight, Blur/Pixelate/Redact, Merge→PDF, Format Convert, Strip EXIF.
- **Visually Lossless Compressor** — Live in-memory preview (`Original → Compressed`, `% saved`), JPEG 4:4:4 (`subsampling=0`), safe PNG palette optimization, WebP lossless toggle, zero-bloat safeguard.
- **Built-In Image Editor** — Full-resolution coordinate-mapped Crop (8 handles, rule-of-thirds, aspect presets), Multiply Highlighter (Shift-drag straight lines), Gaussian Blur / Pixelate / Solid Redact, Undo/Redo, Zoom/Pan.
- **Zero-Admin Windows Integration** — Automatically registers User `PATH` and `"Open with Fily"` in `HKEY_CURRENT_USER` (no Admin required). On Windows 11, classic entries appear under **Show more options** (`Shift+F10`).

## Run From Source
```powershell
pip install -r requirements.txt
python assets/make_icon.py
python main.py "path\to\file.pdf"
```

Launch with no arguments to open the drag-and-drop hub:
```powershell
python main.py
```

## Build Windows Executable
Fast-boot folder build (recommended for instant right-click popup):
```powershell
python build.py
# Output: dist\Fily\Fily.exe
```

Single portable `.exe` build:
```powershell
python build.py --onefile
# Output: dist\Fily.exe
```

## Registry Self-Test (Dry Run)
```powershell
python -m core.registry --dry-run
```
