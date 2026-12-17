"""Native desktop integration for the local viewer."""

import os
import subprocess
import sys
from contextlib import contextmanager, suppress
from pathlib import Path

from .ios import Problem


def windows_backup_dir():
    home = Path.home()
    roaming = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    for parent in (home / "Apple", roaming / "Apple Computer"):
        path = parent / "MobileSync" / "Backup"
        if path.is_dir():
            return path
    return home


def choose_windows(*, backup, archive):
    try:
        from tkinter import Tk, TclError, filedialog
    except ImportError as exc:
        raise Problem("無法載入資料夾選擇器，請直接貼上資料夾路徑。") from exc
    title = "選擇儲存位置"
    if backup:
        title = "選擇包含 Manifest.db 的裝置備份資料夾"
    elif archive:
        title = "選擇 LINE 封存或 .partial 暫存資料夾"
    try:
        window = Tk()
        try:
            window.withdraw()
            window.attributes("-topmost", True)
            selection = filedialog.askdirectory(
                parent=window, title=title, mustexist=True,
                initialdir=str(windows_backup_dir() if backup else Path.home()),
            )
            return str(Path(selection)) if selection else ""
        finally:
            window.destroy()
    except TclError as exc:
        raise Problem("無法開啟選擇視窗，請直接貼上資料夾路徑。") from exc


@contextmanager
def keep_awake():
    """Inhibit idle sleep for this job only, without keeping the display on."""
    if os.name == "nt":
        import ctypes

        set_state = ctypes.windll.kernel32.SetThreadExecutionState
        continuous, system_required = 0x80000000, 0x00000001
        previous = set_state(continuous | system_required)
        try:
            yield
        finally:
            if previous:
                set_state(continuous | previous)
    else:
        inhibitor = None
        if sys.platform == "darwin":
            with suppress(OSError):
                inhibitor = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
        try:
            yield
        finally:
            if inhibitor:
                inhibitor.terminate()
                inhibitor.wait()
