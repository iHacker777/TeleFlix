# TeleFlix

TeleFlix turns the videos in your private Telegram channels, groups, chats and Saved Messages into a streaming library that runs on your own computer. Videos stream directly from Telegram, so whole files never need to be downloaded first. You can watch on the computer, or on your phone at home or away.

Built with Python 3.12+, Telethon, FastAPI, Uvicorn, FFmpeg and Pydantic.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation on macOS](#installation-on-macos)
- [Installation on Windows](#installation-on-windows)
- [First-Time Setup](#first-time-setup)
- [Settings](#settings)
- [Watching on Your Phone](#watching-on-your-phone)
- [Updating](#updating)
- [Troubleshooting](#troubleshooting)
- [Running the Tests](#running-the-tests)

---

## Features

- **Desktop app on macOS and Windows.** On a Mac, `TeleFlix.app` starts the local server (`http://127.0.0.1:8000`) and opens TeleFlix in its own window, with full-screen support. Quitting the app stops the server. On Windows, the Start menu shortcut starts the server and opens TeleFlix in its own window.
- **Fast streaming from Telegram.** HTTP range requests (`206 Partial Content`) over Telethon's `iter_download`, with 4 KiB-aligned offsets and automatic `file_reference` refresh. An in-memory header and tail cache, an asynchronous read-ahead buffer and native decryption (`cryptg` where available, otherwise Python's built-in OpenSSL) give fast start-up and seeking in the browser and in VLC.
- **Built-in player.** Direct playback for `.mp4` and `.mov` files, and on-demand FFmpeg HLS for `.mkv` files with surround audio (EAC3, DD+ 5.1, DTS, AC3). Hardware encoding is detected automatically: Apple VideoToolbox on macOS; NVIDIA NVENC, Intel Quick Sync or AMD AMF on Windows, with a `libx264` fallback. Audio tracks and text subtitles can be switched during playback, and the selected tracks and playback position are saved for each title (Continue Watching).
- **Posters and artwork.** Posters, backdrops, ratings, descriptions and genre rows from TMDB (optional API key), poster photos posted next to a video in Telegram, Telegram thumbnails, or frames extracted with FFmpeg. TeleFlix reads each title and year from the file name, ignoring quality tags and uploader tags at the start such as `@ChannelName` or `www.example.com`. A lookup that fails because TMDB cannot be reached is retried later rather than recorded as "no match".
- **Browse by rating and picture quality.** Home has a **Top Rated** row, ordered by the average of the IMDb, Rotten Tomatoes and TMDB scores that are known for each title (each on a 100-point scale), and rows for **4K Ultra HD**, **1080p Full HD** and **720p & Below**, based on the quality tag in the file name (such as `2160p` or `1080p`). **See All** opens the complete list, with tabs to switch between the four. Top Rated lists each movie once; the quality rows list every file, so a movie available in 4K and 1080p appears in both.
- **IMDb and Rotten Tomatoes ratings.** With an optional OMDb API key, each card shows its IMDb rating and Rotten Tomatoes score with the sites' logos (scores under 50% in red), and clicking one opens the title's page on that site. When only one of the two is known, the TMDB rating fills the second line; a movie's details show all three. Ratings are saved locally and refreshed every few days for new releases and monthly for older titles.
- **Phone access.** The **Mobile** window shows a QR code that opens TeleFlix on any iPhone or Android phone on the same Wi-Fi network, with nothing to install on the phone. On Windows, it detects firewall and network settings that block phones and can fix them. Its **Anywhere** tab sets up Tailscale (free) for access away from home. TeleFlix can also be added to the phone's Home Screen.
- **External players.** Open videos in VLC (macOS, Windows, iOS, Android) or MX Player (Android), copy the stream link, or download an `.m3u` playlist file.
- **One-time sign-in.** Sign in to Telegram once with your API ID, API hash, phone number, login code and, if enabled, your Two-Step Verification password. The session is stored locally in `data/sessions/`. Sources can be added or removed at any time under **Settings > Channels**, and the local SQLite library (`data/hub.db`) updates automatically.
- **English, Malayalam and Hindi.** TeleFlix asks for a language the first time it opens, and the language can be changed at any time under **Settings > Language**. The choice applies on every device that opens TeleFlix, including phones. Dates, numbers, file sizes and durations follow the language. Movie titles and descriptions from TMDB are shown as TMDB provides them.
- **Light and dark.** TeleFlix follows the device's light or dark setting until you flip the **Dark Mode** switch at the top right, which keeps your choice on that device. **Settings > Appearance** switches back to following the device.
- **Settings page.** Language, appearance, channels, movie information and ratings keys, Find Movie, phone access and the Telegram account are all in one place, at `#/settings` in the address bar. On a phone, Settings opens as a list with one page per section.

---

## Requirements

- **A Mac or a Windows PC** with an internet connection. Setup installs everything else TeleFlix needs.
  - **macOS:** macOS 13 Ventura or later, and an administrator account with its password (on a personal Mac, your account is usually an administrator). Setup works best on a Mac with Apple silicon (M1 or later) running macOS 15 Sequoia or later. Homebrew, which setup uses to install Python and FFmpeg, no longer fully supports Intel Macs or macOS 13–14, so on those Macs setup can take much longer or fail. To check your Mac, choose **Apple menu > About This Mac**.
  - **Windows:** 64-bit Windows 10 or 11. Administrator rights are not required.
- **Telegram API credentials** (API ID and API hash), free from [my.telegram.org/apps](https://my.telegram.org/apps). TeleFlix explains how to get them the first time it opens.
- **Optional:** a [TMDB API key](https://www.themoviedb.org/settings/api) for posters, backdrops, ratings and genre rows.
- **Optional:** an [OMDb API key](https://www.omdbapi.com/apikey.aspx) (free, 1,000 lookups a day) for IMDb and Rotten Tomatoes ratings. It needs the TMDB key too, which tells TeleFlix each title's exact IMDb ID.
- **Optional:** [VLC media player](https://www.videolan.org/vlc/) for the **Open in VLC** button, which is useful for Blu-ray (PGS) image subtitles and external playback.

---

## Installation on macOS

### Quick Install (macOS)

1. Open **Terminal**: press **Command-Space**, type `terminal`, and press **Return**.
2. Copy the following command. On GitHub, use the copy button at the right of the box.

   ```bash
   curl -fsSL https://raw.githubusercontent.com/iHacker777/TeleFlix/main/install.sh | bash
   ```

3. Paste the command into Terminal (**Command-V**) and press **Return**.
4. Respond to any prompts. Depending on what your Mac already has, you may see:
   - **A window asking to install the command line developer tools** (on Macs that have never had them). Click **Install**, then **Agree**, and wait for the message that the software was installed (often 5–20 minutes). Click **Done**, then run the command again: click in the Terminal window, press the **Up Arrow** key, and press **Return**.
   - **A password prompt** (`Password:`). Type your Mac login password and press **Return**. Terminal does not show the password as you type.
   - **A prompt to continue** (`Press RETURN/ENTER to continue`). Press **Return**.

Setup reports its progress in seven steps. On a new Mac it can take 15–30 minutes, most of it spent downloading; later runs take a minute or two. When it reports **✅ TeleFlix is installed and running!**, TeleFlix opens and guides you through connecting your Telegram account (see [First-Time Setup](#first-time-setup)). You can then close Terminal.

**What setup does**

- Installs Apple's Command Line Tools, [Homebrew](https://brew.sh), Python 3.13 and FFmpeg (used for MKV playback and previews), skipping anything that is already installed.
- Downloads TeleFlix to `~/TeleFlix`, the TeleFlix folder in your home folder.
- Builds `TeleFlix.app`, copies it to the Applications folder, and opens it.
- If a step fails, stops with the message **❌ TeleFlix setup didn't finish**. See [Troubleshooting](#troubleshooting), then run the command again.

The installer is [`install.sh`](install.sh) in this repository; you can review it before running the command.

### Opening TeleFlix

- Open TeleFlix from the Applications folder or Launchpad, or press **Command-Space**, type `TeleFlix`, and press **Return**. To keep it in the Dock, Control-click its Dock icon while it is open and choose **Options > Keep in Dock**.
- TeleFlix opens in its own window after a few seconds. Keep it open while you watch, including on your phone. Quitting TeleFlix (**Command-Q**, or closing its window) stops it.
- If the macOS firewall is turned on, macOS may ask whether Python may accept incoming network connections. Click **Allow** to use TeleFlix on your phone (see [Watching on Your Phone](#watching-on-your-phone)).

### Uninstalling

1. Quit TeleFlix (**Command-Q**).
2. In Finder, open **Applications** and move **TeleFlix** to the Trash.
3. In Finder, choose **Go > Home** and move the **TeleFlix** folder to the Trash. This deletes TeleFlix's library, watch history and Telegram session on this Mac. Your Telegram account and videos are not affected.
4. Empty the Trash.

To also end TeleFlix's Telegram session, click **Sign Out** in TeleFlix before uninstalling, or end the **TeleFlix** session afterwards in Telegram under **Settings > Devices**. Homebrew, Python and FFmpeg remain installed, as other apps may use them.

### Developer Setup: Install from a Git Clone

```bash
git clone https://github.com/iHacker777/TeleFlix.git ~/TeleFlix
cd ~/TeleFlix
./install.sh
```

Setup uses the clone as it is. You can also double-click `Install TeleFlix.command` in the clone.

To use TeleFlix in Safari or Chrome instead of its own window, run `./install.sh --web` (or `curl -fsSL https://raw.githubusercontent.com/iHacker777/TeleFlix/main/install.sh | bash -s -- --web`). This starts the server in the background, writes its log to `data/server.log`, and opens `http://127.0.0.1:8000`. To stop it, run `pkill -f "uvicorn app.main:app"`.

### Developer Setup: Manual Installation

Requires the Command Line Tools (`xcode-select --install`) and [Homebrew](https://brew.sh).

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

## Installation on Windows

Supported on 64-bit Windows 10 and 11.

### Quick Install (Windows)

Administrator rights are not required, and nothing else needs to be installed first.

1. Open **PowerShell**: press the **Windows** key, type `powershell`, and press **Enter**.
2. Copy the following command. On GitHub, use the copy button at the right of the box.

   ```powershell
   powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/iHacker777/TeleFlix/main/install.ps1 | iex"
   ```

3. Paste the command into PowerShell (right-click in the window, or press **Ctrl+V**) and press **Enter**.

Setup reports its progress in six steps and takes a few minutes. When it reports **TeleFlix is installed!**, TeleFlix opens and guides you through connecting your Telegram account (see [First-Time Setup](#first-time-setup)).

**What setup does**

- Installs Python 3.13 from python.org for the current user only, after verifying that it is signed by the Python Software Foundation. This step is skipped if 64-bit Python 3.12, 3.13 or 3.14 is already installed.
- Downloads TeleFlix to `%USERPROFILE%\TeleFlix` (for example, `C:\Users\YourName\TeleFlix`).
- Adds FFmpeg (used for MKV playback and previews) to TeleFlix's own folder, unless FFmpeg is already installed.
- Adds TeleFlix to the Start menu, the desktop and **Settings > Apps**, where it can be uninstalled.
- Never requests administrator rights, and does not require Git or winget. If a step fails, it explains what happened and what to do, and writes a log to `%TEMP%\TeleFlix-install.log`.

> **Note:** Do not use **Code > Download ZIP** on Windows. Windows marks files extracted from a downloaded ZIP, and Smart App Control then blocks `Start TeleFlix.bat`. The command above is not affected.

The installer is [`install.ps1`](install.ps1) in this repository; you can review it before running the command.

### Opening TeleFlix

- Click **TeleFlix** in the Start menu or on the desktop.
- TeleFlix opens in its own window. A **TeleFlix server** window also appears in the taskbar. It keeps TeleFlix running, so leave it open while you watch; closing it stops TeleFlix.
- The first time, Windows Security may report that Windows Firewall has blocked some features of Python. Click **Allow access** or **Cancel**. TeleFlix works on this PC either way, and its **Mobile** window can allow phones later (see [Watching on Your Phone](#watching-on-your-phone)).

TeleFlix has no `.exe` of its own. It runs on Python's launchers, which are signed by the Python Software Foundation, so Smart App Control allows it.

### Uninstalling

Open **Settings > Apps > Installed apps** (on Windows 10, **Apps & features**), find **TeleFlix**, and choose **Uninstall**. This removes TeleFlix together with its library, watch history and Telegram session on this PC. Your Telegram account and videos are not affected.

To also end TeleFlix's Telegram session, click **Sign Out** in TeleFlix before uninstalling, or end the **TeleFlix** session afterwards in Telegram under **Settings > Devices**. Python remains installed, as other apps may use it.

### Developer Setup: Install from a Git Clone

```powershell
git clone https://github.com/iHacker777/TeleFlix.git $HOME\TeleFlix
cd $HOME\TeleFlix
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Setup uses the clone as it is and never runs Git, so to update, run `git pull` and then `install.ps1` again. You can also double-click `Start TeleFlix.bat` in the clone. Uninstalling a clone removes its shortcuts and its Settings entry but keeps the folder.

### Developer Setup: Manual Installation

Requires 64-bit Python 3.12–3.14, and FFmpeg on `PATH` for MKV playback and previews.

```powershell
git clone https://github.com/iHacker777/TeleFlix.git $HOME\TeleFlix
cd $HOME\TeleFlix
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python.exe windows\launcher.py
```

`windows\launcher.py` starts the server and opens TeleFlix. To run only the server, use `.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000` and open `http://127.0.0.1:8000`.

> **Note:** Use `python.exe -m uvicorn` rather than `.venv\Scripts\uvicorn.exe`. Smart App Control blocks the unsigned `uvicorn.exe` that pip creates.

---

## First-Time Setup

TeleFlix shows these steps on screen the first time it opens and checks each entry as you go.

1. **Choose your language:** English, Malayalam (മലയാളം) or Hindi (हिन्दी). TeleFlix suggests the language your browser uses, and switches the page as soon as you tap one. Click **Continue** to keep it. Until setup is finished, the globe button at the top right of the setup screens changes it again; afterwards, use **Settings > Language**.
2. **Connect TeleFlix to Telegram** (about two minutes, once only):
   1. Click **Open my.telegram.org**, enter your phone number including the country code, and click **Next**.
   2. Telegram sends a code to your Telegram app (not by SMS). Enter it on the website and click **Sign In**.
   3. Click **API development tools**. If a form appears, enter `TeleFlix` as the App title and `teleflix` as the Short name, choose **Desktop**, and click **Create application**.
   4. Copy **App api_id** and **App api_hash** into TeleFlix and click **Continue**. Alternatively, copy the whole page (Ctrl+A, then Ctrl+C; on a Mac, Command-A, then Command-C) and paste it into either field, and TeleFlix finds both values.
3. **Enter your phone number** including the country code (for example, `+1 555 123 4567`), and click **Send me a code**.
4. **Enter the code** that Telegram sends to your Telegram app, followed by your Two-Step Verification password if your account has one. The session is saved locally in `data/sessions/`, so this is needed only once.
5. **Choose your sources:** select the channels, groups, chats or Saved Messages that contain your videos, and click **Build My TeleFlix**.
6. **Add posters (optional):** click **Settings** (the gear at the top right), then **Movie Info & Ratings**. Paste your TMDB API key (a v3 key or a v4 Read Access Token) and click **Apply Key**. Alternatively, set `TMDB_API_KEY=` in `.env`.
7. **Add IMDb and Rotten Tomatoes ratings (optional, needs step 6):**
   1. Get a free key at [omdbapi.com/apikey.aspx](https://www.omdbapi.com/apikey.aspx): choose **FREE**, fill in the form, then click the activation link in the email OMDb sends you.
   2. In **Settings > Movie Info & Ratings**, paste the key into **IMDb and Rotten Tomatoes ratings** and click **Apply Key**. TeleFlix checks the key with OMDb before saving it. Alternatively, set `OMDB_API_KEY=` in `.env`.

If my.telegram.org shows "ERROR" or does not send a code, turn off any VPN or proxy, try another browser with ad blockers disabled, and do not use the word "Telegram" in the App title. If it still fails, try again a few hours later; Telegram sometimes limits new app registrations for a while.

---

## Settings

Click **Settings** (the gear at the top right) or choose **Settings** from the account menu. Each section has its own address, so the browser's Back button returns to the previous section.

| Section | What it does |
| --- | --- |
| **Language** | Switches TeleFlix between English, Malayalam and Hindi straight away, on every device. |
| **Appearance** | **Automatic** (follows the device's light or dark setting), **Light** or **Dark**. The **Dark Mode** switch at the top right of every page does the same. Saved separately on each device. |
| **Channels** | Adds or removes the channels, groups and chats TeleFlix shows. **Save & Update Library** applies the change; **Scan Older Messages** looks further back in the selected channels. |
| **Movie Info & Ratings** | The optional TMDB and OMDb keys (see [First-Time Setup](#first-time-setup)), and whether posters, video frames and ratings are on. |
| **Find Movie** | The Telegram bot or group that **Find Movie** searches, and the channel it saves movies to. |
| **Watch on Phone** | Opens the **Mobile** window (see [Watching on Your Phone](#watching-on-your-phone)). Not shown on phones and tablets. |
| **Account** | Shows the Telegram account TeleFlix uses, and **Sign Out**. Signing out clears the library, the channels and any keys added in TeleFlix from this computer (keys set in `.env` stay), and keeps the language. |

Some text stays in English in every language: names such as Telegram, TMDB, IMDb and Tailscale; the names of buttons on other websites and apps (for example **API development tools** on my.telegram.org, and **Yes** in Windows prompts), so they match what you see there; and TMDB's required attribution notice.

---

## Watching on Your Phone

Keep TeleFlix running on the computer (the TeleFlix app on a Mac, or the **TeleFlix server** window on Windows) and keep the computer awake. Then click **Mobile** at the top right of TeleFlix, or open **Settings > Watch on Phone** and click **Set Up My Phone**. The window has two tabs: **At home** and **Anywhere**.

### At Home

For a phone on the same Wi-Fi network as the computer:

1. Connect the phone to the Wi-Fi network named in the window.
2. Scan the QR code with the phone's Camera app and tap the link. Alternatively, type the address shown below the code (for example, `http://192.168.1.20:8000`) into Safari or Chrome.
3. The window shows **Your iPhone is connected** when the phone opens TeleFlix.

On Windows, the window warns you beforehand if a setting will block the phone:

- **Windows Firewall is blocking your phone:** click **Allow My Phone**, then **Yes** when Windows asks for permission. TeleFlix adds a single firewall rule, **TeleFlix (phones on your home network)**, that lets devices on Private networks reach TeleFlix's port, and disables any rule that blocks Python on Private networks (Windows creates one if **Cancel** was clicked at its first prompt). To undo this, delete the rule in **Windows Defender Firewall with Advanced Security > Inbound Rules**.
- **Is this your home Wi-Fi?:** Windows treats the network as Public and hides the computer from other devices. Click **Yes** only for your own home network; TeleFlix then also switches that network to Private. On public Wi-Fi, such as in a café or hotel, click **No** and use **Anywhere** instead.

### Anywhere

For access over any Wi-Fi network or mobile data, using [Tailscale](https://tailscale.com) (free for personal use):

1. **Install Tailscale on the computer.** On Windows, click **Install Tailscale**: TeleFlix downloads the official installer, verifies its digital signature, and installs it after you click **Yes**. On a Mac, download Tailscale from [tailscale.com/download](https://tailscale.com/download).
2. **Sign in to Tailscale.** A sign-in page opens in the browser. Use a Google, Microsoft, Apple or GitHub account, and note which one you used.
3. **Install Tailscale on the phone.** Scan the QR code to get the app from the App Store or Google Play, allow the VPN configuration when prompted, and sign in with the same account.
4. **Open TeleFlix on the phone.** With Tailscale turned on, scan the second QR code. Only your own devices can reach TeleFlix this way.

### Adding TeleFlix to the Home Screen

- **iPhone (Safari):** tap **Share**, then **Add to Home Screen**.
- **Android (Chrome):** tap the menu (three dots), then **Add to Home screen**.

Videos play inside TeleFlix on the phone, or in an external player through **Open in VLC** or **Open in Player / MX**.

---

## Updating

Updating keeps your Telegram session, library, watch progress, watchlist and settings, which are stored in `data/` and `.env`.

- **macOS:** quit TeleFlix (**Command-Q**), then run the [install command](#quick-install-macos) again. It downloads the latest version, rebuilds the app and opens it. In a Git clone, run `git pull`, then `./install.sh`.
- **Windows:** run the [install command](#quick-install-windows) again. Setup stops TeleFlix during the update and reopens it afterwards. In a Git clone, run `git pull`, then `powershell -ExecutionPolicy Bypass -File .\install.ps1`.

---

## Troubleshooting

### macOS

**A window asks to install the command line developer tools.**
Click **Install**, then **Agree**, and wait until the installation finishes. Then run the install command again.

**Setup stops with `Insufficient permissions to install Homebrew`.**
Homebrew requires an administrator account. In **System Settings > Users & Groups**, check that your account is listed as **Admin**. If it is not, log in to an administrator account (or ask the Mac's owner) and run the install command from there.

**Setup is very slow, or stops while installing Python or FFmpeg.**
On Intel Macs and on macOS 13–14, Homebrew may need to build these from source, which can take an hour or more. Let it finish, or update to macOS 15 or later if your Mac supports it, then run the install command again.

**macOS reports that TeleFlix "can't be opened" or that Apple "could not verify" it.**
Setup builds TeleFlix on your own Mac, so this is uncommon. On macOS 15 Sequoia or later, try to open TeleFlix once, then go to **System Settings > Privacy & Security**, scroll down, click **Open Anyway**, and enter your password. On macOS 13–14, Control-click TeleFlix in the Applications folder, choose **Open**, then click **Open** again.

**TeleFlix shows "Virtual Environment Not Found", "Server Exited Unexpectedly" or "Server Startup Timed Out".**
Run the install command again. If the problem persists, check the log at `~/TeleFlix/data/server.log`. If it reports `address already in use`, another program is using port 8000; quit that program, then open TeleFlix again.

### Windows

**Setup reports "TeleFlix setup didn't finish".**
Follow the instructions under **What to do** (usually to check the internet connection or restart the PC), then run the install command again. The full log is at `%TEMP%\TeleFlix-install.log`; include it when asking for help.

**PowerShell reports that running scripts is disabled (ExecutionPolicy).**
Use the install command exactly as shown; its `-ExecutionPolicy Bypass` applies to that one command only. In a Git clone, run `powershell -ExecutionPolicy Bypass -File .\install.ps1`, or double-click `Start TeleFlix.bat`.

**Windows reports "Another program is already using port 8000".**
Open `%USERPROFILE%\TeleFlix\.env` in Notepad, change `PORT=8000` to another port such as `PORT=8080`, save the file, and open TeleFlix again.

**Windows Security reports "Part of this app has been blocked" (`uvicorn.exe`, `cryptg…pyd` or `rustc.exe`).**
This affects older TeleFlix installations; run the install command again to update. Smart App Control blocks unsigned code, and TeleFlix does not need any of these files:

- `uvicorn.exe`: start TeleFlix from its Start menu shortcut or `Start TeleFlix.bat`, or run `.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000`.
- `cryptg…pyd`: run `.venv\Scripts\python.exe -m pip uninstall cryptg`. TeleFlix then uses Python's built-in OpenSSL, and the server log shows `Telegram decryption backend: OpenSSL …`.
- `rustc.exe`: pip checks for a Rust compiler during installs. This is harmless, and `install.ps1` hides Rust from pip.

### Library

**A movie has no poster, or is missing from Top Rated.**
TeleFlix finds posters and ratings on TMDB using the title and year in the file name, so check that a TMDB key is saved under **Settings > Movie Info & Ratings**. If TMDB could not be reached, TeleFlix pauses briefly and tries again on its own. To check every unmatched title again right away, click **Apply Key** with the same key. A file whose name has no year and starts with extra words (for example `MCU Lift.mkv`) may still not be found: without a year, TeleFlix cannot reliably tell the extra words from the title, so it does not guess.

**A movie is missing from the 4K, 1080p or 720p rows.**
These rows use the quality tag in the file name (`2160p`, `4K`, `UHD`, `1080p`, `720p`, `480p` or `360p`). Files without one appear only in the other rows.

### Phone Access

**The phone cannot reach TeleFlix over Wi-Fi.**
Click **Mobile** in TeleFlix on the computer. On Windows, it checks the firewall and the network type, and fixes them with **Allow My Phone**. Also check that:

- the phone is on the same Wi-Fi network as the computer (not mobile data or a guest network);
- VPN apps are turned off on both devices;
- the iPhone is allowed **Local Network** access, if it asks;
- any third-party security software with its own firewall (such as Norton, McAfee or Bitdefender) allows Python;
- on a Mac with the firewall turned on, Python is allowed in **System Settings > Network > Firewall**;
- `.env` contains `HOST=0.0.0.0` rather than `HOST=127.0.0.1` (restart TeleFlix after changing it).

### Logs

- **macOS:** the server log is at `~/TeleFlix/data/server.log`.
- **Windows:** server output appears in the **TeleFlix server** window in the taskbar. If TeleFlix fails to start, that window stays open and shows the error. The setup log is at `%TEMP%\TeleFlix-install.log`.

---

## Running the Tests

macOS:

```bash
cd ~/TeleFlix
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/python -m pytest -v
```

Windows (use `python.exe -m pytest`, because Smart App Control blocks the unsigned `pytest.exe` that pip creates):

```powershell
cd $HOME\TeleFlix
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe -m pytest -v
```
