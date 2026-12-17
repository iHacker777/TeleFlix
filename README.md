# 🎬 TeleFlix

> **Your private Telegram channels, transformed into a fast Netflix-style streaming theater.**  
> Built with **Python 3.12+**, **Telethon**, **FastAPI**, **Uvicorn**, **FFmpeg**, and **Pydantic** — stream movies and videos from private channels, groups, personal chats, and Saved Messages **without downloading full files**.

**Install on:** [🍎 Mac](#-installation-macos) · [🪟 Windows](#-installation-windows-10--11) &nbsp;|&nbsp; **Then:** [First-time setup](#-first-time-setup-guide) · [Watch on your phone](#-watch-on-your-phone) · [Updating](#-updating-teleflix) · [Troubleshooting](#-troubleshooting)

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
  - Add, switch, or remove source channels anytime under **Channels** in the top bar, and your local SQLite library (`data/hub.db`) updates automatically.

---

## 📋 Before You Install

1. 💻 **A computer:** a Mac with macOS 13 Ventura or newer, **or** a 64-bit Windows 10 / 11 PC, connected to the internet. Setup installs everything else TeleFlix needs.
   - **On a Mac** you need your Mac login password, and your account must be an administrator (on your own Mac it usually is). Setup is smoothest on a Mac with an Apple chip (M1 or newer) and macOS 15 Sequoia or newer. On Intel Macs and on macOS 13–14, Homebrew (which setup uses to install Python and FFmpeg) no longer fully supports your Mac, so setup can take much longer or fail. To check your Mac, open the **Apple menu → About This Mac**.
   - **On Windows** you don't need admin rights.
2. 🔑 **Telegram API Credentials:** Free from **[my.telegram.org/apps](https://my.telegram.org/apps)** (*API ID* and *API Hash*). TeleFlix shows you how to get them the first time it opens.
3. 🎞️ *(Optional)* **TMDB API Key:** Free from **[themoviedb.org/settings/api](https://www.themoviedb.org/settings/api)** for movie posters, backdrops, ratings, and genre rows.
4. 🟠 *(Optional)* **[VLC Media Player](https://www.videolan.org/vlc/):** Only needed for the **Open in VLC** button (for Blu-ray PGS image subtitles or external playback).

---

## 🍎 Installation (macOS)

### Install in 4 Steps (Recommended)

1. **Open Terminal:** press **Cmd + Space**, type **terminal**, and press **Return**.
2. **Copy this line.** On GitHub, click the copy button at the right end of the box:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/iHacker777/TeleFlix/main/install.sh | bash
   ```

3. **Paste it into Terminal and press Return.** To paste, press **Cmd + V**.
4. **Answer what it asks.** Depending on what your Mac already has, you may see some of these:
   - **A window asking to install the "command line developer tools"** (on a Mac that has never had them): click **Install**, then **Agree**. Wait until it says the software was installed (often 5 to 20 minutes) and click **Done**. Then run the command again: click in Terminal, press the **Up arrow** key, and press **Return**.
   - **When it shows `Password:`**, type the password you use to log in to your Mac and press **Return**. Nothing appears while you type; that's normal.
   - **When it shows `Press RETURN/ENTER to continue`**, press **Return**.

Setup shows its progress in seven steps. On a new Mac it can take 15 to 30 minutes, mostly downloading; after that, running it again takes a minute or two. When it says **✅ TeleFlix is installed and running!**, TeleFlix opens and walks you through connecting your Telegram account (see the [First-Time Setup Guide](#-first-time-setup-guide)). You can then close Terminal.

**What setup does:**
- Installs Apple's free **Command Line Tools**, **[Homebrew](https://brew.sh)**, **Python 3.13** and **FFmpeg** (for MKV videos and previews), skipping anything your Mac already has.
- Downloads TeleFlix into the **TeleFlix** folder in your home folder (`~/TeleFlix`).
- Builds **TeleFlix.app** on your Mac, puts it in your **Applications** folder, and opens it.
- If something goes wrong, it stops and says **TeleFlix setup didn't finish**. See [Troubleshooting](#-troubleshooting), then run the command again.

> 🔎 **Want to check what the command runs?** It downloads and runs [`install.sh`](install.sh) from this repository, so you can read it first.

### Opening TeleFlix

- Open **TeleFlix** from your **Applications** folder or **Launchpad**, or press **Cmd + Space**, type **TeleFlix**, and press **Return**. To keep it in the Dock, Control-click its Dock icon while it's open and choose **Options → Keep in Dock**.
- TeleFlix opens in its own window after a few seconds. Leave it open while you watch, also on your phone. Quitting it (**Cmd + Q**, or closing its window) stops TeleFlix.
- If your Mac's firewall is on, macOS may ask whether **Python** may accept incoming network connections. Click **Allow** if you want to watch on your phone (see [Watch on Your Phone](#-watch-on-your-phone)).

### Uninstalling

1. Quit TeleFlix (**Cmd + Q**).
2. In **Finder**, open **Applications** and drag **TeleFlix** to the Trash.
3. In Finder, choose **Go → Home**, then drag the **TeleFlix** folder to the Trash. This removes TeleFlix's library, watch history and Telegram sign-in on this Mac. Your Telegram account and videos aren't affected.
4. Empty the Trash.

- To also sign TeleFlix out of your Telegram account, click **Sign Out** in TeleFlix before you uninstall it, or end the **TeleFlix** session later in Telegram under **Settings > Devices**.
- Homebrew, Python and FFmpeg stay installed, since other apps may use them.

### For Developers: Install from a Git Clone

```bash
git clone https://github.com/iHacker777/TeleFlix.git ~/TeleFlix
cd ~/TeleFlix
./install.sh
```

Setup uses the clone as it is. You can also double-click **`Install TeleFlix.command`** in the clone.

To use TeleFlix in Safari or Chrome instead of its own window, run `./install.sh --web` (or `curl -fsSL https://raw.githubusercontent.com/iHacker777/TeleFlix/main/install.sh | bash -s -- --web`). It starts the server in the background, logs to `data/server.log`, and opens `http://127.0.0.1:8000`. Stop it with `pkill -f "uvicorn app.main:app"`.

### Manual Setup on a Mac

You need the Command Line Tools (`xcode-select --install`) and [Homebrew](https://brew.sh).

```bash
git clone https://github.com/iHacker777/TeleFlix.git ~/TeleFlix
cd ~/TeleFlix
brew install python@3.13 ffmpeg
"$(brew --prefix)/bin/python3.13" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[fast]"
cp .env.example .env
./macos/build_app.sh
cp -R TeleFlix.app /Applications/TeleFlix.app
open /Applications/TeleFlix.app
```

To run only the server, use `.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000` and open `http://127.0.0.1:8000`.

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
   - Copy **App api_id** and **App api_hash** into TeleFlix and click **Continue**. *Tip:* copy the whole page (**Ctrl + A**, then **Ctrl + C**; on a Mac, **Cmd + A**, then **Cmd + C**) and paste it into either box, and TeleFlix finds both.
2. 📞 **Enter your phone number** with your country code (for example `+1 555 123 4567`), then click **Send me a code**.
3. 💬 **Enter the code** Telegram sends to your Telegram app, and your **Two-Step Verification password** if your account has one. Your session is saved locally in `data/sessions/`, so you only do this once.
4. 📺 **Choose your videos:** pick the private channels, groups, personal chats or Saved Messages that hold your videos, then click **Build My TeleFlix**.
5. 🎨 **Add posters (optional):** click **Channels** in the top bar, paste your **TMDB API Key** (v3 key or v4 Read Access Token), and click **Apply Key** (or set `TMDB_API_KEY=` in `.env`).

> **my.telegram.org shows "ERROR" or doesn't send a code?** Turn off any VPN or proxy, try another browser with ad blockers turned off, and don't put the word "Telegram" in the App title. If it still fails, wait a few hours: Telegram sometimes limits new apps for a while.

---

## 📱 Watch on Your Phone

Keep TeleFlix running on your computer (the **TeleFlix** app on a Mac, the **TeleFlix server** window on Windows) and keep the computer awake, then click **Mobile** at the top right of TeleFlix. It shows two tabs:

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

Updating keeps your Telegram sign-in, library, watch progress, watchlist and settings (they live in `data/` and `.env`, which updates don't touch).

- 🍎 **macOS:** quit TeleFlix (**Cmd + Q**), then run the [install command](#install-in-4-steps-recommended) in Terminal again. It downloads the latest TeleFlix, rebuilds the app and opens it. For a Git clone, run `git pull` and then `./install.sh`.
- 🪟 **Windows:** run the [install command](#install-in-3-steps-recommended) again. Setup stops TeleFlix while it updates and opens it again when it's done. For a Git clone, run `git pull` and then `powershell -ExecutionPolicy Bypass -File .\install.ps1`.

---

## 🧰 Troubleshooting

- **🍎 Mac: a window asks to install the "command line developer tools":**  
  Click **Install**, then **Agree**, and wait until it says the software was installed. Then run the install command again.
- **🍎 Mac setup stops with `Insufficient permissions to install Homebrew`:**  
  Homebrew needs a Mac account that's an administrator. In **System Settings → Users & Groups**, your account should say **Admin**. If it doesn't, log in to an administrator account (or ask the Mac's owner) and run the install command there.
- **🍎 Mac setup is very slow, or stops while installing Python or FFmpeg:**  
  On Intel Macs and on macOS 13–14, Homebrew may have to build them from source code, which can take an hour or more. Let it finish, or update to macOS 15 or newer if your Mac supports it, then run the install command again.
- **🍎 Mac says TeleFlix "can't be opened" or "Apple could not verify" it:**  
  Setup builds TeleFlix on your own Mac, so this is rare. On macOS 15 Sequoia or newer, try to open TeleFlix once, then open **System Settings → Privacy & Security**, scroll down, click **Open Anyway** and enter your password. On macOS 13–14, Control-click **TeleFlix** in **Applications**, choose **Open**, then **Open** again.
- **🍎 Mac: TeleFlix says "Virtual Environment Not Found", "Server Exited Unexpectedly" or "Server Startup Timed Out":**  
  Run the install command again. If it keeps happening, look at the log in `~/TeleFlix/data/server.log`. If it says `address already in use`, another program is using port 8000: quit that program, then open TeleFlix again.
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

macOS:

```bash
cd ~/TeleFlix
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/python -m pytest -v
```

Windows (use `python.exe -m pytest`: Smart App Control blocks the unsigned `pytest.exe` that pip creates):

```powershell
cd $HOME\TeleFlix
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe -m pytest -v
```
