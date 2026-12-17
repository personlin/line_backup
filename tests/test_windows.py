import os
import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import app
from tests.test_archive import fixture, PASSWORD, QUIET
from vault import cache, desktop, space
from vault.archive import create, finish, open_archive, stage
from vault.ios import Problem, usb_backup


@unittest.skipUnless(sys.platform == "win32", "requires Windows")
class WindowsTests(unittest.TestCase):
    def setUp(self):
        self.parent = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(cache, "CACHE", self.parent / "cache"))

    def test_backup_picker_and_quoted_paths(self):
        roaming = self.parent / "Roaming"
        classic = roaming / "Apple Computer" / "MobileSync" / "Backup"
        store = self.parent / "Apple" / "MobileSync" / "Backup"
        with (patch("pathlib.Path.home", return_value=self.parent),
              patch.dict(os.environ, APPDATA=str(roaming)),
              patch("tkinter.Tk") as tk, patch("tkinter.filedialog.askdirectory") as dialog):
            self.assertEqual(desktop.windows_backup_dir(), self.parent)
            classic.mkdir(parents=True)
            self.assertEqual(desktop.windows_backup_dir(), classic)
            store.mkdir(parents=True)
            dialog.return_value = store.as_posix()
            self.assertEqual(app.choose(finder=True), str(store))
            self.assertEqual(dialog.call_args.kwargs["initialdir"], str(store))
            self.assertEqual(app.folder(f'"{store}"'), store)
            dialog.return_value = ""
            self.assertEqual(app.choose(archive=True), "")
            self.assertEqual(tk.return_value.destroy.call_count, 2)

    def test_unicode_metadata_and_volume(self):
        self.assertNotEqual(space.describe(self.parent)["filesystem"], "未知")
        src = fixture(self.parent / "資料 #1", encrypted=True)
        date = "2026-12-17 📱"
        (src / "Status.plist").write_bytes(plistlib.dumps({"SnapshotState": "finished", "Date": date}))
        partial = stage(src, self.parent, PASSWORD, QUIET)
        root = finish(partial, QUIET)
        self.assertEqual(open_archive(root, QUIET)[0]["source_date"], date)

    def test_cannot_fall_back_to_unencrypted_usb(self):
        session = app.Session()
        self.assertEqual(session.api("state", {})["platform"], "win32")
        with patch("app.usb_backup") as backup:
            session.run("usb", dict(dest=str(self.parent), encrypt=True, archive_password="a-long-password"))
            backup.assert_not_called()
        self.assertIn("macOS", session.state["error"])
        image = self.parent / "LINE.sparsebundle"
        image.mkdir()
        with patch("subprocess.run") as run:
            session.run("open", dict(source=str(image)))
            self.assertIn("macOS", session.state["error"])
            run.assert_not_called()

    def test_junction_cannot_redirect_archive_objects(self):
        import _winapi

        root = create(fixture(self.parent / "source"), self.parent, progress=QUIET)
        objects = root / "objects"
        moved = objects.rename(self.parent / "moved")
        try:
            _winapi.CreateJunction(str(moved), str(objects))
        except PermissionError:
            self.skipTest("Creating junctions is restricted in this environment")
        self.assertIsNone(cache.fingerprint(root, {}))
        with self.assertRaisesRegex(Problem, "路徑無效"):
            open_archive(root, QUIET)

    def test_executable_opens_default_browser(self):
        with (patch.object(sys, "frozen", True, create=True), patch.object(sys, "argv", ["LineBackup.exe"]),
              patch("app.server") as server, patch("app.webbrowser.open") as browser, patch("builtins.print"),
              patch("app.open_window", return_value=None)):
            http = server.return_value.__enter__.return_value
            http.host = "127.0.0.1:1234"
            http.session.token = "synthetic"
            app.main()
            browser.assert_called_once_with("http://127.0.0.1:1234/synthetic/")

    def test_usb_service_and_missing_device(self):
        device = SimpleNamespace(is_usb=True, serial="1234567890abcdef")
        destination = self.parent / "iPhone"
        client = MagicMock()
        client.__aenter__.return_value.udid = device.serial

        async def backup(*, full, backup_directory, progress_callback):
            self.assertTrue(full)
            self.assertEqual(backup_directory, destination)
            progress_callback(50)
            fixture(backup_directory / device.serial)

        with (patch("pymobiledevice3.usbmux.list_devices", return_value=[]) as devices,
              patch("pymobiledevice3.lockdown.create_using_usbmux", return_value=client) as connect,
              patch("pymobiledevice3.services.mobilebackup2.Mobilebackup2Service") as service):
            with self.assertRaisesRegex(Problem, "Apple 裝置"):
                usb_backup(destination, QUIET)
            self.assertFalse(destination.exists())
            devices.return_value = [device]
            service.return_value.__aenter__.return_value.backup = AsyncMock(side_effect=backup)
            updates = []
            self.assertEqual(usb_backup(destination, updates.append), destination / device.serial)
            connect.assert_awaited_once_with(serial=device.serial, connection_type="USB")
            self.assertIn("50.0%", updates[-1])
