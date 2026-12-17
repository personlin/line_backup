import json
import os
import secrets
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import app
from tests.test_archive import fixture, QUIET, PASSWORD
from vault import cache, space
from vault.archive import create, finish, index_lock, parse_status, stage, verify
from vault.ios import Problem, readonly
from vault.secure import Image


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.parent = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(cache, "CACHE", self.parent / "cache"))
        self.src = self.parent / "source"

    def test_app_window(self):
        exe = self.parent / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        env = {"ProgramFiles(x86)": str(self.parent), "ProgramFiles": "", "LOCALAPPDATA": ""}
        with patch.object(sys, "platform", "linux"):
            self.assertIsNone(app.open_window("http://127.0.0.1:1/t/"))
        with patch.object(sys, "platform", "win32"), patch.dict(os.environ, env), \
                patch("subprocess.Popen") as popen, patch("tempfile.mkdtemp", return_value=str(self.parent / "p")):
            proc, profile = app.open_window("http://127.0.0.1:1/t/")
        cmd = popen.call_args.args[0]
        self.assertEqual(cmd[0], str(exe))
        self.assertIn("--app=http://127.0.0.1:1/t/", cmd)
        self.assertIn(f"--user-data-dir={profile}", cmd)

    def test_window_session_ends_with_window_or_quit(self):
        class Http:
            def __init__(self):
                self.stop = __import__("threading").Event()

            def serve_forever(self):
                self.stop.wait()

            def shutdown(self):
                self.stop.set()

        class Proc:
            def __init__(self, code=None):
                self.code = code

            poll = lambda self: self.code
            terminate = lambda self: setattr(self, "code", 0)
            wait = lambda self: self.code

        profile = self.parent / "profile"
        profile.mkdir()
        # window closed by the user after the grace period
        with patch("time.monotonic", side_effect=[0, 10, 10]):
            proc = Proc()
            http = Http()
            timer = __import__("threading").Timer(0.5, lambda: setattr(proc, "code", 0))
            timer.start()
            self.assertTrue(app.serve_in_window(http, (proc, str(profile))))
        self.assertTrue(http.stop.is_set())
        self.assertFalse(profile.exists())
        # browser handed the URL to another instance and exited at once: keep serving
        http = Http()
        with patch("time.monotonic", side_effect=[0, 1, 1]):
            self.assertFalse(app.serve_in_window(http, (Proc(0), str(self.parent))))
        http.shutdown()

    def test_readonly_uri_with_special_characters(self):
        question = "？" if os.name == "nt" else "?"
        path = self.parent / f"備份 #1 {question} 50%.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE sample(id INTEGER)")
        for immutable in (False, True):
            with self.subTest(immutable=immutable), patch("sqlite3.connect", wraps=sqlite3.connect) as connect:
                with closing(readonly(path, immutable=immutable)) as db:
                    self.assertTrue(connect.call_args.kwargs.get("uri"))
                    self.assertEqual(db.execute("SELECT count(*) FROM sample").fetchone()[0], 0)
                    db.execute("PRAGMA query_only=OFF")
                    with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                        db.execute("INSERT INTO sample VALUES (1)")

    def test_schema_change_preserves_original_and_flags_unreadable(self):
        class ChangedSchema(sqlite3.Connection):
            def executescript(self, sql):
                return super().executescript(sql.replace("ZTEXT TEXT", "ZNEWBODY TEXT"))

        connect = sqlite3.connect
        with patch("sqlite3.connect", lambda *a, **kw: connect(*a, factory=ChangedSchema, **kw)):
            fixture(self.src)
        root = create(self.src, self.parent, progress=QUIET)
        info = verify(root, QUIET)
        self.assertEqual(info["stats"]["messages"], 6)
        self.assertEqual(info["parsing"]["readable"], 0)
        self.assertEqual(parse_status(info)[0], "incomplete")
        self.assertTrue(any("ZTEXT" in s for s in info["parsing"]["issues"]))
        self.assertTrue((root / "objects").is_dir())
        self.assertEqual(parse_status({"warnings": []})[0], "legacy")
        self.assertEqual(parse_status({"warnings": ["缺少 ZTEXT"]})[0], "incomplete")

    def test_disk_checks(self):
        fixture(self.src)
        with patch("vault.space.describe", return_value={"filesystem": "msdos"}), self.assertRaisesRegex(Problem, "FAT32"):
            create(self.src, self.parent, progress=QUIET)
        with patch("vault.space.shutil.disk_usage") as usage:
            usage.return_value.free = space.RESERVE + 1
            with self.assertRaisesRegex(Problem, "DISK-001"):
                create(self.src, self.parent, progress=QUIET)
        self.assertEqual(list(self.parent.glob("LINE-*")), [])

    def test_failed_catalog_copy_can_resume(self):
        fixture(self.src)
        for threshold in (1, 10000):
            with patch("vault.ios.PACK_THRESHOLD", threshold), patch(
                "vault.archive.shutil.copyfileobj", side_effect=OSError(28, "No space left on device")
            ), self.assertRaisesRegex(Problem, "接續"):
                create(self.src, self.parent, progress=QUIET)
            partial, = self.parent.glob("*.partial")
            self.assertFalse((partial / "catalog.sqlite").exists())
            # Simulate a hard exit during a subsequent index build.
            (partial / "catalog.sqlite").write_bytes(b"unfinished")
            (partial / "scratch" / "read.sqlite").write_bytes(b"unfinished")
            root = finish(partial, QUIET)
            self.assertEqual(verify(root, QUIET)["parsing"]["readable"], 2)

    def test_concurrent_resume_refused(self):
        fixture(self.src)
        root = stage(self.src, self.parent, progress=QUIET)
        with index_lock(root):
            with self.assertRaisesRegex(Problem, "另一個"):
                finish(root, QUIET)
        dest = finish(root, QUIET)
        self.assertFalse((dest / "scratch").exists())
        self.assertFalse(list(self.parent.glob("*.lock")))

    def test_encryption_never_falls_back_to_plaintext(self):
        fixture(self.src)
        session = app.Session()
        key = secrets.token_urlsafe()
        with patch.object(Image, "create", side_effect=Problem("failed")):
            session.run("import", dict(source=str(self.src), dest=str(self.parent),
                                      encrypt=True, archive_password=key))
        self.assertIn("error", session.state)
        self.assertNotIn(key, json.dumps(session.state))
        self.assertFalse(list(self.parent.glob("LINE-*")))

    def test_timeout_drops_state(self):
        session = app.Session()
        session.root = self.parent
        session.state.update(info={"secret": 1})
        session.last_use = time.monotonic() - 901
        session.expire()
        self.assertEqual(session.state, {"busy": False, "expired": True})
        self.assertIsNone(session.root)

    @unittest.skipUnless(sys.platform == "darwin" and os.getenv("TEST_HDIUTIL") == "1",
                         "requires macOS disk image mounting")
    def test_real_encrypted_image(self):
        fixture(self.src, encrypted=True)
        session = app.Session()
        self.addCleanup(session.close_archive)
        key = secrets.token_urlsafe() + "密碼"
        session.run("import", dict(source=str(self.src), dest=str(self.parent),
                                  encrypt=True, password=PASSWORD, archive_password=key))
        self.assertNotIn("error", session.state)
        self.assertTrue(session.state["encrypted"])
        self.assertNotIn(key, json.dumps(session.state, ensure_ascii=False))
        bundle = Path(session.state["root"])
        self.assertEqual(bundle.suffix, ".sparsebundle")
        self.assertTrue(session.image.mount.is_mount())
        self.assertEqual(session.state["parsing"], "checked")
        session.api("close", {})
        self.assertFalse(list(self.parent.glob("LINE-*/catalog.sqlite")))
        self.assertFalse(list(self.parent.glob("*.partial")))
        session.run("open", dict(source=str(bundle), archive_password="not the password"))
        self.assertIn("error", session.state)
        self.assertIsNone(session.root)
        session.api("close", {})
        session.run("open", dict(source=str(bundle), archive_password=key))
        self.assertNotIn("error", session.state)
        self.assertEqual(len(session.api("messages", {})["items"]), 6)
        self.assertTrue(os.statvfs(session.root).f_flag & os.ST_RDONLY)
        self.assertIn("cached_at", session.state)
        session.last_use -= 901
        session.expire()
        self.assertIsNone(session.image)
