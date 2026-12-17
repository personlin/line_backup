"""A single-user loopback viewer. Only the local process chooses source/output folders."""

import argparse
import getpass
import json
import os
import re
import secrets
import sqlite3
import shutil
import subprocess
import tempfile
import threading
import sys
import time
import webbrowser
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

from vault import desktop, space
from vault.secure import Image, require_images
from vault.archive import parse_status, create, finish, open_archive, unique, report, EXT, MISC
from vault.ios import Problem, linked, readonly, object_path, pack_path, source_info, usb_backup, regular

UI = Path(__file__).resolve().parent / "ui"
LIMIT = 60


def folder(value):
    if os.name == "nt" and value:
        # File Explorer's "Copy as path" includes double quotes.
        value = str(value).strip().strip('"')
    if not value:
        raise Problem("請先選擇資料夾。")
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        raise Problem(f"找不到資料夾：{path}")
    return path


def choose(finder=False, archive=False, image=False):
    if image:
        require_images()
    if os.name == "nt":
        return desktop.choose_windows(backup=finder, archive=archive)
    script = 'POSIX path of (choose folder with prompt "選擇資料夾")'
    if archive:
        script = 'POSIX path of (choose folder with prompt "選擇含有 report.json 的 LINE 封存資料夾")'
    if image:
        script = 'POSIX path of (choose file with prompt "選擇 .sparsebundle 加密封存")'
    if finder:
        script = """set homeDir to POSIX path of (path to home folder)
try
    set vaultDir to (POSIX file (homeDir & "Library/Application Support/MobileSync/Backup")) as alias
on error
    set vaultDir to path to home folder
end try
POSIX path of (choose folder with prompt "選擇包含 Manifest.db 的裝置資料夾" default location vaultDir)"""
    result = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True)
    if result.returncode:
        if "-128" in result.stderr:
            return ""
        raise Problem("無法開啟選擇視窗，請直接貼上資料夾路徑。")
    return result.stdout.rstrip("\n")


def query(root, action, args):
    offset = max(0, int(args.get("offset", 0)))
    q = args.get("q", "").strip()
    room = int(args.get("room") or 0)
    mode = args.get("filter", "")
    with closing(readonly(root / "catalog.sqlite")) as db:

        def page(sql, params):
            result = [dict(r) for r in db.execute(sql + " LIMIT ? OFFSET ?", [*params, LIMIT + 1, offset])]
            return {"items": result[:LIMIT], "more": len(result) > LIMIT}

        if action == "rooms":
            return page(
                """SELECT * FROM rooms WHERE count>0 AND instr(lower(title),lower(?))
                          ORDER BY latest DESC,id DESC""",
                [q],
            )
        if action == "media":
            where = {
                "thumb": "f.thumb=1",
                "unlinked": "f.message IS NULL",
                "image": "f.mime LIKE 'image/%' AND f.thumb=0",
                "audio": "f.mime LIKE 'audio/%'",
                "video": "f.mime LIKE 'video/%'",
                "file": "f.mime LIKE 'application/%'",
            }.get(mode, "1")
            return page(
                """SELECT f.id,f.path,f.size,f.mime,f.thumb,m.stamp,r.title,m.sender
                     FROM files f LEFT JOIN messages m ON f.message=m.id LEFT JOIN rooms r ON r.id=m.room
                     WHERE f.mime IS NOT NULL AND """
                + where
                + """
                     AND (instr(lower(f.path),lower(?)) OR instr(lower(r.title),lower(?)))
                     ORDER BY m.stamp DESC,f.id DESC""",
                [q, q],
            )
        where, bind = [], []
        if room:
            where.append("m.room=?")
            bind.append(room)
        if q:
            where.append("(instr(lower(m.body),lower(?)) OR instr(lower(m.sender),lower(?)))")
            bind.extend([q, q])
        if mode == "gaps":
            where.append("m.state IN ('missing','thumb','unknown')")
        result = page(
            """SELECT m.id,m.room,m.stamp,m.sender,m.mine,m.body,m.state,r.title
                         FROM messages m JOIN rooms r ON m.room=r.id WHERE """
            + (" AND ".join(where) or "1")
            + " ORDER BY m.stamp DESC,m.id DESC",
            bind,
        )
        for item in result["items"]:
            item["files"] = [
                dict(r)
                for r in db.execute(
                    """SELECT id,path,mime,size,thumb FROM files
                             WHERE message=? ORDER BY thumb,size DESC""",
                    (item["id"],),
                )
            ]
        return result


class Session:
    def __init__(self):
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.state = {"busy": False}
        self.root = None
        self.image = None
        self.worker = None
        self.last_use = time.monotonic()

    def close_archive(self):
        self.root = None
        if self.image:
            self.image.close()
            self.image = None

    def expire(self):
        with self.lock:
            if self.state["busy"]:
                return
            if self.root and time.monotonic() - self.last_use >= 900:
                self.state = {"busy": False, "expired": True}
                try:
                    self.close_archive()
                except (OSError, Problem, subprocess.TimeoutExpired):
                    self.state["error"] = "磁碟尚未退出，請關閉佔用檔案後按「結束」。"

    @desktop.keep_awake()
    def run(self, action, params):
        def update(msg):
            self.state["progress"] = msg

        try:
            if params.get("encrypt"):
                require_images()
            if action != "verify":
                self.close_archive()
            self.state.pop("cached_at", None)
            password = params.get("archive_password", "")
            if action in ("open", "resume"):
                root = folder(params["source"])
                if root.suffix.lower() == ".sparsebundle":
                    update("正在解鎖加密封存")
                    self.image = Image(root)
                    self.image.attach(password, writable=action == "resume")
                    if action == "resume":
                        space.check(root.parent)
                    root = self.image.locate(partial=action == "resume")
            if action in ("open", "verify"):
                if action == "verify":
                    root = self.root
                info, cached_at = open_archive(root, update, force=action == "verify",
                                               image=self.image.path if self.image else None)
                if cached_at:
                    self.state["cached_at"] = cached_at
            elif action == "resume":
                root = finish(root, update, image=self.image.path if self.image else None)
                info = report(root)
            else:
                dest = folder(params["dest"])
                if params.get("encrypt") and len(password) < 10:
                    raise Problem("新封存密碼至少需要 10 個字元。")
                if action == "usb":
                    used = float(params.get("used_gib") or 0)
                    if used > 0:
                        space.check(dest, int(used * space.GIB) + space.RESERVE)
                    update("正在連接 iPhone")
                    source = usb_backup(dest / unique("iPhone"), update)
                    self.state["source"] = str(source)
                else:
                    source = folder(params["source"])
                if source == dest or source in dest.parents:
                    raise Problem("請選擇來源備份以外的儲存位置。")
                if params.get("encrypt"):
                    update("正在建立 AES-256 加密磁碟映像")
                    self.image = Image(dest / (unique("LINE") + ".sparsebundle"))
                    self.image.create(password)
                    dest = self.image.attach(password, writable=True)
                root = create(source, dest, params.get("password", ""), update,
                              image=self.image.path if self.image else None)
                info = report(root)
            self.root = root
            status, issues = parse_status(info)
            progress = "快速開啟" if self.state.get("cached_at") else "檔案驗證完成"
            self.state.update(root=str(self.image.path if self.image else root), info=info,
                              progress=progress, encrypted=bool(self.image), parsing=status, issues=issues)
        except Exception as e:
            message = str(e) or type(e).__name__
            if isinstance(e, OSError) and e.errno == 28:
                message = "DISK-001　磁碟已滿。請保留整機備份，釋放空間後再試。"
            if self.image and self.image.mount:
                message = message.replace(str(self.image.mount), "加密磁碟")
                if any(self.image.mount.glob("LINE-*.partial")):
                    message += f" 請從「接續加密暫存」選擇 {self.image.path}"
            self.state["error"] = message
            try:
                self.close_archive()
            except (OSError, Problem, subprocess.TimeoutExpired):
                self.state["error"] += " 磁碟仍在使用中，請關閉佔用檔案後按「結束」。"
        finally:
            params.clear()
            self.last_use = time.monotonic()
            self.state["busy"] = False

    def api(self, action, params):
        if action == "state":
            return dict(self.state, platform=sys.platform)
        if action == "activity":
            self.expire()
            self.last_use = time.monotonic()
            return {"expired": bool(self.state.get("expired")), "closed": not self.root and not self.state["busy"]}
        if action == "choose":
            return {"path": choose(params.get("finder"), params.get("archive"), params.get("image"))}
        if action == "inspect":
            path = folder(params["path"])
            info = space.describe(path) if not params.get("source") else {}
            if params.get("source"):
                manifest, info["date"] = source_info(path)
                info["encrypted"] = bool(manifest.get("IsEncrypted"))
            return info
        if action in ("usb", "import", "open", "resume", "verify", "close", "quit"):
            with self.lock:
                if self.state["busy"]:
                    raise Problem("工作進行中，請稍候。")
                if action in ("close", "quit"):
                    self.close_archive()
                    self.state = {"busy": False}
                else:
                    if action == "verify" and not self.root:
                        raise Problem("尚未開啟封存。")
                    self.state = {"busy": True, "progress": "準備中"}
                    self.worker = threading.Thread(target=self.run, args=(action, params), daemon=False)
                    self.worker.start()
                return {}
        if action in ("rooms", "messages", "media") and self.root and not self.state["busy"]:
            self.last_use = time.monotonic()
            return query(self.root, action, params)
        raise Problem("請先開啟已驗證的封存。")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        super().end_headers()

    def send(self, data, mime="application/json", code=200):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def authorized_path(self):
        if self.headers.get("Host") != self.server.host:
            return ""
        prefix = "/" + self.server.session.token + "/"
        return self.path[len(prefix) :] if self.path.startswith(prefix) else None

    def do_POST(self):
        route = self.authorized_path()
        if (
            not route
            or not route.startswith("api/")
            or self.headers.get("Origin") != "http://" + self.server.host
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length < 32768:
                return self.send_error(400)
            args = json.loads(self.rfile.read(length))
            action = route[4:]
            result = self.server.session.api(action, args)
            self.send(result)
            if action == "quit":
                self.server.shutdown()
        except Exception as e:
            self.send({"error": str(e)}, code=400)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            return self.send_error(403)
        route = self.authorized_path()
        if route in ("", "app.js", "style.css"):
            name = route or "index.html"
            mime = {
                "index.html": "text/html; charset=utf-8",
                "app.js": "text/javascript",
                "style.css": "text/css",
            }
            return self.send((UI / name).read_bytes(), mime[name])
        match = re.fullmatch(r"(media|download)/(\d+)", route or "")
        root = self.server.session.root
        if not match or not root or self.server.session.state["busy"]:
            return self.send_error(404)
        try:
            with closing(readonly(root / "catalog.sqlite")) as db:
                row = db.execute(
                    "SELECT * FROM files WHERE id=? AND mime IS NOT NULL", (int(match[2]),)
                ).fetchone()
            if not row or not row["size"] or linked(root / "objects"):
                return self.send_error(404)
            start = row["packed_at"] if "packed_at" in row.keys() else None
            path = pack_path(root) if start is not None else object_path(root / "objects", row["fid"])
            if not regular(path) or (start is None and path.stat().st_size != row["size"]):
                return self.send_error(404)
            with path.open("rb") as f:
                self.stream(row, f, match[1] == "download", start or 0)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (OSError, Problem, sqlite3.Error):
            self.send_error(404)

    do_HEAD = do_GET

    def stream(self, row, f, download, base=0):
        size = row["size"]
        start, end = 0, size - 1
        partial = self.headers.get("Range")
        if partial:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", partial)
            if m and m[1]:
                start = int(m[1])
                end = min(end, int(m[2] or end))
            elif m and m[2]:
                start = max(0, size - int(m[2]))
            else:
                start = size
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        mime = row["mime"] if row["mime"] in EXT.values() else MISC
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        remaining = end - start + 1
        self.send_header("Content-Length", str(remaining))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if download or mime.startswith("application/"):
            name = Path(row["path"]).name
            if Path(name).suffix.lower()[1:] not in EXT:
                name += "." + next((ext for ext, m in EXT.items() if m == mime), "bin")
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(name, safe=""))
        self.end_headers()
        if self.command == "HEAD":
            return
        f.seek(base + start)
        while remaining:
            chunk = f.read(min(remaining, 1024 * 256))
            if not chunk:
                break
            self.wfile.write(chunk)
            remaining -= len(chunk)


class LocalServer(ThreadingHTTPServer):
    def service_actions(self):
        self.session.expire()

    def server_close(self):
        super().server_close()
        if hasattr(self, "session"):
            if self.session.worker:
                self.session.worker.join()
            self.session.close_archive()


def server():
    http = LocalServer(("127.0.0.1", 0), Handler)
    http.host = "127.0.0.1:" + str(http.server_port)
    http.session = Session()
    return http


def open_window(url):
    """Windows: show the UI in a chromeless Edge/Chrome app window. Returns (process, profile) or None."""
    if sys.platform != "win32":
        return None
    roots = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for rel in (("Microsoft", "Edge", "Application", "msedge.exe"), ("Google", "Chrome", "Application", "chrome.exe")):
        for root in filter(None, roots):
            exe = Path(root, *rel)
            if exe.is_file():
                # A private profile keeps this a separate process that lives exactly as long as the window,
                # and is deleted on exit so no page cache of the chats is left behind.
                profile = tempfile.mkdtemp(prefix="LineBackup-ui-")
                cmd = [str(exe), f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
                       "--disable-sync", "--window-size=1280,860"]
                return subprocess.Popen(cmd), profile
    return None


def hide_console():
    """Double-clicked console exe: drop the console it owns. A shell's console is left alone."""
    import ctypes

    kernel = ctypes.windll.kernel32
    if kernel.GetConsoleProcessList((ctypes.c_uint * 2)(), 2) == 1:
        kernel.FreeConsole()


def serve_in_window(http, window):
    """Serve until the window is closed or the UI quits. False if the window died at once (kept serving needed)."""
    proc, profile = window
    thread = threading.Thread(target=http.serve_forever)
    thread.start()
    started = time.monotonic()
    try:
        while thread.is_alive() and proc.poll() is None:
            time.sleep(0.3)
        if proc.poll() is not None and time.monotonic() - started < 3 and thread.is_alive():
            # Browser handed the URL to an already-running instance: no window to wait for.
            return False
        http.shutdown()
        thread.join()
        return True
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait()
        shutil.rmtree(profile, ignore_errors=True)


def main():
    if os.name == "nt":
        if hasattr(sys.stdout, "reconfigure") and not sys.stdout.isatty():
            sys.stdout.reconfigure(encoding="utf-8")
    else:
        os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["start", "import", "resume", "verify", "usb", "view"], default="start", nargs="?"
    )
    parser.add_argument("path", nargs="?")
    parser.add_argument("--dest")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.self_test:
        from cryptography.hazmat.primitives.ciphers import Cipher
        from pymobiledevice3.services.mobilebackup2 import Mobilebackup2Service
        from pymobiledevice3.lockdown import create_using_usbmux
        from pymobiledevice3.usbmux import list_devices
        if os.name == "nt":
            from tkinter import Tcl
            from pymobiledevice3.osu.os_utils import get_os_utils

            if not Tcl().eval("info patchlevel") or not get_os_utils().usbmux_address:
                raise RuntimeError("Missing Windows desktop or USB support")
        if not all((UI / name).stat().st_size for name in ("app.js", "style.css", "index.html")):
            raise RuntimeError("Missing interface resources")
        if not all((Cipher, Mobilebackup2Service, create_using_usbmux, list_devices)):
            raise RuntimeError("Missing backup modules")
        return
    if args.action == "resume":
        print("LINE 封存", finish(folder(args.path)))
        return
    if args.action in ("import", "usb"):
        dest = folder(args.dest)
        src = usb_backup(dest / unique("iPhone"), print) if args.action == "usb" else folder(args.path)
        print("iPhone 備份", src)
        password = getpass.getpass("本機備份密碼：") if source_info(src)[0].get("IsEncrypted") else ""
        print("LINE 封存", create(src, dest, password))
        return
    if args.action == "verify":
        info, _ = open_archive(folder(args.path), print, force=True)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return
    if args.action == "view" and not args.path:
        try:
            args.path = choose(archive=True)
            if not args.path:
                return
        except Problem as exc:
            print(exc)
    with server() as http:
        if (sys.platform == "darwin" and args.action == "view" and args.path
                and Path(args.path).suffix.lower() == ".sparsebundle"):
            http.session.state["image_path"] = args.path
        elif args.action == "view" and args.path:
            http.session.api("open", dict(source=args.path))
        url = f"http://{http.host}/{http.session.token}/"
        if args.action == "view":
            url += "#open"
        window = None if args.no_browser else open_window(url)
        if window:
            hide_console()
            if serve_in_window(http, window):
                return
        elif sys.stdout is not None:
            print("請保持此視窗開啟。結束請按 Control + C。\n" + url, flush=True)
        if not args.no_browser and not window:
            if sys.platform == "darwin" and getattr(sys, "frozen", False):
                subprocess.run(["/usr/bin/open", url], check=True)
            else:
                webbrowser.open(url)
        http.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as error:
        raise SystemExit(str(error))
