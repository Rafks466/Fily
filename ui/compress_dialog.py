"""Compact frosted image compression popover with live in-memory preview."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PyQt6.QtCore import QPointF, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.config import config
from core.worker import Worker
from ui.theme import get_theme
from ui.toast import show_toast


def _fmt_bytes(num: int) -> str:
    val = float(max(0, num))
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024.0 or unit == "GB":
            return f"{val:.0f} B" if unit == "B" else f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} GB"


class SplitPreviewWidget(QWidget):
    """Interactive side-by-side split/zoom preview of original vs compressed."""

    def __init__(self) -> None:
        super().__init__()
        self.orig_pixmap: Optional[QPixmap] = None
        self.comp_pixmap: Optional[QPixmap] = None
        self.split_ratio = 0.5
        self.zoomed = False
        self.setMinimumHeight(170)
        self.setMaximumHeight(220)
        self.setCursor(Qt.CursorShape.SplitHCursor)

    def set_images(self, orig: QPixmap, comp: QPixmap) -> None:
        self.orig_pixmap = orig
        self.comp_pixmap = comp
        self.update()

    def toggle_zoom(self) -> None:
        self.zoomed = not self.zoomed
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.split_ratio = max(0.05, min(0.95, event.position().x() / max(1, self.width())))
            self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.split_ratio = max(0.05, min(0.95, event.position().x() / max(1, self.width())))
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = self.rect()
        painter.fillRect(rect, QColor(15, 23, 42, 40))

        if not self.orig_pixmap or not self.comp_pixmap:
            painter.setPen(QColor(148, 163, 184))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Calculating preview…")
            return

        if self.zoomed:
            target_orig = self.orig_pixmap
            target_comp = self.comp_pixmap
            cx = max(0, (target_orig.width() - rect.width()) // 2)
            cy = max(0, (target_orig.height() - rect.height()) // 2)
            orig_draw = target_orig.copy(cx, cy, min(rect.width(), target_orig.width()), min(rect.height(), target_orig.height()))
            comp_draw = target_comp.copy(cx, cy, min(rect.width(), target_comp.width()), min(rect.height(), target_comp.height()))
            ox = (rect.width() - orig_draw.width()) // 2
            oy = (rect.height() - orig_draw.height()) // 2
        else:
            orig_draw = self.orig_pixmap.scaled(
                rect.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            comp_draw = self.comp_pixmap.scaled(
                rect.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            ox = (rect.width() - orig_draw.width()) // 2
            oy = (rect.height() - orig_draw.height()) // 2

        split_x = int(rect.width() * self.split_ratio)

        # Left side: Original
        painter.save()
        painter.setClipRect(0, 0, split_x, rect.height())
        painter.drawPixmap(ox, oy, orig_draw)
        painter.restore()

        # Right side: Compressed
        painter.save()
        painter.setClipRect(split_x, 0, rect.width() - split_x, rect.height())
        painter.drawPixmap(ox, oy, comp_draw)
        painter.restore()

        # Divider line
        painter.setPen(QColor(255, 255, 255, 230))
        painter.drawLine(split_x, 0, split_x, rect.height())

        # Labels
        painter.setPen(QColor(255, 255, 255))
        painter.fillRect(6, 6, 58, 20, QColor(15, 23, 42, 165))
        painter.drawText(10, 20, "Original")
        painter.fillRect(rect.width() - 80, 6, 74, 20, QColor(37, 99, 235, 185))
        painter.drawText(rect.width() - 75, 20, "Compressed")


class CompressDialog(QWidget):
    compressed = pyqtSignal(str)

    def __init__(self, files: str | List[str]) -> None:
        super().__init__()
        self.files = [files] if isinstance(files, str) else list(files)
        self.file_path = self.files[0]
        self._preview_worker: Optional[Worker] = None
        self._save_worker: Optional[Worker] = None
        self._orig_pixmap: Optional[QPixmap] = None
        self._drag_pos: Optional[QPointF] = None

        self.setWindowTitle("Fily — Compress Image")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(440)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(200)
        self._debounce.timeout.connect(self._request_preview)

        self._build_ui()
        self._load_orig_pixmap()
        self._center_on_screen()
        self._debounce.start(50)

    def _build_ui(self) -> None:
        theme = get_theme()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)

        card = QFrame()
        card.setObjectName("compCard")
        card.setStyleSheet(
            f"QFrame#compCard {{ background: {theme.surface_css}; border: 1px solid {theme.border_css}; "
            "border-radius: 18px; }}"
            f"QLabel {{ color: {theme.text_primary}; background: transparent; }}"
            f"QLabel#muted {{ color: {theme.text_muted}; font-size: 11px; }}"
            f"QLabel#warn {{ color: #D97706; font-weight: 600; font-size: 11px; }}"
            f"QLabel#stats {{ font-size: 13px; font-weight: 700; color: {theme.accent}; }}"
            + theme.button_css
            + theme.input_css
        )
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(26)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 85))
        card.setGraphicsEffect(shadow)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 14, 18, 16)
        lay.setSpacing(10)

        # Header
        hdr = QHBoxLayout()
        batch_lbl = (
            f"Compress {len(self.files)} Images" if len(self.files) > 1 else f"Compress — {Path(self.file_path).name}"
        )
        title = QLabel(batch_lbl)
        title.setStyleSheet("font-size: 14px; font-weight: 800;")
        title.setMaximumWidth(330)
        hdr.addWidget(title)
        hdr.addStretch(1)

        close_btn = QPushButton("×")
        close_btn.setFixedSize(26, 26)
        close_btn.setStyleSheet(
            f"QPushButton {{ border: none; background: transparent; color: {theme.text_muted}; font-size: 18px; padding: 0; }}"
            f"QPushButton:hover {{ color: {theme.text_primary}; }}"
        )
        close_btn.clicked.connect(self.close)
        hdr.addWidget(close_btn)
        lay.addLayout(hdr)

        # Preset switcher
        preset_row = QHBoxLayout()
        preset_row.setSpacing(6)
        self.btn_lossless = QPushButton("Visually Lossless")
        self.btn_balanced = QPushButton("Balanced")
        self.btn_custom = QPushButton("Custom")
        for btn, name in (
            (self.btn_lossless, "visually_lossless"),
            (self.btn_balanced, "balanced"),
            (self.btn_custom, "custom"),
        ):
            btn.setCheckable(True)
            btn.clicked.connect(lambda checked, n=name: self._select_preset(n))
            preset_row.addWidget(btn)
        lay.addLayout(preset_row)

        # Live preview widget (single image)
        self.preview = SplitPreviewWidget()
        if len(self.files) == 1:
            lay.addWidget(self.preview)
            zoom_btn = QPushButton("Toggle 100% Split Zoom")
            zoom_btn.clicked.connect(self.preview.toggle_zoom)
            lay.addWidget(zoom_btn)

        # Size stats + zero-bloat warning
        self.stats_lbl = QLabel("Estimating size…")
        self.stats_lbl.setObjectName("stats")
        self.stats_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.stats_lbl)

        self.warn_lbl = QLabel("")
        self.warn_lbl.setObjectName("warn")
        self.warn_lbl.setWordWrap(True)
        self.warn_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.warn_lbl.hide()
        lay.addWidget(self.warn_lbl)

        # Quality slider
        q_row = QHBoxLayout()
        q_row.addWidget(QLabel("Quality:"))
        self.quality_slider = QSlider(Qt.Orientation.Horizontal)
        self.quality_slider.setRange(1, 100)
        self.quality_slider.setValue(88)
        self.quality_slider.valueChanged.connect(self._on_custom_tweaked)
        q_row.addWidget(self.quality_slider, 1)
        self.quality_val = QLabel("88")
        self.quality_val.setFixedWidth(28)
        q_row.addWidget(self.quality_val)
        lay.addLayout(q_row)

        # Format & Resize
        fmt_row = QHBoxLayout()
        fmt_row.addWidget(QLabel("Format:"))
        self.fmt_combo = QComboBox()
        self.fmt_combo.addItem("Keep Original", "original")
        self.fmt_combo.addItem("WebP (Best size)", "webp")
        self.fmt_combo.addItem("JPEG", "jpg")
        self.fmt_combo.addItem("PNG", "png")
        self.fmt_combo.currentIndexChanged.connect(self._on_control_changed)
        fmt_row.addWidget(self.fmt_combo, 1)
        lay.addLayout(fmt_row)

        dim_row = QHBoxLayout()
        dim_row.addWidget(QLabel("Max W / H (0=off):"))
        self.max_w = QSpinBox()
        self.max_w.setRange(0, 16000)
        self.max_w.setSingleStep(100)
        self.max_w.valueChanged.connect(self._on_control_changed)
        self.max_h = QSpinBox()
        self.max_h.setRange(0, 16000)
        self.max_h.setSingleStep(100)
        self.max_h.valueChanged.connect(self._on_control_changed)
        dim_row.addWidget(self.max_w)
        dim_row.addWidget(self.max_h)
        lay.addLayout(dim_row)

        # Checkboxes
        chk_row = QHBoxLayout()
        self.strip_check = QCheckBox("Strip EXIF")
        self.strip_check.setChecked(bool(config.get("strip_metadata", True)))
        self.strip_check.stateChanged.connect(self._on_control_changed)
        self.webp_ll_check = QCheckBox("Lossless WebP")
        self.webp_ll_check.setChecked(bool(config.get("webp_lossless", False)))
        self.webp_ll_check.stateChanged.connect(self._on_control_changed)
        chk_row.addWidget(self.strip_check)
        chk_row.addWidget(self.webp_ll_check)
        chk_row.addStretch(1)
        lay.addLayout(chk_row)

        # Buttons
        btns = QHBoxLayout()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.close)
        btns.addWidget(cancel_btn)
        btns.addStretch(1)

        self.save_btn = QPushButton("Compress & Save" if len(self.files) == 1 else f"Compress {len(self.files)} Files")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self._run_save)
        btns.addWidget(self.save_btn)
        lay.addLayout(btns)

        outer.addWidget(card)
        self._select_preset(str(config.get("compression_preset", "visually_lossless")), trigger_preview=False)

    def _center_on_screen(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        self.adjustSize()
        self.move(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)

    def _load_orig_pixmap(self) -> None:
        pm = QPixmap(self.file_path)
        if not pm.isNull():
            self._orig_pixmap = pm

    def _select_preset(self, preset: str, trigger_preview: bool = True) -> None:
        self._preset = preset
        self.btn_lossless.setChecked(preset == "visually_lossless")
        self.btn_balanced.setChecked(preset == "balanced")
        self.btn_custom.setChecked(preset == "custom")

        self.quality_slider.blockSignals(True)
        if preset == "visually_lossless":
            self.quality_slider.setValue(88)
            self.quality_val.setText("88")
        elif preset == "balanced":
            self.quality_slider.setValue(80)
            self.quality_val.setText("80")
        self.quality_slider.blockSignals(False)

        if trigger_preview:
            self._debounce.start()

    def _on_custom_tweaked(self, val: int) -> None:
        self.quality_val.setText(str(val))
        self._preset = "custom"
        self.btn_lossless.setChecked(False)
        self.btn_balanced.setChecked(False)
        self.btn_custom.setChecked(True)
        self._debounce.start()

    def _on_control_changed(self) -> None:
        self._debounce.start()

    def _current_options(self) -> dict:
        return {
            "preset": self._preset,
            "quality": self.quality_slider.value(),
            "output_format": str(self.fmt_combo.currentData()),
            "webp_lossless": self.webp_ll_check.isChecked(),
            "strip_metadata": self.strip_check.isChecked(),
            "max_width": self.max_w.value() or None,
            "max_height": self.max_h.value() or None,
        }

    def _request_preview(self) -> None:
        if self._preview_worker and self._preview_worker.isRunning():
            self._preview_worker.cancel()

        opts = self._current_options()
        path = self.file_path

        def task():
            from core.compressor import ImageCompressor

            return ImageCompressor.preview_bytes(path, **opts)

        self._preview_worker = Worker(task)
        self._preview_worker.finished.connect(self._on_preview_ready)
        self._preview_worker.error.connect(lambda msg: self.stats_lbl.setText(f"Preview error: {msg}"))
        self._preview_worker.start()

    def _on_preview_ready(self, result) -> None:
        encoded, orig_size, target_fmt, w, h = result
        new_size = len(encoded)
        saved = orig_size - new_size
        pct = (saved / orig_size * 100.0) if orig_size > 0 else 0.0

        if saved > 0:
            self.stats_lbl.setText(
                f"{_fmt_bytes(orig_size)} → {_fmt_bytes(new_size)}  (−{pct:.1f}% · {target_fmt} {w}×{h})"
            )
            self.warn_lbl.hide()
        else:
            self.stats_lbl.setText(
                f"{_fmt_bytes(orig_size)} → {_fmt_bytes(new_size)}  (0% smaller · {target_fmt})"
            )
            self.warn_lbl.setText(
                "Already optimized (0% smaller). Try switching format to WebP or lowering quality."
            )
            self.warn_lbl.show()

        if len(self.files) == 1 and self._orig_pixmap:
            comp_img = QImage.fromData(encoded)
            if not comp_img.isNull():
                self.preview.set_images(self._orig_pixmap, QPixmap.fromImage(comp_img))

    def _run_save(self) -> None:
        self.save_btn.setEnabled(False)
        self.save_btn.setText("Compressing…")
        opts = self._current_options()
        files = list(self.files)

        def task():
            from core.compressor import ImageCompressor

            results = []
            for f in files:
                results.append(ImageCompressor.compress(f, **opts))
            return results

        self._save_worker = Worker(task)
        self._save_worker.finished.connect(self._on_save_done)
        self._save_worker.error.connect(self._on_save_error)
        self._save_worker.start()

    def _on_save_done(self, results) -> None:
        if len(results) == 1:
            res = results[0]
            if res.already_optimized and res.output_path == Path(self.file_path):
                show_toast(
                    f"Already optimized ({_fmt_bytes(res.original_size)}). "
                    "Try WebP or lower quality to reduce further.",
                    title="Fily Compressor",
                    kind="warning",
                )
            else:
                config.set("last_output_path", str(res.output_path))
                show_toast(
                    f"{res.output_path.name}\n"
                    f"{_fmt_bytes(res.original_size)} → {_fmt_bytes(res.new_size)} "
                    f"(−{max(0.0, res.saved_percent):.1f}%)",
                    title="Compressed!",
                    file_path=res.output_path,
                    kind="success",
                )
                self.compressed.emit(str(res.output_path))
        else:
            total_orig = sum(r.original_size for r in results)
            total_new = sum(r.new_size for r in results)
            pct = ((total_orig - total_new) / total_orig * 100.0) if total_orig > 0 else 0.0
            last = results[-1].output_path
            config.set("last_output_path", str(last))
            show_toast(
                f"Compressed {len(results)} images.\n"
                f"{_fmt_bytes(total_orig)} → {_fmt_bytes(total_new)} (−{max(0.0, pct):.1f}%)",
                title="Batch Compression Complete",
                file_path=last,
                kind="success",
            )
            self.compressed.emit(str(last))
        self.close()

    def _on_save_error(self, msg: str) -> None:
        self.save_btn.setEnabled(True)
        self.save_btn.setText("Compress & Save")
        show_toast(msg, title="Compression Failed", kind="error")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 46:
            self._drag_pos = event.globalPosition() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            delta = event.globalPosition() - self._drag_pos
            self.move(int(delta.x()), int(delta.y()))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        super().keyPressEvent(event)
