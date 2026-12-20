"""Built-in full-resolution image editor: Crop, Highlight, Blur / Pixelate / Redact.

Stores the working PIL image separately from the scaled display viewport so all
edits are mapped accurately back to original pixels.
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QGuiApplication,
    QImage,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from core.config import config
from ui.theme import get_theme
from ui.toast import show_toast

HIGHLIGHT_COLORS: List[Tuple[str, Tuple[int, int, int]]] = [
    ("Yellow", (255, 235, 59)),
    ("Green", (74, 222, 128)),
    ("Pink", (244, 114, 182)),
    ("Cyan", (56, 189, 248)),
    ("Orange", (251, 146, 60)),
]

ASPECT_RATIOS = {
    "Free": None,
    "1:1": 1.0,
    "4:3": 4.0 / 3.0,
    "16:9": 16.0 / 9.0,
    "9:16": 9.0 / 16.0,
}


def _pil_to_qpixmap(pil_img) -> QPixmap:
    rgba = pil_img.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    qimg = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(qimg.copy())


class EditorCanvas(QWidget):
    HANDLE_R = 7.0

    def __init__(self, editor: "ImageEditorWindow") -> None:
        super().__init__()
        self.editor = editor
        self.pixmap: Optional[QPixmap] = None
        self.zoom = 1.0
        self.pan = QPointF(0, 0)
        self.fit_scale = 1.0
        self.space_held = False

        # Crop box in image pixel coordinates
        self.crop_rect: Optional[QRectF] = None
        self.aspect_ratio: Optional[float] = None
        self._active_handle: Optional[str] = None
        self._drag_origin_img: Optional[QPointF] = None
        self._orig_crop_rect: Optional[QRectF] = None

        # Panning
        self._panning = False
        self._pan_start = QPointF(0, 0)
        self._pan_origin = QPointF(0, 0)

        # Highlight stroke in image coords
        self._stroke_pts: List[Tuple[float, float]] = []

        # Blur/Redact selection rect in image coords
        self._blur_rect: Optional[QRectF] = None

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(640, 420)

    def set_pixmap(self, pm: QPixmap, reset_view: bool = False) -> None:
        self.pixmap = pm
        if reset_view or self.crop_rect is None:
            self.crop_rect = QRectF(0, 0, pm.width(), pm.height())
        if reset_view:
            self.zoom = 1.0
            self.pan = QPointF(0, 0)
            self._recompute_fit()
        self.update()

    def _recompute_fit(self) -> None:
        if not self.pixmap or self.pixmap.isNull():
            return
        pad = 36.0
        aw = max(10.0, self.width() - pad)
        ah = max(10.0, self.height() - pad)
        self.fit_scale = min(aw / self.pixmap.width(), ah / self.pixmap.height(), 1.0)

    def resizeEvent(self, event) -> None:
        self._recompute_fit()
        super().resizeEvent(event)

    def _display_scale(self) -> float:
        return max(0.05, self.fit_scale * self.zoom)

    def _image_rect_on_widget(self) -> QRectF:
        if not self.pixmap:
            return QRectF()
        s = self._display_scale()
        w = self.pixmap.width() * s
        h = self.pixmap.height() * s
        x = (self.width() - w) / 2.0 + self.pan.x()
        y = (self.height() - h) / 2.0 + self.pan.y()
        return QRectF(x, y, w, h)

    def _widget_to_img(self, pt: QPointF) -> QPointF:
        r = self._image_rect_on_widget()
        s = self._display_scale()
        return QPointF((pt.x() - r.x()) / s, (pt.y() - r.y()) / s)

    def _img_to_widget(self, pt: QPointF) -> QPointF:
        r = self._image_rect_on_widget()
        s = self._display_scale()
        return QPointF(r.x() + pt.x() * s, r.y() + pt.y() * s)

    def _clamp_img_pt(self, pt: QPointF) -> QPointF:
        if not self.pixmap:
            return pt
        return QPointF(
            max(0.0, min(float(self.pixmap.width()), pt.x())),
            max(0.0, min(float(self.pixmap.height()), pt.y())),
        )

    def _crop_handles(self) -> dict[str, QPointF]:
        if not self.crop_rect:
            return {}
        r = self.crop_rect
        tl = self._img_to_widget(r.topLeft())
        tr = self._img_to_widget(r.topRight())
        bl = self._img_to_widget(r.bottomLeft())
        br = self._img_to_widget(r.bottomRight())
        return {
            "tl": tl,
            "tr": tr,
            "bl": bl,
            "br": br,
            "t": QPointF((tl.x() + tr.x()) / 2, tl.y()),
            "b": QPointF((bl.x() + br.x()) / 2, bl.y()),
            "l": QPointF(tl.x(), (tl.y() + bl.y()) / 2),
            "r": QPointF(tr.x(), (tr.y() + br.y()) / 2),
        }

    def _hit_handle(self, wpt: QPointF) -> Optional[str]:
        for name, hpt in self._crop_handles().items():
            if (wpt - hpt).manhattanLength() <= self.HANDLE_R + 6:
                return name
        if self.crop_rect:
            r = self.crop_rect
            wr = QRectF(self._img_to_widget(r.topLeft()), self._img_to_widget(r.bottomRight())).normalized()
            if wr.contains(wpt):
                return "move"
        return None

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor(20, 22, 28))

        if not self.pixmap:
            return

        img_rect = self._image_rect_on_widget()
        # Subtle frame shadow
        painter.fillRect(img_rect.adjusted(-2, -2, 2, 2), QColor(0, 0, 0, 90))
        painter.drawPixmap(img_rect.toRect(), self.pixmap)

        tool = self.editor.current_tool

        if tool == "crop" and self.crop_rect:
            wr = QRectF(
                self._img_to_widget(self.crop_rect.topLeft()),
                self._img_to_widget(self.crop_rect.bottomRight()),
            ).normalized()
            # Dim outside area
            mask = QPainterPath()
            mask.addRect(img_rect)
            cut = QPainterPath()
            cut.addRect(wr)
            painter.fillPath(mask.subtracted(cut), QColor(0, 0, 0, 140))

            # Rule of thirds gridlines
            painter.setPen(QPen(QColor(255, 255, 255, 110), 1, Qt.PenStyle.DashLine))
            for i in (1, 2):
                gx = wr.x() + wr.width() * i / 3.0
                gy = wr.y() + wr.height() * i / 3.0
                painter.drawLine(QPointF(gx, wr.top()), QPointF(gx, wr.bottom()))
                painter.drawLine(QPointF(wr.left(), gy), QPointF(wr.right(), gy))

            # Crop border
            painter.setPen(QPen(QColor(255, 255, 255), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(wr)

            # 8 resize handles
            painter.setBrush(QBrush(QColor(59, 130, 246)))
            painter.setPen(QPen(QColor(255, 255, 255), 1.5))
            for hpt in self._crop_handles().values():
                painter.drawEllipse(hpt, self.HANDLE_R, self.HANDLE_R)

        if tool == "highlight" and self._stroke_pts:
            rgb = self.editor.highlight_color
            alpha = int(self.editor.highlight_opacity * 255)
            width = max(2.0, self.editor.highlight_width * self._display_scale())
            painter.save()
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
            pen = QPen(
                QColor(rgb[0], rgb[1], rgb[2], alpha),
                width,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
            painter.setPen(pen)
            path = QPainterPath()
            p0 = self._img_to_widget(QPointF(*self._stroke_pts[0]))
            path.moveTo(p0)
            for px, py in self._stroke_pts[1:]:
                path.lineTo(self._img_to_widget(QPointF(px, py)))
            painter.drawPath(path)
            painter.restore()

        if tool == "blur" and self._blur_rect:
            wr = QRectF(
                self._img_to_widget(self._blur_rect.topLeft()),
                self._img_to_widget(self._blur_rect.bottomRight()),
            ).normalized()
            mode = self.editor.blur_mode
            if mode == "redact":
                col = QColor(0, 0, 0, 180)
            elif mode == "pixelate":
                col = QColor(245, 158, 11, 65)
            else:
                col = QColor(59, 130, 246, 65)
            painter.fillRect(wr, col)
            painter.setPen(QPen(QColor(255, 255, 255, 220), 1.5, Qt.PenStyle.DashLine))
            painter.drawRect(wr)

    def mousePressEvent(self, event) -> None:
        if not self.pixmap:
            return
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and self.space_held
        ):
            self._panning = True
            self._pan_start = event.position()
            self._pan_origin = QPointF(self.pan)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if event.button() != Qt.MouseButton.LeftButton:
            return

        tool = self.editor.current_tool
        img_pt = self._clamp_img_pt(self._widget_to_img(event.position()))

        if tool == "crop":
            handle = self._hit_handle(event.position())
            self._active_handle = handle
            self._drag_origin_img = img_pt
            self._orig_crop_rect = QRectF(self.crop_rect) if self.crop_rect else None
            return

        if tool == "highlight":
            self._stroke_pts = [(img_pt.x(), img_pt.y())]
            self.update()
            return

        if tool == "blur":
            self._drag_origin_img = img_pt
            self._blur_rect = QRectF(img_pt, img_pt)
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._panning:
            delta = event.position() - self._pan_start
            self.pan = self._pan_origin + delta
            self.update()
            return

        if not self.pixmap:
            return

        img_pt = self._clamp_img_pt(self._widget_to_img(event.position()))
        tool = self.editor.current_tool

        if tool == "crop" and self._active_handle and self._orig_crop_rect and self._drag_origin_img:
            self._update_crop_drag(img_pt)
            self.update()
            return

        if tool == "highlight" and self._stroke_pts and (event.buttons() & Qt.MouseButton.LeftButton):
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if shift:
                sx, sy = self._stroke_pts[0]
                if abs(img_pt.x() - sx) >= abs(img_pt.y() - sy):
                    end_pt = (img_pt.x(), sy)
                else:
                    end_pt = (sx, img_pt.y())
                self._stroke_pts = [(sx, sy), end_pt]
            else:
                self._stroke_pts.append((img_pt.x(), img_pt.y()))
            self.update()
            return

        if tool == "blur" and self._drag_origin_img and (event.buttons() & Qt.MouseButton.LeftButton):
            self._blur_rect = QRectF(self._drag_origin_img, img_pt).normalized()
            self.update()
            return

        # Hover cursor feedback
        if tool == "crop":
            h = self._hit_handle(event.position())
            cursor_map = {
                "tl": Qt.CursorShape.SizeFDiagCursor,
                "br": Qt.CursorShape.SizeFDiagCursor,
                "tr": Qt.CursorShape.SizeBDiagCursor,
                "bl": Qt.CursorShape.SizeBDiagCursor,
                "t": Qt.CursorShape.SizeVerCursor,
                "b": Qt.CursorShape.SizeVerCursor,
                "l": Qt.CursorShape.SizeHorCursor,
                "r": Qt.CursorShape.SizeHorCursor,
                "move": Qt.CursorShape.SizeAllCursor,
            }
            self.setCursor(cursor_map.get(h, Qt.CursorShape.ArrowCursor))
        else:
            self.setCursor(Qt.CursorShape.CrossCursor)

    def _update_crop_drag(self, img_pt: QPointF) -> None:
        assert self._orig_crop_rect and self._drag_origin_img and self.pixmap
        r = QRectF(self._orig_crop_rect)
        max_w = float(self.pixmap.width())
        max_h = float(self.pixmap.height())
        h = self._active_handle

        if h == "move":
            dx = img_pt.x() - self._drag_origin_img.x()
            dy = img_pt.y() - self._drag_origin_img.y()
            nx = max(0.0, min(max_w - r.width(), r.x() + dx))
            ny = max(0.0, min(max_h - r.height(), r.y() + dy))
            self.crop_rect = QRectF(nx, ny, r.width(), r.height())
            return

        left, top, right, bottom = r.left(), r.top(), r.right(), r.bottom()
        if "l" in h:
            left = min(right - 16, img_pt.x())
        if "r" in h:
            right = max(left + 16, img_pt.x())
        if "t" in h:
            top = min(bottom - 16, img_pt.y())
        if "b" in h:
            bottom = max(top + 16, img_pt.y())

        if self.aspect_ratio:
            w = right - left
            target_h = w / self.aspect_ratio
            if "t" in h:
                top = max(0.0, bottom - target_h)
            else:
                bottom = min(max_h, top + target_h)

        self.crop_rect = QRectF(left, top, max(16.0, right - left), max(16.0, bottom - top)).intersected(
            QRectF(0, 0, max_w, max_h)
        )

    def mouseReleaseEvent(self, event) -> None:
        if self._panning:
            self._panning = False
            self.setCursor(Qt.CursorShape.ArrowCursor)
            return

        tool = self.editor.current_tool
        if tool == "crop":
            self._active_handle = None
            return

        if tool == "highlight" and self._stroke_pts:
            pts = list(self._stroke_pts)
            self._stroke_pts.clear()
            self.editor.apply_highlight(pts)
            self.update()
            return

        if tool == "blur" and self._blur_rect:
            rect = QRectF(self._blur_rect).normalized()
            self._blur_rect = None
            self._drag_origin_img = None
            if rect.width() >= 4 and rect.height() >= 4:
                self.editor.apply_blur_or_redact(rect)
            self.update()

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
            self.zoom = max(0.25, min(8.0, self.zoom * factor))
            self.update()
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space:
            self.space_held = True
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.editor.current_tool == "crop":
            self.editor.apply_crop()
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space:
            self.space_held = False
        super().keyReleaseEvent(event)


class ImageEditorWindow(QWidget):
    def __init__(self, image_path: str | Path, initial_tool: str = "crop") -> None:
        super().__init__()
        self.image_path = Path(image_path)
        self.current_tool = initial_tool if initial_tool in ("crop", "highlight", "blur") else "crop"
        self.highlight_color: Tuple[int, int, int] = HIGHLIGHT_COLORS[0][1]
        self.highlight_width: int = 24
        self.highlight_opacity: float = 0.45
        self.blur_mode: str = "blur"  # "blur" | "pixelate" | "redact"
        self.blur_strength: int = 21
        self.redact_color: Tuple[int, int, int] = (0, 0, 0)

        from core.image_ops import load_oriented_pil

        self._original_img = load_oriented_pil(self.image_path)
        self._working_img = self._original_img.copy()
        self._undo_stack: List = []
        self._redo_stack: List = []

        self.setWindowTitle(f"Fily Editor — {self.image_path.name}")
        self.resize(1020, 720)
        self._build_ui()
        self._refresh_canvas(reset_view=True)
        self._select_tool(self.current_tool)
        self._bind_shortcuts()

    def _build_ui(self) -> None:
        theme = get_theme()
        self.setStyleSheet(
            f"QWidget {{ background: #14161C; color: #F8FAFC; font-family: 'Segoe UI'; font-size: 12px; }}"
            "QFrame#toolbar { background: rgba(30, 34, 42, 240); border: 1px solid #334155; border-radius: 12px; }"
            "QPushButton { background: #262B36; color: #F1F5F9; border: 1px solid #3B4252; "
            "border-radius: 7px; padding: 5px 10px; font-weight: 600; }"
            "QPushButton:hover { background: #334155; }"
            "QPushButton:checked { background: #2563EB; border-color: #60A5FA; color: white; }"
            "QPushButton#primary { background: #2563EB; color: white; border: none; }"
            "QPushButton#primary:hover { background: #1D4ED8; }"
            "QPushButton#danger { background: rgba(185,28,28,0.28); color: #FCA5A5; border-color: #B91C1C; }"
            "QComboBox { background: #1E293B; color: #F8FAFC; border: 1px solid #475569; border-radius: 6px; padding: 4px 8px; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # Top save & history bar
        top = QFrame()
        top.setObjectName("toolbar")
        top_lay = QHBoxLayout(top)
        top_lay.setContentsMargins(10, 6, 10, 6)
        top_lay.setSpacing(6)

        self.undo_btn = QPushButton("↶ Undo")
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn = QPushButton("↷ Redo")
        self.redo_btn.clicked.connect(self.redo)
        reset_btn = QPushButton("Reset All")
        reset_btn.clicked.connect(self.reset_all)
        zoom_out = QPushButton("−")
        zoom_out.setFixedWidth(30)
        zoom_out.clicked.connect(lambda: self._zoom_by(1 / 1.2))
        zoom_in = QPushButton("+")
        zoom_in.setFixedWidth(30)
        zoom_in.clicked.connect(lambda: self._zoom_by(1.2))

        top_lay.addWidget(self.undo_btn)
        top_lay.addWidget(self.redo_btn)
        top_lay.addWidget(reset_btn)
        top_lay.addSpacing(8)
        top_lay.addWidget(zoom_out)
        top_lay.addWidget(zoom_in)
        top_lay.addStretch(1)

        self.dims_lbl = QLabel("")
        self.dims_lbl.setStyleSheet("color: #94A3B8;")
        top_lay.addWidget(self.dims_lbl)
        top_lay.addStretch(1)

        copy_cb_btn = QPushButton("Copy to Clipboard")
        copy_cb_btn.clicked.connect(self.copy_to_clipboard)
        save_copy_btn = QPushButton("Save Copy")
        save_copy_btn.setObjectName("primary")
        save_copy_btn.clicked.connect(self.save_copy)
        save_comp_btn = QPushButton("Save & Compress")
        save_comp_btn.clicked.connect(self.save_and_compress)
        overwrite_btn = QPushButton("Overwrite")
        overwrite_btn.setObjectName("danger")
        overwrite_btn.clicked.connect(self.overwrite_original)

        top_lay.addWidget(copy_cb_btn)
        top_lay.addWidget(save_copy_btn)
        top_lay.addWidget(save_comp_btn)
        top_lay.addWidget(overwrite_btn)
        root.addWidget(top)

        # Canvas
        self.canvas = EditorCanvas(self)
        root.addWidget(self.canvas, stretch=1)

        # Bottom frosted tool bar
        bottom = QFrame()
        bottom.setObjectName("toolbar")
        bot_lay = QHBoxLayout(bottom)
        bot_lay.setContentsMargins(12, 8, 12, 8)
        bot_lay.setSpacing(8)

        self.tool_group = QButtonGroup(self)
        self.btn_crop = QPushButton("Crop")
        self.btn_hl = QPushButton("Highlight")
        self.btn_blur = QPushButton("Blur / Redact")
        for btn, name in ((self.btn_crop, "crop"), (self.btn_hl, "highlight"), (self.btn_blur, "blur")):
            btn.setCheckable(True)
            self.tool_group.addButton(btn)
            btn.clicked.connect(lambda checked, t=name: self._select_tool(t))
            bot_lay.addWidget(btn)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet("color: #475569;")
        bot_lay.addWidget(sep)

        # Crop controls
        self.crop_panel = QWidget()
        cp_lay = QHBoxLayout(self.crop_panel)
        cp_lay.setContentsMargins(0, 0, 0, 0)
        cp_lay.setSpacing(6)
        cp_lay.addWidget(QLabel("Aspect:"))
        self.aspect_combo = QComboBox()
        for label in ASPECT_RATIOS:
            self.aspect_combo.addItem(label)
        self.aspect_combo.currentTextChanged.connect(self._on_aspect_changed)
        cp_lay.addWidget(self.aspect_combo)
        apply_crop_btn = QPushButton("Apply Crop (Enter)")
        apply_crop_btn.setObjectName("primary")
        apply_crop_btn.clicked.connect(self.apply_crop)
        cp_lay.addWidget(apply_crop_btn)
        bot_lay.addWidget(self.crop_panel)

        # Highlight controls
        self.hl_panel = QWidget()
        hl_lay = QHBoxLayout(self.hl_panel)
        hl_lay.setContentsMargins(0, 0, 0, 0)
        hl_lay.setSpacing(6)
        for name, rgb in HIGHLIGHT_COLORS:
            sw = QPushButton()
            sw.setFixedSize(22, 22)
            sw.setToolTip(name)
            sw.setStyleSheet(
                f"background: rgb({rgb[0]},{rgb[1]},{rgb[2]}); border: 2px solid #E2E8F0; border-radius: 11px;"
            )
            sw.clicked.connect(lambda checked, c=rgb: setattr(self, "highlight_color", c))
            hl_lay.addWidget(sw)
        hl_lay.addWidget(QLabel("Width:"))
        w_slider = QSlider(Qt.Orientation.Horizontal)
        w_slider.setRange(6, 72)
        w_slider.setValue(self.highlight_width)
        w_slider.setFixedWidth(90)
        w_slider.valueChanged.connect(lambda v: setattr(self, "highlight_width", v))
        hl_lay.addWidget(w_slider)
        hl_lay.addWidget(QLabel("Opacity:"))
        o_slider = QSlider(Qt.Orientation.Horizontal)
        o_slider.setRange(15, 85)
        o_slider.setValue(int(self.highlight_opacity * 100))
        o_slider.setFixedWidth(80)
        o_slider.valueChanged.connect(lambda v: setattr(self, "highlight_opacity", v / 100.0))
        hl_lay.addWidget(o_slider)
        hl_hint = QLabel("Shift+Drag = straight line")
        hl_hint.setStyleSheet("color: #94A3B8; font-size: 11px;")
        hl_lay.addWidget(hl_hint)
        bot_lay.addWidget(self.hl_panel)

        # Blur / Redact controls
        self.blur_panel = QWidget()
        bl_lay = QHBoxLayout(self.blur_panel)
        bl_lay.setContentsMargins(0, 0, 0, 0)
        bl_lay.setSpacing(6)
        self.blur_mode_combo = QComboBox()
        self.blur_mode_combo.addItem("Gaussian Blur", "blur")
        self.blur_mode_combo.addItem("Pixelate / Mosaic", "pixelate")
        self.blur_mode_combo.addItem("Solid Redact (Black)", "redact")
        self.blur_mode_combo.addItem("Solid Redact (White)", "redact_white")
        self.blur_mode_combo.currentIndexChanged.connect(self._on_blur_mode_changed)
        bl_lay.addWidget(self.blur_mode_combo)
        bl_lay.addWidget(QLabel("Strength:"))
        b_slider = QSlider(Qt.Orientation.Horizontal)
        b_slider.setRange(5, 65)
        b_slider.setValue(self.blur_strength)
        b_slider.setFixedWidth(120)
        b_slider.valueChanged.connect(lambda v: setattr(self, "blur_strength", v))
        bl_lay.addWidget(b_slider)
        bl_hint = QLabel("Drag box over sensitive area")
        bl_hint.setStyleSheet("color: #94A3B8; font-size: 11px;")
        bl_lay.addWidget(bl_hint)
        bot_lay.addWidget(self.blur_panel)

        bot_lay.addStretch(1)
        root.addWidget(bottom)

        # Keep reference to avoid unused warning
        _ = theme

    def _bind_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+Z"), self, self.undo)
        QShortcut(QKeySequence("Ctrl+Y"), self, self.redo)
        QShortcut(QKeySequence("Ctrl+S"), self, self.save_copy)
        QShortcut(QKeySequence("Escape"), self, self.close)
        QShortcut(QKeySequence("+"), self, lambda: self._zoom_by(1.2))
        QShortcut(QKeySequence("="), self, lambda: self._zoom_by(1.2))
        QShortcut(QKeySequence("-"), self, lambda: self._zoom_by(1 / 1.2))

    def _select_tool(self, tool: str) -> None:
        self.current_tool = tool
        self.btn_crop.setChecked(tool == "crop")
        self.btn_hl.setChecked(tool == "highlight")
        self.btn_blur.setChecked(tool == "blur")
        self.crop_panel.setVisible(tool == "crop")
        self.hl_panel.setVisible(tool == "highlight")
        self.blur_panel.setVisible(tool == "blur")
        if tool == "crop" and self.canvas.pixmap:
            self.canvas.crop_rect = QRectF(0, 0, self.canvas.pixmap.width(), self.canvas.pixmap.height())
        self.canvas.update()

    def _on_aspect_changed(self, text: str) -> None:
        ratio = ASPECT_RATIOS.get(text)
        self.canvas.aspect_ratio = ratio
        if ratio and self.canvas.pixmap:
            iw, ih = self.canvas.pixmap.width(), self.canvas.pixmap.height()
            if iw / ih > ratio:
                ch = ih
                cw = ch * ratio
            else:
                cw = iw
                ch = cw / ratio
            self.canvas.crop_rect = QRectF((iw - cw) / 2.0, (ih - ch) / 2.0, cw, ch)
            self.canvas.update()

    def _on_blur_mode_changed(self) -> None:
        data = str(self.blur_mode_combo.currentData())
        if data == "redact_white":
            self.blur_mode = "redact"
            self.redact_color = (255, 255, 255)
        else:
            self.blur_mode = data
            self.redact_color = (0, 0, 0)

    def _zoom_by(self, factor: float) -> None:
        self.canvas.zoom = max(0.25, min(8.0, self.canvas.zoom * factor))
        self.canvas.update()

    def _push_undo(self) -> None:
        self._undo_stack.append(self._working_img.copy())
        if len(self._undo_stack) > 25:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._update_history_buttons()

    def _update_history_buttons(self) -> None:
        self.undo_btn.setEnabled(bool(self._undo_stack))
        self.redo_btn.setEnabled(bool(self._redo_stack))

    def _refresh_canvas(self, reset_view: bool = False) -> None:
        pm = _pil_to_qpixmap(self._working_img)
        self.canvas.set_pixmap(pm, reset_view=reset_view)
        self.dims_lbl.setText(f"{self._working_img.width} × {self._working_img.height} px")
        self._update_history_buttons()

    # ---------- Edit Operations ----------

    def apply_crop(self) -> None:
        from core.image_ops import crop_pil

        if not self.canvas.crop_rect:
            return
        r = self.canvas.crop_rect.normalized()
        if r.width() < 4 or r.height() < 4:
            return
        self._push_undo()
        self._working_img = crop_pil(
            self._working_img,
            (int(round(r.x())), int(round(r.y())), int(round(r.width())), int(round(r.height()))),
        )
        self._refresh_canvas(reset_view=True)

    def apply_highlight(self, stroke_pts: List[Tuple[float, float]]) -> None:
        from core.image_ops import highlight_strokes_pil

        self._push_undo()
        self._working_img = highlight_strokes_pil(
            self._working_img,
            [stroke_pts],
            color=self.highlight_color,
            opacity=self.highlight_opacity,
            width=self.highlight_width,
        )
        self._refresh_canvas(reset_view=False)

    def apply_blur_or_redact(self, rect: QRectF) -> None:
        from core.image_ops import blur_region_pil, pixelate_region_pil, redact_region_pil

        box = (int(round(rect.x())), int(round(rect.y())), int(round(rect.width())), int(round(rect.height())))
        self._push_undo()
        if self.blur_mode == "pixelate":
            block = max(4, self.blur_strength // 2)
            self._working_img = pixelate_region_pil(self._working_img, box, block_size=block)
        elif self.blur_mode == "redact":
            self._working_img = redact_region_pil(self._working_img, box, color=self.redact_color)
        else:
            self._working_img = blur_region_pil(self._working_img, box, radius=self.blur_strength)
        self._refresh_canvas(reset_view=False)

    def undo(self) -> None:
        if not self._undo_stack:
            return
        self._redo_stack.append(self._working_img.copy())
        self._working_img = self._undo_stack.pop()
        self._refresh_canvas(reset_view=False)

    def redo(self) -> None:
        if not self._redo_stack:
            return
        self._undo_stack.append(self._working_img.copy())
        self._working_img = self._redo_stack.pop()
        self._refresh_canvas(reset_view=False)

    def reset_all(self) -> None:
        self._push_undo()
        self._working_img = self._original_img.copy()
        self._refresh_canvas(reset_view=True)

    # ---------- Save Actions ----------

    def save_copy(self) -> Path:
        from core.converter import resolve_output_path
        from core.image_ops import save_pil_image

        out = resolve_output_path(self.image_path, self.image_path.suffix, suffix="_edited")
        save_pil_image(self._working_img, out, strip_metadata=bool(config.get("strip_metadata", True)))
        config.set("last_output_path", str(out))
        show_toast(f"Saved: {out.name}", title="Image Saved", file_path=out, kind="success")
        return out

    def save_and_compress(self) -> None:
        out = self.save_copy()
        from ui.compress_dialog import CompressDialog

        self._comp = CompressDialog(str(out))
        self._comp.show()
        self.close()

    def copy_to_clipboard(self) -> None:
        pm = _pil_to_qpixmap(self._working_img)
        QGuiApplication.clipboard().setPixmap(pm)
        show_toast("Edited image copied to clipboard.", title="Fily Editor", kind="info")

    def overwrite_original(self) -> None:
        reply = QMessageBox.question(
            self,
            "Overwrite Original",
            f"Replace '{self.image_path.name}' with your edited version?\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        from core.image_ops import save_pil_image

        save_pil_image(self._working_img, self.image_path, strip_metadata=bool(config.get("strip_metadata", True)))
        config.set("last_output_path", str(self.image_path))
        show_toast(
            f"Overwrote {self.image_path.name}",
            title="Image Updated",
            file_path=self.image_path,
            kind="success",
        )

    def closeEvent(self, event) -> None:
        # Release large pixel buffers immediately on close
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.canvas.pixmap = None
        super().closeEvent(event)
