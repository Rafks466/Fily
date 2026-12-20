"""Offline multi-format conversion engine for Fily.

All heavy libraries (fitz, PIL, docx, pdf2docx, openpyxl, pptx, reportlab,
win32com) are imported lazily inside functions to keep launch time < 300ms.
"""

from __future__ import annotations

import csv
import html
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, List, Optional, Sequence

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif", ".gif", ".ico"}
DOC_EXTS = {".doc", ".docx", ".txt", ".rtf", ".md", ".html", ".htm"}
SHEET_EXTS = {".xlsx", ".xls", ".csv"}
SLIDE_EXTS = {".pptx", ".ppt"}


class ConversionError(RuntimeError):
    """Human-readable error intended for UI toasts."""


def resolve_output_path(
    input_path: str | Path,
    target_ext: str,
    suffix: str = "_converted",
    output_dir: str | Path | None = None,
) -> Path:
    """Return a non-colliding output path (name_converted.ext, name_converted (1).ext)."""
    src = Path(input_path)
    ext = target_ext if target_ext.startswith(".") else f".{target_ext}"
    ext = ext.lower()

    if output_dir is None:
        try:
            from core.config import config

            if config.get("output_folder_mode") == "custom":
                custom = str(config.get("custom_output_folder") or "").strip()
                if custom:
                    output_dir = Path(custom)
        except Exception:
            pass

    parent = Path(output_dir) if output_dir else src.parent
    parent.mkdir(parents=True, exist_ok=True)

    stem = f"{src.stem}{suffix}" if suffix else src.stem
    candidate = parent / f"{stem}{ext}"
    counter = 1
    while candidate.exists():
        candidate = parent / f"{stem} ({counter}){ext}"
        counter += 1
    return candidate


def resolve_output_dir(input_path: str | Path, suffix: str = "_pages") -> Path:
    src = Path(input_path)
    parent = src.parent
    try:
        from core.config import config

        if config.get("output_folder_mode") == "custom":
            custom = str(config.get("custom_output_folder") or "").strip()
            if custom:
                parent = Path(custom)
    except Exception:
        pass
    base = parent / f"{src.stem}{suffix}"
    candidate = base
    counter = 1
    while candidate.exists():
        candidate = parent / f"{src.stem}{suffix} ({counter})"
        counter += 1
    candidate.mkdir(parents=True, exist_ok=True)
    return candidate


def _open_pdf_safe(input_path: str | Path):
    import pymupdf as fitz

    try:
        doc = fitz.open(str(input_path))
    except Exception as exc:
        raise ConversionError(f"Could not open PDF '{Path(input_path).name}': {exc}") from exc

    if doc.needs_pass:
        doc.close()
        raise ConversionError(
            f"'{Path(input_path).name}' is password-protected. Please unlock it before converting."
        )
    if doc.page_count == 0:
        doc.close()
        raise ConversionError(f"'{Path(input_path).name}' has no pages.")
    return doc


def find_libreoffice() -> Optional[str]:
    found = shutil.which("soffice") or shutil.which("soffice.exe")
    if found:
        return found
    candidates = [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def _convert_with_libreoffice(input_path: str | Path, target_ext: str, output_path: Path) -> bool:
    soffice = find_libreoffice()
    if not soffice:
        return False

    ext = target_ext.lstrip(".").lower()
    with tempfile.TemporaryDirectory(prefix="fily_lo_") as tmpdir:
        proc = subprocess.run(
            [
                soffice,
                "--headless",
                "--norestore",
                "--convert-to",
                ext,
                "--outdir",
                tmpdir,
                str(Path(input_path).resolve()),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if proc.returncode != 0:
            return False
        produced = Path(tmpdir) / f"{Path(input_path).stem}.{ext}"
        if not produced.exists():
            matches = list(Path(tmpdir).glob(f"*.{ext}"))
            if not matches:
                return False
            produced = matches[0]
        output_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(produced), str(output_path))
        return True


def _convert_word_com(input_path: str | Path, output_path: Path, file_format: int) -> bool:
    """Convert via Microsoft Word COM automation (pywin32).
    file_format: 17 = PDF, 16 = DOCX, 0 = DOC, 6 = RTF, 8 = HTML, 2 = TXT
    """
    word = None
    doc = None
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        word.DisplayAlerts = 0
        src = str(Path(input_path).resolve())
        dst = str(Path(output_path).resolve())
        doc = word.Documents.Open(src, ReadOnly=True)
        doc.SaveAs(dst, FileFormat=file_format)
        return Path(dst).exists()
    except Exception:
        return False
    finally:
        try:
            if doc is not None:
                doc.Close(False)
        except Exception:
            pass
        try:
            if word is not None:
                word.Quit()
        except Exception:
            pass
        try:
            import pythoncom

            pythoncom.CoUninitialize()
        except Exception:
            pass


def _convert_ppt_com(input_path: str | Path, output_path: Path, save_format: int) -> bool:
    """Convert via Microsoft PowerPoint COM automation. save_format: 32 = PDF."""
    ppt = None
    pres = None
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        ppt = win32com.client.DispatchEx("PowerPoint.Application")
        src = str(Path(input_path).resolve())
        dst = str(Path(output_path).resolve())
        pres = ppt.Presentations.Open(src, ReadOnly=True, Untitled=False, WithWindow=False)
        pres.SaveAs(dst, save_format)
        return Path(dst).exists()
    except Exception:
        return False
    finally:
        try:
            if pres is not None:
                pres.Close()
        except Exception:
            pass
        try:
            if ppt is not None:
                ppt.Quit()
        except Exception:
            pass
        try:
            import pythoncom

            pythoncom.CoUninitialize()
        except Exception:
            pass


def _convert_excel_com(input_path: str | Path, output_path: Path) -> bool:
    """Export spreadsheet to PDF via Microsoft Excel COM."""
    excel = None
    wb = None
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        excel = win32com.client.DispatchEx("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        src = str(Path(input_path).resolve())
        dst = str(Path(output_path).resolve())
        wb = excel.Workbooks.Open(src, ReadOnly=True)
        wb.ExportAsFixedFormat(0, dst)
        return Path(dst).exists()
    except Exception:
        return False
    finally:
        try:
            if wb is not None:
                wb.Close(False)
        except Exception:
            pass
        try:
            if excel is not None:
                excel.Quit()
        except Exception:
            pass
        try:
            import pythoncom

            pythoncom.CoUninitialize()
        except Exception:
            pass


def _register_unicode_font() -> str:
    """Try to register a Windows Unicode TTF (Arial/Segoe UI) for ReportLab."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    if "FilySans" in pdfmetrics.getRegisteredFontNames():
        return "FilySans"

    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for name in ("segoeui.ttf", "arial.ttf", "calibri.ttf", "DejaVuSans.ttf"):
        candidate = win_fonts / name
        if candidate.exists():
            try:
                pdfmetrics.registerFont(TTFont("FilySans", str(candidate)))
                return "FilySans"
            except Exception:
                continue
    return "Helvetica"


def _write_text_pdf(paragraphs: Sequence[str], output_path: Path, title: str = "") -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    font_name = _register_unicode_font()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=title or output_path.stem,
    )
    styles = getSampleStyleSheet()
    body = ParagraphStyle(
        "FilyBody",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=10.5,
        leading=14.5,
        spaceAfter=6,
    )
    story = []
    for raw in paragraphs:
        text = raw.strip()
        if not text:
            story.append(Spacer(1, 6))
            continue
        safe = html.escape(text).replace("\n", "<br/>")
        story.append(Paragraph(safe, body))
    if not story:
        story.append(Paragraph("(Empty document)", body))
    doc.build(story)
    return output_path


def _write_table_pdf(rows: Sequence[Sequence[str]], output_path: Path, title: str = "") -> Path:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle

    font_name = _register_unicode_font()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    max_cols = max((len(r) for r in rows), default=1)
    page = landscape(A4) if max_cols > 6 else A4
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=page,
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=title or output_path.stem,
    )

    clean_rows = [
        [str(c if c is not None else "") for c in list(r) + [""] * (max_cols - len(r))]
        for r in rows
    ] or [["(Empty sheet)"]]

    tbl = Table(clean_rows, repeatRows=1 if len(clean_rows) > 1 else 0)
    tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), font_name),
                ("FONTSIZE", (0, 0), (-1, -1), 8 if max_cols > 6 else 9),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEF2FF")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#1E293B")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    doc.build([tbl])
    return output_path


def _extract_plain_text_from_rtf(rtf_text: str) -> str:
    """Lightweight pure-Python RTF -> plain text stripper for fallback use."""
    text = rtf_text.replace("\\par", "\n").replace("\\line", "\n").replace("\\tab", "\t")
    text = re.sub(r"\\'[0-9a-fA-F]{2}", lambda m: bytes.fromhex(m.group(0)[2:]).decode("cp1252", "ignore"), text)
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    text = text.replace("{", "").replace("}", "")
    return text.strip()


def _text_to_rtf(text: str) -> str:
    escaped = []
    for ch in text:
        code = ord(ch)
        if ch in ("\\", "{", "}"):
            escaped.append(f"\\{ch}")
        elif ch == "\n":
            escaped.append("\\par\n")
        elif ch == "\r":
            continue
        elif code > 127:
            signed = code if code < 32768 else code - 65536
            escaped.append(f"\\u{signed}?")
        else:
            escaped.append(ch)
    return r"{\rtf1\ansi\deff0{\fonttbl{\f0 Segoe UI;}}\f0\fs22 " + "".join(escaped) + "}"


def _strip_html(raw_html: str) -> str:
    cleaned = re.sub(r"(?is)<(script|style).*?>.*?</\1>", "", raw_html)
    cleaned = re.sub(r"(?i)<br\s*/?>", "\n", cleaned)
    cleaned = re.sub(r"(?i)</(p|div|li|tr|h[1-6])>", "\n", cleaned)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)
    return html.unescape(cleaned).strip()


def _read_document_text(input_path: str | Path) -> str:
    src = Path(input_path)
    ext = src.suffix.lower()

    if ext == ".pdf":
        doc = _open_pdf_safe(src)
        try:
            return "\n\n".join(page.get_text("text") for page in doc).strip()
        finally:
            doc.close()

    if ext == ".docx":
        from docx import Document

        d = Document(str(src))
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:
            for row in table.rows:
                parts.append("\t".join(cell.text.replace("\n", " ").strip() for cell in row.cells))
        return "\n".join(parts).strip()

    if ext == ".doc":
        with tempfile.TemporaryDirectory(prefix="fily_doc_") as tmpdir:
            tmp_txt = Path(tmpdir) / "out.txt"
            if _convert_word_com(src, tmp_txt, 2) or _convert_with_libreoffice(src, "txt", tmp_txt):
                return tmp_txt.read_text(encoding="utf-8", errors="replace").strip()
        raise ConversionError(
            "Legacy binary .doc files require Microsoft Word or LibreOffice to be installed."
        )

    if ext in (".txt", ".md"):
        return src.read_text(encoding="utf-8", errors="replace")

    if ext in (".html", ".htm"):
        return _strip_html(src.read_text(encoding="utf-8", errors="replace"))

    if ext == ".rtf":
        return _extract_plain_text_from_rtf(src.read_text(encoding="utf-8", errors="replace"))

    if ext in (".xlsx", ".xls"):
        rows = _read_spreadsheet_rows(src)
        return "\n".join("\t".join(str(c) for c in r) for r in rows)

    if ext == ".csv":
        with src.open("r", encoding="utf-8-sig", newline="") as fh:
            return "\n".join("\t".join(r) for r in csv.reader(fh))

    if ext in (".pptx", ".ppt"):
        if ext == ".ppt":
            with tempfile.TemporaryDirectory(prefix="fily_ppt_") as tmpdir:
                tmp_pptx = Path(tmpdir) / "out.pptx"
                if _convert_with_libreoffice(src, "pptx", tmp_pptx):
                    src = tmp_pptx
                else:
                    raise ConversionError(
                        "Legacy .ppt files require Microsoft PowerPoint or LibreOffice to be installed."
                    )
        from pptx import Presentation

        prs = Presentation(str(src))
        out = []
        for idx, slide in enumerate(prs.slides, start=1):
            lines = [f"--- Slide {idx} ---"]
            for shape in slide.shapes:
                if shape.has_text_frame:
                    txt = shape.text_frame.text.strip()
                    if txt:
                        lines.append(txt)
            out.append("\n".join(lines))
        return "\n\n".join(out).strip()

    raise ConversionError(f"Unsupported input format: {ext}")


def _read_spreadsheet_rows(input_path: str | Path) -> list[list[str]]:
    src = Path(input_path)
    ext = src.suffix.lower()
    if ext == ".csv":
        with src.open("r", encoding="utf-8-sig", newline="") as fh:
            return [list(row) for row in csv.reader(fh)]
    if ext == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(str(src), data_only=True, read_only=True)
        try:
            ws = wb.active
            return [["" if c is None else str(c) for c in row] for row in ws.iter_rows(values_only=True)]
        finally:
            wb.close()
    if ext == ".xls":
        with tempfile.TemporaryDirectory(prefix="fily_xls_") as tmpdir:
            tmp_xlsx = Path(tmpdir) / "out.xlsx"
            if _convert_with_libreoffice(src, "xlsx", tmp_xlsx):
                return _read_spreadsheet_rows(tmp_xlsx)
        raise ConversionError("Legacy .xls files require Microsoft Excel or LibreOffice to be installed.")
    raise ConversionError(f"Not a spreadsheet format: {ext}")


def _write_docx_from_text(text: str, output_path: Path) -> Path:
    from docx import Document

    doc = Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


def _write_html_from_text(text: str, output_path: Path, title: str = "Fily Export") -> Path:
    body_lines = "\n".join(
        f"<p>{html.escape(line)}</p>" if line.strip() else "<br/>"
        for line in text.splitlines()
    )
    doc = (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(title)}</title>"
        "<style>body{font-family:'Segoe UI',Arial,sans-serif;max-width:820px;margin:2rem auto;"
        "line-height:1.55;color:#1e293b;padding:0 1rem;}</style></head>"
        f"<body>\n{body_lines}\n</body></html>\n"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(doc, encoding="utf-8")
    return output_path


class Converter:
    """Stateless conversion helpers with clean fallbacks."""

    @staticmethod
    def convert_image(
        input_path: str | Path,
        target_format: str,
        output_path: Optional[str | Path] = None,
        *,
        strip_metadata: bool = True,
        quality: int = 92,
    ) -> Path:
        from PIL import Image, ImageOps

        src = Path(input_path)
        ext = target_format.lower().lstrip(".")
        if ext == "jpeg":
            ext = "jpg"
        out = Path(output_path) if output_path else resolve_output_path(src, f".{ext}")

        with Image.open(src) as raw:
            exif_bytes = raw.info.get("exif")
            img = ImageOps.exif_transpose(raw)
            img.load()

            if ext in ("jpg", "bmp"):
                if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                    bg = Image.new("RGB", img.size, (255, 255, 255))
                    rgba = img.convert("RGBA")
                    bg.paste(rgba, mask=rgba.getchannel("A"))
                    img = bg
                else:
                    img = img.convert("RGB")
                if ext == "jpg":
                    kwargs = {
                        "format": "JPEG",
                        "quality": quality,
                        "subsampling": 0,
                        "optimize": True,
                        "progressive": True,
                    }
                    if not strip_metadata and exif_bytes:
                        kwargs["exif"] = exif_bytes
                    img.save(out, **kwargs)
                else:
                    img.save(out, format="BMP")
            elif ext == "png":
                img.save(out, format="PNG", optimize=True, compress_level=6)
            elif ext == "webp":
                kwargs = {"format": "WEBP", "quality": quality, "method": 5}
                if not strip_metadata and exif_bytes:
                    kwargs["exif"] = exif_bytes
                img.save(out, **kwargs)
            elif ext in ("tif", "tiff"):
                img.save(out, format="TIFF", compression="tiff_deflate")
            elif ext == "gif":
                img.save(out, format="GIF")
            elif ext == "ico":
                rgba = img.convert("RGBA")
                rgba.save(
                    out,
                    format="ICO",
                    sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
                )
            else:
                raise ConversionError(f"Unsupported image target format: {ext}")
        return out

    @staticmethod
    def strip_exif(input_path: str | Path, output_path: Optional[str | Path] = None) -> Path:
        src = Path(input_path)
        out = Path(output_path) if output_path else resolve_output_path(src, src.suffix, suffix="_clean")
        return Converter.convert_image(src, src.suffix, out, strip_metadata=True, quality=95)

    @staticmethod
    def images_to_pdf(input_paths: Sequence[str | Path], output_path: Optional[str | Path] = None) -> Path:
        from PIL import Image, ImageOps

        if not input_paths:
            raise ConversionError("No images provided to convert to PDF.")
        first = Path(input_paths[0])
        suffix = "_merged" if len(input_paths) > 1 else ""
        out = Path(output_path) if output_path else resolve_output_path(first, ".pdf", suffix=suffix)

        rgb_pages = []
        try:
            for p in input_paths:
                with Image.open(p) as raw:
                    im = ImageOps.exif_transpose(raw)
                    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                        bg = Image.new("RGB", im.size, (255, 255, 255))
                        rgba = im.convert("RGBA")
                        bg.paste(rgba, mask=rgba.getchannel("A"))
                        rgb_pages.append(bg)
                    else:
                        rgb_pages.append(im.convert("RGB"))
            rgb_pages[0].save(
                str(out),
                format="PDF",
                save_all=True,
                append_images=rgb_pages[1:],
                resolution=150.0,
            )
        finally:
            for im in rgb_pages:
                try:
                    im.close()
                except Exception:
                    pass
        return out

    @staticmethod
    def to_pdf(
        input_path: str | Path,
        output_path: Optional[str | Path] = None,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> Path:
        src = Path(input_path)
        ext = src.suffix.lower()
        out = Path(output_path) if output_path else resolve_output_path(src, ".pdf", suffix="")

        if progress_cb:
            progress_cb(15, "Preparing PDF conversion...")

        if ext in IMAGE_EXTS:
            result = Converter.images_to_pdf([src], out)
            if progress_cb:
                progress_cb(100, "Done")
            return result

        if ext == ".pdf":
            return Converter.compress_pdf(src, out)

        if ext in (".docx", ".doc", ".rtf"):
            # 1. MS Word COM
            if _convert_word_com(src, out, 17):
                if progress_cb:
                    progress_cb(100, "Done")
                return out
            # 2. LibreOffice headless
            if _convert_with_libreoffice(src, "pdf", out):
                if progress_cb:
                    progress_cb(100, "Done")
                return out
            # 3. Pure-Python fallback (not available for legacy binary .doc)
            if ext == ".doc":
                raise ConversionError(
                    "Legacy binary .doc files require Microsoft Word or LibreOffice to convert to PDF."
                )
            text = _read_document_text(src)
            _write_text_pdf(text.splitlines(), out, title=src.stem)
            if progress_cb:
                progress_cb(100, "Done")
            return out

        if ext in (".txt", ".md", ".html", ".htm"):
            text = _read_document_text(src)
            _write_text_pdf(text.splitlines(), out, title=src.stem)
            if progress_cb:
                progress_cb(100, "Done")
            return out

        if ext in SHEET_EXTS:
            if _convert_excel_com(src, out) or _convert_with_libreoffice(src, "pdf", out):
                if progress_cb:
                    progress_cb(100, "Done")
                return out
            rows = _read_spreadsheet_rows(src)
            _write_table_pdf(rows, out, title=src.stem)
            if progress_cb:
                progress_cb(100, "Done")
            return out

        if ext in SLIDE_EXTS:
            if _convert_ppt_com(src, out, 32) or _convert_with_libreoffice(src, "pdf", out):
                if progress_cb:
                    progress_cb(100, "Done")
                return out
            if ext == ".ppt":
                raise ConversionError(
                    "Legacy .ppt files require Microsoft PowerPoint or LibreOffice to convert to PDF."
                )
            text = _read_document_text(src)
            _write_text_pdf(text.splitlines(), out, title=src.stem)
            if progress_cb:
                progress_cb(100, "Done")
            return out

        raise ConversionError(f"Cannot convert '{ext}' to PDF.")

    @staticmethod
    def pdf_to_images(
        input_path: str | Path,
        output_dir: Optional[str | Path] = None,
        format: str = "png",
        dpi: int = 160,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> List[Path]:
        import pymupdf as fitz
        from PIL import Image

        src = Path(input_path)
        ext = format.lower().lstrip(".")
        if ext == "jpeg":
            ext = "jpg"
        target_dir = Path(output_dir) if output_dir else resolve_output_dir(src, suffix=f"_{ext}")
        target_dir.mkdir(parents=True, exist_ok=True)

        doc = _open_pdf_safe(src)
        paths: List[Path] = []
        try:
            total = doc.page_count
            zoom = dpi / 72.0
            mat = fitz.Matrix(zoom, zoom)
            for idx, page in enumerate(doc):
                pix = page.get_pixmap(matrix=mat, alpha=False)
                out = target_dir / f"{src.stem}_page_{idx + 1:03d}.{ext}"
                if ext in ("png", "jpg"):
                    pix.save(str(out))
                else:
                    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    if ext == "webp":
                        im.save(out, format="WEBP", quality=90, method=5)
                    elif ext in ("tif", "tiff"):
                        im.save(out, format="TIFF", compression="tiff_deflate")
                    else:
                        im.save(out)
                    im.close()
                paths.append(out)
                if progress_cb:
                    progress_cb(int((idx + 1) / total * 100), f"Rendered page {idx + 1}/{total}")
        finally:
            doc.close()
        return paths

    @staticmethod
    def pdf_to_txt(input_path: str | Path, output_path: Optional[str | Path] = None) -> Path:
        src = Path(input_path)
        out = Path(output_path) if output_path else resolve_output_path(src, ".txt", suffix="")
        doc = _open_pdf_safe(src)
        try:
            chunks = [page.get_text("text") for page in doc]
        finally:
            doc.close()
        out.write_text("\n\n".join(chunks), encoding="utf-8")
        return out

    @staticmethod
    def pdf_to_html(input_path: str | Path, output_path: Optional[str | Path] = None) -> Path:
        src = Path(input_path)
        out = Path(output_path) if output_path else resolve_output_path(src, ".html", suffix="")
        doc = _open_pdf_safe(src)
        try:
            sections = [page.get_text("html") for page in doc]
        finally:
            doc.close()
        wrapped = (
            "<!doctype html><html><head><meta charset='utf-8'>"
            f"<title>{html.escape(src.stem)}</title></head><body>\n"
            + "\n<hr/>\n".join(sections)
            + "\n</body></html>"
        )
        out.write_text(wrapped, encoding="utf-8")
        return out

    @staticmethod
    def pdf_to_md(input_path: str | Path, output_path: Optional[str | Path] = None) -> Path:
        src = Path(input_path)
        out = Path(output_path) if output_path else resolve_output_path(src, ".md", suffix="")
        doc = _open_pdf_safe(src)
        try:
            parts = []
            for idx, page in enumerate(doc, start=1):
                parts.append(f"## Page {idx}\n\n{page.get_text('text').strip()}")
        finally:
            doc.close()
        out.write_text("\n\n---\n\n".join(parts), encoding="utf-8")
        return out

    @staticmethod
    def pdf_to_rtf(input_path: str | Path, output_path: Optional[str | Path] = None) -> Path:
        src = Path(input_path)
        out = Path(output_path) if output_path else resolve_output_path(src, ".rtf", suffix="")
        text = _read_document_text(src)
        out.write_text(_text_to_rtf(text), encoding="utf-8")
        return out

    @staticmethod
    def pdf_to_docx(
        input_path: str | Path,
        output_path: Optional[str | Path] = None,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> Path:
        src = Path(input_path)
        out = Path(output_path) if output_path else resolve_output_path(src, ".docx", suffix="")
        # Validate PDF (handles password-protected cleanly) before invoking pdf2docx
        check_doc = _open_pdf_safe(src)
        check_doc.close()

        if progress_cb:
            progress_cb(20, "Converting PDF layout to DOCX...")
        try:
            from pdf2docx import Converter as PDF2DocxConverter

            cv = PDF2DocxConverter(str(src))
            try:
                cv.convert(str(out))
            finally:
                cv.close()
            if progress_cb:
                progress_cb(100, "Done")
            return out
        except Exception:
            # Safe fallback: PyMuPDF text extraction into python-docx
            text = _read_document_text(src)
            _write_docx_from_text(text, out)
            if progress_cb:
                progress_cb(100, "Done (text fallback)")
            return out

    @staticmethod
    def pdf_to_doc(input_path: str | Path, output_path: Optional[str | Path] = None) -> Path:
        src = Path(input_path)
        out = Path(output_path) if output_path else resolve_output_path(src, ".doc", suffix="")
        with tempfile.TemporaryDirectory(prefix="fily_p2d_") as tmpdir:
            tmp_docx = Path(tmpdir) / f"{src.stem}.docx"
            Converter.pdf_to_docx(src, tmp_docx)
            if _convert_word_com(tmp_docx, out, 0) or _convert_with_libreoffice(tmp_docx, "doc", out):
                return out
        raise ConversionError(
            "Converting to legacy .doc requires Microsoft Word or LibreOffice. "
            "Use DOCX instead for offline conversion."
        )

    @staticmethod
    def pdf_to_pptx(
        input_path: str | Path,
        output_path: Optional[str | Path] = None,
        dpi: int = 150,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> Path:
        import io
        import pymupdf as fitz
        from pptx import Presentation
        from pptx.util import Inches

        src = Path(input_path)
        out = Path(output_path) if output_path else resolve_output_path(src, ".pptx", suffix="")
        doc = _open_pdf_safe(src)
        try:
            first_rect = doc[0].rect
            prs = Presentation()
            prs.slide_width = Inches(first_rect.width / 72.0)
            prs.slide_height = Inches(first_rect.height / 72.0)
            blank_layout = prs.slide_layouts[6]

            total = doc.page_count
            zoom = dpi / 72.0
            mat = fitz.Matrix(zoom, zoom)
            for idx, page in enumerate(doc):
                pix = page.get_pixmap(matrix=mat, alpha=False)
                stream = io.BytesIO(pix.tobytes("png"))
                slide = prs.slides.add_slide(blank_layout)
                slide.shapes.add_picture(
                    stream,
                    left=0,
                    top=0,
                    width=prs.slide_width,
                    height=prs.slide_height,
                )
                if progress_cb:
                    progress_cb(int((idx + 1) / total * 100), f"Building slide {idx + 1}/{total}")
            prs.save(str(out))
        finally:
            doc.close()
        return out

    @staticmethod
    def pdf_to_xlsx(
        input_path: str | Path,
        output_path: Optional[str | Path] = None,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> Path:
        import openpyxl

        src = Path(input_path)
        out = Path(output_path) if output_path else resolve_output_path(src, ".xlsx", suffix="")
        doc = _open_pdf_safe(src)
        wb = openpyxl.Workbook()
        # Remove default empty sheet only if we create page/table sheets
        default_ws = wb.active
        wrote_table = False

        try:
            total = doc.page_count
            for idx, page in enumerate(doc, start=1):
                tables = []
                if hasattr(page, "find_tables"):
                    try:
                        found = page.find_tables()
                        tables = getattr(found, "tables", []) or []
                    except Exception:
                        tables = []

                if tables:
                    for t_idx, tbl in enumerate(tables, start=1):
                        ws = wb.create_sheet(title=f"P{idx}_T{t_idx}"[:31])
                        for row in tbl.extract():
                            ws.append(["" if c is None else str(c) for c in row])
                        wrote_table = True
                if progress_cb:
                    progress_cb(int(idx / total * 90), f"Scanning page {idx}/{total}")

            if not wrote_table:
                default_ws.title = "Extracted Text"
                for idx, page in enumerate(doc, start=1):
                    default_ws.append([f"Page {idx}"])
                    for line in page.get_text("text").splitlines():
                        cols = [c.strip() for c in re.split(r"\t+|\s{2,}", line.strip()) if c.strip()]
                        if cols:
                            default_ws.append(cols)
            else:
                wb.remove(default_ws)
            wb.save(str(out))
        finally:
            doc.close()
            wb.close()
        if progress_cb:
            progress_cb(100, "Done")
        return out

    @staticmethod
    def merge_pdfs(input_paths: Sequence[str | Path], output_path: Optional[str | Path] = None) -> Path:
        import pymupdf as fitz

        if len(input_paths) < 2:
            raise ConversionError("Select at least 2 PDF files to merge.")
        out = Path(output_path) if output_path else resolve_output_path(input_paths[0], ".pdf", suffix="_merged")
        merged = fitz.open()
        try:
            for p in input_paths:
                src_doc = _open_pdf_safe(p)
                try:
                    merged.insert_pdf(src_doc)
                finally:
                    src_doc.close()
            merged.save(str(out), garbage=3, deflate=True)
        finally:
            merged.close()
        return out

    @staticmethod
    def split_pdf(
        input_path: str | Path,
        output_dir: Optional[str | Path] = None,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> List[Path]:
        import pymupdf as fitz

        src = Path(input_path)
        target_dir = Path(output_dir) if output_dir else resolve_output_dir(src, suffix="_split")
        target_dir.mkdir(parents=True, exist_ok=True)
        doc = _open_pdf_safe(src)
        outputs: List[Path] = []
        try:
            total = doc.page_count
            for i in range(total):
                single = fitz.open()
                try:
                    single.insert_pdf(doc, from_page=i, to_page=i)
                    out = target_dir / f"{src.stem}_page_{i + 1:03d}.pdf"
                    single.save(str(out), garbage=3, deflate=True)
                    outputs.append(out)
                finally:
                    single.close()
                if progress_cb:
                    progress_cb(int((i + 1) / total * 100), f"Split page {i + 1}/{total}")
        finally:
            doc.close()
        return outputs

    @staticmethod
    def compress_pdf(input_path: str | Path, output_path: Optional[str | Path] = None) -> Path:
        src = Path(input_path)
        out = Path(output_path) if output_path else resolve_output_path(src, ".pdf", suffix="_compressed")
        doc = _open_pdf_safe(src)
        try:
            doc.save(str(out), garbage=4, deflate=True, clean=True)
        finally:
            doc.close()
        return out

    @staticmethod
    def convert_document(
        input_path: str | Path,
        target_format: str,
        output_path: Optional[str | Path] = None,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> Path | List[Path]:
        src = Path(input_path)
        ext = src.suffix.lower()
        target = target_format.lower().lstrip(".")
        if target == "jpeg":
            target = "jpg"

        if target == "pdf":
            return Converter.to_pdf(src, output_path, progress_cb=progress_cb)

        if target in ("png", "jpg", "webp"):
            if ext == ".pdf":
                return Converter.pdf_to_images(src, format=target, progress_cb=progress_cb)
            # Route non-PDF docs/sheets/slides through a temporary PDF first
            with tempfile.TemporaryDirectory(prefix="fily_img_") as tmpdir:
                tmp_pdf = Path(tmpdir) / f"{src.stem}.pdf"
                Converter.to_pdf(src, tmp_pdf, progress_cb=progress_cb)
                return Converter.pdf_to_images(tmp_pdf, output_dir=resolve_output_dir(src, f"_{target}"), format=target)

        if target == "txt":
            out = Path(output_path) if output_path else resolve_output_path(src, ".txt", suffix="")
            if ext == ".pdf":
                return Converter.pdf_to_txt(src, out)
            text = _read_document_text(src)
            out.write_text(text, encoding="utf-8")
            return out

        if target == "md":
            out = Path(output_path) if output_path else resolve_output_path(src, ".md", suffix="")
            if ext == ".pdf":
                return Converter.pdf_to_md(src, out)
            text = _read_document_text(src)
            out.write_text(text, encoding="utf-8")
            return out

        if target == "html":
            out = Path(output_path) if output_path else resolve_output_path(src, ".html", suffix="")
            if ext == ".pdf":
                return Converter.pdf_to_html(src, out)
            if ext in SHEET_EXTS:
                rows = _read_spreadsheet_rows(src)
                trs = []
                for r_i, row in enumerate(rows):
                    tag = "th" if r_i == 0 else "td"
                    cells = "".join(f"<{tag}>{html.escape(str(c))}</{tag}>" for c in row)
                    trs.append(f"<tr>{cells}</tr>")
                doc = (
                    "<!doctype html><html><head><meta charset='utf-8'>"
                    f"<title>{html.escape(src.stem)}</title>"
                    "<style>table{border-collapse:collapse;font-family:'Segoe UI',sans-serif;}"
                    "th,td{border:1px solid #cbd5e1;padding:6px 10px;text-align:left;}"
                    "th{background:#eef2ff;}</style></head><body><table>"
                    + "\n".join(trs)
                    + "</table></body></html>"
                )
                out.write_text(doc, encoding="utf-8")
                return out
            text = _read_document_text(src)
            return _write_html_from_text(text, out, title=src.stem)

        if target == "rtf":
            out = Path(output_path) if output_path else resolve_output_path(src, ".rtf", suffix="")
            if ext in (".docx", ".doc") and (
                _convert_word_com(src, out, 6) or _convert_with_libreoffice(src, "rtf", out)
            ):
                return out
            text = _read_document_text(src)
            out.write_text(_text_to_rtf(text), encoding="utf-8")
            return out

        if target == "docx":
            out = Path(output_path) if output_path else resolve_output_path(src, ".docx", suffix="")
            if ext == ".pdf":
                return Converter.pdf_to_docx(src, out, progress_cb=progress_cb)
            if ext == ".doc":
                if _convert_word_com(src, out, 16) or _convert_with_libreoffice(src, "docx", out):
                    return out
                raise ConversionError(
                    "Legacy binary .doc files require Microsoft Word or LibreOffice to convert to DOCX."
                )
            text = _read_document_text(src)
            return _write_docx_from_text(text, out)

        if target == "doc":
            return Converter.pdf_to_doc(src, output_path) if ext == ".pdf" else _convert_to_doc_generic(src, output_path)

        if target == "csv":
            out = Path(output_path) if output_path else resolve_output_path(src, ".csv", suffix="")
            rows = _read_spreadsheet_rows(src)
            with out.open("w", encoding="utf-8-sig", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerows(rows)
            return out

        if target == "xlsx":
            if ext == ".pdf":
                return Converter.pdf_to_xlsx(src, output_path, progress_cb=progress_cb)
            import openpyxl

            out = Path(output_path) if output_path else resolve_output_path(src, ".xlsx", suffix="")
            rows = _read_spreadsheet_rows(src)
            wb = openpyxl.Workbook()
            ws = wb.active
            for r in rows:
                ws.append(r)
            wb.save(str(out))
            wb.close()
            return out

        if target == "pptx":
            if ext == ".pdf":
                return Converter.pdf_to_pptx(src, output_path, progress_cb=progress_cb)
            raise ConversionError(f"Cannot convert '{ext}' to PPTX directly.")

        if target == "tiff":
            if ext == ".pdf":
                return Converter.pdf_to_images(src, format="tiff", progress_cb=progress_cb)
            if ext in IMAGE_EXTS:
                return Converter.convert_image(src, "tiff", output_path)

        raise ConversionError(f"Unsupported conversion: {ext} -> .{target}")


def _convert_to_doc_generic(src: Path, output_path: Optional[str | Path]) -> Path:
    out = Path(output_path) if output_path else resolve_output_path(src, ".doc", suffix="")
    if _convert_word_com(src, out, 0) or _convert_with_libreoffice(src, "doc", out):
        return out
    raise ConversionError(
        "Converting to legacy .doc requires Microsoft Word or LibreOffice. "
        "Please export as DOCX instead."
    )
