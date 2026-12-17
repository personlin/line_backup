"""Standalone, portable archive. The viewer reads the derived catalog only."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import uuid
from contextlib import closing, contextmanager, nullcontext, suppress
from datetime import datetime
from pathlib import Path

from . import cache, space
from .ios import CHAT_DATABASES, Problem, extract, hash_file, integrity, linked, object_path, pack_path, readonly, regular

SCHEMA = """
CREATE TABLE files(id INTEGER PRIMARY KEY,fid TEXT UNIQUE,domain TEXT,path TEXT,size INTEGER,sha TEXT,
                   mime TEXT,thumb INTEGER DEFAULT 0,message INTEGER,packed_at INTEGER);
CREATE INDEX paths ON files(domain,path);
CREATE TABLE rooms(id INTEGER PRIMARY KEY, title TEXT, mid TEXT, source TEXT,
                   count INTEGER DEFAULT 0, latest INTEGER, preview TEXT);
CREATE TABLE messages(id INTEGER PRIMARY KEY,room INTEGER,mid TEXT,account TEXT,stamp INTEGER,
                      sender TEXT,mine INTEGER,body TEXT,kind INTEGER,state TEXT);
"""
KINDS = {1: "照片", 2: "影片", 3: "語音", 7: "貼圖", 13: "聯絡人", 14: "檔案", 16: "通話", 18: "系統訊息"}
TYPES = {1: "image/", 2: "video/", 3: "audio/", 14: ""}
EXT = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
    "heic": "image/heic",
    "heif": "image/heif",
    "mp4": "video/mp4",
    "mov": "video/quicktime",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "pdf": "application/pdf",
    "ogg": "audio/ogg",
    "amr": "audio/amr",
    "webm": "video/webm",
}
MISC = "application/octet-stream"


def detect(path, name, header=None):
    if header is None:
        with path.open("rb") as f:
            header = f.read(32)
    h = header
    for prefix, mime in [
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"\x89PNG\r\n", "image/png"),
        (b"GIF8", "image/gif"),
        (b"%PDF-", "application/pdf"),
        (b"ID3", "audio/mpeg"),
        (b"OggS", "audio/ogg"),
        (b"#!AMR", "audio/amr"),
    ]:
        if h.startswith(prefix):
            return mime
    if h[4:8] == b"ftyp":
        brand = h[8:12]
        if brand in (b"heic", b"heix", b"mif1", b"hevc"):
            return "image/heic"
        if brand in (b"M4A ", b"M4B ") or name.lower().endswith(".m4a"):
            return "audio/mp4"
        return "video/quicktime" if brand == b"qt  " else "video/mp4"
    if len(h) >= 2 and h[0] == 255 and h[1] & 0xF6 == 0xF0:
        return "audio/aac"
    if len(h) >= 2 and h[0] == 255 and h[1] & 0xE6 == 0xE2:
        return "audio/mpeg"
    if h.startswith(b"RIFF"):
        return {b"WEBP": "image/webp", b"WAVE": "audio/wav"}.get(h[8:12], MISC)
    return EXT.get(Path(name).suffix[1:].lower(), MISC)


def account(rel):
    m = re.search(r"(?:^|/)PrivateStore/P_([^/]+)/", rel, re.I)
    return m[1] if m else ""


def stamp(value):
    try:
        t = float(value or 0)
        if t == float("inf"):
            return 0
        while t >= 1e11:
            t /= 1000
        if 1e8 < t < 1e9:
            t += 978307200
        return int(t) if 0 < t < 1e11 else 0
    except (TypeError, ValueError, OverflowError):
        return 0


def rows(db, table, fields, required=()):
    columns = {r[1].upper() for r in db.execute(f'PRAGMA table_info("{table}")')}
    if not set(required) <= columns:
        raise Problem(f"無法辨識 {table} 欄位，請保留手機與整機備份。")
    if columns:
        expr = ",".join(k if k in columns else "NULL" for k in fields.split())
        yield from db.execute(f'SELECT {expr} FROM "{table}"')


def snapshot(root, db, file):
    # Replay WAL on a private scratch copy. Rebuild -shm instead of trusting stale locks.
    pending = db.execute(
        "SELECT 1 FROM files WHERE domain=? AND path IN (?,?) AND size>0",
        (file["domain"], file["path"] + "-wal", file["path"] + "-journal"),
    ).fetchone()
    if not pending:
        # The archive object is already a private copy. Never write into it.
        return object_path(root / "objects", file["fid"])
    scratch = root / "scratch"
    name = scratch / "read.sqlite"
    for suffix in ("", "-wal", "-journal"):
        item = db.execute(
            "SELECT fid FROM files WHERE domain=? AND path=?", (file["domain"], file["path"] + suffix)
        ).fetchone()
        if item:
            shutil.copyfile(object_path(root / "objects", item[0]), scratch / (name.name + suffix))
    return name


def clear_snapshot(root):
    for suffix in ("", "-wal", "-shm", "-journal"):
        (root / "scratch" / ("read.sqlite" + suffix)).unlink(missing_ok=True)


def string(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return "" if value is None else str(value)


def index_chat(src, db, file, unified, progress, parsing):
    acct = account(file["path"])
    square = Path(file["path"]).name.lower() == "linesquare.sqlite"
    label = ("社群" if square else "LINE") + (" · " + acct[-6:] if acct else "")
    users, titles, rooms = {}, {}, {}
    for r in rows(src, "ZUSER", "Z_PK ZMID ZCUSTOMNAME ZADDRESSBOOKNAME ZNAME ZDISPLAYNAME"):
        name = next((string(v) for v in r[2:] if v), string(r[1]))
        users[r[0]] = (r[1], name)
        if r[1]:
            titles[r[1]] = name
    for pk, mid, name in rows(src, "ZSQUAREMEMBER", "Z_PK ZMID ZDISPLAYNAME"):
        users[pk] = (mid, name or mid)
    for mid, name in rows(src, "ZGROUP", "ZID ZNAME"):
        if mid and name:
            titles[mid] = name
    titles.update(unified.get(acct, {}))
    squares = dict(rows(src, "ZSQUARE", "Z_PK ZNAME"))

    def make(pk, mid="", title=""):
        rooms[pk] = db.execute(
            "INSERT INTO rooms(title,mid,source) VALUES(?,?,?)",
            (title or mid or f"聊天室 {pk or '未分類'}", mid, label),
        ).lastrowid

    for pk, mid, name, sq in rows(src, "ZCHAT", "Z_PK ZMID ZNAME ZSQUARE"):
        make(pk, mid, name or titles.get(mid) or squares.get(sq))
    columns = {r[1].upper() for r in src.execute("PRAGMA table_info(ZMESSAGE)")}
    for field in ("ZCONTENTTYPE", "ZID", "ZTIMESTAMP", "ZTEXT", "ZSENDER"):
        if field not in columns:
            parsing["issues"].append(f"{label} 缺少 {field}，部分訊息可能無法顯示或配對。")
    fields = "ZCHAT ZID ZTIMESTAMP ZSENDER ZSENDSTATUS ZMESSAGETYPE ZTEXT ZCONTENTTYPE ZLATITUDE ZLONGITUDE"
    previous_readable = parsing["readable"]
    previous_text = parsing["text_rows"]
    count = 0
    for chat, mid, ts, sender, status, typ, body, kind, lat, lng in rows(src, "ZMESSAGE", fields, ["ZCHAT"]):
        if chat not in rooms:
            make(chat)
        try:
            kind = int(kind or 0)
        except ValueError:
            kind = -1
        uid, name = users.get(sender, (None, None))
        mine = (
            bool(acct and uid == acct)
            if sender
            else (kind not in (18, 96, 111) and (str(status) == "1" or typ == "S"))
        )
        who = "我" if mine else name or (f"成員 {sender}" if sender else "未辨識")
        if kind == 0:
            parsing["text_rows"] += 1
            if isinstance(body, str) and body.strip():
                parsing["readable"] += 1
            elif isinstance(body, bytes) and body:
                parsing["binary"] += 1
        timestamp = stamp(ts)
        if not timestamp:
            parsing["undated"] += 1
        body = string(body)
        if lat is not None and lng is not None and (lat or lng):
            body += f" 📍 {lat}, {lng}"
        if not body:
            body = "［" + KINDS.get(kind, f"訊息類型 {kind}") + "］"
        db.execute(
            """INSERT INTO messages(room,mid,account,stamp,sender,mine,body,kind,state)
                      VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                rooms[chat],
                string(mid),
                acct,
                timestamp,
                who,
                int(mine),
                body,
                kind,
                "missing" if kind in TYPES else "",
            ),
        )
        count += 1
        if count % 25000 == 0:
            progress(f"正在整理 {label} 對話  {count:,} 則")
    if parsing["text_rows"] > previous_text and parsing["readable"] == previous_readable:
        parsing["issues"].append(f"{label} 的文字類訊息都沒有可辨識的文字。")
    if count != src.execute("SELECT count(*) FROM ZMESSAGE").fetchone()[0]:
        raise Problem("來源訊息筆數不符，請保留整機備份。")
    return count


def link_files(root, db, progress):
    progress("正在配對照片、影片、語音與檔案")
    packed = db.execute("SELECT 1 FROM files WHERE packed_at IS NOT NULL LIMIT 1").fetchone()
    with (pack_path(root).open("rb", buffering=256*1024) if packed else nullcontext()) as pack:
        _link_files(root, db, progress, pack)
    db.execute("CREATE INDEX linked ON files(message)")
    db.execute("CREATE INDEX media_rows ON files(mime) WHERE mime IS NOT NULL")


def _link_files(root, db, progress, pack):
    for f in db.execute("SELECT id,fid,path,size,packed_at FROM files ORDER BY id"):
        if f["id"] % 5000 == 0:
            progress(f"正在配對附件  {f['id']:,}")
        path = f["path"]
        low = "/" + path.lower()
        thumb = "/message thumbnails/" in low
        attachment = thumb or "/message attachments/" in low
        known = Path(path).suffix[1:].lower() in EXT
        # LINE also stores extensionless media outside the two message folders.
        if f["packed_at"] is not None:
            pack.seek(f["packed_at"])
            mime = detect(None, path, pack.read(min(32, f["size"])))
        else:
            mime = detect(object_path(root / "objects", f["fid"]), path)
        if not (attachment or known) and mime == MISC:
            continue
        msg = None
        if attachment and f["size"]:
            parts = path.split("/")
            key = next((m[1] for part in reversed(parts) if (m := re.match(r"^(\d{8,})", part))), None)
            if key:
                hits = db.execute(
                    """SELECT m.id,m.kind,m.state,r.mid,m.account FROM messages m
                    JOIN rooms r ON r.id=m.room WHERE m.mid=?""",
                    (key,),
                ).fetchall()
                acct = account(path)
                hits = [h for h in hits if not acct or not h["account"] or acct == h["account"]]
                chatids = {s for s in parts if re.fullmatch("[ucrs][0-9a-fA-F]{32}", s)}
                if chatids:
                    hits = [h for h in hits if h["mid"] in chatids]
                if len(hits) == 1:
                    hit = hits[0]
                    msg = hit["id"]
                    kind = hit["kind"]
                    # Some voice messages use a generic ISO media brand.
                    if kind == 3 and mime == "video/mp4":
                        mime = "audio/mp4"
                    if kind in TYPES and hit["state"] != "found":
                        if thumb:
                            state = "thumb" if hit["state"] == "missing" else hit["state"]
                        else:
                            state = "found" if mime.startswith(TYPES[kind]) else "unknown"
                        db.execute("UPDATE messages SET state=? WHERE id=?", (state, msg))
        db.execute("UPDATE files SET mime=?,thumb=?,message=? WHERE id=?", (mime, int(thumb), msg, f["id"]))


def build_index(root, db, progress, parsing):
    databases = [
        r
        for r in db.execute("SELECT fid,domain,path,size FROM files WHERE lower(path) LIKE '%.sqlite'")
        if Path(r["path"]).name.lower() in CHAT_DATABASES
    ]
    if not any(Path(f["path"]).name.lower() == "line.sqlite" for f in databases):
        raise Problem("備份中沒有 Line.sqlite，無法確認對話已保存。請勿移除 LINE。")
    unified, warnings, count = {}, [], 0
    for file in sorted(databases, key=lambda f: Path(f["path"]).name.lower() != "unifiedgroup.sqlite"):
        if not file["size"]:
            name = Path(file["path"]).name
            # Empty legacy paths can coexist with the active PrivateStore databases.
            # Never discard a database from an account or one with pending changes.
            legacy = file["path"].lower() == "library/application support/messages/" + name.lower()
            replacement = any(
                other["size"] and file["domain"] == other["domain"] and account(other["path"])
                and Path(other["path"]).name.lower() == name.lower() for other in databases
            )
            pending = db.execute(
                "SELECT 1 FROM files WHERE domain=? AND path IN (?,?) AND size>0",
                (file["domain"], file["path"] + "-wal", file["path"] + "-journal"),
            ).fetchone()
            if not legacy or not replacement or pending:
                raise Problem(f"{name} 為空，無法確認資料完整性。請保留原始備份。")
            warnings.append(f"已保留舊路徑的空白 {name}，改讀取 PrivateStore 內的同名資料庫。")
            continue
        progress(f"正在檢查 {Path(file['path']).name} 與交易紀錄")
        name = snapshot(root, db, file)
        with closing(readonly(name, immutable=name.parent != root / "scratch")) as src:
            integrity(src)
            if Path(file["path"]).name.lower() == "unifiedgroup.sqlite":
                titles = unified.setdefault(account(file["path"]), {})
                titles.update(
                    {mid: name for mid, name in rows(src, "ZUNIFIEDGROUP", "ZID ZNAME") if mid and name}
                )
            else:
                count += index_chat(src, db, file, unified, progress, parsing)
        clear_snapshot(root)
    if not count or count != db.execute("SELECT count(*) FROM messages").fetchone()[0]:
        raise Problem("沒有讀取到可核對的訊息，請保留手機原始資料。")
    progress("正在建立聊天室排序與搜尋索引")
    db.execute("CREATE INDEX chat_order ON messages(room,stamp DESC,id DESC)")
    db.execute("CREATE INDEX msg_ids ON messages(mid)")
    db.execute("CREATE INDEX time_order ON messages(stamp DESC,id DESC)")
    db.execute("CREATE INDEX gaps ON messages(stamp DESC,id DESC) WHERE state IN ('missing','thumb','unknown')")
    db.execute("""UPDATE rooms SET count=(SELECT count(*) FROM messages WHERE room=rooms.id),
        latest=(SELECT max(stamp) FROM messages WHERE room=rooms.id),
        preview=(SELECT substr(body,1,90) FROM messages WHERE room=rooms.id ORDER BY stamp DESC,id DESC LIMIT 1)""")
    link_files(root, db, progress)
    return warnings


def statistics(db):
    info = dict(
        db.execute("""SELECT count(*) messages,min(nullif(stamp,0)) oldest,max(stamp) newest,
                  sum(state='missing') missing,sum(state='thumb') thumb,sum(state='found') found,
                  sum(state='unknown') unknown,sum(kind NOT IN (0,1,2,3,7,13,14,16,18)) unusual,
                  (SELECT count(*) FROM rooms WHERE count>0) rooms FROM messages""").fetchone()
    )
    info.update(
        db.execute("""SELECT count(*) files,sum(size) bytes,count(mime) media,
                  sum(mime IS NOT NULL AND message IS NULL) unlinked FROM files""").fetchone()
    )
    return info


def report(root):
    path = root / "report.json"
    if not regular(path) or root.name.endswith(".partial"):
        raise Problem("請選擇已完成的 LINE 封存資料夾，內含 report.json。")
    info = json.loads(path.read_text(encoding="utf-8"))
    if info.get("version") not in (1, 2):
        raise Problem("不支援的封存版本。")
    return info


def parse_status(info):
    # Older archives had only free-form warnings and no readability counters.
    quality = info.get("parsing")
    if quality is None:
        issues = [w for w in info.get("warnings", []) if "缺少 Z" in w]
        return "incomplete" if issues else "legacy", issues
    return ("incomplete" if quality["issues"] else "checked"), quality["issues"]


def open_archive(root, progress, *, force=False, image=None):
    progress("正在核對封存檔案資訊")
    info = report(root)
    signature = cache.fingerprint(root, info, image)
    if not force:
        verified_at = cache.lookup(image or root, signature)
        if verified_at:
            return info, verified_at
    cache.invalidate(image or root)
    verify(root, progress, info)
    cache.remember(root, info, signature, image)
    return info, None


def verify(root, progress, info=None):
    info = info or report(root)
    catalog = root / "catalog.sqlite"
    progress("正在驗證索引與訊息筆數")
    if not regular(catalog) or hash_file(catalog) != info["catalog_sha256"]:
        raise Problem("封存索引已變動或損壞。請勿刪除原始資料。")
    if linked(root / "objects"):
        raise Problem("封存路徑無效。")
    with closing(readonly(catalog)) as db:
        integrity(db)
        if statistics(db) != info["stats"]:
            raise Problem("驗證報告與實際筆數不一致。")
        verify_files(root, db, progress, info["stats"]["files"])
    return info


def verify_files(root, db, progress, nfiles):
    offset = "packed_at" if any(r[1] == "packed_at" for r in db.execute("PRAGMA table_info(files)")) else "NULL"
    packed = db.execute(f"SELECT 1 FROM files WHERE {offset} IS NOT NULL LIMIT 1").fetchone()
    with (pack_path(root).open("rb", buffering=2**20) if packed else nullcontext()) as pack:
        rows = db.execute(f"SELECT fid,sha,size,{offset} FROM files ORDER BY id")
        for n, (fid, sha, size, start) in enumerate(rows, 1):
            if n == 1 or n % 100 == 0 or n == nfiles:
                progress(f"正在逐檔驗證 SHA-256  {n:,} / {nfiles:,}")
            if start is None:
                path = object_path(root / "objects", fid)
                ok = regular(path) and path.stat().st_size == size and hash_file(path) == sha
            else:
                if pack.tell() != start or size < 0:
                    raise Problem("封存媒體位置不符。請保留原始備份。")
                digest = hashlib.sha256()
                left = size
                while left:
                    block = pack.read(min(left, 2**20))
                    if not block:
                        break
                    digest.update(block)
                    left -= len(block)
                ok = not left and digest.hexdigest() == sha
            if not ok:
                raise Problem(f"封存檔案遺失或損壞：{fid}。請保留手機與整機備份。")
        if pack and pack.read(1):
            raise Problem("封存媒體長度不符。請保留原始備份。")


def unique(prefix):
    return prefix + datetime.now().strftime("-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def stage(source, parent, password="", progress=print, *, backing=None):
    """Keep a recoverable copy of the extracted objects while indexing large archives."""
    source, parent = source.resolve(), parent.resolve()
    if parent == source or source in parent.parents:
        raise Problem("請選擇來源備份以外的儲存位置。")
    space.check(parent, backing=backing, check_format=True)
    root = (parent / unique("LINE")).with_suffix(".partial")
    root.mkdir(mode=0o700)
    try:
        (root / "scratch").mkdir()
        staging = root / "scratch" / "files.sqlite"
        with closing(sqlite3.connect(staging)) as db:
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA cache_size=-131072")
            db.executescript(SCHEMA)
            warnings = []
            date = extract(source, root, db, password, progress, warnings, backing=backing)
            db.commit()
        data = dict(source_date=date, warnings=warnings, sha256=hash_file(staging))
        (root / "scratch" / "extracted.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return root
    except BaseException:
        shutil.rmtree(root,ignore_errors=True)
        raise


@contextmanager
def index_lock(root):
    busy = "另一個匯入工作正在建立索引，請稍候。"
    if os.name == "nt":
        # Windows cannot rename a directory with an open file inside it.
        # Create an exclusive sibling that Windows deletes when the process exits.
        try:
            fd = os.open(root.with_suffix(".partial.lock"),
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_TEMPORARY, 0o600)
        except FileExistsError as exc:
            raise Problem(busy) from exc
        try:
            yield
        finally:
            os.close(fd)
    else:
        import fcntl

        with (root / "scratch" / "files.sqlite").open("rb") as guard:
            try:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Problem(busy) from exc
            yield


def finish(root, progress=print, *, image=None):
    scratch = root / "scratch"
    staging = scratch / "files.sqlite"
    if (not re.fullmatch(r"LINE-\d{8}-\d{6}-[0-9a-f]{6}\.partial", root.name)
            or linked(root) or linked(scratch) or linked(root / "objects")
            or not regular(staging) or not regular(scratch / "extracted.json")):
        raise Problem("找不到完整的匯入暫存，請保留原始備份。")
    with index_lock(root):
        return _finish(root, scratch, staging, progress, image)


def _finish(root, scratch, staging, progress, image):
    if root.with_suffix("").exists():
        raise Problem("已有同名封存，無法重複建立。")
    marker = scratch / "indexing"
    catalog, output = root / "catalog.sqlite", root / "report.json"
    generated = [catalog, output, root / "catalog.sqlite-journal",
                 *(scratch / ("read.sqlite" + ext) for ext in ("", "-wal", "-shm", "-journal"))]
    retry = regular(marker) and marker.read_bytes() == b"index-v1"
    if not retry and any(p.exists() or linked(p) for p in generated):
        raise Problem("暫存有未結束的工作，請先確認之前的處理狀態。")
    if any(linked(p) or (p.exists() and not regular(p)) for p in generated + [marker]):
        raise Problem("暫存路徑無效。")
    allowed = {"files.sqlite", "extracted.json", ".DS_Store", "indexing"}
    if any(p.name not in allowed and p not in generated and not p.name.startswith("._")
           for p in scratch.iterdir()):
        raise Problem("暫存有未知檔案，請先確認之前的處理狀態。")
    progress("正在讀取已複製的 LINE 檔案清單")
    data = json.loads((scratch / "extracted.json").read_text(encoding="utf-8"))
    if hash_file(staging) != data["sha256"]:
        raise Problem("暫存清單已變動，請重新匯入原始備份。")
    if retry:
        for p in generated:
            p.unlink(missing_ok=True)
    else:
        with marker.open("xb") as flag:
            flag.write(b"index-v1")
    space.check(root, staging.stat().st_size + space.RESERVE, backing=image)
    try:
        with staging.open("rb") as inp, catalog.open("xb") as out:
            shutil.copyfileobj(inp, out, 2**20)
        with closing(sqlite3.connect(catalog)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA cache_size=-262144")
            warnings = data["warnings"]
            parsing = dict(text_rows=0, readable=0, undated=0, binary=0, issues=[])
            warnings.extend(build_index(root, db, progress, parsing))
            if parsing["binary"]:
                parsing["issues"].append("部分文字欄位為二進位資料，內容可能無法正確顯示。")
            if parsing["undated"]:
                parsing["issues"].append(f"有 {parsing['undated']:,} 則訊息的時間無法辨識。")
            db.commit()
            info = dict(
                version=2 if (root / "objects" / "media.bin").is_file() else 1,
                source_date=data["source_date"],
                created=datetime.now().astimezone().isoformat(),
                stats=statistics(db),
                parsing=parsing,
                warnings=warnings,
            )
        progress("正在計算索引摘要")
        info["catalog_sha256"] = hash_file(catalog)
        signature = cache.fingerprint(root, info, image)
        verify(root, progress, info)
        dest = root.with_suffix("")
        output.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        root.rename(dest)
    except BaseException:
        for p in generated:
            p.unlink(missing_ok=True)
        raise
    # The atomic rename is the commit point. Cleanup can no longer lose the checkpoint.
    # Only remove known staging files. Leave unrelated metadata untouched.
    scratch = dest / "scratch"
    with suppress(OSError):
        for name in ("files.sqlite", "extracted.json", "indexing"):
            (scratch / name).unlink(missing_ok=True)
        if not any(scratch.iterdir()):
            scratch.rmdir()
    cache.remember(dest, info, signature, image)
    return dest


def create(source, parent, password="", progress=print, *, image=None):
    root = stage(source, parent, password, progress, backing=image)
    try:
        return finish(root, progress, image=image)
    except Exception as exc:
        raise Problem(f"{exc} 已保留複製完成的暫存，可從建立索引接續：{root}") from exc
