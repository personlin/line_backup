"""Read a completed local iOS backup. Never modify the source or its encryption settings."""

from . import space

import asyncio
import hashlib
import importlib.util
import os
import plistlib
import re
import shutil
import sqlite3
import subprocess
import struct
from contextlib import ExitStack, closing, nullcontext
from pathlib import Path


class Problem(Exception):
    pass


def linked(path):
    return path.is_symlink() or (os.name == "nt" and path.is_junction())


def regular(path):
    return not path.is_symlink() and path.is_file()


def read_plist(path):
    if not regular(path):
        raise Problem(f"找不到 {path.name}。請選擇含 Manifest.db 的完整備份資料夾。")
    with path.open("rb") as f:
        return plistlib.load(f)


def readonly(path, immutable=True):
    if not regular(path):
        raise Problem(f"找不到檔案 {path.name}")
    uri = path.as_uri() + "?mode=ro" + ("&immutable=1" if immutable else "")
    db = sqlite3.connect(uri, uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA temp_store=MEMORY")
    # Read-only mapping lets SQLite reuse the OS cache during large integrity checks.
    db.execute("PRAGMA mmap_size=2147483648")
    return db


def integrity(db):
    db.execute("PRAGMA cache_size=-65536")
    row = db.execute("PRAGMA integrity_check(1)").fetchone()
    if not row or row[0] != "ok":
        raise Problem("SQLite 完整性檢查失敗，請保留手機原始資料。")


def metadata(blob):
    if not blob:
        return {}
    archive = plistlib.loads(blob)
    objects = archive["$objects"]

    def resolve(obj):
        if isinstance(obj, plistlib.UID):
            obj = objects[obj.data]
        if isinstance(obj, dict) and "NS.data" in obj:
            return resolve(obj["NS.data"])
        return obj

    root = resolve(archive["$top"]["root"])
    return {k: resolve(root[k]) for k in ("Size", "ProtectionClass", "EncryptionKey", "Digest") if k in root}


def unwrap(key, value):
    from cryptography.hazmat.primitives.keywrap import aes_key_unwrap, InvalidUnwrap

    try:
        return aes_key_unwrap(key, value)
    except (InvalidUnwrap, ValueError) as e:
        raise Problem("無法解密。請確認 iPhone 本機備份密碼及備份完整性。") from e


class Keybag:
    def __init__(self, manifest, password):
        if importlib.util.find_spec("cryptography") is None:
            raise Problem("加密備份需要 cryptography。請依 README 安裝。")
        if not password:
            raise Problem("這是加密備份，請輸入建立本機備份時的密碼。")
        bag = manifest["BackupKeyBag"]
        attrs, groups = {}, []
        offset = 0
        block = attrs
        while offset < len(bag):
            tag, size = struct.unpack_from(">4sI", bag, offset)
            offset += 8
            data = bag[offset : offset + size]
            if len(data) != size:
                raise Problem("備份金鑰資料截斷。")
            offset += size
            if tag == b"UUID" and tag in attrs:
                block = {}
                groups.append(block)
            block[tag] = data

        def derive(hash_name, secret, salt, count, limit):
            iterations = int.from_bytes(attrs[count], "big")
            if not 0 < iterations <= limit:
                raise Problem("不支援的備份金鑰參數。")
            return hashlib.pbkdf2_hmac(hash_name, secret, attrs[salt], iterations, 32)

        key = password.encode("utf-8")
        if b"DPIC" in attrs:
            key = derive("sha256", key, b"DPSL", b"DPIC", 20000000)
        key = derive("sha1", key, b"SALT", b"ITER", 2000000)
        self.keys = {}
        for group in groups:
            if b"WPKY" in group and int.from_bytes(group.get(b"WRAP", b""), "big") & 2:
                cls = int.from_bytes(group[b"CLAS"], "big")
                self.keys[cls] = unwrap(key, group[b"WPKY"])
        self.manifest_key = self.file_key(manifest["ManifestKey"])

    def file_key(self, wrapped, cls=None):
        if not wrapped or len(wrapped) != 44:
            raise Problem("缺少檔案金鑰，無法確認備份內容。")
        cls = cls or int.from_bytes(wrapped[:4], "little")
        if cls not in self.keys:
            raise Problem(f"不支援的備份保護類別 {cls}。")
        return unwrap(self.keys[cls], wrapped[4:])


def copy_file(src, dst, meta, key=None, *, pack=None):
    """Stream, trim iOS block padding to declared size, check plaintext where possible."""
    size = meta.get("Size")
    dec = None
    if key is not None:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        dec = Cipher(algorithms.AES(key), modes.CBC(bytes(16))).decryptor()
    expected = meta.get("Digest")
    sha = hashlib.sha256()
    digest = hashlib.sha1() if isinstance(expected, bytes) and len(expected) == 20 else None
    total, tail = 0, b""
    if pack is None:
        dst.parent.mkdir(exist_ok=True, parents=True)
    with src.open("rb") as inp, (dst.open("xb") if pack is None else nullcontext(pack)) as out:

        def write(data):
            nonlocal total
            if dec and size is not None:
                data = data[: max(0, size - total)]
            total += len(data)
            sha.update(data)
            if digest:
                digest.update(data)
            out.write(data)

        while chunk := inp.read(1024 * 1024):
            if dec:
                chunk = tail + dec.update(chunk)
                chunk, tail = chunk[:-16], chunk[-16:]
            write(chunk)
        if dec:
            tail += dec.finalize()
            if size is None and tail and 1 <= tail[-1] <= 16 and tail.endswith(bytes([tail[-1]]) * tail[-1]):
                tail = tail[: -tail[-1]]
            write(tail)
            if size is not None and inp.tell() - size > 16:
                raise Problem("檔案長度與加密備份不符。")
    if size is not None and total != size:
        raise Problem(f"來源清單為 {size:,} 位元組，實際讀取 {total:,} 位元組。請保留原始備份。")
    if digest and digest.digest() != expected:
        raise Problem("內容與來源清單的 SHA-1 摘要不符。請保留原始備份。")
    return total, sha.hexdigest()


def hash_file(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def object_path(root, fid):
    if not re.fullmatch("[0-9a-f]{40}", fid):
        raise Problem("備份檔案識別碼無效。")
    path = root / fid[:2] / fid
    if linked(path.parent) or linked(path):
        raise Problem("不接受符號連結或目錄接合點。")
    return path


def pack_path(root):
    path = root / "objects" / "media.bin"
    if linked(path.parent) or not regular(path):
        raise Problem("找不到封存媒體檔或路徑無效。")
    return path


def source_info(root):
    status = read_plist(root / "Status.plist")
    if str(status.get("SnapshotState", "")).lower() != "finished":
        raise Problem("iPhone 備份尚未完成。請等整機備份結束。")
    manifest = read_plist(root / "Manifest.plist")
    if not regular(root / "Manifest.db") or (root / "Manifest.db-wal").exists():
        raise Problem("找不到已完成的 Manifest.db，請檢查備份版本與狀態。")
    date = status.get("Date") or manifest.get("Date")
    return manifest, str(date or "未知")


DOMAINS = (
    "AppDomain-jp.naver.line",
    "AppDomainGroup-group.com.linecorp.line",
    "AppDomain-com.linecorp.line",
    "AppDomainGroup-group.jp.naver.line",
)


CHAT_DATABASES = {"line.sqlite", "linesquare.sqlite", "unifiedgroup.sqlite"}
SQLITE_SUFFIXES = (".sqlite", ".sqlite3", ".db", ".store")
PACK_THRESHOLD = 10000


def check_sqlite_snapshot(path, size):
    """Require a self-consistent SQLite image, never infer completeness from a suffix."""
    with path.open("rb") as stream:
        header = stream.read(100)
    if len(header) != 100 or not header.startswith(b"SQLite format 3\0"):
        raise Problem("檔案大小不符，且不是有效的 SQLite 資料庫。")
    page = int.from_bytes(header[16:18], "big")
    page = 65536 if page == 1 else page
    pages = int.from_bytes(header[28:32], "big")
    if (not 512 <= page <= 65536 or page & (page - 1) or not pages
            or header[24:28] != header[92:96] or pages * page != size):
        raise Problem("SQLite 頁數與實際長度不符，可能有截斷。請保留原始備份。")


def copy_entry(src, out, rel, meta, key, warnings):
    """An unencrypted iOS SQLite snapshot can differ from the size recorded in Files."""
    expected = meta.get("Size")
    name = Path(rel).name
    actual = src.stat().st_size
    if (key is None and name.lower().endswith(SQLITE_SUFFIXES) and isinstance(expected, int)
            and expected > 0 and actual != expected):
        check_sqlite_snapshot(src, actual)
        # Retain any supplied digest. Never pad the file or edit the source manifest.
        result = copy_file(src, out, {**meta, "Size": actual})
        check_sqlite_snapshot(out, result[0])
        # Message databases undergo integrity_check with their WAL in build_index.
        if name.lower() not in CHAT_DATABASES:
            with closing(readonly(out)) as snapshot:
                integrity(snapshot)
        warnings.append(f"{name} 清單為 {expected:,} 位元組，實檔為 {actual:,} 位元組。"
                        "已依實檔封存並檢查 SQLite 結構，仍請對照手機內容。")
        return result
    return copy_file(src, out, meta, key)


def extract(source, dest, db, password, progress, warnings, *, backing=None):
    manifest, date = source_info(source)
    original_stat = (source / "Manifest.db").stat()
    temp = dest / "scratch" / "Manifest.db"
    bag = None
    path = source / "Manifest.db"
    if manifest.get("IsEncrypted"):
        space.check(dest, path.stat().st_size + space.RESERVE, backing=backing)
        progress("正在解鎖加密備份")
        bag = Keybag(manifest, password)
        copy_file(path, temp, {}, bag.manifest_key)
        path = temp
    progress("正在檢查 iOS 備份清單")
    with closing(readonly(path)) as index, ExitStack() as stack:
        where = """ FROM Files WHERE flags=1 AND (domain COLLATE NOCASE IN (?,?,?,?)
                    OR domain LIKE 'AppDomainPlugin-jp.naver.line.%'
                    OR domain LIKE 'AppDomainPlugin-com.linecorp.line.%')"""
        count = index.execute("SELECT count(*)" + where, DOMAINS).fetchone()[0]
        if not count:
            raise Problem("此份 iPhone 備份中找不到 LINE 資料。請確認裝置及備份日期。")
        progress("正在估算 LINE 檔案、索引與暫存空間")
        total = databases = 0
        for fid, rel, blob in index.execute("SELECT fileID,relativePath,file" + where, DOMAINS):
            size = metadata(blob).get("Size")
            if not isinstance(size, int) or size < 0:
                src = object_path(source, fid)
                size = src.stat().st_size if regular(src) else 0
            total += size
            if rel.lower().endswith((".sqlite", "-wal", "-journal")):
                databases += size
        needed = space.budget(total, databases, count)
        free = space.check(dest, needed, backing=backing)
        summary = f"預估需 {needed/space.GIB:.2f} GiB，可用 {free/space.GIB:.2f} GiB"
        # On exFAT each tiny file can consume 128 KiB. Store the original bytes
        # contiguously with per-file offsets and hashes, keeping SQLite files loose.
        pack = None
        if count >= PACK_THRESHOLD:
            (dest / "objects").mkdir(exist_ok=True)
            pack = stack.enter_context((dest / "objects" / "media.bin").open("xb", buffering=4*1024*1024))
        rows = index.execute("SELECT fileID,domain,relativePath,file" + where + " ORDER BY fileID", DOMAINS)
        for n, (fid, domain, rel, blob) in enumerate(rows, 1):
            if n == 1 or n % 100 == 0 or n == count:
                progress(f"正在複製 LINE 檔案  {n:,} / {count:,} · {summary}")
            src = object_path(source, fid)
            if not regular(src):
                src = source / fid
            meta = metadata(blob)
            if not regular(src):
                raise Problem(f"iOS 清單中的檔案遺失：{rel}。請重新備份。")
            key = None
            if bag and (src.stat().st_size or meta.get("Size")):
                key = bag.file_key(meta.get("EncryptionKey"), meta.get("ProtectionClass"))
            offset = None
            try:
                if pack is not None and not rel.lower().endswith((*SQLITE_SUFFIXES, "-wal", "-shm", "-journal")):
                    offset = pack.tell()
                    size, sha = copy_file(src, None, meta, key, pack=pack)
                else:
                    out = object_path(dest / "objects", fid)
                    size, sha = copy_entry(src, out, rel, meta, key, warnings)
            except (Problem, sqlite3.DatabaseError) as exc:
                raise Problem(f"匯入第 {n:,} 個檔案失敗（{fid}）：{exc}") from exc
            db.execute(
                "INSERT INTO files(fid,domain,path,size,sha,packed_at) VALUES(?,?,?,?,?,?)",
                (fid, domain, rel, size, sha, offset),
            )
    if bag:
        temp.unlink()
    stat = (source / "Manifest.db").stat()
    if (stat.st_size, stat.st_mtime_ns) != (original_stat.st_size, original_stat.st_mtime_ns) or source_info(
        source
    )[1] != date:
        raise Problem("匯入期間來源備份有變動，請在備份完成後重試。")
    return date


def binary(name):
    for prefix in ["/opt/homebrew/bin", "/usr/local/bin"]:
        p = Path(prefix) / name
        if os.access(p, os.X_OK):
            return str(p)
    return shutil.which(name)


def usb_backup(destination, progress):
    space.check(destination.parent, check_format=True)
    if os.name == "nt":
        return asyncio.run(python_usb(destination, progress))
    device, backup = binary("idevice_id"), binary("idevicebackup2")
    if not device or not backup:
        return asyncio.run(python_usb(destination, progress))
    result = subprocess.run([device, "-l"], capture_output=True, timeout=15, text=True)
    ids = result.stdout.strip().splitlines()
    if result.returncode or len(ids) != 1 or not re.fullmatch(r"[a-fA-F0-9-]{16,64}", ids[0]):
        raise Problem("請只連接一台 iPhone，解鎖並點選「信任」後再試。")
    destination.mkdir(mode=0o700)
    progress("正在備份整台 iPhone，請保持連線並留意手機上的密碼提示")
    with subprocess.Popen(
        [backup, "-u", ids[0], "backup", "--full", str(destination)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        stdin=subprocess.DEVNULL,
    ) as proc:
        for line in proc.stdout:
            match = re.search(r"(\d{1,3}(?:\.\d+)?)%", line)
            if match:
                progress("正在備份整台 iPhone  " + match[0])
        if proc.wait():
            raise Problem(
                f"USB 備份失敗。請檢查信任、連線與磁碟空間，或改用 Finder。未完成資料位於 {destination}"
            )
    root = destination / ids[0]
    source_info(root)
    return root


async def python_usb(destination, progress):
    try:
        from pymobiledevice3.usbmux import list_devices
        from pymobiledevice3.lockdown import create_using_usbmux
        from pymobiledevice3.services.mobilebackup2 import Mobilebackup2Service
    except ImportError as e:
        raise Problem("請先安裝 pymobiledevice3，或匯入已完成的 iPhone 本機備份。") from e
    hint = "請確認「Apple 裝置」或 iTunes 能辨識手機。" if os.name == "nt" else "請確認 Finder 能辨識手機。"
    try:
        devices = [d for d in await list_devices() if d.is_usb]
        if len(devices) != 1:
            raise Problem("請只用 USB 連接一台 iPhone，解鎖後再試。" + hint)
        progress("請在 iPhone 上確認信任這台電腦，並留意密碼提示")
        async with await create_using_usbmux(serial=devices[0].serial, connection_type="USB") as client:
            destination.mkdir(mode=0o700)

            def update(value):
                if isinstance(value, (float, int)) and 0 <= value <= 100:
                    progress(f"正在備份整台 iPhone  {value:.1f}% · 請留意手機上的密碼提示")

            async with Mobilebackup2Service(client) as service:
                await service.backup(full=True, backup_directory=destination, progress_callback=update)
            root = destination / client.udid
        source_info(root)
        return root
    except Problem:
        raise
    except Exception as e:
        raise Problem(
            f"USB 備份失敗（{type(e).__name__}）。{hint}請檢查信任與磁碟空間，或匯入已完成的本機備份。備份位置：{destination}"
        ) from e
