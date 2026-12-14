# TeleFlix

A Netflix-style personal media center and streaming server built with **Python 3.12+**, **Telethon**, **FastAPI**, **Uvicorn**, **FFmpeg**, and **Pydantic**. Stream movies and videos directly from your private Telegram channels, private groups, personal chats, and Saved Messages—without downloading full files to your Mac.

---

## Key Features

- **Native macOS Desktop App (`TeleFlix.app`):**
  - Double-click to automatically start the local server (`http://localhost:8000`) and open TeleFlix in a native dark macOS window with full-screen support.
  - Closing the window (`Cmd + Q` or `✕`) automatically stops the background server.
- **One-Time Setup & Source Management:**
  - After signing in with Telegram (API ID, API Hash, Phone, OTP, and 2FA password), pick the channels/chats you want in your library.
  - Switch, add, or remove source channels anytime under **⚙ Channels**—the local SQLite catalog (`data/hub.db`) updates automatically.
- **Built-In Player with Multi-Audio, Subtitles & Resume:**
  - Plays `.mp4` / `.mov` directly and automatically uses **on-demand FFmpeg HLS** (hardware-accelerated on Apple Silicon) for `.mkv` files with surround audio (`EAC3`, `DD+5.1`, `DTS`, `AC3`).
  - Switch **Audio languages** and **Text Subtitles (CC)** right inside the player—your selected tracks and playback timestamp (**Continue Watching / Resume**) are remembered per movie.
- **Rich Posters & Previews:**
  - Supports **TMDB** posters, backdrops, ratings, descriptions, and genre rows (optional API key), **adjacent Telegram poster photos**, Telegram thumbnails, and **FFmpeg frame extraction**.
- **Mobile & External Player Ready:**
  - Stream on your **iPhone or Android** over Wi-Fi (`http://<your-mac-ip>:8000`), or launch directly in **VLC** (Mac, iOS, Android) and **MX Player** (Android).

---

## Before You Install

1. **macOS:** Apple Silicon or Intel Mac (macOS 13+).
2. **Telegram API Credentials:** Free from **[my.telegram.org/apps](https://my.telegram.org/apps)** (*API ID* and *API Hash*).
3. *(Optional)* **TMDB API Key:** Free from **[themoviedb.org/settings/api](https://www.themoviedb.org/settings/api)** for official movie posters, backdrops, ratings, and genre rows.
4. *(Optional)* **[VLC Media Player](https://www.videolan.org/vlc/):** Only needed if you want to use the **Open in VLC** button (for Blu-ray PGS image subtitles or direct playback).

---

## Installation (macOS)

### Option 1: One-Command Install (Recommended)

Open **Terminal** (`Cmd + Space` → `Terminal`) and run:

```bash
curl -fsSL https://raw.githubusercontent.com/runnerjack007/TeleFlix/main/install.sh | bash
```

**What this does automatically:**
1. Clones `TeleFlix` into `~/TeleFlix`.
2. Checks Xcode Command Line Tools (`swiftc`) and Homebrew.
3. Installs **Python 3.13** and **FFmpeg** (if missing).
4. Creates `.venv`, installs all Python dependencies, and initializes `.env`.
5. Builds **`TeleFlix.app`**, installs it to `/Applications/TeleFlix.app`, and launches it.

> **Prefer opening in Chrome/Safari instead of the Mac app window?**
> ```bash
> curl -fsSL https://raw.githubusercontent.com/runnerjack007/TeleFlix/main/install.sh | bash -s -- --web
> ```

---

### Option 2: From a Cloned / Downloaded Repo

```bash
git clone https://github.com/runnerjack007/TeleFlix.git ~/TeleFlix
cd ~/TeleFlix
./install.sh
```
Or simply **double-click `Install TeleFlix.command`** in Finder.

---

### Option 3: Manual Step-by-Step Setup

```bash
git clone https://github.com/runnerjack007/TeleFlix.git ~/TeleFlix
cd ~/TeleFlix

# 1. Install Python 3.13 and FFmpeg (if not already installed)
brew install python@3.13 ffmpeg

# 2. Create virtual environment and install TeleFlix
/opt/homebrew/bin/python3.13 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e .

# 3. Create environment config
cp .env.example .env

# 4. Build & install TeleFlix.app (or run uvicorn directly)
chmod +x macos/build_app.sh
./macos/build_app.sh
cp -R TeleFlix.app /Applications/TeleFlix.app
open /Applications/TeleFlix.app
```

To run the web server manually without the Mac app:
```bash
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Then open `http://localhost:8000`.

---

## First-Time Setup Guide

1. **Sign in to Telegram:**
   - Enter your **API ID**, **API Hash**, and **Phone Number** (international format, e.g. `+15551234567`).
   - Enter the Telegram verification **OTP code** (and your **Two-Step Verification password** if enabled).
   - Your session is saved locally in `data/sessions/` (`0600` permissions), so you won't be asked for OTP again on restart.
2. **Choose Your Sources:**
   - Select the private Telegram channels, groups, personal chats, or Saved Messages containing your movies, then click **Build My TeleFlix**.
3. **Add Posters (Optional):**
   - Click **⚙ Channels** in the top bar, paste your **TMDB API Key** (v3 key or v4 Read Access Token), and click **Apply Key** (or set `TMDB_API_KEY=` in `.env`).

---

## Using TeleFlix on Your iPhone / Android (Same Wi-Fi)

1. Keep **`TeleFlix.app`** (or `uvicorn`) running on your Mac.
2. Inside **`TeleFlix.app`**, press **`Cmd + L`** (*View → Show Mobile LAN URL*) to copy your Mac's local IP address (e.g., `http://192.168.1.6:8000`).
3. Open that URL in Safari (iPhone) or Chrome (Android) on the same Wi-Fi network:
   - Play directly in the mobile browser, or tap **Open in VLC** / **Open in Player / MX**.

---

## Updating TeleFlix

Your Telegram session, watch progress, and `.env` are kept inside `data/` and `.env` (both git-ignored), so updating preserves everything:

```bash
cd ~/TeleFlix
git pull
./install.sh
```

---

## Troubleshooting

- **"Xcode Command Line Tools" popup appears on a new Mac:**
  Click **Install**, wait for it to finish, then re-run the install command.
- **macOS says `"TeleFlix.app" cannot be opened` / developer cannot be verified:**
  Right-click `/Applications/TeleFlix.app` → **Open** → **Open** (only needed once).
- **Phone cannot reach `http://<MAC-IP>:8000`:**
  Make sure both devices are on the same Wi-Fi and check **System Settings → Network → Firewall** on your Mac to allow incoming connections for Python/`uvicorn`.
- **Logs:**
  Server logs are saved at `~/TeleFlix/data/server.log`.

---

## Running Tests

```bash
cd ~/TeleFlix
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -v
```
