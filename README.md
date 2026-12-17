# 🎬 TeleFlix

> **Your private Telegram channels, transformed into a fast Netflix-style streaming theater.**  
> Built with **Python 3.12+**, **Telethon**, **FastAPI**, **Uvicorn**, **FFmpeg**, and **Pydantic** — stream movies and videos from private channels, groups, personal chats, and Saved Messages **without downloading full files**.

---

## ✨ Key Features

- 🍎 **Native macOS Desktop App (`TeleFlix.app`):**
  - Double-click to automatically start the local server (`http://127.0.0.1:8000`) and launch TeleFlix in a sleek dark macOS window with full-screen support.
  - Quitting the app (`Cmd + Q` or `✕`) automatically stops the background server.
- ⚡ **Fast MTProto Streaming Engine:**
  - HTTP `Range` (`206 Partial Content`) streaming via Telethon `iter_download` with 4 KiB-aligned offsets and automatic `file_reference` refresh.
  - **In-memory header/tail LRU cache** + **async read-ahead buffer** + fast native decryption (optional **`cryptg`**, or Python's built-in OpenSSL automatically on Windows) for instant startup and snappy seeking in both browser and VLC.
- 🎧 **Built-In Player with Multi-Audio, Subtitles & Resume:**
  - Direct playback for `.mp4` / `.mov`, and **on-demand FFmpeg HLS** for `.mkv` files with surround audio (`EAC3`, `DD+5.1`, `DTS`, `AC3`).
  - Hardware-accelerated encoding auto-detection (**Apple VideoToolbox** on macOS; **NVIDIA NVENC / Intel QSV / AMD AMF** on Windows with fast `libx264` fallback).
  - Switch **Audio languages** and **Text Subtitles (CC)** live inside the player — selected tracks and watch position (**Continue Watching / Resume**) are saved per movie.
- 🖼️ **Rich Posters & Previews:**
  - Automatically pulls **TMDB** posters, backdrops, ratings, descriptions, and genre rows (optional API key), **adjacent Telegram poster photos**, Telegram thumbnails, or **FFmpeg frame extraction**.
- 📱 **Watch on Your Phone, at Home or Anywhere:**
  - Click **Mobile** in the top bar and scan the QR code with your phone's camera: TeleFlix opens on any iPhone or Android phone on your Wi-Fi, with no app to install. If Windows Firewall is in the way, TeleFlix says so and fixes it for you.
  - Away from home, the **Anywhere** tab installs and sets up **Tailscale** (free) for you, step by step.
  - Add TeleFlix to your **iPhone or Android Home Screen** so it opens like an app.
  - One-click **Open in VLC** (macOS, Windows, iOS, Android), **MX Player** (Android), **Copy Link**, or a **playlist file** (`.m3u`) download.
- ⚙️ **One-Time Setup & Live Channel Switching:**
  - Sign in once with Telegram (API ID, API Hash, Phone, OTP, and optional 2FA) — sessions stay persisted securely in `data/sessions/`.
  - Add, switch, or remove source channels anytime under **⚙ Channels**, and your local SQLite library (`data/hub.db`) updates automatically.

---

## 📋 Before You Install

1. 💻 **OS:** macOS 13+ (Apple Silicon or Intel) **or** 64-bit Windows 10 / 11 (setup installs everything else TeleFlix needs).
2. 🔑 **Telegram API Credentials:** Free from **[my.telegram.org/apps](https://my.telegram.org/apps)** (*API ID* and *API Hash*). TeleFlix shows you how to get them the first time it opens.
3. 🎞️ *(Optional)* **TMDB API Key:** Free from **[themoviedb.org/settings/api](https://www.themoviedb.org/settings/api)** for movie posters, backdrops, ratings, and genre rows.
4. 🟠 *(Optional)* **[VLC Media Player](https://www.videolan.org/vlc/):** Only needed for the **Open in VLC** button (for Blu-ray PGS image subtitles or external playback).

---

## 🍎 Installation (macOS)

### Option 1: One-Command Install (Recommended)

Open **Terminal** (`Cmd + Space` → `Terminal`) and run:

```bash
curl -fsSL https://raw.githubusercontent.com/iHacker777/TeleFlix/main/install.sh | bash
```

**What this does automatically:**
1. Clones `TeleFlix` into `~/TeleFlix`.
2. Checks Xcode Command Line Tools (`swiftc`) and Homebrew.
3. Installs **Python 3.13** and **FFmpeg** (if missing).
4. Creates `.venv`, installs dependencies (plus best-effort `cryptg`), and creates `.env`.
5. Builds **`TeleFlix.app`**, installs it into `/Applications/TeleFlix.app`, and launches it.

> 🌐 **Prefer opening in Chrome/Safari instead of the Mac app window?**
> ```bash
> curl -fsSL https://raw.githubusercontent.com/iHacker777/TeleFlix/main/install.sh | bash -s -- --web
> ```

### Option 2: From a Cloned / Downloaded Repo

```bash
git clone https://github.com/iHacker777/TeleFlix.git ~/TeleFlix
cd ~/TeleFlix
./install.sh
```
Or simply **double-click `Install TeleFlix.command`** in Finder.

### Option 3: Manual Step-by-Step Setup

```bash
git clone https://github.com/iHacker777/TeleFlix.git ~/TeleFlix
cd ~/TeleFlix

# 1. Install Python 3.13 and FFmpeg (if not already installed)
brew install python@3.13 ffmpeg

# 2. Create virtual environment and install TeleFlix
/opt/homebrew/bin/python3.13 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e ".[fast]"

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
Then open `http://127.0.0.1:8000`.

---

## 🪟 Installation (Windows 10 / 11)

### Install in 3 Steps (Recommended)

You don't need admin rights, and you don't need to install anything else first.

1. **Open PowerShell:** press the **Windows key**, type **powershell**, and press **Enter**.
2. **Copy this line.** On GitHub, click the copy button at the right end of the box:

   ```powershell
   powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/iHacker777/TeleFlix/main/install.ps1 | iex"
   ```

3. **Paste it into PowerShell and press Enter.** To paste, right-click inside the PowerShell window or press **Ctrl + V**.

Setup shows its progress in six steps and takes a few minutes. When it says **TeleFlix is installed!**, TeleFlix opens and walks you through connecting your Telegram account (see the [First-Time Setup Guide](#-first-time-setup-guide)).

**What setup does:**
- Installs **Python 3.13** for your account only, from python.org, after checking that the Python Software Foundation signed it. It skips this if your PC already has 64-bit Python 3.12, 3.13 or 3.14.
- Downloads TeleFlix into **`%USERPROFILE%\TeleFlix`** (for example `C:\Users\YourName\TeleFlix`).
- Adds **FFmpeg** (for MKV videos and previews) to TeleFlix's own folder, unless FFmpeg is already installed.
- Adds **TeleFlix** to the Start menu, the desktop and **Settings > Apps**, where you can uninstall it.
- It never asks for admin rights and doesn't need Git or `winget`. If something goes wrong, it says what happened and what to do, and keeps a log at `%TEMP%\TeleFlix-install.log`.

> ⚠️ **Don't use Code → Download ZIP on Windows.** Windows marks the files in a downloaded ZIP, and Smart App Control then blocks `Start TeleFlix.bat`. The command above doesn't have this problem.
>
> 🔎 **Want to check what the command runs?** It downloads and runs [`install.ps1`](install.ps1) from this repository, so you can read it first.

### Opening TeleFlix

- Click **TeleFlix** in the Start menu or on your desktop.
- TeleFlix opens in its own window. A **TeleFlix server** window also appears in the taskbar: it keeps TeleFlix running, so leave it open while you watch. Close it to stop TeleFlix.
- **The first time, Windows Security may ask about Python** ("Windows Firewall has blocked some features of this app"). Click **Allow access** or **Cancel**: TeleFlix works on this PC either way, and its **Mobile** button lets your phone in later (see [Watch on Your Phone](#-watch-on-your-phone)).

There's no `.exe` to download: TeleFlix runs on Python's own launchers, which the Python Software Foundation signs, so Windows **Smart App Control** allows it.

### Uninstalling

Open **Settings > Apps > Installed apps** (on Windows 10: **Apps & features**), find **TeleFlix** and choose **Uninstall**. This removes TeleFlix with its library, watch history and Telegram sign-in on this PC. Your Telegram account and videos aren't affected.

- To also sign TeleFlix out of your Telegram account, click **Sign Out** in TeleFlix before you uninstall it, or end the **TeleFlix** session later in Telegram under **Settings > Devices**.
- Python stays installed, since other apps may use it.

### For Developers: Install from a Git Clone

```powershell
git clone https://github.com/iHacker777/TeleFlix.git $HOME\TeleFlix
cd $HOME\TeleFlix
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Setup uses the clone as it is and never runs Git, so update it with `git pull` and run `install.ps1` again. You can also double-click **`Start TeleFlix.bat`** in the clone. Uninstalling a clone removes its shortcuts and Settings entry but keeps the folder.

### Manual Setup on Windows

You need 64-bit Python 3.12–3.14, plus FFmpeg on `PATH` for MKV playback and previews.

```powershell
git clone https://github.com/iHacker777/TeleFlix.git $HOME\TeleFlix
cd $HOME\TeleFlix
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python.exe windows\launcher.py
```

`windows\launcher.py` starts the server and opens TeleFlix. To run only the server, use `.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000` and open `http://127.0.0.1:8000`.

> Use `python.exe -m uvicorn`, not `.venv\Scripts\uvicorn.exe`: Smart App Control blocks the unsigned `uvicorn.exe` that pip creates.

---

## 🚀 First-Time Setup Guide

TeleFlix shows these steps on screen the first time it opens, and checks what you type as you go.

1. 🔑 **Connect TeleFlix to Telegram** (about 2 minutes, only once):
   - Click **Open my.telegram.org**, enter your phone number with your country code, and click **Next**.
   - Telegram sends a code to your **Telegram app** (not by SMS). Enter it on the website and click **Sign In**.
   - Click **API development tools**. If you see a form, type **TeleFlix** as the App title and **teleflix** as the Short name, choose **Desktop**, and click **Create application**.
   - Copy **App api_id** and **App api_hash** into TeleFlix and click **Continue**. *Tip:* copy the whole page (**Ctrl + A**, then **Ctrl + C**) and paste it into either box, and TeleFlix finds both.
2. 📞 **Enter your phone number** with your country code (for example `+1 555 123 4567`), then click **Send me a code**.
3. 💬 **Enter the code** Telegram sends to your Telegram app, and your **Two-Step Verification password** if your account has one. Your session is saved locally in `data/sessions/`, so you only do this once.
4. 📺 **Choose your videos:** pick the private channels, groups, personal chats or Saved Messages that hold your videos, then click **Build My TeleFlix**.
5. 🎨 **Add posters (optional):** click **⚙ Channels** in the top bar, paste your **TMDB API Key** (v3 key or v4 Read Access Token), and click **Apply Key** (or set `TMDB_API_KEY=` in `.env`).

> **my.telegram.org shows "ERROR" or doesn't send a code?** Turn off any VPN or proxy, try another browser with ad blockers turned off, and don't put the word "Telegram" in the App title. If it still fails, wait a few hours: Telegram sometimes limits new apps for a while.

---

## 📱 Watch on Your Phone

Keep TeleFlix running on your computer (**`TeleFlix.app`** on a Mac, the **TeleFlix server** window on Windows), then click **Mobile** at the top right of TeleFlix. It shows two tabs:

**At home** (your phone and computer on the same Wi-Fi):

1. Connect your phone to the Wi-Fi named in the window.
2. Scan the QR code with your phone's **Camera** app and tap the link. No camera? Type the address shown under the code (for example `http://192.168.1.20:8000`) into Safari or Chrome.
3. The window says **"Your iPhone is connected"** when your phone opens TeleFlix.

If something on Windows blocks your phone, the window tells you before you start:

- **"Windows Firewall is blocking your phone":** click **Allow My Phone**, then **Yes** when Windows asks for permission. TeleFlix adds one firewall rule named **TeleFlix (phones on your home network)** that lets devices on *Private* networks reach TeleFlix's port, and turns off any rule that blocks Python on private networks (Windows makes one if you clicked **Cancel** on its first question). To undo it, delete that rule in *Windows Defender Firewall with Advanced Security → Inbound Rules*.
- **"Is this your home Wi-Fi?":** Windows treats the Wi-Fi as *Public* and hides your computer. Click **Yes** only for your own home Wi-Fi: TeleFlix then switches that network to *Private* as well. On a café's or hotel's Wi-Fi, click **No** and use **Anywhere** instead.

**Anywhere** (any Wi-Fi or mobile data, through [Tailscale](https://tailscale.com), free for personal use):

1. **Install Tailscale on this computer:** on Windows, click **Install Tailscale**. TeleFlix downloads the official installer from Tailscale, checks its digital signature, and installs it after you click **Yes**. On a Mac, download it from [tailscale.com/download](https://tailscale.com/download).
2. **Sign in to Tailscale:** a sign-in page opens in your browser. Use any Google, Microsoft, Apple or GitHub account, and remember which one.
3. **Get Tailscale on your phone:** scan the QR code to get the app from the App Store or Google Play, allow the VPN when your phone asks, and sign in with the **same account**.
4. **Open TeleFlix on your phone:** with Tailscale on, scan the second QR code. Only your own devices can reach TeleFlix this way.

**Add TeleFlix to your Home Screen** so it opens like an app:

- **iPhone (Safari):** tap **Share**, then **Add to Home Screen**.
- **Android (Chrome):** tap **⋮**, then **Add to Home screen**.

Videos play inside TeleFlix on the phone, or tap **Open in VLC** / **Open in Player / MX**.

---

## 🔄 Updating TeleFlix

Your Telegram session, watch progress, watchlist, and `.env` live inside `data/` and `.env` (both git-ignored), so updating keeps everything intact:

- 🍎 **macOS:**
  ```bash
  cd ~/TeleFlix && git pull && ./install.sh
  ```
- 🪟 **Windows:** run the [install command](#install-in-3-steps-recommended) again. Setup stops TeleFlix while it updates and opens it again when it's done. For a Git clone, run `git pull` and then `powershell -ExecutionPolicy Bypass -File .\install.ps1`.

---

## 🛠️ Troubleshooting

- **⚠️ "Xcode Command Line Tools" popup appears on a new Mac:**  
  Click **Install**, wait for it to finish, then re-run the install command.
- **🛡️ macOS says `"TeleFlix.app" cannot be opened` / developer cannot be verified:**  
  Right-click `/Applications/TeleFlix.app` → **Open** → **Open** (only needed once).
- **🪟 Windows setup says "TeleFlix setup didn't finish":**  
  Do what it says under **What to do** (usually: check your internet connection, or restart your PC), then run the install command again. The full log is at `%TEMP%\TeleFlix-install.log`; share it if you ask for help.
- **📜 Windows PowerShell says running scripts is disabled (`ExecutionPolicy`):**  
  Use the install command exactly as shown: its `-ExecutionPolicy Bypass` applies to that one command only. For a Git clone, run `powershell -ExecutionPolicy Bypass -File .\install.ps1`, or double-click **`Start TeleFlix.bat`**.
- **⛔ Windows says "Another program is already using port 8000":**  
  Open `%USERPROFILE%\TeleFlix\.env` in Notepad, change `PORT=8000` to another number such as `PORT=8080`, save it, and open TeleFlix again.
- **🛡️ Windows Security says "Part of this app has been blocked" (`uvicorn.exe`, `cryptg…pyd`, or `rustc.exe`):**  
  This comes from older TeleFlix setups; run the install command again to update. Smart App Control blocks unsigned code, and TeleFlix needs none of these files:
  - `uvicorn.exe`: start TeleFlix from its Start menu shortcut or **`Start TeleFlix.bat`**, or run `.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000`.
  - `cryptg…pyd`: run `.venv\Scripts\python.exe -m pip uninstall cryptg`, and TeleFlix will use Python's built-in OpenSSL instead. The server log then shows `Telegram decryption backend: OpenSSL …`.
  - `rustc.exe`: pip checks for a Rust compiler during installs. It's harmless, and `install.ps1` hides Rust from pip.
- **📶 Phone cannot reach TeleFlix over Wi-Fi:**  
  Click **Mobile** in TeleFlix on the computer: it checks Windows Firewall and your Wi-Fi's network type, and fixes them with **Allow My Phone**. Also check that the phone uses the same Wi-Fi (not mobile data or a guest network), turn off VPN apps on both devices, and tap **Allow** if your iPhone asks for **Local Network** access. Another security app with its own firewall (Norton, McAfee, Bitdefender and the like) must allow Python too. On a Mac, allow Python in *System Settings → Network → Firewall*. If `.env` has `HOST=127.0.0.1`, change it to `HOST=0.0.0.0` and restart TeleFlix.
- **📄 Logs (macOS):**  
  Server logs are saved at `~/TeleFlix/data/server.log`.
- **📄 Logs (Windows):**  
  Server output appears in the **TeleFlix server** window in the taskbar. If TeleFlix fails to start, that window stays open and shows the error. Setup's log is at `%TEMP%\TeleFlix-install.log`.

---

## 🧪 Running Tests

```bash
cd ~/TeleFlix
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -v
```
