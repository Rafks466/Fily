"""Sleek rounded frosted launch window shown when Fily opens without CLI files."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QDragEnterEvent, QDropEvent, QGuiApplication
from PyQt6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.config import config
from ui.theme import get_theme
from ui.toast import reveal_in_folder, show_toast


class DropZone(QWidget):
    def __init__(
        self,
        on_files: Callable[[List[str]], None],
        on_settings: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.on_files = on_files
        self.on_settings = on_settings
        self._drag_pos: QPointF | None = None
        self._hovering_drop = False

        self.setAcceptDrops(True)
        self.setWindowTitle("Fily")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(410, 320)

        self._build_ui()
        self._center_on_screen()

    def _build_ui(self) -> None:
        theme = get_theme()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)

        self.card = QFrame()
        self.card.setObjectName("dropCard")
        self.card.setStyleSheet(self._card_style(theme, dragging=False))

        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 80))
        self.card.setGraphicsEffect(shadow)

        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(20, 14, 20, 18)
        lay.setSpacing(12)

        # Top bar
        top = QHBoxLayout()
        brand = QLabel("● Fily")
        brand.setStyleSheet(
            f"font-size: 16px; font-weight: 800; color: {theme.accent}; background: transparent;"
        )
        top.addWidget(brand)
        top.addStretch(1)

        close_btn = QPushButton("×")
        close_btn.setFixedSize(28, 28)
        close_btn.setToolTip("Close (Esc)")
        close_btn.setStyleSheet(
            f"QPushButton {{ border: none; border-radius: 14px; background: transparent; "
            f"color: {theme.text_muted}; font-size: 18px; }}"
            f"QPushButton:hover {{ background: rgba(148,163,184,0.22); color: {theme.text_primary}; }}"
        )
        close_btn.clicked.connect(self.close)
        top.addWidget(close_btn)
        lay.addLayout(top)

        # Dashed drop target
        self.target_box = QFrame()
        self.target_box.setObjectName("targetBox")
        self.target_box.setStyleSheet(
            f"QFrame#targetBox {{ border: 2px dashed {theme.border_css}; border-radius: 16px; "
            f"background: {'rgba(15,23,42,0.35)' if theme.is_dark else 'rgba(241,245,249,0.75)'}; }}"
        )
        box_lay = QVBoxLayout(self.target_box)
        box_lay.setContentsMargins(16, 26, 16, 26)
        box_lay.setSpacing(6)

        icon_lbl = QLabel("◎")
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_lbl.setStyleSheet(f"font-size: 40px; color: {theme.accent}; background: transparent; border: none;")
        box_lay.addWidget(icon_lbl)

        title = QLabel("Drop files here to open radial menu")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(
            f"font-size: 14px; font-weight: 700; color: {theme.text_primary}; background: transparent; border: none;"
        )
        box_lay.addWidget(title)

        sub = QLabel("PDF · DOCX · XLSX · PPTX · Images · 100% Offline")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet(f"font-size: 11px; color: {theme.text_muted}; background: transparent; border: none;")
        box_lay.addWidget(sub)

        browse_btn = QPushButton("Browse Files…")
        browse_btn.setObjectName("primary")
        browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_btn.clicked.connect(self.browse)
        box_lay.addSpacing(6)
        box_lay.addWidget(browse_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        lay.addWidget(self.target_box, stretch=1)

        # Bottom action buttons
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        last_btn = QPushButton("Open Last Output")
        last_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        last_btn.clicked.connect(self._open_last_output)
        bottom.addWidget(last_btn)

        settings_btn = QPushButton("Settings")
        settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        settings_btn.clicked.connect(self._open_settings)
        bottom.addWidget(settings_btn)
        lay.addLayout(bottom)

        outer.addWidget(self.card)

    def _card_style(self, theme, *, dragging: bool) -> str:
        border = theme.accent if dragging else theme.border_css
        return (
            f"QFrame#dropCard {{ background: {theme.surface_css}; border: 1.5px solid {border}; "
            "border-radius: 20px; }}"
            + theme.button_css
        )

    def _center_on_screen(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        self.move(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)

    def _open_last_output(self) -> None:
        last = str(config.get("last_output_path") or "").strip()
        if last and Path(last).exists():
            reveal_in_folder(last)
        else:
            show_toast("No recent output file found yet.", title="Fily", kind="info")

    def _open_settings(self) -> None:
        if self.on_settings:
            self.on_settings()
        else:
            from ui.settings_dialog import SettingsDialog

            self._settings = SettingsDialog()
            self._settings.show()

    def browse(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Select Files for Fily")
        if files:
            self.close()
            self.on_files(files)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            theme = get_theme()
            self.card.setStyleSheet(self._card_style(theme, dragging=True))
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        theme = get_theme()
        self.card.setStyleSheet(self._card_style(theme, dragging=False))
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        files = [
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.isLocalFile() and Path(url.toLocalFile()).is_file()
        ]
        theme = get_theme()
        self.card.setStyleSheet(self._card_style(theme, dragging=False))
        if files:
            self.close()
            self.on_files(files)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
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
