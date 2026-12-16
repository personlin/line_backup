"""A single-user loopback viewer. Only the local process chooses source/output folders."""

import argparse
import getpass
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import webbrowser
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

from vault.archive import create, finish, verify, unique, report, EXT, MISC
from vault.ios import Problem, readonly, object_path, pack_path, source_info, usb_backup, regular

UI = Path(__file__).resolve().parent / "ui"
LIMIT = 60


def folder(value):
    if not value:
        raise Problem("請先選擇資料夾。")
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        raise Problem(f"找不到資料夾：{path}")
    return path


def choose(finder=False):
    script = 'POSIX path of (choose folder with prompt "選擇資料夾")'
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

    def run(self, action, params):
        def update(msg):
            self.state["progress"] = msg

        try:
            if action == "open":
                root = folder(params["source"])
                info = verify(root, update)
            elif action == "resume":
                root = finish(folder(params["source"]), update)
                info = report(root)
            elif action == "verify":
                root = self.root
                info = verify(root, update)
            else:
                dest = folder(params["dest"])
                if action == "usb":
                    update("正在連接 iPhone")
                    source = usb_backup(dest / unique("iPhone"), update)
                    self.state["source"] = str(source)
                else:
                    source = folder(params["source"])
                root = create(source, dest, params.get("password", ""), update)
                info = report(root)
            self.root = root
            self.state.update(root=str(root), info=info, progress="驗證完成")
        except Exception as e:
            self.root = None
            self.state["error"] = str(e) or type(e).__name__
        finally:
            params.clear()
            self.state["busy"] = False

    def api(self, action, params):
        if action == "state":
            return self.state.copy()
        if action == "choose":
            return {"path": choose(params.get("finder"))}
        if action == "inspect":
            path = folder(params["path"])
            info = {"free": shutil.disk_usage(path).free}
            if params.get("source"):
                manifest, info["date"] = source_info(path)
                info["encrypted"] = bool(manifest.get("IsEncrypted"))
            return info
        if action in ("usb", "import", "open", "resume", "verify", "close", "quit"):
            with self.lock:
                if self.state["busy"]:
                    raise Problem("工作進行中，請稍候。")
                if action in ("close", "quit"):
                    self.root = None
                    self.state = {"busy": False}
                else:
                    if action == "verify" and not self.root:
                        raise Problem("尚未開啟封存。")
                    self.state = {"busy": True, "progress": "準備中"}
                    threading.Thread(target=self.run, args=(action, params), daemon=False).start()
                return {}
        if action in ("rooms", "messages", "media") and self.root and not self.state["busy"]:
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
            if not row or not row["size"] or (root / "objects").is_symlink():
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


def server():
    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    http.host = "127.0.0.1:" + str(http.server_port)
    http.session = Session()
    return http


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["start", "import", "resume", "verify", "usb", "view"], default="start", nargs="?"
    )
    parser.add_argument("path", nargs="?")
    parser.add_argument("--dest")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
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
        print(json.dumps(verify(folder(args.path), print), ensure_ascii=False, indent=2))
        return
    with server() as http:
        if args.action == "view":
            http.session.api("open", dict(source=args.path))
        url = f"http://{http.host}/{http.session.token}/"
        print("請保持此視窗開啟。結束請按 Control + C。\n" + url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        http.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as error:
        raise SystemExit(str(error))
