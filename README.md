# TeleFlix

A production-minded Python 3.12+ personal media center and streaming server built with **Telethon**, **FastAPI**, **Uvicorn**, **FFmpeg**, and **Pydantic** that lets you browse and stream videos from your private Telegram channels, groups, Saved Messages, and DMs via **HTTP Range requests** and **on-demand HLS**—without downloading entire files to disk.

## Key Features

- **Telethon MTProto Integration**:
  - Supports private channels, private groups/supergroups, personal DMs, Saved Messages, and videos received from other users.
  - Interactive Web UI authentication (API ID, API Hash, Phone Number, OTP, and Two-Step Verification password).
  - Persistent SQLite Telegram session (`data/sessions/`) with restrictive `0700`/`0600` permissions so server restarts do not re-prompt for OTP.
- **Intelligent Media Library**:
  - Inspects both native Telegram video messages and video files sent as Telegram documents (including `application/octet-stream` files with extensions like `.mp4`, `.mkv`, `.mov`, `.webm`, `.avi`, `.ts`, etc.).
  - Cursor-based pagination (`offset_id` / `next_offset_id`) so large channels load quickly without downloading media files.
  - Lazy, LRU-cached thumbnail retrieval.
- **HTTP Range Streaming Engine (`iter_download`)**:
  - Full `GET` and `HEAD` support with `200 OK`, `206 Partial Content`, and `416 Range Not Satisfiable`.
  - Aligns MTProto `upload.getFile` offsets to chunk boundaries (`4096` / `request_size`), adapts chunk sizes for tiny seek probes vs. sequential playback, converts `memoryview` chunks cleanly, and recovers automatically from mid-stream `FileReferenceExpiredError`.
  - Compatible with the built-in HTML5 `<video>` player as well as external players (**VLC**, **MX Player**) via `/stream/{chat_id}/{message_id}/{filename}` and downloadable `.m3u` links.

## Quick Start

### Option A: One-Click Install (macOS)

Run this single command in Terminal to clone, install Python/FFmpeg dependencies, build `TeleFlix.app`, and add it to `/Applications`:

```bash
curl -fsSL https://raw.githubusercontent.com/runnerjack007/TeleFlix/main/install.sh | bash
```

Or if you downloaded/cloned the repo, simply double-click **`Install TeleFlix.command`** in Finder.

### Option B: Manual Setup

1. **Create a virtual environment & install dependencies** (Python 3.12+):
   ```bash
   python3.13 -m venv .venv
   source .venv/bin/activate
   pip install -e ".[dev]"
   ```

2. **Optional environment configuration**:
   ```bash
   cp .env.example .env
   ```
   You can configure `TG_API_ID`, `TG_API_HASH`, and `TMDB_API_KEY` in `.env`, or enter them directly in the UI.

3. **Run the server (or launch `TeleFlix.app`)**:
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```

4. **Open TeleFlix**:
   Launch **`TeleFlix.app`** from Applications (or visit `http://localhost:8000`), sign in with your Telegram account, select your channels/chats, and stream!

## Running Tests

```bash
pytest
```
