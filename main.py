"""Fily — Ultra-fast, 100% offline radial file converter & quick-editor.

CRITICAL PERFORMANCE RULE:
Only PyQt6 + stdlib are imported at module level so right-click popup latency
stays sub-300ms. Heavy libraries load lazily inside QThread workers.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

from core.config import config
from core.registry import ensure_first_run_setup, get_app_root

SOCKET_NAME = "fily_single_instance_ipc_v1"
DEBOUNCE_MS = 160


def _parse_args(argv: List[str]) -> tuple[List[str], bool, bool]:
    files: List[str] = []
    open_settings = False
    skip_register = False
    for arg in argv[1:]:
        if arg == "--settings":
            open_settings = True
        elif arg == "--no-register":
            skip_register = True
        elif arg.startswith("--"):
            continue
        else:
            p = Path(arg)
            if p.exists():
                files.append(str(p.resolve()))
    return files, open_settings, skip_register


def _send_to_existing_instance(files: List[str], open_settings: bool) -> bool:
    socket = QLocalSocket()
    socket.connectToServer(SOCKET_NAME)
    if not socket.waitForConnected(180):
        return False
    lines = list(files)
    if open_settings:
        lines.append("__FILY_SETTINGS__")
    payload = "\n".join(lines).encode("utf-8")
    if payload:
        socket.write(payload)
        socket.waitForBytesWritten(500)
    socket.disconnectFromServer()
    return True


def _load_app_icon() -> QIcon:
    if getattr(sys, "frozen", False):
        return QIcon(sys.executable)
    ico = get_app_root() / "assets" / "fily.ico"
    if ico.exists():
        return QIcon(str(ico))
    return QIcon()


class FilyAppController:
    """Owns the active window, IPC server, and 160ms multi-file debounce."""

    def __init__(self, app: QApplication, server: QLocalServer) -> None:
        self.app = app
        self.server = server
        self.pending_files: List[str] = []
        self.active_window = None
        self._settings_win = None

        self._debounce = QTimer()
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(DEBOUNCE_MS)
        self._debounce.timeout.connect(self._flush_pending_files)

        self.server.newConnection.connect(self._on_ipc_connection)

    def _on_ipc_connection(self) -> None:
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            if sock is None:
                continue
            if sock.waitForReadyRead(400):
                raw = bytes(sock.readAll().data()).decode("utf-8", errors="ignore")
                lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
                if "__FILY_SETTINGS__" in lines:
                    lines = [ln for ln in lines if ln != "__FILY_SETTINGS__"]
                    self.show_settings()
                if lines:
                    self.enqueue_files(lines)
            sock.close()

    def enqueue_files(self, files: List[str]) -> None:
        for f in files:
            if f not in self.pending_files:
                self.pending_files.append(f)
        self._debounce.start()

    def _flush_pending_files(self) -> None:
        if not self.pending_files:
            return
        batch = list(self.pending_files)
        self.pending_files.clear()
        self.show_radial_menu(batch)

    def show_radial_menu(self, files: List[str]) -> None:
        from ui.radial_menu import FilyRadialMenu

        if isinstance(self.active_window, FilyRadialMenu) and self.active_window.isVisible():
            self.active_window.add_files(files)
            self.active_window.raise_()
            self.active_window.activateWindow()
            return

        if self.active_window is not None:
            try:
                self.active_window.close()
            except Exception:
                pass

        menu = FilyRadialMenu(files)
        self.active_window = menu
        menu.show()
        menu.raise_()
        menu.activateWindow()
        menu.setFocus()

    def show_drop_zone(self) -> None:
        from ui.drop_zone import DropZone

        dz = DropZone(on_files=self.show_radial_menu, on_settings=self.show_settings)
        self.active_window = dz
        dz.show()
        dz.raise_()
        dz.activateWindow()

    def show_settings(self) -> None:
        from ui.settings_dialog import SettingsDialog

        self._settings_win = SettingsDialog()
        self._settings_win.show()
        self._settings_win.raise_()
        self._settings_win.activateWindow()


def main() -> int:
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = QApplication(sys.argv)
    app.setApplicationName("Fily")
    app.setQuitOnLastWindowClosed(True)
    icon = _load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    files, open_settings, skip_register = _parse_args(sys.argv)

    # First-run zero-admin HKCU PATH & context menu registration
    if not skip_register:
        try:
            ensure_first_run_setup(config, dry_run=False)
        except Exception:
            pass

    # Merge multi-file Explorer invocations into a single radial wheel
    if _send_to_existing_instance(files, open_settings):
        return 0

    QLocalServer.removeServer(SOCKET_NAME)
    server = QLocalServer()
    server.listen(SOCKET_NAME)

    controller = FilyAppController(app, server)
    if open_settings:
        controller.show_settings()
    elif files:
        # Short wait allows sibling Explorer invocations to coalesce cleanly.
        controller.enqueue_files(files)
    else:
        controller.show_drop_zone()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
