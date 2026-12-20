"""Exact circular frosted-glass radial donut pie-menu (modeled after Filee UI).

CRITICAL PERFORMANCE RULE: Only PyQt6 + stdlib imported at module top level.
All conversion/compression/editor modules are imported lazily when clicked.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from PyQt6.QtCore import QPointF, QRectF, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QWheelEvent,
)
from PyQt6.QtWidgets import QWidget

from core.config import config
from core.worker import Worker
from ui.theme import get_theme
from ui.toast import reveal_in_folder, show_toast

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif", ".gif", ".ico"}
DOC_EXTS = {".doc", ".docx", ".txt", ".rtf", ".md", ".html", ".htm"}
SHEET_EXTS = {".xlsx", ".xls", ".csv"}
SLIDE_EXTS = {".pptx", ".ppt"}


@dataclass
class RadialWedge:
    label: str
    sub_label: str = ""
    icon_kind: str = ""  # "image", "doc", "sheet", "slide", "pdf", "compress", "crop", "highlight", "blur", "more", "settings", "folder", "merge", "split", "exif"
    action_id: str = ""
    preview: str = ""
    disabled: bool = False
    sub_menu: Optional[List["RadialWedge"]] = None
    scale: float = 0.0  # animated outward offset in pixels


def _classify_files(files: Sequence[str]) -> tuple[str, str, str]:
    """Return (category, badge_type, common_ext).
    category: "pdf" | "image" | "doc" | "sheet" | "slide" | "mixed"
    """
    if not files:
        return "mixed", "Files", ""
    exts = [Path(f).suffix.lower() for f in files]
    unique = set(exts)
    if len(unique) == 1:
        ext = exts[0]
        label = ext.lstrip(".").upper() or "FILE"
        if ext == ".pdf":
            return "pdf", "PDF", ext
        if ext in IMAGE_EXTS:
            return "image", label, ext
        if ext in DOC_EXTS:
            return "doc", label, ext
        if ext in SHEET_EXTS:
            return "sheet", label, ext
        if ext in SLIDE_EXTS:
            return "slide", label, ext
        return "mixed", label, ext

    if all(e in IMAGE_EXTS for e in exts):
        return "image", "Images", ""
    if all(e in DOC_EXTS for e in exts):
        return "doc", "Docs", ""
    if all(e in SHEET_EXTS for e in exts):
        return "sheet", "Sheets", ""
    if all(e in SLIDE_EXTS for e in exts):
        return "slide", "Slides", ""
    return "mixed", "Mixed", ""


class FilyRadialMenu(QWidget):
    """Frameless translucent 8-wedge circular donut menu floating over Explorer."""

    closed = pyqtSignal()

    CANVAS_SIZE = 468
    HUB_RADIUS = 88.0
    INNER_RADIUS = 99.0
    OUTER_RADIUS = 212.0
    GAP_PX = 6.0
    HOVER_PUSH = 6.5

    def __init__(self, files: Sequence[str]) -> None:
        super().__init__()
        self.files: List[str] = [str(Path(f)) for f in files if f]
        self.center = QPointF(self.CANVAS_SIZE / 2.0, self.CANVAS_SIZE / 2.0)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(self.CANVAS_SIZE, self.CANVAS_SIZE)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.hovered_index: int = -1
        self._dragging_hub = False
        self._drag_offset = QPointF(0, 0)
        self._processing = False
        self._progress = 0.0
        self._spinner_angle = 0.0
        self._status_text = ""
        self._worker: Optional[Worker] = None
        self._child_windows: List[QWidget] = []

        self._ring_stack: List[tuple[List[RadialWedge], str]] = []
        self.wedges: List[RadialWedge] = []
        self._current_ring_title = ""

        self._theme = get_theme()
        self._build_context_menu()

        # Smooth 60 FPS hover & progress arc animation timer
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._tick_animation)
        self._anim_timer.start()

        self.move_to_cursor()

    def add_files(self, new_files: Sequence[str]) -> None:
        existing = {str(Path(f).resolve()) if Path(f).exists() else f for f in self.files}
        changed = False
        for nf in new_files:
            key = str(Path(nf).resolve()) if Path(nf).exists() else nf
            if key not in existing:
                self.files.append(nf)
                existing.add(key)
                changed = True
        if changed:
            self._ring_stack.clear()
            self._build_context_menu()
            self.update()

    def move_to_cursor(self) -> None:
        cursor_pos = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor_pos) or QGuiApplication.primaryScreen()
        x = cursor_pos.x() - self.CANVAS_SIZE // 2
        y = cursor_pos.y() - self.CANVAS_SIZE // 2
        if screen is not None:
            geo = screen.availableGeometry()
            x = max(geo.left(), min(geo.right() - self.CANVAS_SIZE, x))
            y = max(geo.top(), min(geo.bottom() - self.CANVAS_SIZE, y))
        self.move(x, y)

    def _build_context_menu(self) -> None:
        cat, _, common_ext = _classify_files(self.files)
        count = len(self.files)
        enable_hwp = bool(config.get("enable_hwp", False))

        if cat == "pdf":
            more_wedges = [
                RadialWedge("DOC", "Word 97", "doc", "to_doc", "→ Convert to DOC"),
                RadialWedge("HTML", "Web page", "doc", "to_html", "→ Convert to HTML"),
                RadialWedge("MD", "Markdown", "doc", "to_md", "→ Convert to MD"),
                RadialWedge("RTF", "Rich text", "doc", "to_rtf", "→ Convert to RTF"),
                RadialWedge("TIFF", "Lossless", "image", "to_tiff", "→ Convert to TIFF"),
                RadialWedge("Merge", "PDFs", "merge", "merge_pdf", "→ Merge PDFs", disabled=count < 2),
                RadialWedge("Split", "Pages", "split", "split_pdf", "→ Split into pages"),
                RadialWedge("Compress", "Smaller PDF", "compress", "compress_pdf", "→ Compress PDF"),
            ]
            if enable_hwp:
                more_wedges[4] = RadialWedge("HWP", "Hancom", "doc", "to_hwp", "→ HWP (requires Word/LO)")

            if count > 1:
                self.wedges = [
                    RadialWedge("Merge PDF", f"{count} files", "merge", "merge_pdf", "→ Merge PDFs"),
                    RadialWedge("PNG", "Pages", "image", "to_png", "→ Convert to PNG"),
                    RadialWedge("JPG", "Pages", "image", "to_jpg", "→ Convert to JPG"),
                    RadialWedge("DOCX", "Word", "doc", "to_docx", "→ Convert to DOCX"),
                    RadialWedge("XLSX", "Tables", "sheet", "to_xlsx", "→ Extract to XLSX"),
                    RadialWedge("PPTX", "slides", "slide", "to_pptx", "→ PDF to PPTX"),
                    RadialWedge("TXT", "Plain text", "doc", "to_txt", "→ Extract TXT"),
                    RadialWedge("More ▸", "8 tools", "more", "more", "Open more tools", sub_menu=more_wedges),
                ]
            else:
                self.wedges = [
                    RadialWedge("PNG", "Pages", "image", "to_png", "→ Convert to PNG"),
                    RadialWedge("JPG", "Pages", "image", "to_jpg", "→ Convert to JPG"),
                    RadialWedge("DOCX", "Word", "doc", "to_docx", "→ Convert to DOCX"),
                    RadialWedge("XLSX", "Tables", "sheet", "to_xlsx", "→ Extract to XLSX"),
                    RadialWedge("PPTX", "(slides)", "slide", "to_pptx", "→ Convert to PPTX"),
                    RadialWedge("TXT", "Plain text", "doc", "to_txt", "→ Convert to TXT"),
                    RadialWedge("WEBP", "Pages", "image", "to_webp", "→ Convert to WEBP"),
                    RadialWedge("More ▸", "More", "more", "more", "Open more tools", sub_menu=more_wedges),
                ]
            return

        if cat == "doc":
            self.wedges = [
                RadialWedge("PDF", "Document", "pdf", "to_pdf", "→ Convert to PDF"),
                RadialWedge("TXT", "Plain text", "doc", "to_txt", "→ Convert to TXT"),
                RadialWedge("DOCX", "Re-save" if common_ext == ".docx" else "Word", "doc", "to_docx", "→ Convert to DOCX"),
                RadialWedge("MD", "Markdown", "doc", "to_md", "→ Convert to MD"),
                RadialWedge("HTML", "Web page", "doc", "to_html", "→ Convert to HTML"),
                RadialWedge("RTF", "Rich text", "doc", "to_rtf", "→ Convert to RTF"),
                RadialWedge("PNG", "Pages", "image", "to_png", "→ Render as PNG"),
                RadialWedge("JPG", "Pages", "image", "to_jpg", "→ Render as JPG"),
            ]
            return

        if cat == "sheet":
            more_wedges = [
                RadialWedge("Open Dir", "Explorer", "folder", "open_folder", "Open containing folder"),
                RadialWedge("Settings", "Prefs", "settings", "settings", "Open Fily Settings"),
            ]
            self.wedges = [
                RadialWedge("PDF", "Table", "pdf", "to_pdf", "→ Export as PDF"),
                RadialWedge("CSV", "Comma sep", "sheet", "to_csv", "→ Convert to CSV"),
                RadialWedge("XLSX", "Workbook", "sheet", "to_xlsx", "→ Convert to XLSX"),
                RadialWedge("TXT", "Tab text", "doc", "to_txt", "→ Export as TXT"),
                RadialWedge("HTML", "Web table", "doc", "to_html", "→ Export as HTML"),
                RadialWedge("PNG", "Render", "image", "to_png", "→ Render as PNG"),
                RadialWedge("Open Dir", "Explorer", "folder", "open_folder", "Open folder"),
                RadialWedge("Settings", "Prefs", "settings", "settings", "Open Settings", sub_menu=None),
            ]
            return

        if cat == "slide":
            self.wedges = [
                RadialWedge("PDF", "Slides", "pdf", "to_pdf", "→ Export to PDF"),
                RadialWedge("PNG", "Images", "image", "to_png", "→ Export PNG slides"),
                RadialWedge("JPG", "Images", "image", "to_jpg", "→ Export JPG slides"),
                RadialWedge("TXT", "Notes/Text", "doc", "to_txt", "→ Extract text"),
                RadialWedge("WEBP", "Images", "image", "to_webp", "→ Export WEBP slides"),
                RadialWedge("HTML", "Outline", "doc", "to_html", "→ Export HTML"),
                RadialWedge("Open Dir", "Explorer", "folder", "open_folder", "Open folder"),
                RadialWedge("Settings", "Prefs", "settings", "settings", "Open Settings"),
            ]
            return

        if cat == "image":
            src_ext = common_ext.lstrip(".")
            if src_ext == "jpeg":
                src_ext = "jpg"

            more_wedges = [
                RadialWedge("WEBP", "Modern", "image", "img_webp", "→ Convert to WEBP"),
                RadialWedge("BMP", "Bitmap", "image", "img_bmp", "→ Convert to BMP"),
                RadialWedge("TIFF", "Lossless", "image", "img_tiff", "→ Convert to TIFF"),
                RadialWedge("ICO", "Win Icon", "image", "img_ico", "→ Convert to ICO"),
                RadialWedge("GIF", "Graphics", "image", "img_gif", "→ Convert to GIF"),
                RadialWedge("Merge→PDF", f"{count} imgs", "merge", "images_to_pdf", "→ Merge images to PDF"),
                RadialWedge("Strip EXIF", "Clean", "exif", "strip_exif", "→ Remove metadata"),
                RadialWedge("Settings", "Prefs", "settings", "settings", "Open Settings"),
            ]
            png_label = "Optimize" if src_ext == "png" else "To PNG"
            png_act = "compress" if src_ext == "png" else "img_png"
            png_prev = "→ Optimize PNG" if src_ext == "png" else "→ Convert to PNG"

            jpg_label = "Optimize" if src_ext == "jpg" else "To JPG"
            jpg_act = "compress" if src_ext == "jpg" else "img_jpg"
            jpg_prev = "→ Optimize JPG" if src_ext == "jpg" else "→ Convert to JPG"

            pdf_label = "Merge→PDF" if count > 1 else "To PDF"
            pdf_prev = "→ Merge images to PDF" if count > 1 else "→ Convert to PDF"

            self.wedges = [
                RadialWedge("Compress", "Lossless", "compress", "compress", "→ Open Compressor"),
                RadialWedge("Crop", "Trim", "crop", "edit_crop", "→ Open Crop Editor"),
                RadialWedge("Highlight", "Marker", "highlight", "edit_highlight", "→ Open Highlighter"),
                RadialWedge("Blur", "Redact", "blur", "edit_blur", "→ Open Blur / Redact"),
                RadialWedge(pdf_label, "Document", "pdf", "images_to_pdf", pdf_prev),
                RadialWedge(png_label, "Image", "image", png_act, png_prev),
                RadialWedge(jpg_label, "Image", "image", jpg_act, jpg_prev),
                RadialWedge("More ▸", "More", "more", "more", "Open more formats", sub_menu=more_wedges),
            ]
            return

        # Mixed files fallback
        self.wedges = [
            RadialWedge("PDF", "Convert", "pdf", "to_pdf", "→ Convert to PDF"),
            RadialWedge("PNG", "Convert", "image", "to_png", "→ Convert to PNG"),
            RadialWedge("JPG", "Convert", "image", "to_jpg", "→ Convert to JPG"),
            RadialWedge("TXT", "Extract", "doc", "to_txt", "→ Extract text"),
            RadialWedge("Merge PDF", "If PDFs", "merge", "merge_pdf", "→ Merge PDFs"),
            RadialWedge("Compress", "Images", "compress", "compress", "→ Compress images"),
            RadialWedge("Open Dir", "Explorer", "folder", "open_folder", "Open folder"),
            RadialWedge("Settings", "Prefs", "settings", "settings", "Open Settings"),
        ]

    # ---------- Geometry & Painting ----------

    def _wedge_path(self, index: int, count: int, outer_r: float) -> QPainterPath:
        span_deg = 360.0 / max(1, count)
        mid_deg = -90.0 + index * span_deg + span_deg / 2.0
        half_span = span_deg / 2.0

        outer_gap_deg = math.degrees(self.GAP_PX / max(1.0, outer_r))
        inner_gap_deg = math.degrees(self.GAP_PX / max(1.0, self.INNER_RADIUS))

        # Qt arc angles: 0 deg = 3 o'clock, counter-clockwise positive
        outer_start_qt = -(mid_deg - half_span + outer_gap_deg / 2.0)
        outer_sweep_qt = -(span_deg - outer_gap_deg)
        inner_start_qt = -(mid_deg + half_span - inner_gap_deg / 2.0)
        inner_sweep_qt = span_deg - inner_gap_deg

        outer_rect = QRectF(
            self.center.x() - outer_r,
            self.center.y() - outer_r,
            outer_r * 2.0,
            outer_r * 2.0,
        )
        inner_rect = QRectF(
            self.center.x() - self.INNER_RADIUS,
            self.center.y() - self.INNER_RADIUS,
            self.INNER_RADIUS * 2.0,
            self.INNER_RADIUS * 2.0,
        )

        path = QPainterPath()
        path.arcMoveTo(outer_rect, outer_start_qt)
        path.arcTo(outer_rect, outer_start_qt, outer_sweep_qt)
        path.arcTo(inner_rect, inner_start_qt, inner_sweep_qt)
        path.closeSubpath()
        return path

    def _tick_animation(self) -> None:
        needs_repaint = False
        for i, w in enumerate(self.wedges):
            target = self.HOVER_PUSH if (i == self.hovered_index and not w.disabled) else 0.0
            diff = target - w.scale
            if abs(diff) > 0.15:
                w.scale += diff * 0.28
                needs_repaint = True
            elif w.scale != target:
                w.scale = target
                needs_repaint = True

        if self._processing:
            self._spinner_angle = (self._spinner_angle + 6.0) % 360.0
            needs_repaint = True

        if needs_repaint:
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        theme = self._theme
        count = len(self.wedges)

        # Draw subtle soft drop shadows behind wedges and hub
        shadow_color = QColor(0, 0, 0, 42 if not theme.is_dark else 85)
        for i, wedge in enumerate(self.wedges):
            outer_r = self.OUTER_RADIUS + wedge.scale
            s_path = self._wedge_path(i, count, outer_r).translated(0, 4)
            painter.fillPath(s_path, QBrush(shadow_color))

        # Draw wedges
        for i, wedge in enumerate(self.wedges):
            self._draw_wedge(painter, i, count, wedge)

        # Draw hub shadow + frosted hub circle
        hub_shadow = QRectF(
            self.center.x() - self.HUB_RADIUS,
            self.center.y() - self.HUB_RADIUS + 4,
            self.HUB_RADIUS * 2.0,
            self.HUB_RADIUS * 2.0,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 48 if not theme.is_dark else 95))
        painter.drawEllipse(hub_shadow)

        self._draw_hub(painter)

    def _draw_mini_icon(self, painter: QPainter, kind: str, center: QPointF, color: QColor) -> None:
        if not kind:
            return
        painter.save()
        pen = QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        x, y = center.x(), center.y()

        if kind == "image":
            painter.drawRoundedRect(QRectF(x - 7, y - 6, 14, 12), 2, 2)
            painter.drawEllipse(QPointF(x - 3, y - 2), 1.3, 1.3)
            painter.drawLine(QPointF(x - 6, y + 4), QPointF(x - 1, y))
            painter.drawLine(QPointF(x - 1, y), QPointF(x + 2, y + 3))
            painter.drawLine(QPointF(x + 2, y + 3), QPointF(x + 6, y - 1))
        elif kind == "slide":
            painter.drawRoundedRect(QRectF(x - 8, y - 6, 16, 10), 1.5, 1.5)
            painter.drawLine(QPointF(x - 4, y + 7), QPointF(x, y + 4))
            painter.drawLine(QPointF(x + 4, y + 7), QPointF(x, y + 4))
        elif kind == "sheet":
            painter.drawRoundedRect(QRectF(x - 7, y - 6, 14, 12), 1.5, 1.5)
            painter.drawLine(QPointF(x - 7, y - 2), QPointF(x + 7, y - 2))
            painter.drawLine(QPointF(x - 2, y - 6), QPointF(x - 2, y + 6))
        elif kind in ("doc", "pdf"):
            painter.drawRoundedRect(QRectF(x - 5.5, y - 7, 11, 14), 1.5, 1.5)
            painter.drawLine(QPointF(x - 3, y - 2), QPointF(x + 3, y - 2))
            painter.drawLine(QPointF(x - 3, y + 1.5), QPointF(x + 3, y + 1.5))
            painter.drawLine(QPointF(x - 3, y + 4.5), QPointF(x + 1, y + 4.5))
        elif kind == "compress":
            painter.drawLine(QPointF(x - 6, y - 6), QPointF(x - 2, y - 2))
            painter.drawLine(QPointF(x + 6, y + 6), QPointF(x + 2, y + 2))
            painter.drawLine(QPointF(x - 2, y - 2), QPointF(x - 5, y - 2))
            painter.drawLine(QPointF(x - 2, y - 2), QPointF(x - 2, y - 5))
            painter.drawLine(QPointF(x + 2, y + 2), QPointF(x + 5, y + 2))
            painter.drawLine(QPointF(x + 2, y + 2), QPointF(x + 2, y + 5))
        elif kind == "crop":
            painter.drawLine(QPointF(x - 4, y - 7), QPointF(x - 4, y + 4))
            painter.drawLine(QPointF(x - 4, y + 4), QPointF(x + 7, y + 4))
            painter.drawLine(QPointF(x - 7, y - 4), QPointF(x + 4, y - 4))
            painter.drawLine(QPointF(x + 4, y - 4), QPointF(x + 4, y + 7))
        elif kind == "highlight":
            painter.drawLine(QPointF(x - 5, y + 4), QPointF(x + 4, y - 5))
            painter.drawLine(QPointF(x - 6, y + 6), QPointF(x + 6, y + 6))
        elif kind == "blur":
            for dx in (-4, 0, 4):
                for dy in (-4, 0, 4):
                    painter.drawPoint(QPointF(x + dx, y + dy))
        elif kind == "more":
            painter.setBrush(QBrush(color))
            painter.setPen(Qt.PenStyle.NoPen)
            for dx in (-5, 0, 5):
                painter.drawEllipse(QPointF(x + dx, y), 1.8, 1.8)
        elif kind == "folder":
            painter.drawRoundedRect(QRectF(x - 7, y - 4, 14, 10), 1.5, 1.5)
            painter.drawLine(QPointF(x - 7, y - 4), QPointF(x - 2, y - 6))
        elif kind == "settings":
            painter.drawEllipse(QPointF(x, y), 4.5, 4.5)
            painter.drawEllipse(QPointF(x, y), 1.5, 1.5)
        elif kind == "merge":
            painter.drawLine(QPointF(x - 5, y - 5), QPointF(x, y))
            painter.drawLine(QPointF(x + 5, y - 5), QPointF(x, y))
            painter.drawLine(QPointF(x, y), QPointF(x, y + 6))
        elif kind == "split":
            painter.drawLine(QPointF(x, y - 6), QPointF(x, y))
            painter.drawLine(QPointF(x, y), QPointF(x - 5, y + 5))
            painter.drawLine(QPointF(x, y), QPointF(x + 5, y + 5))
        elif kind == "exif":
            painter.drawEllipse(QPointF(x, y), 5.5, 5.5)
            painter.drawLine(QPointF(x - 4, y + 4), QPointF(x + 4, y - 4))

        painter.restore()

    def _draw_wedge(self, painter: QPainter, index: int, count: int, wedge: RadialWedge) -> None:
        theme = self._theme
        is_hovered = index == self.hovered_index and not wedge.disabled
        outer_r = self.OUTER_RADIUS + wedge.scale
        path = self._wedge_path(index, count, outer_r)

        if wedge.disabled:
            fill = QColor(*theme.wedge_dim_bg)
            border_color = QColor(*theme.wedge_border)
            text_color = QColor(theme.text_muted)
        elif is_hovered:
            fill = QColor(*theme.wedge_hover_bg)
            ar, ag, ab = theme.accent_rgb
            border_color = QColor(ar, ag, ab, 215)
            text_color = QColor(ar, ag, ab)
        else:
            fill = QColor(*theme.wedge_bg)
            border_color = QColor(*theme.wedge_border)
            text_color = QColor(theme.text_primary)

        painter.setBrush(QBrush(fill))
        painter.setPen(QPen(border_color, 1.8 if is_hovered else 1.0))
        painter.drawPath(path)

        # Position label/icon centered in wedge
        span_deg = 360.0 / max(1, count)
        mid_rad = math.radians(-90.0 + index * span_deg + span_deg / 2.0)
        mid_r = (self.INNER_RADIUS + outer_r) / 2.0
        pt = QPointF(
            self.center.x() + math.cos(mid_rad) * mid_r,
            self.center.y() + math.sin(mid_rad) * mid_r,
        )

        # Subtle key number badge near inner arc (1-8)
        if not wedge.disabled and index < 8:
            num_r = self.INNER_RADIUS + 14.0
            npt = QPointF(
                self.center.x() + math.cos(mid_rad) * num_r,
                self.center.y() + math.sin(mid_rad) * num_r,
            )
            painter.setPen(QColor(theme.text_muted))
            painter.setFont(QFont("Segoe UI", 7))
            painter.drawText(QRectF(npt.x() - 8, npt.y() - 7, 16, 14), Qt.AlignmentFlag.AlignCenter, str(index + 1))

        # Mini icon above text
        if wedge.icon_kind:
            icon_color = QColor(text_color)
            if not is_hovered and not wedge.disabled:
                icon_color.setAlpha(190)
            self._draw_mini_icon(painter, wedge.icon_kind, QPointF(pt.x(), pt.y() - 14), icon_color)
            label_y = pt.y() - 3
        else:
            label_y = pt.y() - 12

        painter.setPen(text_color)
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold if is_hovered else QFont.Weight.DemiBold))
        painter.drawText(QRectF(pt.x() - 48, label_y, 96, 18), Qt.AlignmentFlag.AlignCenter, wedge.label)

        if wedge.sub_label:
            painter.setPen(QColor(theme.text_muted))
            painter.setFont(QFont("Segoe UI", 7))
            painter.drawText(
                QRectF(pt.x() - 46, label_y + 15, 92, 13),
                Qt.AlignmentFlag.AlignCenter,
                wedge.sub_label,
            )

    def _draw_hub(self, painter: QPainter) -> None:
        theme = self._theme
        hub_rect = QRectF(
            self.center.x() - self.HUB_RADIUS,
            self.center.y() - self.HUB_RADIUS,
            self.HUB_RADIUS * 2.0,
            self.HUB_RADIUS * 2.0,
        )
        painter.setBrush(QColor(*theme.hub_bg))
        painter.setPen(QPen(QColor(*theme.hub_border), 1.4))
        painter.drawEllipse(hub_rect)

        # Progress arc around center hub during background conversion
        if self._processing:
            ar, ag, ab = theme.accent_rgb
            arc_rect = hub_rect.adjusted(-3.5, -3.5, 3.5, 3.5)
            track_pen = QPen(QColor(ar, ag, ab, 45), 4.0)
            painter.setPen(track_pen)
            painter.drawArc(arc_rect, 0, 360 * 16)

            arc_pen = QPen(QColor(ar, ag, ab, 240), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(arc_pen)
            if self._progress > 1.0:
                span = int(-self._progress / 100.0 * 360.0 * 16)
                painter.drawArc(arc_rect, 90 * 16, span)
            else:
                start = int(-self._spinner_angle * 16)
                painter.drawArc(arc_rect, start, -100 * 16)

            painter.setPen(QColor(theme.text_primary))
            painter.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
            pct_txt = f"{int(self._progress)}%" if self._progress > 0 else "Working…"
            painter.drawText(QRectF(self.center.x() - 72, self.center.y() - 18, 144, 24), Qt.AlignmentFlag.AlignCenter, pct_txt)
            painter.setPen(QColor(theme.text_muted))
            painter.setFont(QFont("Segoe UI", 8))
            painter.drawText(
                QRectF(self.center.x() - 72, self.center.y() + 8, 144, 20),
                Qt.AlignmentFlag.AlignCenter,
                self._status_text or "Processing…",
            )
            return

        # Normal hub readout
        _, badge_type, _ = _classify_files(self.files)
        title = f"{len(self.files)} × {badge_type}"
        painter.setPen(QColor(theme.text_primary))
        painter.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
        painter.drawText(
            QRectF(self.center.x() - 74, self.center.y() - 32, 148, 24),
            Qt.AlignmentFlag.AlignCenter,
            title,
        )

        # Hover preview or "Esc to close"
        if 0 <= self.hovered_index < len(self.wedges) and not self.wedges[self.hovered_index].disabled:
            hovered = self.wedges[self.hovered_index]
            ar, ag, ab = theme.accent_rgb
            painter.setPen(QColor(ar, ag, ab))
            painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            painter.drawText(
                QRectF(self.center.x() - 74, self.center.y() - 6, 148, 20),
                Qt.AlignmentFlag.AlignCenter,
                hovered.preview or hovered.label,
            )
        else:
            painter.setPen(QColor(theme.text_muted))
            painter.setFont(QFont("Segoe UI", 8))
            painter.drawText(
                QRectF(self.center.x() - 70, self.center.y() - 6, 140, 20),
                Qt.AlignmentFlag.AlignCenter,
                "Esc to close",
            )

        # Interactive back button indicator inside sub-rings
        if self._ring_stack:
            painter.setPen(QColor(theme.accent))
            painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            painter.drawText(
                QRectF(self.center.x() - 70, self.center.y() + 18, 140, 20),
                Qt.AlignmentFlag.AlignCenter,
                "↺ Tab back",
            )
        elif len(self.files) == 1:
            name = Path(self.files[0]).name
            if len(name) > 20:
                name = name[:10] + "…" + name[-8:]
            painter.setPen(QColor(theme.text_muted))
            painter.setFont(QFont("Segoe UI", 7))
            painter.drawText(
                QRectF(self.center.x() - 72, self.center.y() + 18, 144, 18),
                Qt.AlignmentFlag.AlignCenter,
                name,
            )

    # ---------- Input Handling ----------

    def _hit_test(self, pos: QPointF) -> tuple[str, int]:
        dx = pos.x() - self.center.x()
        dy = pos.y() - self.center.y()
        dist = math.hypot(dx, dy)
        if dist <= self.HUB_RADIUS:
            return "hub", -1
        if self.INNER_RADIUS <= dist <= self.OUTER_RADIUS + self.HOVER_PUSH + 6:
            angle = math.degrees(math.atan2(dy, dx)) + 90.0
            if angle < 0:
                angle += 360.0
            count = len(self.wedges)
            if count > 0:
                idx = int(angle // (360.0 / count)) % count
                return "wedge", idx
        return "outside", -1

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging_hub:
            delta = event.globalPosition() - self._drag_offset
            self.move(int(delta.x()), int(delta.y()))
            return

        zone, idx = self._hit_test(event.position())
        new_hover = idx if zone == "wedge" else -1
        if new_hover != self.hovered_index:
            self.hovered_index = new_hover
            self.update()
        if zone == "wedge" and 0 <= idx < len(self.wedges) and not self.wedges[idx].disabled:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif zone == "hub":
            self.setCursor(Qt.CursorShape.OpenHandCursor if not self._ring_stack else Qt.CursorShape.PointingHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self._close_menu()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return

        zone, idx = self._hit_test(event.position())
        if zone == "outside":
            self._close_menu()
            return
        if zone == "hub":
            self._dragging_hub = True
            self._drag_start_global = event.globalPosition()
            self._drag_offset = event.globalPosition() - self.frameGeometry().topLeft()
            return
        if zone == "wedge" and not self._processing:
            self._trigger_index(idx)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._dragging_hub:
            moved = (event.globalPosition() - self._drag_start_global).manhattanLength()
            self._dragging_hub = False
            if moved < 5 and self._ring_stack:
                self._go_back()
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if not self.wedges or self._processing:
            return
        step = -1 if event.angleDelta().y() > 0 else 1
        if self.hovered_index < 0:
            self.hovered_index = 0
        else:
            self.hovered_index = (self.hovered_index + step) % len(self.wedges)
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self._close_menu()
            return
        if key == Qt.Key.Key_Tab or key == Qt.Key.Key_Backtab:
            if self._ring_stack:
                self._go_back()
            return
        if Qt.Key.Key_1 <= key <= Qt.Key.Key_8:
            idx = key - Qt.Key.Key_1
            if idx < len(self.wedges) and not self._processing:
                self._trigger_index(idx)
            return
        if key in (Qt.Key.Key_Right, Qt.Key.Key_Down):
            if self.wedges:
                self.hovered_index = (self.hovered_index + 1) % len(self.wedges)
                self.update()
            return
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Up):
            if self.wedges:
                self.hovered_index = (self.hovered_index - 1) % len(self.wedges)
                self.update()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if 0 <= self.hovered_index < len(self.wedges) and not self._processing:
                self._trigger_index(self.hovered_index)
            return
        super().keyPressEvent(event)

    def _go_back(self) -> None:
        if not self._ring_stack:
            return
        prev_wedges, prev_title = self._ring_stack.pop()
        self.wedges = prev_wedges
        self._current_ring_title = prev_title
        for w in self.wedges:
            w.scale = 0.0
        self.hovered_index = -1
        self.update()

    def _close_menu(self) -> None:
        if self._processing and self._worker and self._worker.isRunning():
            # Keep menu alive briefly or let worker finish cleanly? Dismiss visually, keep ref.
            self.hide()
            return
        self._anim_timer.stop()
        self.closed.emit()
        self.close()

    # ---------- Action Dispatch ----------

    def _trigger_index(self, idx: int) -> None:
        if not (0 <= idx < len(self.wedges)):
            return
        wedge = self.wedges[idx]
        if wedge.disabled:
            return
        if wedge.sub_menu:
            self._ring_stack.append((self.wedges, self._current_ring_title))
            self.wedges = wedge.sub_menu
            self._current_ring_title = wedge.label
            for w in self.wedges:
                w.scale = 0.0
            self.hovered_index = -1
            self.update()
            return
        self._execute_action(wedge.action_id)

    def _open_child(self, widget: QWidget) -> None:
        self._child_windows.append(widget)
        widget.show()
        widget.raise_()
        widget.activateWindow()
        self.hide()

    def _execute_action(self, action_id: str) -> None:
        if action_id == "open_folder":
            if self.files:
                reveal_in_folder(self.files[0])
            self._close_menu()
            return

        if action_id == "settings":
            from ui.settings_dialog import SettingsDialog

            dlg = SettingsDialog()
            dlg.settings_changed.connect(self._reload_theme)
            self._open_child(dlg)
            return

        if action_id == "compress":
            from ui.compress_dialog import CompressDialog

            dlg = CompressDialog(self.files)
            self._open_child(dlg)
            return

        if action_id in ("edit_crop", "edit_highlight", "edit_blur"):
            tool_map = {"edit_crop": "crop", "edit_highlight": "highlight", "edit_blur": "blur"}
            from ui.editor_window import ImageEditorWindow

            editor = ImageEditorWindow(self.files[0], initial_tool=tool_map[action_id])
            self._open_child(editor)
            return

        if action_id == "to_hwp":
            show_toast(
                "HWP/HWPX export requires Hancom Office or LibreOffice HWP filter installed.",
                title="Fily",
                kind="info",
            )
            self._close_menu()
            return

        # Run all conversions inside a background QThread with animated progress arc
        files = list(self.files)
        strip_meta = bool(config.get("strip_metadata", True))

        def run_job(progress_cb: Optional[Callable[[int, str], None]] = None):
            from core.converter import Converter

            if action_id == "merge_pdf":
                pdfs = [f for f in files if Path(f).suffix.lower() == ".pdf"]
                return [Converter.merge_pdfs(pdfs)]

            if action_id == "images_to_pdf":
                imgs = [f for f in files if Path(f).suffix.lower() in IMAGE_EXTS]
                return [Converter.images_to_pdf(imgs)]

            if action_id == "split_pdf":
                outputs = []
                for f in files:
                    outputs.extend(Converter.split_pdf(f, progress_cb=progress_cb))
                return outputs

            if action_id == "compress_pdf":
                return [Converter.compress_pdf(f) for f in files]

            if action_id == "strip_exif":
                return [Converter.strip_exif(f) for f in files]

            if action_id.startswith("img_"):
                fmt = action_id[4:]
                out_list = []
                for i, f in enumerate(files):
                    out_list.append(Converter.convert_image(f, fmt, strip_metadata=strip_meta))
                    if progress_cb:
                        progress_cb(int((i + 1) / len(files) * 100), f"Converted {i + 1}/{len(files)}")
                return out_list

            if action_id.startswith("to_"):
                fmt = action_id[3:]
                out_list = []
                for i, f in enumerate(files):
                    res = Converter.convert_document(f, fmt, progress_cb=progress_cb)
                    if isinstance(res, list):
                        out_list.extend(res)
                    else:
                        out_list.append(res)
                return out_list

            raise RuntimeError(f"Unknown action: {action_id}")

        self._processing = True
        self._progress = 0.0
        self._status_text = "Starting…"
        self.update()

        self._worker = Worker(run_job)
        self._worker.progress.connect(self._on_progress)
        self._worker.status.connect(self._on_status)
        self._worker.finished.connect(self._on_job_done)
        self._worker.error.connect(self._on_job_error)
        self._worker.start()

    def _reload_theme(self) -> None:
        self._theme = get_theme()
        self.update()

    def _on_progress(self, value: int) -> None:
        self._progress = float(value)
        self.update()

    def _on_status(self, text: str) -> None:
        self._status_text = text[:20]
        self.update()

    def _on_job_done(self, result) -> None:
        self._processing = False
        outputs = [Path(p) for p in (result if isinstance(result, list) else [result]) if p]
        if outputs:
            first = outputs[0]
            config.set("last_output_path", str(first))
            if len(outputs) == 1:
                show_toast(
                    f"Saved: {first.name}",
                    title="Conversion Complete",
                    file_path=first,
                    kind="success",
                )
            else:
                show_toast(
                    f"Created {len(outputs)} files in {first.parent.name}",
                    title="Conversion Complete",
                    file_path=first,
                    folder_path=first.parent,
                    kind="success",
                )
        self._close_menu()

    def _on_job_error(self, message: str) -> None:
        self._processing = False
        show_toast(message, title="Fily Error", kind="error", duration_ms=7000)
        self._close_menu()
