"""Non-blocking frosted notification toast with Open File / Open Folder actions."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QColor, QGuiApplication
from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.theme import get_theme

# Keep live references so toasts aren't garbage-collected before auto-dismiss.
_ACTIVE_TOASTS: list["Toast"] = []


def open_path(target: str | Path) -> None:
    p = Path(target)
    if not p.exists():
        return
    try:
        if os.name == "nt":
            os.startfile(str(p))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception:
        pass


def reveal_in_folder(target: str | Path) -> None:
    p = Path(target)
    if p.is_dir():
        open_path(p)
        return
    if os.name == "nt" and p.exists():
        try:
            subprocess.Popen(["explorer", "/select,", str(p.resolve())])
            return
        except Exception:
            pass
    if p.parent.exists():
        open_path(p.parent)


class Toast(QWidget):
    def __init__(
        self,
        message: str,
        *,
        title: str = "Fily",
        file_path: Optional[str | Path] = None,
        folder_path: Optional[str | Path] = None,
        kind: str = "success",  # "success" | "info" | "warning" | "error"
        duration_ms: int = 5500,
    ) -> None:
        super().__init__()
        self.file_path = Path(file_path) if file_path else None
        self.folder_path = Path(folder_path) if folder_path else (
            self.file_path.parent if self.file_path and self.file_path.is_file() else self.file_path
        )
        self.duration_ms = duration_ms

        theme = get_theme()
        accent_map = {
            "success": "#10B981",
            "info": theme.accent,
            "warning": "#F59E0B",
            "error": "#EF4444",
        }
        badge_color = accent_map.get(kind, theme.accent)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)

        card = QFrame()
        card.setObjectName("toastCard")
        card.setStyleSheet(
            f"QFrame#toastCard {{ background: {theme.surface_css}; "
            f"border: 1px solid {theme.border_css}; border-left: 4px solid {badge_color}; "
            "border-radius: 12px; }}"
            f"QLabel {{ color: {theme.text_primary}; background: transparent; border: none; }}"
            f"QLabel#muted {{ color: {theme.text_muted}; }}"
            + theme.button_css
        )
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 75))
        card.setGraphicsEffect(shadow)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)

        header = QHBoxLayout()
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet(f"font-weight: 700; font-size: 13px; color: {badge_color};")
        header.addWidget(title_lbl)
        header.addStretch(1)

        close_btn = QPushButton("×")
        close_btn.setFixedSize(22, 22)
        close_btn.setStyleSheet(
            f"QPushButton {{ border: none; background: transparent; color: {theme.text_muted}; "
            "font-size: 15px; padding: 0; }}"
            f"QPushButton:hover {{ color: {theme.text_primary}; }}"
        )
        close_btn.clicked.connect(self.close)
        header.addWidget(close_btn)
        lay.addLayout(header)

        msg_lbl = QLabel(message)
        msg_lbl.setObjectName("muted")
        msg_lbl.setWordWrap(True)
        msg_lbl.setMaximumWidth(340)
        msg_lbl.setStyleSheet(f"font-size: 12px; color: {theme.text_primary};")
        lay.addWidget(msg_lbl)

        if self.file_path or self.folder_path:
            btns = QHBoxLayout()
            btns.setSpacing(8)
            if self.file_path and self.file_path.exists():
                open_btn = QPushButton("Open File")
                open_btn.setObjectName("primary")
                open_btn.clicked.connect(self._on_open_file)
                btns.addWidget(open_btn)
            if self.folder_path and self.folder_path.exists():
                folder_btn = QPushButton("Open Folder")
                folder_btn.clicked.connect(self._on_open_folder)
                btns.addWidget(folder_btn)
            btns.addStretch(1)
            lay.addLayout(btns)

        outer.addWidget(card)
        self.adjustSize()
        self._position_bottom_right()

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.close)
        if duration_ms > 0:
            self._timer.start(duration_ms)

        _ACTIVE_TOASTS.append(self)

    def _position_bottom_right(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        stack_offset = min(len(_ACTIVE_TOASTS), 4) * 18
        x = geo.right() - self.width() - 18
        y = geo.bottom() - self.height() - 18 - stack_offset
        self.move(max(geo.left() + 8, x), max(geo.top() + 8, y))

    def _on_open_file(self) -> None:
        if self.file_path:
            open_path(self.file_path)
        self.close()

    def _on_open_folder(self) -> None:
        target = self.file_path if (self.file_path and self.file_path.exists()) else self.folder_path
        if target:
            reveal_in_folder(target)
        self.close()

    def enterEvent(self, event) -> None:
        self._timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if self.duration_ms > 0:
            self._timer.start(2500)
        super().leaveEvent(event)

    def closeEvent(self, event) -> None:
        if self in _ACTIVE_TOASTS:
            _ACTIVE_TOASTS.remove(self)
        super().closeEvent(event)


def show_toast(
    message: str,
    *,
    title: str = "Fily",
    file_path: Optional[str | Path] = None,
    folder_path: Optional[str | Path] = None,
    kind: str = "success",
    duration_ms: int = 5500,
) -> Toast:
    toast = Toast(
        message,
        title=title,
        file_path=file_path,
        folder_path=folder_path,
        kind=kind,
        duration_ms=duration_ms,
    )
    toast.show()
    return toast
