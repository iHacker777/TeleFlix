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

1. **Operating System:** macOS 13+ (Apple Silicon or Intel) **or** Windows 10 / 11 (with PowerShell & `winget`).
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

## Installation (Windows 10 / 11)

### Option 1: One-Line PowerShell Install (Recommended)

Open **PowerShell** (Start → type `PowerShell`) and run:

```powershell
irm https://raw.githubusercontent.com/runnerjack007/TeleFlix/main/install.ps1 | iex
```

**What this does automatically:**
1. Installs **Git**, **Python 3.13**, and **FFmpeg** via `winget` (if missing).
2. Clones `TeleFlix` into `%USERPROFILE%\TeleFlix`.
3. Creates `.venv`, installs all Python dependencies, and initializes `.env`.
4. Starts TeleFlix and opens `http://localhost:8000` in your browser.

> **Next time you want to launch TeleFlix on Windows:** Simply double-click **`Start TeleFlix.bat`** inside `%USERPROFILE%\TeleFlix` (you can also right-click it → *Create shortcut* on your Desktop).

---

### Option 2: Manual Setup on Windows

```powershell
# 1. Install Git, Python 3.13, and FFmpeg (restart PowerShell afterward if newly installed)
winget install Git.Git Python.Python.3.13 Gyan.FFmpeg

# 2. Clone the repository
git clone https://github.com/runnerjack007/TeleFlix.git $HOME\TeleFlix
cd $HOME\TeleFlix

# 3. Create virtual environment and install TeleFlix
python -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -e .

# 4. Create environment config
copy .env.example .env

# 5. Start TeleFlix
.venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000
```
Then open `http://localhost:8000` in your browser (or double-click **`Start TeleFlix.bat`**).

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

1. Keep **`TeleFlix.app`** (Mac) or **`Start TeleFlix.bat`** / `uvicorn` (Windows) running.
2. Find your computer's local IP address:
   - **Mac (`TeleFlix.app`):** Press **`Cmd + L`** (*View → Show Mobile LAN URL*).
   - **Windows:** Run `ipconfig` in PowerShell/CMD and look for **IPv4 Address** (e.g., `192.168.1.6`).
3. Open `http://<YOUR-PC-IP>:8000` in Safari (iPhone) or Chrome (Android) on the same Wi-Fi network:
   - Play directly in the mobile browser, or tap **Open in VLC** / **Open in Player / MX**.

---

## Updating TeleFlix

Your Telegram session, watch progress, and `.env` are kept inside `data/` and `.env` (both git-ignored), so updating preserves everything:

- **macOS:**
  ```bash
  cd ~/TeleFlix && git pull && ./install.sh
  ```
- **Windows (PowerShell):**
  ```powershell
  cd $HOME\TeleFlix; git pull; .\install.ps1
  ```

---

## Troubleshooting

- **"Xcode Command Line Tools" popup appears on a new Mac:**
  Click **Install**, wait for it to finish, then re-run the install command.
- **macOS says `"TeleFlix.app" cannot be opened` / developer cannot be verified:**
  Right-click `/Applications/TeleFlix.app` → **Open** → **Open** (only needed once).
- **Windows PowerShell says running scripts is disabled (`ExecutionPolicy`):**
  Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` in PowerShell, or double-click **`Start TeleFlix.bat`**.
- **Phone cannot reach `http://<YOUR-PC-IP>:8000`:**
  Make sure both devices are on the same Wi-Fi and allow Python/`uvicorn` through **macOS Firewall** (*System Settings → Network → Firewall*) or **Windows Defender Firewall** (Private network).
- **Logs (macOS):**
  Server logs are saved at `~/TeleFlix/data/server.log`.

---

## Running Tests

```bash
cd ~/TeleFlix
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -v
```
