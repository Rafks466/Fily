"""Fily Settings dialog: theme, output folder, compression defaults, registry & PATH."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.config import config
from core.registry import (
    add_to_path,
    is_context_menu_registered,
    is_path_registered,
    register_context_menu,
    remove_from_path,
    uninstall_all,
    unregister_context_menu,
)
from ui.theme import get_theme
from ui.toast import show_toast


class SettingsDialog(QWidget):
    settings_changed = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Fily Settings")
        self.setMinimumWidth(440)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self._build_ui()

    def _build_ui(self) -> None:
        theme = get_theme()
        self.setStyleSheet(
            f"QWidget {{ background: {theme.panel_bg_css}; color: {theme.text_primary}; "
            "font-family: 'Segoe UI'; font-size: 12px; }}"
            f"QLabel#section {{ font-weight: 700; font-size: 13px; color: {theme.accent}; margin-top: 6px; }}"
            f"QLabel#hint {{ color: {theme.text_muted}; font-size: 11px; }}"
            f"QFrame#sep {{ background: {theme.border_css}; max-height: 1px; }}"
            + theme.button_css
            + theme.input_css
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(10)

        header = QLabel("Fily Preferences")
        header.setStyleSheet("font-size: 17px; font-weight: 800;")
        root.addWidget(header)

        # Appearance
        sec1 = QLabel("Appearance & Output")
        sec1.setObjectName("section")
        root.addWidget(sec1)

        theme_row = QHBoxLayout()
        theme_row.addWidget(QLabel("Theme:"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItem("Auto (Follow Windows)", "auto")
        self.theme_combo.addItem("Light Frosted Glass", "light")
        self.theme_combo.addItem("Dark Frosted Glass", "dark")
        idx = self.theme_combo.findData(config.get("theme", "auto"))
        self.theme_combo.setCurrentIndex(max(0, idx))
        theme_row.addWidget(self.theme_combo, 1)
        root.addLayout(theme_row)

        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("Output Folder:"))
        self.out_mode_combo = QComboBox()
        self.out_mode_combo.addItem("Same folder as source file", "same")
        self.out_mode_combo.addItem("Custom folder", "custom")
        midx = self.out_mode_combo.findData(config.get("output_folder_mode", "same"))
        self.out_mode_combo.setCurrentIndex(max(0, midx))
        self.out_mode_combo.currentIndexChanged.connect(self._toggle_custom_dir)
        out_row.addWidget(self.out_mode_combo, 1)
        root.addLayout(out_row)

        dir_row = QHBoxLayout()
        self.custom_dir_edit = QLineEdit(str(config.get("custom_output_folder", "")))
        self.custom_dir_edit.setPlaceholderText("Choose output directory…")
        dir_row.addWidget(self.custom_dir_edit, 1)
        self.browse_dir_btn = QPushButton("Browse…")
        self.browse_dir_btn.clicked.connect(self._browse_dir)
        dir_row.addWidget(self.browse_dir_btn)
        root.addLayout(dir_row)
        self._toggle_custom_dir()

        # Image & Format options
        sep1 = QFrame()
        sep1.setObjectName("sep")
        root.addWidget(sep1)

        sec2 = QLabel("Conversion & Compression")
        sec2.setObjectName("section")
        root.addWidget(sec2)

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel("Default Preset:"))
        self.preset_combo = QComboBox()
        self.preset_combo.addItem("Visually Lossless (JPEG q88 4:4:4)", "visually_lossless")
        self.preset_combo.addItem("Balanced (Smaller size)", "balanced")
        self.preset_combo.addItem("Custom", "custom")
        pidx = self.preset_combo.findData(config.get("compression_preset", "visually_lossless"))
        self.preset_combo.setCurrentIndex(max(0, pidx))
        preset_row.addWidget(self.preset_combo, 1)
        root.addLayout(preset_row)

        self.meta_check = QCheckBox("Strip metadata (EXIF) after auto-rotating upright")
        self.meta_check.setChecked(bool(config.get("strip_metadata", True)))
        root.addWidget(self.meta_check)

        self.webp_lossless_check = QCheckBox("Prefer true lossless WebP compression by default")
        self.webp_lossless_check.setChecked(bool(config.get("webp_lossless", False)))
        root.addWidget(self.webp_lossless_check)

        self.hwp_check = QCheckBox("Enable optional HWP/HWPX menu labels")
        self.hwp_check.setChecked(bool(config.get("enable_hwp", False)))
        root.addWidget(self.hwp_check)

        # Windows Integration
        sep2 = QFrame()
        sep2.setObjectName("sep")
        root.addWidget(sep2)

        sec3 = QLabel("Windows Integration (No Admin Required)")
        sec3.setObjectName("section")
        root.addWidget(sec3)

        self.ctx_check = QCheckBox('Windows 10/11 Context Menu ("Open with Fily")')
        self.ctx_check.setChecked(is_context_menu_registered() or bool(config.get("context_menu_enabled", True)))
        self.ctx_check.setToolTip(
            "Note for Windows 11: Classic HKCU shell entries appear under "
            '"Show more options" (Shift+F10).'
        )
        root.addWidget(self.ctx_check)

        win11_hint = QLabel(
            'Windows 11 tip: classic HKCU entries appear under "Show more options" (Shift+F10).'
        )
        win11_hint.setObjectName("hint")
        win11_hint.setWordWrap(True)
        root.addWidget(win11_hint)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Context Menu Scope:"))
        self.ctx_mode_combo = QComboBox()
        self.ctx_mode_combo.addItem("All files (*)", "all")
        self.ctx_mode_combo.addItem("Supported extensions only", "associations")
        cidx = self.ctx_mode_combo.findData(config.get("context_menu_mode", "all"))
        self.ctx_mode_combo.setCurrentIndex(max(0, cidx))
        mode_row.addWidget(self.ctx_mode_combo, 1)
        root.addLayout(mode_row)

        self.path_check = QCheckBox("Add Fily directory to User PATH (HKCU\\Environment)")
        self.path_check.setChecked(is_path_registered() or bool(config.get("path_enabled", True)))
        root.addWidget(self.path_check)

        # Actions
        root.addSpacing(8)
        btn_row = QHBoxLayout()
        uninstall_btn = QPushButton("Uninstall Registry & PATH")
        uninstall_btn.setObjectName("danger")
        uninstall_btn.clicked.connect(self._uninstall)
        btn_row.addWidget(uninstall_btn)
        btn_row.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.close)
        btn_row.addWidget(cancel_btn)

        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self.save)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)

    def _toggle_custom_dir(self) -> None:
        is_custom = self.out_mode_combo.currentData() == "custom"
        self.custom_dir_edit.setEnabled(is_custom)
        self.browse_dir_btn.setEnabled(is_custom)

    def _browse_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Default Output Folder")
        if chosen:
            self.custom_dir_edit.setText(chosen)

    def _uninstall(self) -> None:
        messages = uninstall_all(config_obj=config)
        self.ctx_check.setChecked(False)
        self.path_check.setChecked(False)
        show_toast("\n".join(messages), title="Fily Uninstalled Integration", kind="info")

    def save(self) -> None:
        ctx_enabled = self.ctx_check.isChecked()
        ctx_mode = str(self.ctx_mode_combo.currentData())
        path_enabled = self.path_check.isChecked()

        config.update(
            {
                "theme": self.theme_combo.currentData(),
                "output_folder_mode": self.out_mode_combo.currentData(),
                "custom_output_folder": self.custom_dir_edit.text().strip(),
                "compression_preset": self.preset_combo.currentData(),
                "strip_metadata": self.meta_check.isChecked(),
                "webp_lossless": self.webp_lossless_check.isChecked(),
                "enable_hwp": self.hwp_check.isChecked(),
                "context_menu_enabled": ctx_enabled,
                "context_menu_mode": ctx_mode,
                "path_enabled": path_enabled,
            }
        )

        notes: list[str] = []
        if path_enabled:
            _, msg = add_to_path()
            notes.append(msg)
        else:
            _, msg = remove_from_path()
            notes.append(msg)

        if ctx_enabled:
            _, msg = register_context_menu(mode=ctx_mode)
            notes.append(msg)
        else:
            _, msg = unregister_context_menu()
            notes.append(msg)

        self.settings_changed.emit()
        show_toast("Settings saved.\n" + "\n".join(notes), title="Fily", kind="success")
        self.close()
