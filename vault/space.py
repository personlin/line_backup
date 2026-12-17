"""Conservative estimates, checked again on the server before copying."""
import os
import plistlib
import shutil
import subprocess
import sys

GIB = 1024**3
RESERVE = GIB // 2


def windows_filesystem(path):
    import ctypes

    kernel = ctypes.windll.kernel32
    volume = ctypes.create_unicode_buffer(32768)
    name = ctypes.create_unicode_buffer(256)
    if (kernel.GetVolumePathNameW(str(path.resolve()), volume, len(volume))
            and kernel.GetVolumeInformationW(volume.value, None, 0, None, None, None, name, len(name))):
        return name.value
    return "未知"


def describe(path):
    result = dict(free=shutil.disk_usage(path).free, filesystem="未知")
    if os.name == "nt":
        result["filesystem"] = windows_filesystem(path)
    elif sys.platform == "darwin":
        try:
            volume = path.resolve()
            while not volume.is_mount():
                volume = volume.parent
            data = subprocess.check_output(["/usr/sbin/diskutil", "info", "-plist", str(volume)],
                                           timeout=8, stderr=subprocess.DEVNULL)
            info = plistlib.loads(data)
            result["filesystem"] = info.get("FilesystemType") or info.get("FilesystemName") or "未知"
        except (OSError, subprocess.SubprocessError, ValueError, plistlib.InvalidFileException):
            pass
    return result


def check(path, needed=RESERVE, *, backing=None, check_format=False):
    from .ios import Problem

    if check_format and describe(path)["filesystem"].lower() in {"msdos", "fat", "fat32", "ms-dos fat32"}:
        raise Problem("DISK-002　FAT32 無法保存大型檔案。請選擇 NTFS、APFS 或 exFAT 磁碟。")
    if not os.access(path, os.W_OK):
        raise Problem("DISK-003　沒有寫入權限，請選擇其他儲存位置。")
    free = shutil.disk_usage(path).free
    if backing is not None:
        free = min(free, shutil.disk_usage(backing).free)
    if free < needed:
        raise Problem(f"DISK-001　預估需要 {needed/GIB:.2f} GiB，目前可用 {free/GIB:.2f} GiB。"
                      "請先釋放空間或選擇其他磁碟。")
    return free


def budget(total, databases, count):
    # Room for the largest WAL replay, derived rows, sort indexes and metadata.
    return total + databases * 2 + count * 2048 + RESERVE
