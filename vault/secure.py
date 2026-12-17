"""macOS encrypted APFS images. Plaintext stays inside the mounted volume."""
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path

from . import space
from .ios import Problem

HDI = "/usr/bin/hdiutil"


def require_images():
    if sys.platform != "darwin":
        raise Problem("只有 macOS 支援 .sparsebundle 加密封存。請在 Mac 上開啟映像，或使用一般封存資料夾。")


def _run(args, password, message):
    if not password or any(c in password for c in "\0\r\n"):
        raise Problem("請輸入有效的封存密碼。")
    # hdiutil reads a NUL-terminated UTF-8 passphrase from stdin, never argv.
    result = subprocess.run([HDI, *args, "-stdinpass"], input=password.encode() + b"\0",
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise Problem(message)


class Image:
    def __init__(self, path):
        require_images()
        self.path = Path(path)
        self.mount = None

    def create(self, password):
        if len(password) < 10:
            raise Problem("新封存密碼至少需要 10 個字元。")
        if self.path.exists() or self.path.is_symlink():
            raise Problem("已有同名磁碟映像，請更換儲存位置。")
        free = space.check(self.path.parent, space.GIB, check_format=True)
        # A sparse bundle allocates bands only as data is written.
        size = max(2, free // space.GIB + 1)
        _run(["create", "-type", "SPARSEBUNDLE", "-size", f"{size}g", "-fs", "APFS",
              "-nospotlight", "-volname", "LineBackup", "-encryption", "AES-256", str(self.path)],
             password, "無法建立加密封存。請檢查磁碟空間及寫入權限。")

    def attach(self, password, *, writable=False):
        if self.path.suffix.lower() != ".sparsebundle" or not self.path.is_dir() or self.path.is_symlink():
            raise Problem("請選擇本工具建立的 .sparsebundle 加密封存。")
        check = subprocess.run([HDI, "isencrypted", "-plist", str(self.path)], capture_output=True)
        if check.returncode or not plistlib.loads(check.stdout).get("encrypted"):
            raise Problem("此映像未加密或格式無效，已停止掛載。")
        directory = Path(tempfile.mkdtemp(prefix="line-backup-"))
        args = ["attach", "-nobrowse", "-noautoopen", "-mountpoint", str(directory)]
        if not writable:
            args.append("-readonly")
        try:
            _run([*args, str(self.path)], password, "無法開啟加密封存。請確認密碼正確，且映像未在其他位置掛載。")
        except BaseException:
            if not directory.is_mount():
                directory.rmdir()
            raise
        if not directory.is_mount():
            directory.rmdir()
            raise Problem("加密磁碟掛載失敗，已停止寫入。")
        self.mount = directory
        return directory

    def locate(self, *, partial=False):
        candidates = [p for p in self.mount.glob("LINE-*") if p.is_dir() and not p.is_symlink()
                      and p.name.endswith(".partial") == partial]
        if len(candidates) != 1:
            raise Problem("找不到唯一的封存。若先前建立索引中斷，請選「接續加密暫存」。")
        return candidates[0]

    def close(self):
        if self.mount is None:
            return
        if self.mount.is_mount():
            result = subprocess.run([HDI, "detach", str(self.mount)], capture_output=True, timeout=45)
            if result.returncode:
                raise Problem("加密磁碟仍在使用中。請停止播放、關閉相關檔案後重試退出。")
        if self.mount.exists():
            self.mount.rmdir()
        self.mount = None
