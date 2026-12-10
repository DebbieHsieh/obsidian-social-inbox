# Obsidian Social Inbox（多平台社群收藏進 Obsidian 自動化引擎）

> 把散落在各社群 App 裡「收藏了卻永遠沒回頭看」的連結，自動轉成可搜尋、含原圖與逐字稿的 Obsidian 筆記。**全程本機運算、每月固定成本 US\$0、免 Docker、不接付費 AI API**。

[English](./README.md) | 繁體中文

在手機上看到任何想留的 **小紅書**、**Instagram**、**Threads**、**YouTube** 或 **一般網頁文章**，只要分享給自己的私人 Telegram Bot（可選配補一個字標記意圖：`試`／`學`／`存`），本機 Mac 就會自動抓取完整文案、把輪播原圖下載進 Obsidian 附件資料夾、用 Apple Silicon GPU 跑 `mlx-whisper` 本機轉逐字稿，再寫入 Obsidian 收件匣。

---

## 為什麼做這套系統

多數人的問題不是「存不下來」，而是「存了之後用不到」：
- 收藏散落於小紅書、IG、Threads、YouTube，要找時完全想不起存在哪個 App。
- 短影音沒有文字，無法全文搜尋。
- Instagram 與 Threads 的圖片網址有簽章時效，只存外部連結過幾天就變破圖。
- 收藏當下沒記「為什麼想存」，一週後完全忘記要幹嘛。

**分工原則**：
- **n8n＋本機腳本**：負責所有機械性工作（輪詢 Telegram、網域分流、下載原圖、本機轉逐字稿、寫入 Obsidian），**API 費用 US\$0**。
- **選配的每日 AI 排程整理**：一天跑一次，負責需要判斷的工作（校正逐字稿、分類歸檔、寫重點與「我可以怎麼用」、挑出今日最值得動手的 3 件事），範本見 [`prompts/daily-digest-prompt.md`](./prompts/daily-digest-prompt.md)。

---

## 支援平台一覽

| 平台 | 擷取內容 | 圖片與影片逐字稿處理 | 是否需要登入 |
| :--- | :--- | :--- | :--- |
| **小紅書（RedNote）** | 標題、作者、文案、標籤 | 下載影片並用本機 `mlx-whisper` 轉逐字稿 | 預設免登入（遇風控才選配小號 Cookie） |
| **Instagram（Reels 與圖文）** | 作者、完整文案、Hashtag | Reels：用 `yt-dlp` 僅抓音軌＋自動語言偵測 `mlx-whisper` 轉錄<br>圖文／輪播：自動透過 `gallery-dl` 或嵌入頁下載原圖存附件 | 公開貼文免登入（可選配 `ig_cookies.txt`） |
| **Threads（`threads.com`／`.net`）** | 主貼文＋**作者完整串文（Self-thread）**＋引用貼文＋附帶連結 | 自動展開 `/share/` 短網址、下載全部輪播原圖至 Obsidian 附件，有影片一樣本機轉逐字稿 | 公開貼文免登入 |
| **YouTube** | 標題、頻道主、簡介、標籤 | 優先抓取現成字幕（`zh-Hant`／`zh`／`en`），無字幕自動改跑本機 `mlx-whisper` | 免登入 |
| **其他一般網頁（Fallback）** | 透過 [Jina Reader](https://r.jina.ai)（`r.jina.ai`）轉乾淨 Markdown | 若 Jina 逾時自動退回直連擷取 | 免登入 |

> 備註：Instagram **限時動態（Stories）** 需登入且 24 小時過期，匿名抓取時會回報明確提示，不會存入登入牆雜訊。

---

## 系統架構

```mermaid
flowchart TD
    A["手機 App 分享連結<br/>（小紅書／IG／Threads／YT／網頁）"] --> B["私人 Telegram Bot<br/>連結＋可選配 試／學／存 與備註"]
    B -->|"每 5 分鐘輪詢（免對外開 Port）"| C["本機 n8n（Apple Silicon Mac）"]
    C --> D["拆成每個連結與意圖標籤<br/>純正規表達式網域分流"]
    D --> E{"是小紅書嗎？"}
    E -->|"是"| F["解析 window.__INITIAL_STATE__<br/>＋ transcribe.sh（mlx-whisper）"]
    E -->|"否（IG／Threads／YT／網頁）"| G["scripts/fetch_link.py<br/>原圖下載進附件資料夾<br/>＋ 自動語言偵測 mlx-whisper"]
    F --> H["匯流整理成統一 Markdown"]
    G --> H
    H --> I["Obsidian Local REST API<br/>（https://127.0.0.1:27124）"]
    I --> J["Telegram 回覆結果<br/>（標示平台、意圖與圖片張數）"]
```

---

## 關鍵設計與踩坑保護

- **Telegram 輪詢取代 Webhook**：不用開對外 Port，也不用裝 Cloudflare Tunnel，n8n 僅監聽 `127.0.0.1`。
- **不用 Docker（Apple Silicon 原生加速）**：`mlx-whisper` 直接跑 Metal GPU（8GB M1 MacBook Pro 轉 4 分鐘影片僅需約 1 至 2 分鐘），腳本內建資料夾鎖確保一次只轉一支，避免 8GB 記憶體爆掉。
- **原圖落地不破圖**：`fetch_link.py` 直接把 IG／Threads 輪播原圖存進你的 Obsidian 附件資料夾，並以短檔名 `![[檔名]]` 嵌入筆記，桌機與手機同步皆可永久離線開啟。
- **指令注入防護**：傳給 Shell 的參數僅限嚴格白名單驗證後的 `platform`、`itemId` 與 `url`，Telegram 自由輸入備註絕不帶入指令。
- **已內建兩項 n8n 2.x 實戰避坑修復**：
  - 使用純正規表達式解析網址主機（避開 n8n 2.x JS Task Runner 沙盒沒有全域 `URL` 建構子導致全誤判成 `web` 的地雷）。
  - 所有 `Execute Command` 節點皆已設為 `executeOnce: false`（n8n 預設為 `true`，會讓同一輪收到多條連結時只執行第一筆、後面全被吞掉）。

---

## 快速安裝步驟（macOS Apple Silicon）

### 1. 安裝本機相依工具

```bash
# 安裝基礎工具與抓取器
brew install node@22 ffmpeg yt-dlp gallery-dl pipx

# 安裝 Apple Silicon 本機語音轉錄（建議指定 Python 3.12）
brew install python@3.12
pipx install --python /opt/homebrew/bin/python3.12 mlx-whisper

# 全域安裝 n8n 與 pm2（背景常駐）
npm install -g n8n pm2
```

### 2. 下載專案並設定 `.env`

```bash
git clone https://github.com/DebbieHsieh/obsidian-social-inbox.git ~/obsidian-social-inbox
cd ~/obsidian-social-inbox
cp .env.example .env
```

編輯 `.env`，將 `OBSIDIAN_ATTACH_DIR` 改成你的 Obsidian 附件資料夾實際路徑：

```bash
OBSIDIAN_ATTACH_DIR="$HOME/Documents/ObsidianVault/Attachments"
```

### 3. 開啟 Obsidian Local REST API 外掛

1. 在 Obsidian 社群外掛安裝 **Local REST API**。
2. 啟用 HTTPS（預設連接埠 `27124`）並複製 API Key。

### 4. 用 `pm2` 啟動本機 n8n（記得開啟 `Execute Command` 節點）

```bash
N8N_LISTEN_ADDRESS=127.0.0.1 \
NODES_EXCLUDE="[]" \
TZ="Asia/Taipei" \
GENERIC_TIMEZONE="Asia/Taipei" \
pm2 start n8n --name n8n

pm2 save
pm2 startup
```

### 5. 匯入並設定 n8n 工作流

1. 瀏覽器打開 `http://localhost:5678`，匯入 [`workflows/obsidian-social-inbox.json`](./workflows/obsidian-social-inbox.json)。
2. 修改工作流內 3 個個人設定：
   - **`HTTP Request` 節點**：把網址中的 `<YOUR_TELEGRAM_BOT_TOKEN>` 換成你的 BotFather Token。
   - **`整理訊息` 節點**：把 `MY_CHAT_ID` 改成你自己的數字型 Telegram Chat ID（可向 `@userinfobot` 查詢，防止陌生人觸發）。
   - **`拆成每個連結` 節點**：把 `timeZone` 改成你的時區（例如 `"Asia/Taipei"` 或 `"Australia/Brisbane"`）。
3. 在 n8n Credentials 建立並綁定 2 組必要憑證：
   - **Telegram Bot API**：填入 Bot Token（綁定到 `Send a text message`）。
   - **Obsidian Local REST API**（Header Auth）：Name 填 `Authorization`，Value 填 `Bearer <你的_Obsidian_API_Key>`（綁定到 `寫入 Obsidian`）。
   - （選配）**小紅書 Cookie**：預設免登入即可運作；只有日後若遇到小紅書風控回傳解析失敗時，再到 `打開小紅書頁面` 開啟 Header Auth（Name：`Cookie`）補上小號 Cookie 即可。
4. 開啟右上角 **Active / Publish** 即完成上線！

---

## 日常使用方式

1. 手機滑到任何想收藏的內容，點「分享」傳給你的 Telegram Bot。
2. 30 秒內可選擇性補一則訊息標記意圖（沒標預設為 `save`；同時支援英文 `try`／`learn`／`save` 與中文 `試`／`學`／`存`）：
   - `試`：想動手實作或測試的工具／方法。
   - `學`：想吸收的觀念或教學。
   - `存`：先備用，需要時查得到就好。
   - 範例：`試 週末拿來套用在自己的工作流`
3. 5 分鐘內會收到 Telegram 回覆 `✅ Saved to Inbox`（含平台、意圖與圖片張數），檔案自動存進 Obsidian 的 `Social Inbox/`。
4. （選配）搭配 [`prompts/daily-digest-prompt.md`](./prompts/daily-digest-prompt.md) 設定每日 AI 排程，每天自動整理分類並產出「今日建議嘗試的 3 件事」。

---

## 常見狀況與維護

- **Instagram 偶爾出現登入限制**：從瀏覽器匯出 IG 小號的 Netscape 格式 Cookie 存成 `ig_cookies.txt`，在 `.env` 指定 `IG_COOKIES_FILE` 路徑即可自動套用。
- **小紅書回覆「解析失敗」**：到 `rednote.com` 重新複製小號 Cookie，更新 n8n 的「小紅書 Cookie」憑證。
- **8GB Mac 轉錄速度較慢**：在 `.env` 將 `WHISPER_MODEL` 改成 `mlx-community/whisper-small-mlx`。
- **平台改版更新抓取器**：定期執行 `brew upgrade yt-dlp gallery-dl` 即可跟上最新解析規則。

---

## 授權條款

本專案採用 [MIT License](./LICENSE) 開源授權，歡迎自由改作與分享。
