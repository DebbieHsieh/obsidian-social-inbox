# Obsidian Social Inbox

> Turn social media bookmarks you never revisit into searchable, actionable Obsidian notes. Local-first, **$0/month**, no Docker, no paid AI APIs.

English | [繁體中文](./README.zh-TW.md)

Share any link from **Xiaohongshu (RedNote)**, **Instagram**, **Threads**, **YouTube**, or **any web page** to your private Telegram Bot (with an optional intent tag: `try` / `learn` / `save`, or Chinese `試` / `學` / `存`). Your local Mac automatically extracts captions, downloads full-resolution carousel images into your Obsidian attachment folder, transcribes videos locally on Apple Silicon GPU with `mlx-whisper`, and writes structured Markdown straight into Obsidian.

---

## Why This Exists

Most people don't have a "saving" problem; they have an "using" problem:
- Bookmarks live across 5 different apps and never get revisited.
- Video reels and tutorials aren't text-searchable.
- Image CDN links on Instagram and Threads expire within hours or days.
- You forget *why* you saved a post a week later.

**Obsidian Social Inbox** separates mechanical work from thinking work:
- **n8n + local scripts**: Polling Telegram, platform routing, downloading images, local GPU transcription, writing Markdown to Obsidian (**$0 API cost**).
- **Optional nightly AI task**: Cleaning transcripts, categorizing notes, and surfacing 3 actionable "Try" items each morning (see [`prompts/daily-digest-prompt.md`](./prompts/daily-digest-prompt.md)).

---

## Supported Platforms

| Platform | Extracted Content | Media & Transcription | Auth Required? |
| :--- | :--- | :--- | :--- |
| **Xiaohongshu / RedNote** | Title, author, caption, tags | Downloads video + local `mlx-whisper` transcript | None by default (optional Cookie if rate-limited) |
| **Instagram (Reels & Posts)** | Author, full caption, hashtags | Reels: audio-only via `yt-dlp` + auto-language `mlx-whisper` transcript<br>Photo/Carousel posts: local image download via `gallery-dl` / embed fallback | None for public posts (optional `ig_cookies.txt`) |
| **Threads (`threads.com` / `.net`)** | Root post + **full author self-thread** + quoted post + link preview | Downloads all carousel images locally into Obsidian attachments; transcribes video if present | None for public posts |
| **YouTube** | Title, channel, description, tags | Uses existing subtitles (`zh-Hant`/`zh`/`en`) first; falls back to local `mlx-whisper` | None |
| **Any Web Article (Fallback)** | Clean Markdown via [Jina Reader](https://r.jina.ai) (`r.jina.ai`) | Direct HTML fallback if Jina is unreachable | None |

> Note: Instagram **Stories** expire after 24 hours and require login, so anonymous fetching returns a clear reminder instead of a broken login page.

---

## Architecture

```mermaid
flowchart TD
    A["Mobile App Share<br/>(XHS / IG / Threads / YT / Web)"] --> B["Private Telegram Bot<br/>URL + optional intent (try / learn / save)"]
    B -->|"Polled every 5 min (no public port)"| C["Local n8n (Apple Silicon Mac)"]
    C --> D["Extract URLs & Intent<br/>Pure-regex domain routing"]
    D --> E{"Xiaohongshu?"}
    E -->|"Yes"| F["Parse window.__INITIAL_STATE__<br/>+ transcribe.sh (mlx-whisper)"]
    E -->|"No (IG / Threads / YT / Web)"| G["scripts/fetch_link.py<br/>Download images to Attachments<br/>+ auto-lang mlx-whisper"]
    F --> H["Merge & Format Markdown"]
    G --> H
    H --> I["Obsidian Local REST API<br/>(https://127.0.0.1:27124)"]
    I --> J["Telegram Reply<br/>Confirmation + Title + Image Count"]
```

---

## Key Design Decisions

- **Telegram `getUpdates` polling instead of Webhooks**: Zero exposed ports, no Cloudflare Tunnel, n8n listens on `127.0.0.1` only.
- **No Docker on Apple Silicon**: `mlx-whisper` runs natively on Metal GPU (a 4-minute video transcribes in ~1 to 2 minutes on an 8GB M1 MacBook Pro), and a folder lock serializes transcriptions so 8GB RAM never OOMs.
- **Permanent local images**: Instagram and Threads CDN links expire quickly. `fetch_link.py` downloads all carousel images directly into your Obsidian attachment folder and embeds them via clean wiki-links (`![[filename.jpg]]`).
- **Command-injection safe**: Only strictly regex-validated `platform`, `itemId`, and `url` are passed to shell commands; free-text Telegram notes never touch the shell.
- **Battle-tested n8n 2.x fixes baked in**:
  - Uses pure regex instead of `new URL()` (which is unavailable in n8n 2.x's sandboxed JS Task Runner).
  - Sets `executeOnce: false` on every `Execute Command` node (n8n defaults `executeOnce` to `true`, which silently drops items 2+ when multiple links arrive in the same 5-minute batch).

---

## Quick Start (macOS / Apple Silicon)

### 1. Prerequisites

```bash
# Homebrew tools
brew install node@22 ffmpeg yt-dlp gallery-dl pipx

# Local Apple Silicon Whisper (Python 3.12 recommended)
brew install python@3.12
pipx install --python /opt/homebrew/bin/python3.12 mlx-whisper

# n8n + pm2 (keep running in background)
npm install -g n8n pm2
```

### 2. Clone & Configure

```bash
git clone https://github.com/DebbieHsieh/obsidian-social-inbox.git ~/obsidian-social-inbox
cd ~/obsidian-social-inbox
cp .env.example .env
```

Edit `.env` and set `OBSIDIAN_ATTACH_DIR` to your Obsidian vault's attachment folder:

```bash
OBSIDIAN_ATTACH_DIR="$HOME/Documents/ObsidianVault/Attachments"
```

### 3. Enable Obsidian Local REST API

1. Install the **Local REST API** community plugin in Obsidian.
2. Enable HTTPS (default port `27124`) and copy the generated API key.

### 4. Start n8n Locally (with `Execute Command` enabled)

```bash
N8N_LISTEN_ADDRESS=127.0.0.1 \
NODES_EXCLUDE="[]" \
TZ="Asia/Taipei" \
GENERIC_TIMEZONE="Asia/Taipei" \
pm2 start n8n --name n8n

pm2 save
pm2 startup
```

### 5. Import & Configure the n8n Workflow

1. Open `http://localhost:5678` and import [`workflows/obsidian-social-inbox.json`](./workflows/obsidian-social-inbox.json).
2. Update the 3 personal settings inside the workflow:
   - **`HTTP Request` node**: Replace `<YOUR_TELEGRAM_BOT_TOKEN>` with your BotFather token.
   - **`整理訊息` node**: Set `MY_CHAT_ID` to your numeric Telegram user ID (get it from `@userinfobot`).
   - **`拆成每個連結` node**: Set `timeZone` to your IANA timezone (e.g. `Asia/Taipei`, `Australia/Brisbane`, `America/New_York`).
3. Create & attach the 2 required n8n Credentials:
   - **Telegram Bot API**: Your BotFather token (for `Send a text message`).
   - **Obsidian Local REST API** (Header Auth): Header Name `Authorization`, Value `Bearer <YOUR_OBSIDIAN_API_KEY>` (for `寫入 Obsidian`).
   - *(Optional)* **Xiaohongshu Cookie** (Header Auth): Not required by default (guest access works out of the box). Only enable Generic Credential Type → Header Auth (`Cookie`) on `打開小紅書頁面` if RedNote starts returning parse errors.
4. Toggle **Active / Publish** on the workflow!

---

## Daily Usage

1. Share any link from your phone to your Telegram Bot.
2. Within 30 seconds, optionally reply with an intent tag and note (case-insensitive; Chinese `試` / `學` / `存` are also supported):
   - `try`: Something you want to build or test.
   - `learn`: Concepts or tutorials to study.
   - `save`: Reference for later (default if omitted).
   - Example: `try test this workflow next weekend`
3. Within 5 minutes, the bot replies with `✅ Saved to Inbox (Threads | try)` and the note is saved to `Social Inbox/` in Obsidian.
4. *(Optional)* Run [`prompts/daily-digest-prompt.md`](./prompts/daily-digest-prompt.md) nightly with Claude / Codex to organize notes and generate your Top 3 daily actions.

---

## Troubleshooting

- **Instagram requires login / rate limits**: Export Netscape-format cookies from a secondary IG account to `ig_cookies.txt` and point `IG_COOKIES_FILE` to it in `.env`.
- **Xiaohongshu parse error**: Refresh your cookie from `rednote.com` and update the Xiaohongshu Cookie credential in n8n.
- **Slow transcription on 8GB RAM**: Set `WHISPER_MODEL="mlx-community/whisper-small-mlx"` in `.env`.
- **Upgrading `yt-dlp`**: Social platforms change frequently; run `brew upgrade yt-dlp gallery-dl` if Instagram or YouTube extraction breaks.

---

## Repository Structure

```text
obsidian-social-inbox/
├── README.md
├── README.zh-TW.md
├── LICENSE
├── .env.example
├── scripts/
│   ├── fetch_link.py                 # Cross-platform fetcher (IG / Threads / YT / Web)
│   └── transcribe.sh                 # Local ffmpeg + mlx-whisper wrapper with RAM lock
├── workflows/
│   └── obsidian-social-inbox.json    # Ready-to-import n8n workflow template
└── prompts/
    └── daily-digest-prompt.md        # Optional nightly AI curation prompt template
```

---

## License

[MIT](./LICENSE)
