"""Persistent user configuration stored in %APPDATA%\\Fily\\config.json."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def get_app_data_dir() -> Path:
    base = os.getenv("APPDATA")
    if base:
        app_dir = Path(base) / "Fily"
    else:
        app_dir = Path.home() / ".fily"
    app_dir.mkdir(parents=True, exist_ok=True)
    return app_dir


class Config:
    DEFAULTS: dict[str, Any] = {
        "theme": "auto",  # "light" | "dark" | "auto"
        "output_folder_mode": "same",  # "same" | "custom"
        "custom_output_folder": "",
        "strip_metadata": True,
        "compression_preset": "visually_lossless",  # "visually_lossless" | "balanced" | "custom"
        "webp_lossless": False,
        "enable_hwp": False,
        "context_menu_enabled": True,
        "context_menu_mode": "all",  # "all" (*) | "associations" (SystemFileAssociations)
        "path_enabled": True,
        "last_output_path": "",
        "setup_done": False,
        "registered_exe_path": "",
    }

    def __init__(self, config_path: Path | None = None) -> None:
        self.app_data = get_app_data_dir()
        self.config_path = config_path or (self.app_data / "config.json")
        self.defaults = dict(self.DEFAULTS)
        self.data: dict[str, Any] = self.load()

    def load(self) -> dict[str, Any]:
        if self.config_path.exists():
            try:
                raw = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    merged = dict(self.defaults)
                    merged.update(raw)
                    return merged
            except (OSError, json.JSONDecodeError):
                pass
        return dict(self.defaults)

    def save(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.data, indent=2, ensure_ascii=False)
        try:
            fd, tmp_name = tempfile.mkstemp(
                dir=str(self.config_path.parent), prefix=".config_", suffix=".tmp"
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(payload)
                os.replace(tmp_name, self.config_path)
            except Exception:
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)
                raise
        except OSError:
            self.config_path.write_text(payload, encoding="utf-8")

    def get(self, key: str, default: Any = None) -> Any:
        if key in self.data:
            return self.data[key]
        if default is not None:
            return default
        return self.defaults.get(key)

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value
        self.save()

    def update(self, values: dict[str, Any]) -> None:
        self.data.update(values)
        self.save()


config = Config()
