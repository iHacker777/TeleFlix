from __future__ import annotations

import logging
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import uvicorn
import webview

from app.config import _default_app_root
from app.main import create_app

PORT = 8000
BASE_URL = f"http://127.0.0.1:{PORT}"
HEALTH_URL = f"{BASE_URL}/api/health"


def _configure_frozen_logging() -> None:
    """Redirect stdout/stderr to a log file when running under a windowed Windows `.exe`."""
    app_root = _default_app_root()
    data_dir = app_root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    log_path = data_dir / "server.log"

    if sys.stdout is None or sys.stderr is None:
        log_fh = open(log_path, "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        if sys.stdout is None:
            sys.stdout = log_fh  # type: ignore[assignment]
        if sys.stderr is None:
            sys.stderr = log_fh  # type: ignore[assignment]

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8")],
        force=True,
    )


def _server_is_healthy(timeout: float = 0.8) -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def main() -> None:
    _configure_frozen_logging()

    started_server: uvicorn.Server | None = None
    server_thread: threading.Thread | None = None

    if not _server_is_healthy():
        app = create_app()
        config = uvicorn.Config(
            app,
            host="0.0.0.0",
            port=PORT,
            log_config=None,
            access_log=False,
        )
        started_server = uvicorn.Server(config)
        server_thread = threading.Thread(target=started_server.run, daemon=True)
        server_thread.start()

        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if _server_is_healthy():
                break
            time.sleep(0.15)

    window = webview.create_window(
        "TeleFlix",
        BASE_URL,
        width=1360,
        height=860,
        min_size=(900, 620),
        background_color="#0b0b0f",
        text_select=True,
    )

    def _on_closed() -> None:
        if started_server is not None:
            started_server.should_exit = True

    window.events.closed += _on_closed

    storage_dir = str(_default_app_root() / "webview")
    os.makedirs(storage_dir, exist_ok=True)
    webview.start(private_mode=False, storage_path=storage_dir, debug=False)

    if started_server is not None:
        started_server.should_exit = True
    if server_thread is not None and server_thread.is_alive():
        server_thread.join(timeout=4.0)


if __name__ == "__main__":
    main()
