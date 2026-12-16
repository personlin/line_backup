# 拾光 · LINE 本機封存

在 Mac 透過 USB 建立 iPhone 整機本機備份，也能直接匯入已完成的 Finder 備份。工具會另存可獨立瀏覽的 LINE 封存，保留辨識到的 LINE 容器內所有一般檔案，並建立聊天與媒體索引。完成後不需要再連接 iPhone。

**先不要刪除 LINE 或清快取。** iOS 備份可能不含快取、未下載的原檔或已過期媒體。這個工具只能保存備份中實際存在的內容，無法把封存匯回 LINE，也不能從 LINE 伺服器取回遺失資料。

## 第一次使用

1. 準備一個有足夠空間、受密碼保護且不會自動上傳雲端的儲存位置。建議使用加密 APFS 外接硬碟。USB 模式要能容納整機備份、LINE 檔案、索引及處理中的資料庫副本。可先以 iPhone 已使用容量，加上兩倍 LINE 用量，再多留餘裕來估算。避免使用有 4 GB 單檔上限的 FAT32。
2. 在 Finder 雙擊 [open-line-backup.command](open-line-backup.command)。保留終端機視窗，瀏覽器會開啟只限這台 Mac 的網址。如未自動開啟，請複製終端機顯示的完整網址到瀏覽器。這個網址含本次存取憑證，請勿分享。
3. 選擇下方任一流程。匯入時請勿同時讓 Finder 更新同一份備份。備份期間讓 Mac 接上電源並避免睡眠。
4. 等候「封存報告」，檢查備份日期與訊息起訖時間。工具會先在名稱結尾為 `.partial` 的新目錄作業，完成逐檔驗證後才改名。請勿把未完成的資料夾當作可用備份。
5. 使用完畢按右上角「結束」，停止本機服務。只關閉網頁不會停止服務。

### USB 備份

- 用支援傳輸的 USB 線接上一台 iPhone，解鎖並確認信任。選擇「USB 備份」和儲存位置。若曾啟用 Finder 加密備份，請輸入**本機備份密碼**。手機解鎖密碼只在 iPhone 上輸入。
- 按「建立備份與封存」。留意 iPhone 是否要求再次輸入裝置密碼。工具沿用裝置的備份加密設定，沒有清除、還原或關閉加密功能。
- 儲存位置下會新增 `iPhone-日期-隨機碼/<裝置識別碼>/` 及 `LINE-日期-隨機碼/`。前者含整台手機的私密資料，請保留並妥善保護。若整機備份完成後密碼不正確，可在「匯入 Finder 備份」重試，無需再備份手機。
- 偵測不到裝置時，先確認 Finder 能看見這台 iPhone，結束其他備份作業。也可改用已完成的 Finder 備份。

### 整機備份完成，LINE 匯入失敗時

先保留原始備份。若 `Status.plist` 的 `SnapshotState` 是 `finished`，且有非空的 `Manifest.db` 和 `Manifest.plist`，可直接選「匯入 Finder 備份」，指定 `iPhone-日期-隨機碼` 下面的裝置子資料夾。先前由本工具建立的 USB 備份也適用。若已更新程式，請等目前工作結束再關閉舊服務並重開啟動檔。

目前「USB 備份」每次都會建立獨立的整機備份。重試匯入可省去 USB 傳輸。請勿手動修改備份狀態、混合不同備份的檔案，或同時更新正在匯入的備份。

如果錯誤訊息中顯示「已保留複製完成的暫存」，選「開啟封存」，選取訊息裡的 `LINE-….partial`，按「接續建立索引並驗證」。工具會重新核對暫存清單，從建立索引開始，完成全部驗證才會改名。這只適用於檔案已複製完成、索引階段失敗且已正常退出的新版大型封存。USB 傳輸中斷、複製尚未完成、強制關閉或舊版已清除的暫存無法用此方式接續。

### 匯入 Finder 備份

在 Finder 選擇 iPhone → 一般 → 將 iPhone 上的所有資料備份到這部 Mac → 立即備份。請先確認系統碟空間足夠。若使用加密備份，請另行妥善保存密碼。

選擇「匯入 Finder 備份」。可從 Finder 的「管理備份」找到資料夾，或在 Finder 按 ⇧⌘G 前往 `~/Library/Application Support/MobileSync/Backup/`。請選擇**內含 Manifest.db、Manifest.plist、Status.plist 的裝置子資料夾**，再選來源以外的儲存位置。若 macOS 限制 Terminal 讀取該位置，可先用 Finder 將完整裝置資料夾複製到可存取的位置後匯入。僅支援現代本機備份格式，不直接讀取 iCloud、舊版 Manifest.mbdb 或 .imazingapp。

### 離線瀏覽

下次雙擊啟動檔，選擇「開啟封存」，指定整個 `LINE-…` 資料夾。每次開啟都會重算 SHA-256，大型封存可能需要較長時間。驗證時不需手機或原始整機備份。

- 「對話」可搜尋聊天室、訊息與傳送者，按「全部對話」可跨聊天室查詢。每頁最多 60 則，按「更早」往前翻。
- 「媒體庫」可依類型、路徑、聊天室查看，包含未配對檔案。點照片放大，支援的影音可直接播放，點檔名另存。若格式無法在瀏覽器播放，可試 Safari 或下載後用「預覽程式」／QuickTime Player 開啟。只開啟信任的附件。
- 請一起保留 `objects/`、`catalog.sqlite` 和 `report.json`，不要重新命名內部檔案。即使原始備份加密，**這份可瀏覽封存是明文**。磁碟需妥善加密及保管。程式只監聽 127.0.0.1，不載入遠端圖片或將資料傳到外部服務。
- 滿 10,000 個檔案時，工具會以新版格式把媒體等資料按原始位元組依序寫進 `objects/media.bin`，另存各自的位置、長度及 SHA-256，減少外接硬碟上的小檔案讀寫。這是資料容器，不是單一影片，請透過媒體庫開啟或下載檔案。新版仍可開啟舊封存。

## 刪除或重裝 LINE 前

- [ ] 確認選對裝置與日期。對照手機抽查重要聊天室的最早、最近訊息、群組和附件。
- [ ] 檢查「待核對附件」與媒體庫「未配對檔案」。實際放大原圖、播放語音及影片並打開重要檔案。缺件時先從手機手動另存。不要把縮圖視為原檔。
- [ ] 將整個封存複製到另一個受保護的實體磁碟。拔掉手機後重新開啟第二份封存，確認能驗證及瀏覽。保留原始整機備份。
- [ ] 先完成 [LINE 帳號移動準備](https://help.line.me/line/smartphone?contentId=20023724&lang=zh-Hant) 和 [LINE 官方聊天備份](https://help.line.me/line/smartphone?contentId=20023473&lang=zh-Hant)，確認最後成功時間。標準備份只含文字。若要在重裝後的 LINE 裡保留媒體，請確認官方進階備份可用且已完成，重要檔案仍建議另存。
- [ ] 只想釋放空間時，可在資料另存後先考慮 [只清除快取](https://help.line.me/line/ios/pc?contentId=20005079&lang=zh-Hant)。已過期的媒體清除後可能無法再看。

**驗證通過不代表可以安全刪除手機資料。** 它只表示已取得的資料通過檢查。任何無法取代的檔案若仍缺失，請保留原手機資料。

## 驗證範圍與限制

- 讀取 iOS 的 Files 清單，選取 LINE 主程式、App Group 和相關外掛網域內 flags=1 的檔案。以檔案識別碼存放，保留路徑對照。若清單中的檔案不存在、一般檔案大小或可用的 SHA-1 不符、無法解密或核心資料庫無法讀取，匯入會中止。整機備份不會被刪除。
- 未加密備份中，部分 SQLite 實檔大小可能與清單記載不同。針對 `.sqlite`、`.sqlite3`、`.db`、`.store` 檔，會檢查 SQLite 檔頭、頁數、實際長度及結構完整性，保留可用的摘要比對，並在報告中列出差異。若舊路徑只有空資料庫、沒有待合併的交易紀錄，且同一網域的 PrivateStore 有同名非空資料庫，會保留空檔並使用帳號資料庫建立索引。結構檢查無法證明每一則訊息都在。
- 使用資料庫副本讀取 Line.sqlite、LineSquare.sqlite 和 UnifiedGroup.sqlite，保留原始 WAL、SHM，在副本重建 SHM。檢查 SQLite 完整性、比對 ZMESSAGE 筆數並重新讀取封存檔核對 SHA-256。雜湊用於檢查意外損壞，沒有數位簽章。
- 媒體配對依賴訊息 ID、帳號與路徑線索。缺件統計以常見照片、影片、語音和檔案類型為準。其他類型、貼圖、收回訊息、相簿、記事本、社群、位置或特殊訊息未必能完整呈現。姓名、傳送方向和時間單位可能因版本而誤判。「已配對」不保證檔案可解碼或為最高畫質。
- 中斷或磁碟滿時請保留原始資料，檢查剩餘空間後重試。突然斷電可能留下含明文檔案的 `.partial` 目錄。請避免在未受信任的來源或公用電腦上操作。

## 安裝與命令列

本機專案已建好 `.venv`。移到其他 Mac 時可用 Python 3.13 或 3.14 重新安裝。請在專案根目錄執行下列命令。

```sh
uv venv --python 3.14 .venv
uv pip install -r requirements.txt
.venv/bin/python app.py
```

也可用 `python3 -m venv .venv` 及 `.venv/bin/python -m pip install -r requirements.txt`。若系統已安裝 libimobiledevice，USB 模式優先使用 idevicebackup2，否則使用 pymobiledevice3。加密備份以 cryptography 解密。命令列會互動詢問備份密碼，不接受密碼參數。

```sh
.venv/bin/python app.py usb --dest "/Volumes/Backup"
.venv/bin/python app.py import "/path/to/DEVICE" --dest "/Volumes/Backup"
.venv/bin/python app.py resume "/Volumes/Backup/LINE-....partial"
.venv/bin/python app.py verify "/Volumes/Backup/LINE-..."
.venv/bin/python app.py view "/Volumes/Backup/LINE-..."
.venv/bin/python -m unittest -v
```

測試使用合成資料，包含加密、WAL、縮圖、缺件、讀取權限、HTTP Range 及損壞檢查。若有 ffmpeg，也會產生短片和音訊做配對測試。測試無須接上手機，不能代替實機驗證。

## 參考專案

- [libimobiledevice](https://github.com/libimobiledevice/libimobiledevice/blob/master/docs/idevicebackup2.1) 的 USB 備份命令與參數。
- [LINE Cheater](https://github.com/zeuikli/line-cheater) 的 iOS LINE 容器路徑、資料表與附件線索。
- [pymobiledevice3](https://github.com/doronz88/pymobiledevice3) 的 MobileBackup2 服務。
- [iphone_backup_decrypt](https://github.com/jsharkey13/iphone_backup_decrypt) 的加密本機備份格式與金鑰處理。
