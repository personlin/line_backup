# 拾光 · LINE 本機封存

[專案介紹與圖文教學](https://personlin.github.io/line_backup/) · [下載與安裝](https://personlin.github.io/line_backup/#install) · [常見問題](https://personlin.github.io/line_backup/#faq)

在 Windows 或 macOS 透過 USB 建立 iPhone 整機本機備份，也能直接匯入「Apple 裝置」、iTunes 或 Finder 已完成的備份。工具會另存可獨立瀏覽的 LINE 封存，保留辨識到的 LINE 容器內所有一般檔案，並建立聊天與媒體索引。完成後不需要再連接 iPhone。

**先不要刪除 LINE 或清快取。** iOS 備份可能不含快取、未下載的原檔或已過期媒體。這個工具只能保存備份中實際存在的內容，無法把封存匯回 LINE，也不能從 LINE 伺服器取回遺失資料。

## 使用 Windows 測試版（x64）

1. 核對 `LineBackup-Windows-x64.zip` 的來源及同版 SHA-256，解壓縮後雙擊 `LineBackup.exe`。執行檔已包含 Python 和備份套件，啟動時需等候解壓。此測試版未簽章，若受系統阻擋，請改用下方原始碼版，請勿停用安全機制。
2. 雙擊後會開啟獨立的應用視窗（使用內建的 Microsoft Edge，找不到時改用 Chrome），不會留下命令提示字元視窗。用完按「結束」或直接關閉視窗，暫存的瀏覽器設定檔會一併刪除。若兩者都未安裝，則維持舊行為：保留命令提示字元視窗，在瀏覽器中開啟網址。
3. **已有備份**可直接選「匯入本機備份」。若要**透過 USB 備份**，請先在 Windows 的「Apple 裝置」App 或 iTunes 確認電腦能辨識 iPhone，結束其他同步或備份作業，再回到拾光操作。USB 流程仍需實機驗證，建議先用 [Apple 官方流程建立本機備份](https://support.apple.com/zh-tw/108967)。

Windows 可用本機備份密碼讀取加密的 iPhone 備份。**匯出的 LINE 資料夾和暫存檔含明文**，建議選擇已加密的 NTFS 磁碟，避開 OneDrive 等同步位置。一般封存可在 Windows 與 Mac 間完整複製，`.sparsebundle` 加密映像只能在 macOS 建立及開啟。

## 安裝 macOS 測試版

1. 依「關於這台 Mac」選擇安裝檔。Apple 晶片用 `LineBackup-arm64.dmg`，Intel 用 `LineBackup-x86_64.dmg`。
2. 核對下載來源及同版 SHA-256 檔。打開 DMG，將 `LineBackup.app` 拖入「應用程式」，退出安裝映像。
3. 開啟 App，預設瀏覽器會顯示本機介面。App 已內含 Python、USB 備份模組與解密套件。結束時按網頁右上角「結束」。關閉分頁無法關閉程式。

目前建置採本機臨時簽章，未經 Developer ID 簽章或 Apple 公證。從網路下載後 macOS 可能阻擋啟動。遇到阻擋時請使用可信的原始碼版或等待公證版本，請勿停用系統安全機制。這是獨立開發的非官方工具。

## 第一次使用

1. 準備一個有足夠空間、受密碼保護且不會自動上傳雲端的儲存位置。建議使用加密的 NTFS 或 APFS 外接硬碟。USB 模式要能容納整機備份、LINE 檔案、索引及處理中的資料庫副本。可先以 iPhone 已使用容量，加上兩倍 LINE 用量，再多留餘裕來估算。避免使用有 4 GB 單檔上限的 FAT32。
2. 開啟 App。從原始碼使用時，先完成下方安裝步驟，再雙擊 Windows 的 [open-line-backup.cmd](open-line-backup.cmd) 或 Mac 的 [open-line-backup.command](open-line-backup.command)，並保留終端機視窗。瀏覽器會開啟只限這台電腦的網址。若未自動開啟，請複製終端機顯示的完整網址到瀏覽器。這個網址含本次存取憑證，請勿分享。
3. 選擇下方任一流程。匯入時請勿同時更新同一份備份。備份期間讓電腦接上電源並避免睡眠。
4. 等候「封存報告」，檢查備份日期與訊息起訖時間。工具會先在名稱結尾為 `.partial` 的新目錄作業，完成逐檔驗證後才改名。請勿把未完成的資料夾當作可用備份。
5. 使用完畢按右上角「結束」，停止本機服務。只關閉網頁不會停止服務。

### 加密 LINE 封存（僅限 macOS）

- 若要保護對話與媒體，勾選「加密 LINE 封存」，設定至少 10 個字元的獨立密碼並重複輸入。完成後請保存整個 `LINE-….sparsebundle`。密碼不會由工具保管，遺失後無法代為復原。
- 本工具會建立 macOS AES-256 加密的 APFS 稀疏磁碟映像。LINE 暫存、解密後的清單與索引都寫入映像內。**USB 建立的整機備份在映像之外**，加密與否取決於 iPhone 的本機備份設定。一般資料夾封存會保存明文資料。
- 在「開啟封存」選「加密封存」，選取未掛載的 `.sparsebundle` 並輸入密碼。平時以唯讀方式掛載。若有已複製完成的暫存，可選「接續加密暫存」重新建立索引，此時需可寫入。
- 按「關閉封存」或「結束」後會退出加密映像。閒置 15 分鐘會自動關閉封存，請勿只靠閒置計時保護電腦。若退出失敗或程式異常終止，請到「磁碟工具程式」檢查 LineBackup 映像是否仍掛載。退出後再複製整個映像或拔除外接磁碟。另存的附件不受映像密碼保護。

### 容量預估與復原

USB 模式可選填 iPhone 已使用空間，檢查整機備份的估計下限。工具讀取備份清單後，會在複製前估算 LINE 檔案、資料庫副本、索引和至少 512 MiB 的緩衝，並顯示可用空間。若選擇加密會同時檢查實體磁碟空間。估算值可能因檔案系統及實際資料而有差異。辨識出 FAT32 或可用空間不足時會停止。工作期間會嘗試防止閒置睡眠，請保持電源與裝置連線。

報告分開顯示檔案驗證、文字可讀性及附件狀態。若標示「訊息解析不完整」，仍可瀏覽已取得的內容，但應保留手機及整機備份，等待相容版本後重新匯入。舊封存若未記錄文字可讀性會另外提示。文字欄位有值也不能保證所有訊息都正確。

### USB 備份

- 用支援傳輸的 USB 線接上一台 iPhone，解鎖並確認信任。選擇「USB 備份」和儲存位置。若曾啟用本機備份加密，請輸入**本機備份密碼**。手機解鎖密碼只在 iPhone 上輸入。
- 按「建立備份與封存」。留意 iPhone 是否要求再次輸入裝置密碼。工具沿用裝置的備份加密設定，沒有清除、還原或關閉加密功能。
- 儲存位置下會新增 `iPhone-日期-隨機碼/<裝置識別碼>/` 及 `LINE-日期-隨機碼/`。前者含整台手機的私密資料，請保留並妥善保護。若整機備份完成後密碼不正確，可在「匯入本機備份」重試，無需再備份手機。
- 偵測不到裝置時，先確認「Apple 裝置」、iTunes 或 Finder 能看見這台 iPhone，結束其他備份作業。也可改用已完成的本機備份。

### 整機備份完成，LINE 匯入失敗時

先保留原始備份。若 `Status.plist` 的 `SnapshotState` 是 `finished`，且有非空的 `Manifest.db` 和 `Manifest.plist`，可直接選「匯入本機備份」，指定 `iPhone-日期-隨機碼` 下面的裝置子資料夾。先前由本工具建立的 USB 備份也適用。若已更新程式，請等目前工作結束再關閉舊服務並重開啟動檔。

目前「USB 備份」每次都會建立獨立的整機備份。重試匯入可省去 USB 傳輸。請勿手動修改備份狀態、混合不同備份的檔案，或同時更新正在匯入的備份。

如果錯誤訊息中顯示「已保留複製完成的暫存」，選「開啟封存」，選取訊息裡的 `LINE-….partial`，按「接續建立索引並驗證」。工具會重新核對暫存清單，從建立索引開始，完成全部驗證才會改名。新版會保留已複製完成的檔案清單，並用作業鎖避免同時建立索引。若建立索引時磁碟已滿，先釋出空間再接續。僅適用於複製完成、清單有效的暫存。USB 傳輸或 LINE 檔案複製中途失敗時需重新執行對應階段。

### 匯入本機備份

**Windows** 在「Apple 裝置」的「一般」或 iTunes 的「摘要」選擇備份到電腦，按「立即備份」。可從「管理備份」找到備份，或在檔案總管網址列貼上下列路徑。詳見 [Apple 的備份位置說明](https://support.apple.com/zh-tw/108809)。

- 「Apple 裝置」或 Microsoft Store 版 iTunes 通常使用 `%USERPROFILE%\Apple\MobileSync\Backup`。
- 傳統版 iTunes 通常使用 `%APPDATA%\Apple Computer\MobileSync\Backup`。

**macOS** 在 Finder 選擇 iPhone → 一般 → 將 iPhone 上的所有資料備份到這部 Mac → 立即備份。可從「管理備份」找到資料夾，或按 ⇧⌘G 前往 `~/Library/Application Support/MobileSync/Backup/`。若 macOS 限制 Terminal 讀取該位置，可先將完整裝置資料夾複製到可存取的位置。

備份完成後，在拾光選擇「匯入本機備份」。請選擇**內含 Manifest.db、Manifest.plist、Status.plist 的裝置子資料夾**，再選來源以外的儲存位置。若使用加密備份，請輸入建立該備份時的密碼。僅支援現代本機備份格式，不直接讀取 iCloud、舊版 Manifest.mbdb 或 .imazingapp。

### 離線瀏覽

從主程式選擇「開啟封存」，選擇任一磁碟上含有 `report.json` 的封存資料夾。原始碼版也可雙擊 Windows 的 [view-line-backup.cmd](view-line-backup.cmd) 或 Mac 的 [view-line-backup.command](view-line-backup.command)。瀏覽時不需手機或原始整機備份。

匯入完成或第一次開啟舊封存時，工具會完整驗證 SHA-256，並在本機儲存驗證摘要和時間。快取不包含對話、媒體或明文路徑。再次開啟時會核對報告內容，以及索引和媒體的檔名、大小、時間與檔案識別資訊。相符時會顯示「已快速開啟封存」和上次完整驗證時間。移動封存、偵測到異動或快取失效時會自動重新驗證。

快速開啟無法發現檔案資訊未變的內容損壞。**重裝 LINE 或刪除原始資料前，請在封存報告按「重新驗證所有檔案」**，並完成下方的核對清單。

- 「對話」可搜尋聊天室、訊息與傳送者，按「全部對話」可跨聊天室查詢。每頁最多 60 則，按「更早」往前翻。
- 「媒體庫」可依類型、路徑、聊天室查看，包含未配對檔案。點照片放大，支援的影音可直接播放，點檔名另存。若格式無法在瀏覽器播放，可下載後用相容的播放器開啟。只開啟信任的附件。
- 請一起保留 `objects/`、`catalog.sqlite` 和 `report.json`，不要重新命名內部檔案。即使原始整機備份加密，**未勾選加密的資料夾封存仍是明文**。磁碟需妥善加密及保管。程式只監聽 127.0.0.1，不載入遠端圖片或將資料傳到外部服務。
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

使用原始碼時，請用 Python 3.13 或 3.14 建立自己的虛擬環境。請在專案根目錄執行下列命令。

### Windows PowerShell

請使用含 Tcl/Tk 的 64 位元 Python。若安裝的是 3.13，請將下方的 `-3.14` 換成 `-3.13`。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\open-line-backup.cmd
```

指令列也支援獨立執行檔。以下範例請換成實際路徑，原始碼版可將 `.\LineBackup.exe` 換成 `.\.venv\Scripts\python.exe app.py`。儲存位置須為已存在的資料夾。

```powershell
.\LineBackup.exe usb --dest "D:\Backup"
.\LineBackup.exe import "$env:USERPROFILE\Apple\MobileSync\Backup\DEVICE" --dest "D:\Backup"
.\LineBackup.exe resume "D:\Backup\LINE-....partial"
.\LineBackup.exe verify "D:\Backup\LINE-..."
.\LineBackup.exe view "D:\Backup\LINE-..."
```

### macOS

```sh
uv venv --python 3.14 .venv
uv pip install -r requirements.txt
.venv/bin/python app.py
```

也可用 `python3 -m venv .venv` 及 `.venv/bin/python -m pip install -r requirements.txt`。macOS 若已安裝 libimobiledevice，USB 模式優先使用 idevicebackup2，否則和 Windows 一樣使用 pymobiledevice3。加密備份以 cryptography 解密。命令列會互動詢問備份密碼，不接受密碼參數。

```sh
.venv/bin/python app.py usb --dest "/Volumes/Backup"
.venv/bin/python app.py import "/path/to/DEVICE" --dest "/Volumes/Backup"
.venv/bin/python app.py resume "/Volumes/Backup/LINE-....partial"
.venv/bin/python app.py verify "/Volumes/Backup/LINE-..."
.venv/bin/python app.py view
.venv/bin/python app.py view "/Volumes/Backup/LINE-..."
.venv/bin/python -m unittest -v
```

測試使用合成資料，包含加密、WAL、縮圖、缺件、讀取權限、HTTP Range 及損壞檢查。若有 ffmpeg，也會產生短片和音訊做配對測試。測試無須接上手機，不能代替實機驗證。

## 開發與發布

### Windows x64

完成 Windows 虛擬環境設定後，在 PowerShell 執行以下命令。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe scripts\build-windows.py
```

建置程式會在 `dist\` 產生 `LineBackup.exe`，檢查 USB、解密和介面資源，再透過獨立執行檔匯入合成的加密備份、查詢訊息與媒體、重新開啟並驗證。通過後輸出 `LineBackup-Windows-x64.zip` 和 `.zip.sha256`。可用 `Get-FileHash .\dist\LineBackup-Windows-x64.zip -Algorithm SHA256` 比對。

### macOS

在 macOS 上安裝 Xcode 命令列工具後，從專案根目錄執行以下指令。

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt
TEST_HDIUTIL=1 .venv/bin/python -m unittest -v
scripts/build-macos.sh
```

`TEST_HDIUTIL=1` 會在暫存目錄建立及掛載測試用加密映像，僅使用合成資料。建置流程會產生圖示、打包、核對臨時簽章，並以獨立 App 匯入合成的加密備份、查詢對話和媒體。輸出在 `dist/`，僅限當前 CPU 架構。不要將自己的備份、封存或 `.venv` 打包分享。

### 自動建置

[GitHub Actions](.github/workflows/macos.yml) 在主分支更新、Pull Request、手動執行或推送 `v*` 標籤時分別測試 Windows x64、Intel Mac 與 Apple Silicon Mac。全部成功後，標籤推送會建立附有 Windows ZIP、兩份 DMG 和 SHA-256 的草稿。請在公開前確認版本、簽章、公證及實機相容性。

請參閱[隱私與問題回報](PRIVACY.md)。

## 開源授權

拾光（LineBackup）採用 [GNU General Public License 第 3 版或任何後續版本](LICENSE)（SPDX `GPL-3.0-or-later`）。你可以依授權條款使用、修改與散布本程式。本程式不提供任何擔保。

發佈執行檔、ZIP 或 DMG 時，請隨附授權全文、保留相關聲明，並依 GPL 條款提供該版本的完整對應原始碼及建置腳本。第三方元件各自適用其原有授權，包括採用 [GPL-3.0-or-later 的 pymobiledevice3](https://pypi.org/project/pymobiledevice3/11.77.0/)。

## 參考專案

- [libimobiledevice](https://github.com/libimobiledevice/libimobiledevice/blob/master/docs/idevicebackup2.1) 的 USB 備份命令與參數。
- [LINE Cheater](https://github.com/zeuikli/line-cheater) 的 iOS LINE 容器路徑、資料表與附件線索。
- [pymobiledevice3](https://github.com/doronz88/pymobiledevice3) 的 MobileBackup2 服務。
- [iphone_backup_decrypt](https://github.com/jsharkey13/iphone_backup_decrypt) 的加密本機備份格式與金鑰處理。
