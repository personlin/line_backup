"""Local verification receipts. Never write into the portable archive."""

import hashlib
import json
import os
import stat
import tempfile
import time
from pathlib import Path

from .ios import linked

if os.name == "nt":
    CACHE = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "LineBackup"
else:
    CACHE = Path.home() / "Library" / "Caches" / "line-backup"
CACHE = CACHE / "verification-v1"


def receipt(root):
    return CACHE / (hashlib.sha256(os.fsencode(root.resolve())).hexdigest() + ".json")


def fingerprint(root, info, image=None):
    """Cover the report, catalog, packed media and all loose objects, including v1."""
    digest = hashlib.sha256(json.dumps(info, sort_keys=True).encode())

    # macOS assigns a new device ID and mount directory on each attach.
    # Identify that volume by its backing bundle, retaining each inner inode.
    device = None
    if image is not None:
        try:
            bundle = image.stat()
            device = (bundle.st_dev, bundle.st_ino)
        except OSError:
            return None

    def add(path):
        s = path.lstat()
        if not stat.S_ISREG(s.st_mode):
            raise OSError("Unexpected archive entry")
        meta = (str(path.relative_to(root)), device or s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        digest.update(json.dumps(meta).encode())

    try:
        add(root / "catalog.sqlite")
        objects = root / "objects"
        if linked(objects) or not stat.S_ISDIR(objects.lstat().st_mode):
            return None
        for path in sorted(objects.iterdir()):
            if path.name.startswith("."):  # Finder metadata and AppleDouble sidecars
                continue
            if stat.S_ISDIR(path.lstat().st_mode):
                if linked(path):
                    return None
                for child in sorted(path.iterdir()):
                    if not child.name.startswith("."):
                        add(child)
            else:
                add(path)
        return digest.hexdigest()
    except OSError:
        return None  # Missing files, symlinks or unreadable metadata require full verification.


def lookup(root, signature):
    if signature:
        try:
            data = json.loads(receipt(root).read_text(encoding="utf-8"))
            stamp = data["verified_at"]
            if data["signature"] == signature and type(stamp) is int and 0 < stamp <= time.time():
                return stamp
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return None


def invalidate(root):
    try:
        receipt(root).unlink(missing_ok=True)
    except OSError:
        pass


def remember(root, info, before, image=None):
    if not before or before != fingerprint(root, info, image):
        return
    try:
        CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            path = Path(tmp) / "receipt.json"
            path.write_text(json.dumps({"signature": before, "verified_at": int(time.time())}), encoding="utf-8")
            path.replace(receipt(image or root))
    except OSError:
        pass  # A read-only or full cache must not prevent browsing.
