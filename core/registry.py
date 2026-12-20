"""Zero-admin HKCU PATH & Windows Explorer context-menu integration.

Run `python -m core.registry --dry-run` to inspect planned registry/PATH
changes without touching the Windows registry.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
from pathlib import Path
from typing import Sequence

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # type: ignore[assignment]

SUPPORTED_EXTENSIONS: tuple[str, ...] = (
    ".pdf",
    ".doc",
    ".docx",
    ".txt",
    ".rtf",
    ".md",
    ".html",
    ".htm",
    ".xlsx",
    ".xls",
    ".csv",
    ".pptx",
    ".ppt",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".tiff",
    ".tif",
    ".gif",
    ".ico",
)

SHELL_KEY_ALL = r"Software\Classes\*\shell\Fily"
SHELL_KEY_ASSOC_FMT = r"Software\Classes\SystemFileAssociations\{ext}\shell\Fily"
ENV_KEY = r"Environment"
MENU_LABEL = "Open with Fily"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_app_root() -> Path:
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_icon_path() -> str:
    if is_frozen():
        return f"{Path(sys.executable).resolve()},0"
    ico = get_app_root() / "assets" / "fily.ico"
    return str(ico) if ico.exists() else f"{Path(sys.executable).resolve()},0"


def get_launch_command() -> str:
    """Return the exact command string Windows Explorer runs on right-click."""
    if is_frozen():
        exe = Path(sys.executable).resolve()
        return f'"{exe}" "%1"'

    py_exe = Path(sys.executable).resolve()
    pythonw = py_exe.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else py_exe
    main_py = get_app_root() / "main.py"
    return f'"{launcher}" "{main_py}" "%1"'


def get_registered_target() -> str:
    """Identifier used to detect moved executables/scripts."""
    if is_frozen():
        return str(Path(sys.executable).resolve())
    return str((get_app_root() / "main.py").resolve())


def _normalize_dir(entry: str) -> str:
    cleaned = entry.strip().strip('"')
    return os.path.normcase(os.path.normpath(cleaned)) if cleaned else ""


def compute_updated_path(current_path: str, target_dir: str) -> tuple[str, bool]:
    """Return (new_path_value, changed) with case-insensitive deduplication."""
    entries = [e for e in current_path.split(";") if e.strip()]
    target_norm = _normalize_dir(target_dir)
    if any(_normalize_dir(e) == target_norm for e in entries):
        return current_path, False
    entries.append(target_dir)
    return ";".join(entries), True


def compute_removed_path(current_path: str, target_dir: str) -> tuple[str, bool]:
    """Return (new_path_value, changed) removing target_dir safely."""
    entries = [e for e in current_path.split(";") if e.strip()]
    target_norm = _normalize_dir(target_dir)
    kept = [e for e in entries if _normalize_dir(e) != target_norm]
    if len(kept) == len(entries):
        return current_path, False
    return ";".join(kept), True


def broadcast_environment_change() -> None:
    """Notify Windows shells/Explorer that HKCU\\Environment changed."""
    if sys.platform != "win32":
        return
    try:
        hwnd_broadcast = 0xFFFF
        wm_settingchange = 0x001A
        smto_abortifhung = 0x0002
        result = ctypes.c_ulong(0)
        ctypes.windll.user32.SendMessageTimeoutW(
            hwnd_broadcast,
            wm_settingchange,
            0,
            "Environment",
            smto_abortifhung,
            3000,
            ctypes.byref(result),
        )
    except Exception:
        pass


def add_to_path(target_dir: str | None = None, dry_run: bool = False) -> tuple[bool, str]:
    """Append Fily's directory to HKCU\\Environment\\Path preserving type."""
    if sys.platform != "win32" or winreg is None:
        return False, "Skipped: Windows registry unavailable."

    folder = str(Path(target_dir).resolve() if target_dir else get_app_root())
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ENV_KEY, 0, winreg.KEY_READ) as rkey:
            try:
                current_val, reg_type = winreg.QueryValueEx(rkey, "Path")
            except FileNotFoundError:
                current_val, reg_type = "", winreg.REG_EXPAND_SZ
    except OSError as exc:
        return False, f"Failed to read HKCU\\Environment\\Path: {exc}"

    if reg_type not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
        reg_type = winreg.REG_EXPAND_SZ

    updated, changed = compute_updated_path(str(current_val), folder)
    if not changed:
        return True, f"Already in User PATH: {folder}"

    if dry_run:
        return True, f"[DRY RUN] Would add to User PATH (type={reg_type}): {folder}"

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ENV_KEY, 0, winreg.KEY_SET_VALUE) as wkey:
            winreg.SetValueEx(wkey, "Path", 0, reg_type, updated)
        broadcast_environment_change()
        return True, f"Added to User PATH: {folder}"
    except OSError as exc:
        return False, f"Failed to update User PATH: {exc}"


def remove_from_path(target_dir: str | None = None, dry_run: bool = False) -> tuple[bool, str]:
    """Remove Fily's directory from HKCU\\Environment\\Path."""
    if sys.platform != "win32" or winreg is None:
        return False, "Skipped: Windows registry unavailable."

    folder = str(Path(target_dir).resolve() if target_dir else get_app_root())
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ENV_KEY, 0, winreg.KEY_READ) as rkey:
            try:
                current_val, reg_type = winreg.QueryValueEx(rkey, "Path")
            except FileNotFoundError:
                return True, "User PATH entry not present."
    except OSError as exc:
        return False, f"Failed to read HKCU\\Environment\\Path: {exc}"

    if reg_type not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
        reg_type = winreg.REG_EXPAND_SZ

    updated, changed = compute_removed_path(str(current_val), folder)
    if not changed:
        return True, "Fily directory was not in User PATH."

    if dry_run:
        return True, f"[DRY RUN] Would remove from User PATH: {folder}"

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ENV_KEY, 0, winreg.KEY_SET_VALUE) as wkey:
            winreg.SetValueEx(wkey, "Path", 0, reg_type, updated)
        broadcast_environment_change()
        return True, f"Removed from User PATH: {folder}"
    except OSError as exc:
        return False, f"Failed to update User PATH: {exc}"


def _delete_key_tree(root, subkey_path: str) -> None:
    """Recursively delete a registry key tree safely (ignores missing keys)."""
    if winreg is None:
        return
    try:
        with winreg.OpenKey(root, subkey_path, 0, winreg.KEY_ALL_ACCESS) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _delete_key_tree(root, f"{subkey_path}\\{child}")
        winreg.DeleteKey(root, subkey_path)
    except FileNotFoundError:
        return
    except OSError:
        return


def _write_shell_entry(key_path: str, command: str, icon_path: str) -> None:
    assert winreg is not None
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, MENU_LABEL)
        winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, icon_path)
        with winreg.CreateKey(key, "command") as cmd_key:
            winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, command)


def unregister_context_menu(dry_run: bool = False) -> tuple[bool, str]:
    """Remove all Fily Explorer context-menu entries from HKCU."""
    if sys.platform != "win32" or winreg is None:
        return False, "Skipped: Windows registry unavailable."

    targets = [SHELL_KEY_ALL] + [SHELL_KEY_ASSOC_FMT.format(ext=e) for e in SUPPORTED_EXTENSIONS]
    if dry_run:
        return True, f"[DRY RUN] Would remove {len(targets)} HKCU shell keys."

    for key_path in targets:
        _delete_key_tree(winreg.HKEY_CURRENT_USER, key_path)
    return True, "Removed Fily context-menu entries."


def register_context_menu(
    mode: str = "all",
    dry_run: bool = False,
) -> tuple[bool, str]:
    """Register 'Open with Fily' under HKCU (zero administrator rights).

    mode: "all" -> HKCU\\Software\\Classes\\*\\shell\\Fily
          "associations" -> HKCU\\Software\\Classes\\SystemFileAssociations\\<ext>\\shell\\Fily
    """
    if sys.platform != "win32" or winreg is None:
        return False, "Skipped: Windows registry unavailable."

    command = get_launch_command()
    icon_path = get_icon_path()

    if dry_run:
        if mode == "associations":
            sample = SHELL_KEY_ASSOC_FMT.format(ext=".pdf")
            return (
                True,
                f"[DRY RUN] Would register {len(SUPPORTED_EXTENSIONS)} SystemFileAssociations "
                f"keys (e.g. HKCU\\{sample}) -> {command} (Icon={icon_path})",
            )
        return (
            True,
            f"[DRY RUN] Would register HKCU\\{SHELL_KEY_ALL} -> {command} (Icon={icon_path})",
        )

    try:
        # Clean previous mode entries to avoid duplicate menu items.
        unregister_context_menu(dry_run=False)
        if mode == "associations":
            for ext in SUPPORTED_EXTENSIONS:
                _write_shell_entry(SHELL_KEY_ASSOC_FMT.format(ext=ext), command, icon_path)
            return True, f"Registered 'Open with Fily' for {len(SUPPORTED_EXTENSIONS)} file types."

        _write_shell_entry(SHELL_KEY_ALL, command, icon_path)
        return True, "Registered 'Open with Fily' in Explorer context menu."
    except OSError as exc:
        return False, f"Failed to register context menu: {exc}"


def is_context_menu_registered() -> bool:
    if sys.platform != "win32" or winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SHELL_KEY_ALL):
            return True
    except OSError:
        pass
    try:
        sample = SHELL_KEY_ASSOC_FMT.format(ext=".pdf")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sample):
            return True
    except OSError:
        return False


def is_path_registered(target_dir: str | None = None) -> bool:
    if sys.platform != "win32" or winreg is None:
        return False
    folder = str(Path(target_dir).resolve() if target_dir else get_app_root())
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ENV_KEY, 0, winreg.KEY_READ) as rkey:
            current_val, _ = winreg.QueryValueEx(rkey, "Path")
            _, changed = compute_updated_path(str(current_val), folder)
            return not changed
    except OSError:
        return False


def ensure_first_run_setup(config_obj, dry_run: bool = False) -> list[str]:
    """Automatically configure HKCU PATH and context menu on first run or path move."""
    messages: list[str] = []
    current_target = get_registered_target()
    needs_setup = (
        not config_obj.get("setup_done")
        or config_obj.get("registered_exe_path") != current_target
    )
    if not needs_setup:
        return messages

    if config_obj.get("path_enabled", True):
        _, msg = add_to_path(dry_run=dry_run)
        messages.append(msg)

    if config_obj.get("context_menu_enabled", True):
        mode = str(config_obj.get("context_menu_mode", "all"))
        _, msg = register_context_menu(mode=mode, dry_run=dry_run)
        messages.append(msg)

    if not dry_run:
        config_obj.update(
            {
                "setup_done": True,
                "registered_exe_path": current_target,
            }
        )
    return messages


def uninstall_all(config_obj=None, dry_run: bool = False) -> list[str]:
    messages: list[str] = []
    _, m1 = unregister_context_menu(dry_run=dry_run)
    _, m2 = remove_from_path(dry_run=dry_run)
    messages.extend([m1, m2])
    if config_obj is not None and not dry_run:
        config_obj.update(
            {
                "context_menu_enabled": False,
                "path_enabled": False,
                "setup_done": False,
                "registered_exe_path": "",
            }
        )
    return messages


def _main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fily HKCU registry & PATH manager")
    parser.add_argument("--dry-run", action="store_true", help="Print planned changes without writing")
    parser.add_argument("--install", action="store_true", help="Install PATH and context menu")
    parser.add_argument("--uninstall", action="store_true", help="Remove PATH and context menu")
    parser.add_argument("--mode", choices=("all", "associations"), default="all")
    args = parser.parse_args(argv)

    if args.dry_run or (not args.install and not args.uninstall):
        print("=== Fily Registry Dry Run ===")
        print("App root:", get_app_root())
        print("Launch cmd:", get_launch_command())
        print("Icon:", get_icon_path())
        print("Currently registered (menu):", is_context_menu_registered())
        print("Currently registered (PATH):", is_path_registered())
        # Deduplication self-test
        sample = r"C:\Windows\System32;C:\Users\Test\Fily"
        out1, ch1 = compute_updated_path(sample, r"c:\users\test\fily\\")
        out2, ch2 = compute_updated_path(sample, r"C:\Tools\NewFily")
        out3, ch3 = compute_removed_path(out2, r"C:\Users\Test\Fily")
        assert not ch1 and out1 == sample, "Dedup failed"
        assert ch2 and r"C:\Tools\NewFily" in out2, "Append failed"
        assert ch3 and r"Fily;" not in out3, "Remove failed"
        print("PATH dedup/append/remove self-test: PASSED")
        _, m1 = add_to_path(dry_run=True)
        _, m2 = register_context_menu(mode=args.mode, dry_run=True)
        print(m1)
        print(m2)
        return 0

    if args.uninstall:
        for line in uninstall_all(dry_run=False):
            print(line)
        return 0

    _, m1 = add_to_path(dry_run=False)
    _, m2 = register_context_menu(mode=args.mode, dry_run=False)
    print(m1)
    print(m2)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
