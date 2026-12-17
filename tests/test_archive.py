import base64
import hashlib
from http.client import HTTPConnection
import os
import plistlib
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from contextlib import closing
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.keywrap import aes_key_wrap

import app
from vault import cache
from vault.archive import create, verify, stage, finish, open_archive
from vault.ios import Problem, hash_file, object_path, copy_entry

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
GROUP = "AppDomainGroup-group.com.linecorp.line"
BASE = "Library/Application Support/PrivateStore/P_u1234/"
PASSWORD = "備份密碼-123"
QUIET = lambda msg: None


def encrypt(data, key):
    padding = 16 - len(data) % 16
    cipher = Cipher(algorithms.AES(key), modes.CBC(bytes(16))).encryptor()
    return cipher.update(data + bytes([padding]) * padding) + cipher.finalize()


def fixture(root, encrypted=False, extras=None, volume=0):
    root.mkdir()
    source = root.parent / "fixture.db"
    db = sqlite3.connect(source)
    db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA wal_autocheckpoint=0;
        CREATE TABLE ZCHAT(Z_PK INTEGER, ZMID TEXT);
        CREATE TABLE ZUSER(Z_PK INTEGER,ZMID TEXT,ZNAME TEXT);
        CREATE TABLE ZMESSAGE(Z_PK INTEGER PRIMARY KEY,ZCHAT INTEGER,ZID TEXT,ZTIMESTAMP INTEGER,
            ZSENDER INTEGER,ZSENDSTATUS INTEGER,ZTEXT TEXT,ZCONTENTTYPE INTEGER);
        INSERT INTO ZUSER VALUES(1,'u5678','林小安'),(2,'u1234','小明');
        INSERT INTO ZCHAT VALUES(1,'u5678'),(2,'c8765');
        INSERT INTO ZMESSAGE VALUES(1,1,'10000001',1710000000000,1,0,'週末一起去海邊？',0);
        INSERT INTO ZMESSAGE VALUES(2,1,'10000002',1710000001000,2,1,NULL,1);
        INSERT INTO ZMESSAGE VALUES(3,2,'10000003',1710000002000,1,0,NULL,2);
        INSERT INTO ZMESSAGE VALUES(4,2,'10000004',1710000003000,1,0,NULL,3);
        INSERT INTO ZMESSAGE VALUES(5,1,'10000005',1710000004000,NULL,1,'好啊！',0);
        INSERT INTO ZMESSAGE VALUES(6,2,'10000006',1710000005000,1,0,'行程.pdf',14);
    """)
    if volume:
        db.executemany(
            "INSERT INTO ZMESSAGE VALUES(?,1,?,?,1,0,?,0)",
            ((i + 7, str(i + 20000000), 1710000010000 + i, "測試 " + str(i)) for i in range(volume)),
        )
        db.commit()
    line = source.read_bytes()
    wal = Path(str(source) + "-wal").read_bytes()
    db.close()
    other = root.parent / "group.db"
    with closing(sqlite3.connect(other)) as groups:
        groups.executescript(
            "CREATE TABLE ZUNIFIEDGROUP(ZID,ZNAME); INSERT INTO ZUNIFIEDGROUP VALUES('c8765','旅行計畫');"
        )
    files = {
        "Messages/Line.sqlite": line,
        "Messages/Line.sqlite-wal": wal,
        "Messages/UnifiedGroup.sqlite": other.read_bytes(),
        "Message Attachments/u5678/10000002": PNG,
        "Message Thumbnails/c8765/10000003_t": PNG,
        "Message Attachments/c8765/10000006/行程.pdf": b"%PDF-1.4 test",
        "Message Attachments/c8765/10000007": b"ID3" + bytes(20),
    }
    files.update(extras or {})
    manifest = {"IsEncrypted": encrypted}
    cls = os.urandom(32)

    def wrap(key):
        return struct.pack("<I", 4) + aes_key_wrap(cls, key)

    if encrypted:

        def tlv(tag, data):
            if isinstance(data, int):
                data = struct.pack(">I", data)
            return tag.encode() + struct.pack(">I", len(data)) + data

        dp, salt = os.urandom(20), os.urandom(20)
        k1 = hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), dp, 500, 32)
        k2 = hashlib.pbkdf2_hmac("sha1", k1, salt, 200, 32)
        manifest["BackupKeyBag"] = b"".join(
            tlv(*pair)
            for pair in [
                ("VERS", 5),
                ("UUID", os.urandom(16)),
                ("WRAP", 2),
                ("DPSL", dp),
                ("DPIC", 500),
                ("SALT", salt),
                ("ITER", 200),
                ("UUID", os.urandom(16)),
                ("CLAS", 4),
                ("WRAP", 2),
                ("KTYP", 0),
                ("WPKY", aes_key_wrap(k2, cls)),
            ]
        )
    index = root / "Manifest.db"
    with closing(sqlite3.connect(index)) as conn:
        conn.execute("CREATE TABLE Files(fileID,domain,relativePath,flags,file)")
        conn.execute("INSERT INTO Files VALUES('ignored','AppDomain-unrelated','secret',1,NULL)")
        for name, data in files.items():
            rel = BASE + name
            fid = hashlib.sha1((GROUP + "-" + rel).encode()).hexdigest()
            key = os.urandom(32)
            attr = {"Size": len(data), "Digest": plistlib.UID(2), "ProtectionClass": 4}
            if encrypted:
                attr["EncryptionKey"] = plistlib.UID(3)
            blob = plistlib.dumps(
                {
                    "$top": {"root": plistlib.UID(1)},
                    "$objects": [
                        "$null",
                        attr,
                        {"NS.data": hashlib.sha1(data).digest()},
                        {"NS.data": wrap(key)},
                    ],
                },
                fmt=plistlib.FMT_BINARY,
            )
            conn.execute("INSERT INTO Files VALUES(?,?,?,1,?)", (fid, GROUP, rel, blob))
            out = object_path(root, fid)
            out.parent.mkdir(exist_ok=True)
            out.write_bytes(encrypt(data, key) if encrypted else data)
        conn.commit()
    if encrypted:
        key = os.urandom(32)
        manifest["ManifestKey"] = wrap(key)
        index.write_bytes(encrypt(index.read_bytes(), key))
    (root / "Manifest.plist").write_bytes(plistlib.dumps(manifest))
    (root / "Status.plist").write_bytes(
        plistlib.dumps({"SnapshotState": "finished", "Date": "2026-12-14 10:00:00"})
    )
    return root


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name).resolve()
        self.src = self.parent / "source"
        self.enterContext(patch.object(cache, "CACHE", self.parent / "cache"))

    def build(self, encrypted=False):
        fixture(self.src, encrypted)
        originals = {p: hash_file(p) for p in self.src.rglob("*") if p.is_file()}
        root = create(self.src, self.parent, PASSWORD, QUIET)
        self.assertEqual(originals, {p: hash_file(p) for p in self.src.rglob("*") if p.is_file()})
        shutil.rmtree(self.src)
        return root

    def test_view_picker(self):
        path = str(self.parent / "LINE 封存")
        with (
            patch.object(sys, "argv", ["app.py", "view"]),
            patch("app.server") as server,
            patch("app.choose", return_value="") as choose,
            patch("app.webbrowser.open") as browser,
            patch("app.open_window", return_value=None),
            patch("builtins.print"),
        ):
            app.main()
            choose.assert_called_once_with(archive=True)
            server.assert_not_called()
            choose.return_value = path
            app.main()
            http = server.return_value.__enter__.return_value
            self.assertTrue(browser.call_args.args[0].endswith("/#open"))
            http.session.api.assert_called_once_with("open", {"source": path})
            sys.argv.append(path)
            app.main()
            self.assertEqual(choose.call_count, 2)
            self.assertEqual(http.session.api.call_count, 2)

    def test_fast_open_and_force(self):
        root = self.build()
        self.assertIsNotNone(open_archive(root, QUIET)[1])  # Import already verified it.
        cache.receipt(root).unlink()
        with patch("vault.archive.verify", wraps=verify) as full:
            first = app.Session()
            first.run("open", {"source": str(root)})
            self.assertNotIn("cached_at", first.state)
            second = app.Session()
            second.run("open", {"source": str(root)})
            self.assertTrue(second.state["cached_at"])
            self.assertEqual(first.state["info"], second.state["info"])
            self.assertEqual(full.call_count, 1)
            with patch("app.threading.Thread") as worker:
                second.api("verify", {})
                worker.return_value.start.assert_called_once()
                job = worker.call_args.kwargs
                job["target"](*job["args"])
            self.assertIn("info", second.state)
            self.assertNotIn("cached_at", second.state)
            self.assertEqual(full.call_count, 2)

    def test_cache_fallbacks(self):
        root = self.build()
        cache.receipt(root).write_text("invalid")
        self.assertIsNone(open_archive(root, QUIET)[1])
        moved = root.rename(self.parent / "Moved archive")
        self.assertIsNone(open_archive(moved, QUIET)[1])
        (moved / "objects" / "._media.bin").write_bytes(b"Finder")
        self.assertIsNotNone(open_archive(moved, QUIET)[1])
        with patch.object(cache, "CACHE", moved / "report.json"):
            self.assertIsNone(open_archive(moved, QUIET)[1])

    def test_cached_archive_checks_report_catalog_and_objects(self):
        root = self.build()
        report = root / "report.json"
        original = report.read_text(encoding="utf-8")
        report.write_text(original.replace('"messages": 6', '"messages": 7'), encoding="utf-8")
        with self.assertRaises(Problem):
            open_archive(root, QUIET)
        report.write_text(original, encoding="utf-8")
        for path in [next((root / "objects").glob("??/*")), root / "catalog.sqlite"]:
            open_archive(root, QUIET, force=True)
            data = path.read_bytes()
            path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
            with self.assertRaises(Problem):
                open_archive(root, QUIET)
            self.assertFalse(cache.receipt(root).exists())
            path.write_bytes(data)

    @patch("vault.ios.PACK_THRESHOLD", 1)
    def test_cached_pack_checks(self):
        root = self.build()
        pack = root / "objects" / "media.bin"
        self.assertIsNotNone(open_archive(root, QUIET)[1])
        pack.write_bytes(b"bad")
        with self.assertRaises(Problem):
            open_archive(root, QUIET)

    @patch("vault.ios.PACK_THRESHOLD", 1)
    def test_packed_symlink_rejected(self):
        root = self.build()
        pack = root / "objects" / "media.bin"
        other = pack.rename(self.parent / "other")
        try:
            pack.symlink_to(other)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows symlink privilege unavailable")
            raise
        with self.assertRaises(Problem):
            open_archive(root, QUIET)
        pack.unlink()
        other.rename(pack)
        open_archive(root, QUIET)

    def test_plain_and_wal(self):
        root = self.build()
        stats = verify(root, QUIET)["stats"]
        self.assertEqual(
            [stats[k] for k in ("rooms", "messages", "found", "missing", "thumb", "files", "unlinked")],
            [2, 6, 2, 1, 1, 7, 1],
        )
        self.assertEqual(app.query(root, "rooms", {"q": "旅行"})["items"][0]["title"], "旅行計畫")
        self.assertEqual(len(app.query(root, "messages", {"filter": "gaps"})["items"]), 2)
        self.assertEqual(app.query(root, "messages", {"q": "好啊"})["items"][0]["mine"], 1)
        self.assertEqual(app.query(root, "messages", {"q": "海邊"})["items"][0]["sender"], "林小安")
        self.assertEqual(len(app.query(root, "media", {"filter": "image"})["items"]), 1)
        self.assertEqual(len(app.query(root, "media", {"filter": "unlinked"})["items"]), 1)

    def test_encrypted(self):
        root = self.build(True)
        self.assertEqual(verify(root, QUIET)["stats"]["messages"], 6)
        self.assertFalse((root / "scratch").exists())

    def test_ios_sqlite_sizes_and_empty_legacy_path(self):
        fixture(self.src)
        with closing(sqlite3.connect(self.src / "Manifest.db")) as db:
            for name, delta in (("Line.sqlite", 8192), ("UnifiedGroup.sqlite", -4096)):
                rel = BASE + "Messages/" + name
                row = db.execute("SELECT file FROM Files WHERE relativePath=?", (rel,)).fetchone()
                archive = plistlib.loads(row[0])
                archive["$objects"][1]["Size"] += delta
                db.execute("UPDATE Files SET file=? WHERE relativePath=?",
                           (plistlib.dumps(archive, fmt=plistlib.FMT_BINARY), rel))
            legacy = "Library/Application Support/Messages/Line.sqlite"
            fid = hashlib.sha1((GROUP + "-" + legacy).encode()).hexdigest()
            path = object_path(self.src, fid)
            path.parent.mkdir(exist_ok=True)
            path.touch()
            db.execute("INSERT INTO Files VALUES(?,?,?,1,NULL)", (fid, GROUP, legacy))
            db.commit()
        root = create(self.src, self.parent, progress=QUIET)
        info = verify(root, QUIET)
        self.assertEqual(info["stats"]["messages"], 6)
        self.assertEqual(len(info["warnings"]), 3)
        self.assertEqual(object_path(root / "objects", fid).stat().st_size, 0)

    def test_sqlite_size_exception_remains_strict(self):
        fixture(self.src)
        path = self.parent / "group.db"
        data = path.read_bytes()
        bad = self.parent / "bad"
        for i, (payload, name, meta) in enumerate([
            (data[:-4096], "Aux.sqlite", {"Size":len(data)}),
            (data + bytes(4096), "Aux.sqlite", {"Size":len(data)}),
            (data, "Aux.sqlite", {"Size":len(data)+1, "Digest":bytes(20)}),
            (data, "file.png", {"Size":len(data)+1}),
            (PNG, "Aux.sqlite", {"Size":len(PNG)+1}),
        ]):
            with self.subTest(i=i), self.assertRaises(Problem):
                bad.write_bytes(payload)
                copy_entry(bad, self.parent / str(i), name, meta, None, [])

    def test_sqlite_snapshot_extensions(self):
        fixture(self.src)
        src = self.parent / "group.db"
        for i, ext in enumerate((".sqlite", ".sqlite3", ".store", ".db", ".SQLITE3")):
            with self.subTest(ext=ext):
                dest = self.parent / (f"restored-{i}" + ext)
                warnings = []
                result = copy_entry(src, dest, "line.chat.storage" + ext, {"Size":5521408}, None, warnings)
                self.assertEqual(result, (src.stat().st_size, hash_file(src)))
                self.assertEqual(len(warnings), 1)
                dest.unlink()
                with self.assertRaises(Problem):
                    copy_entry(src, dest, "aux" + ext, {"Size":5521408, "Digest":bytes(20)}, None, [])

    @patch("vault.ios.PACK_THRESHOLD", 1)
    def test_packed_resume_and_corruption(self):
        fixture(self.src, encrypted=True, extras={"Other/test.bin":os.urandom(1200000)})
        partial = stage(self.src, self.parent, PASSWORD, QUIET)
        shutil.rmtree(self.src)
        with patch("vault.archive.build_index", side_effect=Problem("interrupted")), self.assertRaises(Problem):
            finish(partial, QUIET)
        self.assertFalse((partial / "catalog.sqlite").exists())
        root = finish(partial, QUIET)
        self.assertEqual(verify(root,QUIET)["version"], 2)
        self.assertEqual(len(app.query(root,"media",{"filter":"image"})["items"]),1)
        data = root / "objects" / "media.bin"
        with data.open("r+b") as f:
            f.seek(-1, 2)
            byte = f.read(1)[0]
            f.seek(-1, 2)
            f.write(bytes([byte ^ 1]))
        with self.assertRaises(Problem):
            verify(root, QUIET)

    @patch("vault.ios.PACK_THRESHOLD", 1)
    def test_packed_refuses_incomplete_checkpoint(self):
        fixture(self.src)
        partial = stage(self.src, self.parent, progress=QUIET)
        (partial / "scratch" / "files.sqlite").write_bytes(b"truncated")
        with self.assertRaises(Problem):
            finish(partial, QUIET)

    @patch("vault.ios.PACK_THRESHOLD", 1)
    def test_exfat_finder_files_and_index_resume(self):
        fixture(self.src)
        partial = stage(self.src, self.parent, progress=QUIET)
        for name in ("._extracted.json", "._files.sqlite", ".DS_Store"):
            (partial / "scratch" / name).write_bytes(b"Finder metadata")
        busy = partial / "scratch" / "read.sqlite"
        busy.touch()
        with self.assertRaises(Problem):
            finish(partial, QUIET)
        busy.unlink()
        session = app.Session()
        session.run("resume", {"source":str(partial)})
        self.assertNotIn("error", session.state)
        self.assertEqual(verify(session.root, QUIET)["stats"]["messages"],6)

    @patch("vault.ios.PACK_THRESHOLD", 1)
    def test_http_packed(self):
        self.test_http()

    def test_empty_account_db_is_not_silently_skipped(self):
        fixture(self.src, extras={"Messages/Line.sqlite":b""})
        with self.assertRaises(Problem):
            create(self.src, self.parent, progress=QUIET)

    def test_wrong_password(self):
        fixture(self.src, True)
        with self.assertRaises(Problem):
            create(self.src, self.parent, "bad", QUIET)
        self.assertEqual(list(self.parent.glob("LINE-*")), [])

    def test_paging(self):
        fixture(self.src, volume=180)
        root = create(self.src, self.parent, progress=QUIET)
        ids = []
        for offset in range(0, 186, 60):
            page = app.query(root, "messages", {"offset": offset})
            ids.extend(m["id"] for m in page["items"])
            self.assertEqual(page["more"], offset < 180)
        self.assertEqual(len(set(ids)), 186)
        self.assertEqual(ids, sorted(ids, reverse=True))

    def test_independent_reader(self):
        from packaging.version import Version
        from types import SimpleNamespace
        from pyiosbackup.keybag import Keybag

        fixture(self.src, True)
        manifest = plistlib.loads((self.src / "Manifest.plist").read_bytes())
        bag = Keybag.from_manifest(
            SimpleNamespace(keybag=manifest["BackupKeyBag"], product_version=Version("18.0")), PASSWORD
        )
        raw = bag.decrypt((self.src / "Manifest.db").read_bytes(), manifest["ManifestKey"])
        self.assertTrue(raw.startswith(b"SQLite format 3"))

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is optional")
    def test_audio_and_video(self):
        def media(src, suffix):
            out = self.parent / ("sample." + suffix)
            subprocess.run(
                ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", src, "-t", "0.3", str(out)], check=True
            )
            return out.read_bytes()

        audio = media("sine=frequency=440", "m4a")
        video = media("color=c=blue:s=64x64", "mp4")
        fixture(
            self.src,
            True,
            {
                "Message Attachments/c8765/10000003": video,
                "Message Attachments/c8765/10000004": audio,
                "Other/without-extension": PNG,
            },
        )
        root = create(self.src, self.parent, PASSWORD, QUIET)
        stats = verify(root, QUIET)["stats"]
        self.assertEqual(stats["found"], 4)
        self.assertEqual(stats["missing"] + stats["thumb"], 0)
        self.assertEqual(stats["unlinked"], 2)
        for kind in ["audio", "video"]:
            hits = app.query(root, "media", {"filter": kind})["items"]
            self.assertTrue(any(h["title"] == "旅行計畫" for h in hits))

    def test_incomplete(self):
        fixture(self.src)
        (self.src / "Status.plist").write_bytes(plistlib.dumps({"SnapshotState": "pending"}))
        with self.assertRaises(Problem):
            create(self.src, self.parent, "", QUIET)

    def test_missing_source_file(self):
        fixture(self.src)
        next(self.src.glob("??/*")).unlink()
        with self.assertRaises(Problem):
            create(self.src, self.parent, "", QUIET)

    def test_tampering(self):
        root = self.build()
        next((root / "objects").glob("??/*")).write_bytes(b"corrupt")
        with self.assertRaises(Problem):
            verify(root, QUIET)
        (root / "catalog.sqlite").write_bytes(b"corrupt")
        with self.assertRaises(Problem):
            verify(root, QUIET)

    def test_bad_id(self):
        with self.assertRaises(Problem):
            object_path(self.parent, "../secret")

    def test_http(self):
        root = self.build()
        with app.server() as http:
            http.session.root = root
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:

                def req(path, headers=None, post=False):
                    conn = HTTPConnection(http.host, timeout=5)
                    conn.request("POST" if post else "GET", path, b"{}" if post else None, headers or {})
                    res = conn.getresponse()
                    data = res.read()
                    conn.close()
                    return res.status, data

                prefix = "/" + http.session.token + "/"
                self.assertEqual(req("/")[0], 404)
                self.assertEqual(req(prefix)[0], 200)
                self.assertEqual(req(prefix + "api/state", {}, True)[0], 403)
                headers = {"Origin": "http://" + http.host, "Content-Type": "application/json"}
                self.assertEqual(req(prefix + "api/messages", headers, True)[0], 200)
                image = app.query(root, "media", {"filter": "image"})["items"][0]["id"]
                url = prefix + "media/" + str(image)
                self.assertEqual(req(url), (200, PNG))
                self.assertEqual(req(url, {"Range": "bytes=0-5"}), (206, PNG[:6]))
                self.assertEqual(req(url, {"Range": "bytes=-10"}), (206, PNG[-10:]))
                self.assertEqual(req(url, {"Range": "bytes=800-"})[0], 416)
            finally:
                http.shutdown()
                thread.join()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "demo":
        parent = Path(tempfile.mkdtemp(prefix="line-demo-"))
        print(create(fixture(parent / "iOS"), parent, progress=QUIET))
    else:
        unittest.main()
