



# Fily

Ultra-fast, 100% offline Windows desktop file converter & quick-editor with a circular frosted-glass radial pie-menu (modeled after Filee UI).
<img width="528" height="528" alt="radial_image_dark" src="https://github.com/user-attachments/assets/3869d92d-5d6b-4fab-a438-6d5a29cca41c" />
<img width="528" height="528" alt="radial_pdf_light" src="https://github.com/user-attachments/assets/dcf953fe-822b-4b62-850e-1267be1a12a8" />
## Features
- **Sub-300ms Radial Pie-Menu** — Frameless translucent 8-wedge donut wheel rendered with PyQt6 `QPainter`, lazy imports so heavy libraries only load inside background `QThread` workers.
- **Full Offline Conversion Matrix**:
  - **PDF**: `PNG`, `JPG`, `WEBP`, `TIFF`, `DOCX`, `XLSX` (table extraction), `PPTX` (full-slide images), `TXT`, `MD`, `HTML`, `RTF`, `DOC` (via Word/LibreOffice), Merge PDFs, Split Pages, Compress PDF.
  - **Word / Text (`DOCX`, `DOC`, `TXT`, `RTF`, `MD`, `HTML`)**: `PDF`, `TXT`, `DOCX`, `MD`, `HTML`, `RTF`, `PNG`, `JPG`.
  - **Spreadsheets (`XLSX`, `CSV`)**: `PDF`, `CSV`, `XLSX`, `TXT`, `HTML`, `PNG`.
  - **Presentations (`PPTX`)**: `PDF`, `PNG`, `JPG`, `TXT`, `WEBP`, `HTML`.
  - **Images (`PNG`, `JPG`, `WEBP`, `BMP`, `TIFF`, `GIF`, `ICO`)**: Compress, Crop, Highlight, Blur/Pixelate/Redact, Merge→PDF, Format Convert, Strip EXIF.
    <img width="488" height="604" alt="compress_dialog" src="https://github.com/user-attachments/assets/014cb8e6-d68f-43b5-a260-faa778ac8de5" />
- **Visually Lossless Compressor** — Live in-memory preview (`Original → Compressed`, `% saved`), JPEG 4:4:4 (`subsampling=0`), safe PNG palette optimization, WebP lossless toggle, zero-bloat safeguard.
- **Built-In Image Editor** — Full-resolution coordinate-mapped Crop (8 handles, rule-of-thirds, aspect presets), Multiply Highlighter (Shift-drag straight lines), Gaussian Blur / Pixelate / Solid Redact, Undo/Redo, Zoom/Pan.
- **Zero-Admin Windows Integration** — Automatically registers User `PATH` and `"Open with Fily"` in `HKEY_CURRENT_USER` (no Admin required). On Windows 11, classic entries appear under **Show more options** (`Shift+F10`).

## Run From Source
```powershell
pip install -r requirements.txt
python assets/make_icon.py
python main.py "path\to\file.pdf"
```
<img width="466" height="376" alt="drop_zone" src="https://github.com/user-attachments/assets/5e74c7fb-1d00-491b-b79a-5c71530c41a4" />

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
<img width="1020" height="640" alt="image_editor" src="https://github.com/user-attachments/assets/be60f3a8-eac6-4135-aa7d-a192e7df66ed" />
Single portable `.exe` build:
```powershell
python build.py --onefile
# Output: dist\Fily.exe
```

## Registry Self-Test (Dry Run)
```powershell
python -m core.registry --dry-run
```
