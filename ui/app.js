"use strict";
const $ = (id) => document.getElementById(id);
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function error(msg = "") {
  $("alert").textContent = msg;
  $("alert").hidden = !msg;
}
window.addEventListener("unhandledrejection", (e) => error(e.reason.message));
async function api(action, params = {}) {
  const res = await fetch("api/" + action, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "無法完成操作");
  return data;
}
const fmt = (n) => Number(n).toLocaleString("zh-TW");
const date = (t) => (t ? new Date(t * 1000).toLocaleString("zh-TW", { hour12: false }) : "時間未知");
function size(n) {
  const u = ["B", "KiB", "MiB", "GiB", "TiB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) {
    n /= 1024;
    i++;
  }
  return n.toFixed(i ? 1 : 0) + " " + u[i];
}
let platform,
  mode = "usb",
  current = "",
  room = 0,
  offset = 0,
  version = 0,
  roomVersion = 0;
const guides = {
  usb: [
    "請用 USB 連接一台已解鎖的 iPhone，並點選「信任」。請預留整台手機備份與 LINE 封存所需的空間。",
    "建立備份與封存",
  ],
  import: ["選擇包含 Manifest.db 和 Status.plist 的裝置備份資料夾。來源只供讀取。", "匯入並驗證"],
  open: [
    "選擇含有 report.json 的 LINE 封存資料夾。首次開啟會完整驗證，之後若檔案資訊相同就能快速開啟。也可選擇 .partial 資料夾接續建立索引。",
    "開啟封存",
  ],
};
function configure(os) {
  platform = os;
  if (os === "win32") {
    guides.usb[0] = "請先確認「Apple 裝置」或 iTunes 能辨識這台 iPhone。結束其他備份作業，保持 USB 連線並解鎖手機。";
    guides.import[0] = "選擇「Apple 裝置」或 iTunes 已完成的備份。請選含 Manifest.db 和 Status.plist 的裝置子資料夾。";
  }
  if (os !== "darwin") {
    $("privacy").textContent = "即使 iPhone 備份已加密，匯出的 LINE 資料夾和暫存仍含明文。請使用加密磁碟，並避開雲端同步資料夾。";
    $("encrypt").disabled = $("format").disabled = true;
  }
  setMode(location.hash === "#open" ? "open" : "usb");
}
function readPath(id) {
  const value = $(id).value.trim();
  return platform === "win32" ? value.replace(/^"(.*)"$/, "$1") : value;
}
const isImage = (path) => /\.sparsebundle[\\/]*$/i.test(path);
const isPartial = (path) => /\.partial[\\/]*$/.test(path);
function setMode(m) {
  mode = m;
  document
    .querySelectorAll("[data-mode]")
    .forEach((b) => b.classList.toggle("active", b.dataset.mode === m));
  $("sourceRow").hidden = m === "usb";
  $("openOptions").hidden = m !== "open" || platform !== "darwin";
  $("usbSize").hidden = m !== "usb";
  $("protect").hidden = m === "open" || platform !== "darwin";
  $("destRow").hidden = $("passRow").hidden = m === "open";
  $("srcLabel").textContent = m === "open" ? "LINE 封存資料夾" : "iPhone 備份資料夾";
  $("source").value = $("password").value = $("sourceInfo").textContent = "";
  [$("guide").textContent, $("start").textContent] = guides[m];
  updateEncryption();
  error();
}
function imageMode() {
  return platform === "darwin" && mode === "open" && $("format").value !== "folder";
}
function updateEncryption() {
  $("archiveKey").hidden = platform !== "darwin" || (mode === "open" ? !imageMode() : !$("encrypt").checked);
  $("repeatKey").hidden = mode === "open";
  $("key").value = $("confirmKey").value = "";
  if (mode === "open") {
    $("srcLabel").textContent = imageMode() ? "加密封存映像檔" : "LINE 封存資料夾";
    $("source").placeholder = imageMode() ? "選擇 .sparsebundle 映像檔" : "貼上路徑，或選擇資料夾";
    $("guide").textContent = imageMode() ? "選擇未掛載的 .sparsebundle，輸入建立封存時的密碼。使用完畢請關閉封存以退出磁碟。" : guides.open[0];
    $("start").textContent = $("format").value === "recover" ? "解鎖並接續建立索引" : imageMode() ? "解鎖並開啟" : guides.open[1];
  } else {
    $("source").placeholder = "貼上路徑，或選擇資料夾";
  }
}
$("format").onchange = () => {
  $("source").value = $("sourceInfo").textContent = "";
  updateEncryption();
};
$("encrypt").onchange = updateEncryption;
document.querySelectorAll("[data-mode]").forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));
async function inspect(id) {
  const path = readPath(id);
  const target = $(id === "dest" ? "space" : "sourceInfo");
  target.textContent = "";
  if (mode === "open" && id === "source") {
    if (imageMode()) return;
    if (isImage(path)) {
      if (platform !== "darwin") {
        $("start").textContent = guides.open[1];
        target.textContent = ".sparsebundle 加密封存只能在 macOS 上開啟。";
        return;
      }
      $("format").value = "image";
      updateEncryption();
      return;
    }
    const pending = isPartial(path);
    $("start").textContent = pending ? "接續建立索引並驗證" : guides.open[1];
    target.textContent = pending ? "僅適用已完成複製的暫存。成功後會將資料夾改為正式封存名稱。" : "";
    return;
  }
  if (!path) return;
  const data = await api("inspect", { path, source: id === "source" });
  target.textContent =
    id === "dest"
      ? data.filesystem + " · 可用空間 " + size(data.free) + " · 複製前會另估 LINE 檔案與索引大小"
      : "備份時間 " + data.date + " UTC · " + (data.encrypted ? "已加密" : "未加密");
  return data;
}
for (const id of ["source", "dest"]) $(id).onchange = () => inspect(id);
document.querySelectorAll("[data-choose]").forEach(
  (b) =>
    (b.onclick = async () => {
      error();
      const id = b.dataset.choose;
      b.disabled = true;
      try {
        const selection = await api("choose", {
          finder: id === "source" && mode === "import",
          archive: id === "source" && mode === "open",
          image: id === "source" && imageMode(),
        });
        if (selection.path) {
          $(id).value = selection.path;
          await inspect(id);
        }
      } finally {
        b.disabled = false;
      }
    }),
);
function show(tab) {
  current = tab;
  version++;
  roomVersion++;
  for (const id of ["home", "busy", "report", "chat", "media"]) $(id).hidden = id !== tab;
  $("nav").hidden = $("close").hidden = ["home", "busy"].includes(tab);
  $("quit").disabled = tab === "busy";
  for (const b of document.querySelectorAll("[data-tab]"))
    b.classList.toggle("active", tab === b.dataset.tab);
  for (const player of document.querySelectorAll("video,audio")) player.pause();
  if (tab === "chat") {
    loadRooms();
    loadMessages();
  }
  if (tab === "media") loadMedia();
  window.scrollTo(0, 0);
}
document.querySelectorAll("[data-tab]").forEach((b) => (b.onclick = () => show(b.dataset.tab)));
async function poll(delay = 80) {
  const state = await api("state");
  if (!platform) configure(state.platform);
  if (state.busy) {
    $("progress").textContent = state.progress;
    show("busy");
    setTimeout(() => poll(Math.min(delay * 2, 750)), delay);
    return;
  }
  if (state.info) {
    renderReport(state);
    show("report");
    return;
  }
  show("home");
  if (state.source) {
    setMode("import");
    $("source").value = state.source;
    $("sourceInfo").textContent = "整機備份已建立，可直接重試匯入。";
  }
  if (state.image_path) {
    $("format").value = "image";
    setMode("open");
    $("source").value = state.image_path;
  }
  if (state.expired) setMode("open");
  if (state.error || state.expired) error(state.error || "已閒置 15 分鐘，請重新開啟封存。");
}
async function start(action, args = {}) {
  error();
  $("progress").textContent = "準備中";
  show("busy");
  try {
    await api(action, args);
    await poll();
  } catch (e) {
    show("home");
    error(e.message);
  }
}
$("start").onclick = async () => {
  error();
  const source = readPath("source"),
    dest = readPath("dest"),
    password = $("password").value;
  if ((mode !== "usb" && !source) || (mode !== "open" && !dest)) return error("請先選擇資料夾。");
  const encrypt = platform === "darwin" && mode !== "open" && $("encrypt").checked;
  const archive_password = encrypt || imageMode() ? $("key").value : "";
  const used_gib = mode === "usb" ? Number($("used").value) : 0;
  if (mode === "usb" && !$("used").validity.valid) return error("請確認 iPhone 已使用空間。");
  if (encrypt && Array.from(archive_password).length < 10) return error("封存密碼至少需要 10 個字元。");
  if (encrypt && archive_password !== $("confirmKey").value) return error("兩次輸入的封存密碼不一致。");
  if (imageMode() && !archive_password) return error("請輸入 LINE 封存密碼。");
  if (imageMode() && !isImage(source)) return error("請選擇 .sparsebundle 加密封存。");
  if (mode === "import" && (await inspect("source")).encrypted && !password)
    return error("請輸入本機備份密碼。");
  if (mode !== "open") {
    const { free } = await inspect("dest");
    if (used_gib && free < (used_gib + 0.5) * 1024 ** 3)
      return error("整機備份預估需 " + size(used_gib * 1024 ** 3) + "，另需 LINE 封存空間。請選擇其他磁碟。");
  }
  const resume = mode === "open" && ((imageMode() && $("format").value === "recover") || isPartial(source));
  if (resume && !confirm("要從這份暫存接續建立索引嗎？驗證完成後將移除暫存清單並改名為正式封存。")) return;
  $("password").value = $("key").value = $("confirmKey").value = "";
  await start(resume ? "resume" : mode, { source, dest, password, encrypt, archive_password, used_gib });
};
$("verify").onclick = () => start("verify");
$("close").onclick = async () => {
  await api("close");
  location.reload();
};
$("quit").onclick = async () => {
  await api("quit");
  document.body.replaceChildren(el("p", "本機服務已結束，可以關閉此分頁。", "empty"));
};
function renderReport({ root, info, cached_at, parsing, issues, encrypted }) {
  const s = info.stats;
  const incomplete = parsing === "incomplete";
  $("reportTitle").textContent = incomplete ? "訊息解析不完整" : cached_at ? "已快速開啟封存" : "封存檔案驗證通過";
  $("quality").classList.toggle("caution", parsing !== "checked");
  $("qualityTitle").textContent = incomplete ? "請保留手機與整機備份，暫勿重裝 LINE" :
    parsing === "legacy" ? "舊版封存未記錄文字可讀性" : "已檢查訊息欄位與文字可讀性";
  const p = info.parsing;
  $("qualityText").textContent = [
    !cached_at ? "檔案 SHA-256 驗證通過。" : "",
    p ? "文字類訊息 " + fmt(p.text_rows) + " 則，其中 " + fmt(p.readable) + " 則含可讀文字。" : "建議用新版重新匯入並抽查重要對話。",
    ...issues,
    "請另行核對附件與手機上的對話。",
  ].filter(Boolean).join(" ");
  $("lockInfo").textContent = (encrypted ? "AES-256 加密封存 · 關閉時會退出磁碟。" : "資料夾封存 · 請妥善保管檔案。") + "閒置 15 分鐘後會關閉封存。";
  $("details").textContent =
    (cached_at ? "上次完整驗證　" + date(cached_at) + "　｜　本次已核對檔案資訊，未重算 SHA-256。\n" : "") +
    "iPhone 備份時間　" +
    info.source_date +
    " UTC\n訊息期間　" +
    date(s.oldest) +
    " － " +
    date(s.newest) +
    "\n封存位置　" +
    root;
  $("metrics").replaceChildren();
  for (const [k, v] of [
    ["聊天室", fmt(s.rooms)],
    ["訊息", fmt(s.messages)],
    [cached_at ? "封存檔案" : "已驗證檔案", fmt(s.files)],
    ["封存原始資料", size(s.bytes)],
  ]) {
    const box = el("div", k, "metric");
    box.append(el("b", v));
    $("metrics").append(box);
  }
  $("coverage").replaceChildren();
  for (const [label, n] of [
    ["已配對非縮圖附件", s.found],
    ["僅有縮圖", s.thumb],
    ["找不到附件", s.missing],
    ["格式有待確認", s.unknown],
    ["未配對檔案（見媒體庫）", s.unlinked],
  ]) {
    const row = el("div", label, "row");
    row.append(el("b", fmt(n)));
    $("coverage").append(row);
  }
  $("warnings").textContent =
    info.warnings.join("\n") +
    (s.unusual ? " 另有 " + fmt(s.unusual) + " 則其他類型訊息，可能包含未辨識的附件。" : "");
  $("warningDetails").hidden = !$("warnings").textContent;
  $("warningTitle").textContent = "查看匯入注意事項" + (info.warnings.length ? "（" + info.warnings.length + " 項）" : "");
  $("gaps").disabled = !(s.thumb + s.missing + s.unknown);
}
function selectRoom(id, name) {
  room = id;
  offset = 0;
  $("chatName").textContent = name;
  $("msgQuery").value = $("msgFilter").value = "";
  for (const b of document.querySelectorAll(".room"))
    b.classList.toggle("selected", Number(b.dataset.id) === id);
  loadMessages();
}
$("all").onclick = () => selectRoom(0, "全部對話");
function openChat(gaps) {
  room = 0;
  offset = 0;
  $("chatName").textContent = "全部對話";
  $("msgFilter").value = gaps ? "gaps" : "";
  $("msgQuery").value = $("roomQuery").value = "";
  show("chat");
}
$("gaps").onclick = () => openChat(true);
$("browse").onclick = () => openChat(false);
async function loadRooms(skip = 0) {
  const v = ++roomVersion;
  const data = await api("rooms", { q: $("roomQuery").value, offset: skip });
  if (v !== roomVersion) return;
  const list = $("rooms");
  if (!skip) list.replaceChildren();
  if (!data.items.length && !skip) list.append(el("p", "找不到聊天室", "empty"));
  for (const r of data.items) {
    const b = el("button", null, "room" + (r.id === room ? " selected" : ""));
    b.dataset.id = r.id;
    b.append(
      el("b", r.title),
      el("span", r.preview),
      el("span", r.source + " · " + fmt(r.count) + " 則"),
    );
    b.onclick = () => selectRoom(r.id, r.title);
    list.append(b);
  }
  if (data.more) {
    const more = el("button", "更多聊天室");
    list.append(more);
    more.onclick = () => {
      more.remove();
      loadRooms(skip + data.items.length);
    };
  }
}
function file(f) {
  const box = el("div", null, "file");
  const name = f.path.split("/").pop();
  box.title = f.path;
  if (f.size && /^(image|video|audio)\//.test(f.mime)) {
    const type = f.mime.split("/")[0],
      player = el(type === "image" ? "img" : type);
    if (type === "image") {
      player.alt = name;
      player.loading = "lazy";
      player.onclick = () => {
        $("large").src = player.src;
        $("lightbox").showModal();
      };
    } else {
      player.controls = true;
      player.preload = "none";
    }
    player.onerror = () => player.replaceWith(el("span", "此瀏覽器無法預覽，請另存查看。", "warn"));
    player.src = "media/" + f.id;
    box.append(player);
  }
  if (f.size) {
    const link = el("a", (f.thumb ? "縮圖 · " : "") + name + " ↓ " + size(f.size));
    link.href = "download/" + f.id;
    link.download = "";
    box.append(link);
  } else box.append(el("span", "空檔案 · " + name, "warn"));
  return box;
}
$("dismiss").onclick = () => $("lightbox").close();
$("lightbox").onclose = () => $("large").removeAttribute("src");
async function loadMessages() {
  const v = ++version;
  const data = await api("messages", {
    q: $("msgQuery").value,
    room,
    offset,
    filter: $("msgFilter").value,
  });
  if (v !== version) return;
  const list = $("messages");
  list.replaceChildren();
  if (!data.items.length) list.append(el("div", "沒有符合條件的訊息", "empty"));
  for (const m of data.items.reverse()) {
    const row = el("article", null, "message" + (m.mine ? " mine" : ""));
    row.append(el("div", (room ? "" : m.title + "  ·  ") + m.sender + "  ·  " + date(m.stamp), "meta"));
    const bubble = el("div", m.body, "bubble");
    for (const f of m.files) if (!f.thumb || m.state !== "found") bubble.append(file(f));
    const notice = { thumb: "僅找到縮圖", missing: "找不到對應的原始附件", unknown: "附件格式待確認" }[
      m.state
    ];
    if (notice) bubble.append(el("span", notice, "warn"));
    row.append(bubble);
    list.append(row);
  }
  list.scrollTop = list.scrollHeight;
  $("page").textContent = "第 " + (offset / 60 + 1) + " 頁 · 本頁 " + data.items.length + " 則";
  $("older").disabled = !data.more;
  $("newer").disabled = !offset;
}
$("older").onclick = () => {
  offset += 60;
  loadMessages();
};
$("newer").onclick = () => {
  offset = Math.max(0, offset - 60);
  loadMessages();
};
async function loadMedia(skip = 0) {
  const v = ++version;
  const data = await api("media", {
    q: $("mediaQuery").value,
    offset: skip,
    filter: $("mediaFilter").value,
  });
  if (v !== version) return;
  const list = $("gallery");
  if (!skip) list.replaceChildren();
  if (!data.items.length && !skip) list.append(el("div", "沒有符合條件的檔案", "empty"));
  for (const f of data.items) {
    const card = file(f);
    card.append(el("div", f.title ? f.title + " · " + date(f.stamp) : "未配對", "meta"));
    list.append(card);
  }
  $("moreMedia").hidden = !data.more;
  $("moreMedia").onclick = () => loadMedia(skip + data.items.length);
}
function debounce(fn) {
  let timer;
  return () => {
    clearTimeout(timer);
    timer = setTimeout(fn, 260);
  };
}
$("roomQuery").oninput = debounce(() => {
  if (current === "chat") loadRooms();
});
$("msgQuery").oninput = debounce(() => {
  if (current === "chat") {
    offset = 0;
    loadMessages();
  }
});
$("msgFilter").onchange = () => {
  offset = 0;
  loadMessages();
};
$("mediaQuery").oninput = debounce(() => {
  if (current === "media") loadMedia();
});
$("mediaFilter").onchange = () => loadMedia();
let active = false;
for (const event of ["pointerdown", "keydown", "scroll"])
  document.addEventListener(event, () => { active = true; }, { capture: true, passive: true });
setInterval(async () => {
  if (!["report", "chat", "media"].includes(current)) return;
  const state = await api(active ? "activity" : "state");
  active = false;
  if (state.expired || state.closed || (!state.info && !state.busy && !("expired" in state))) location.reload();
}, 15000);
poll();
