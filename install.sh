#!/usr/bin/env bash
set -euo pipefail

REPO_URL="${TELEFLIX_REPO_URL:-https://github.com/iHacker777/TeleFlix.git}"
DEFAULT_INSTALL_DIR="${TELEFLIX_DIR:-$HOME/TeleFlix}"

echo "========================================"
echo "  TeleFlix One-Click Installer (macOS)"
echo "========================================"

# Ensure Homebrew paths are visible on Apple Silicon & Intel Macs
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:$PATH"

if [[ "$(uname -s)" == "Darwin" ]]; then TOTAL=7; else TOTAL=6; fi

# If a step fails, say so in plain words instead of stopping silently.
on_error() {
  echo ""
  echo "❌ TeleFlix setup didn't finish. Scroll up to see what went wrong, then run the same command again."
  echo "   Help: see Troubleshooting at https://github.com/iHacker777/TeleFlix#readme"
}
trap on_error ERR

# Apple's free Command Line Tools provide git and the Swift compiler. On a new Mac,
# /usr/bin/git exists but only offers to install them, so check for the tools themselves.
if [[ "$(uname -s)" == "Darwin" ]] && ! xcode-select -p >/dev/null 2>&1; then
  xcode-select --install >/dev/null 2>&1 || true
  echo ""
  echo "TeleFlix first needs Apple's free Command Line Tools. A window should appear asking to install them."
  echo "(If you don't see it, it may be hidden behind this window.)"
  echo "  1. Click Install, then Agree."
  echo "  2. Wait until it says \"The software was installed\" (often 5 to 20 minutes), then click Done."
  echo "  3. Run the same command again: click in this window, press the Up arrow key, then press Return."
  exit 1
fi

# 1. Determine whether we are running inside an existing TeleFlix checkout or via curl
if [[ -f "./pyproject.toml" && -d "./app" && -d "./macos" ]]; then
  PROJECT_DIR="$(pwd)"
  echo "[1/${TOTAL}] Using existing repository: ${PROJECT_DIR}"
else
  if ! command -v git >/dev/null 2>&1; then
    echo "Git is required. Installing Xcode Command Line Tools..."
    xcode-select --install || true
    echo "Please complete the Xcode Command Line Tools prompt and re-run this installer."
    exit 1
  fi
  PROJECT_DIR="${DEFAULT_INSTALL_DIR}"
  if [[ -d "${PROJECT_DIR}/.git" ]]; then
    echo "[1/${TOTAL}] Updating existing TeleFlix checkout in ${PROJECT_DIR}..."
    git -C "${PROJECT_DIR}" pull --ff-only || true
  else
    echo "[1/${TOTAL}] Cloning TeleFlix into ${PROJECT_DIR}..."
    git clone "${REPO_URL}" "${PROJECT_DIR}"
  fi
  cd "${PROJECT_DIR}"
fi

# 2. Check Xcode Command Line Tools (for swiftc) on macOS
if [[ "$(uname -s)" == "Darwin" ]]; then
  if ! command -v swiftc >/dev/null 2>&1; then
    echo "Swift compiler (swiftc) not found. Launching Xcode Command Line Tools installer..."
    xcode-select --install || true
    echo "Please finish installing Xcode Command Line Tools, then re-run this script."
    exit 1
  fi
fi

# 3. Check/Install Homebrew on macOS
if [[ "$(uname -s)" == "Darwin" ]] && ! command -v brew >/dev/null 2>&1; then
  echo "[2/${TOTAL}] Installing Homebrew (it installs Python and FFmpeg for TeleFlix)..."
  echo "      When it asks for your password, type your Mac login password and press Return."
  echo "      Nothing appears while you type: that's normal. Press Return again if it asks you to."
  brew_installer="$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  if [[ ! -t 0 ]] && { : </dev/tty; } 2>/dev/null; then
    # "curl ... | bash" feeds this script through stdin. Give Homebrew the keyboard instead:
    # without a terminal it runs non-interactively, can't ask for the password, and stops.
    /bin/bash -c "${brew_installer}" </dev/tty
  else
    /bin/bash -c "${brew_installer}"
  fi
  export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
else
  echo "[2/${TOTAL}] Homebrew ready."
fi

# 4. Find or install Python 3.12+
find_python() {
  for cand in python3.13 python3.12 python3; do
    if command -v "${cand}" >/dev/null 2>&1; then
      if "${cand}" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
        command -v "${cand}"
        return 0
      fi
    fi
  done
  return 1
}

PYTHON_BIN="$(find_python || true)"
if [[ -z "${PYTHON_BIN}" ]]; then
  echo "[3/${TOTAL}] Installing Python 3.13 via Homebrew..."
  brew install python@3.13
  PYTHON_BIN="$(find_python)"
fi
echo "[3/${TOTAL}] Using Python: $(${PYTHON_BIN} --version) (${PYTHON_BIN})"

# 5. Check/Install FFmpeg
if ! command -v ffmpeg >/dev/null 2>&1 && [[ ! -x "/opt/homebrew/opt/ffmpeg/bin/ffmpeg" ]]; then
  echo "[4/${TOTAL}] Installing FFmpeg via Homebrew (this can take several minutes)..."
  brew install ffmpeg
else
  echo "[4/${TOTAL}] FFmpeg ready."
fi

# 6. Create virtualenv, install dependencies, and prepare .env
echo "[5/${TOTAL}] Setting up Python virtual environment and dependencies..."
if [[ ! -d "${PROJECT_DIR}/.venv" ]]; then
  "${PYTHON_BIN}" -m venv "${PROJECT_DIR}/.venv"
fi
"${PROJECT_DIR}/.venv/bin/pip" install --upgrade pip >/dev/null
"${PROJECT_DIR}/.venv/bin/pip" install -e "${PROJECT_DIR}"
# Best-effort C-accelerated Telegram decryption for faster streaming
"${PROJECT_DIR}/.venv/bin/pip" install cryptg >/dev/null 2>&1 || true

if [[ ! -f "${PROJECT_DIR}/.env" && -f "${PROJECT_DIR}/.env.example" ]]; then
  cp "${PROJECT_DIR}/.env.example" "${PROJECT_DIR}/.env"
  chmod 600 "${PROJECT_DIR}/.env"
  echo "Created .env from .env.example (optional: add TMDB_API_KEY in .env or in Settings)."
fi

# 7. Build TeleFlix.app, install to /Applications, and start immediately
if [[ "$(uname -s)" == "Darwin" ]]; then
  echo "[6/${TOTAL}] Building TeleFlix.app and installing into /Applications..."
  # An open TeleFlix keeps running the old version until it's quit and opened again.
  WAS_OPEN=0
  if pgrep -xq TeleFlix; then WAS_OPEN=1; fi
  chmod +x "${PROJECT_DIR}/macos/build_app.sh"
  "${PROJECT_DIR}/macos/build_app.sh"
  rm -rf "/Applications/TeleFlix.app"
  cp -R "${PROJECT_DIR}/TeleFlix.app" "/Applications/TeleFlix.app"

  echo "[7/${TOTAL}] Launching TeleFlix (starts http://127.0.0.1:8000 automatically)..."
  if [[ "${1:-}" == "--web" ]]; then
    mkdir -p "${PROJECT_DIR}/data"
    nohup "${PROJECT_DIR}/.venv/bin/uvicorn" app.main:app --host 0.0.0.0 --port 8000 >"${PROJECT_DIR}/data/server.log" 2>&1 &
    sleep 2
    open "http://127.0.0.1:8000"
  else
    open "/Applications/TeleFlix.app"
  fi

  echo ""
  echo "✅ TeleFlix is installed and running!"
  echo "   • Next time, open TeleFlix from your Applications folder, Launchpad or Spotlight."
  echo "   • Web UI: http://127.0.0.1:8000"
  echo "   • App:    /Applications/TeleFlix.app"
  echo "   • Repo:   ${PROJECT_DIR}"
  if [[ "${WAS_OPEN}" == "1" ]]; then
    echo ""
    echo "   TeleFlix was already open. Quit it (Cmd + Q) and open it again to use the new version."
  fi
else
  echo "[6/${TOTAL}] Starting TeleFlix server on http://0.0.0.0:8000..."
  mkdir -p "${PROJECT_DIR}/data"
  nohup "${PROJECT_DIR}/.venv/bin/uvicorn" app.main:app --host 0.0.0.0 --port 8000 >"${PROJECT_DIR}/data/server.log" 2>&1 &
  echo "✅ TeleFlix is running at http://127.0.0.1:8000 (logs: ${PROJECT_DIR}/data/server.log)"
fi
