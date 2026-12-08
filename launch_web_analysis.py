#!/usr/bin/env python3
"""Start GitLab Health & Engineering Intelligence on http://localhost:5003 (local only, no telemetry).

    python launch_web_analysis.py            # starts the server and opens your browser
    python launch_web_analysis.py --no-open  # server only
"""

from __future__ import annotations

import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser

from gitlab_web.paths import PORT, ROOT

URL = f"http://localhost:{PORT}"


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _wait_until_up(timeout: float = 30.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"{URL}/_stcore/health", timeout=1):
                return True
        except OSError:
            time.sleep(0.5)
    return False


def main() -> int:
    if _port_in_use(PORT):
        print(
            f"\nAn instance is already listening on {URL}.\n"
            "Refresh your browser tab (stale Python modules auto-reload), or stop the old server "
            "first if you want a fresh process.\n"
        )
        if "--no-open" not in sys.argv:
            webbrowser.open(URL)
        return 0

    # headless = no first-run email prompt and no auto-open; we open the browser ourselves.
    cmd = [
        sys.executable, "-m", "streamlit", "run", str(ROOT / "web_app" / "Executive_Report.py"),
        "--server.port", str(PORT), "--server.address", "localhost", "--server.headless", "true",
        "--browser.gatherUsageStats", "false",
    ]
    proc = subprocess.Popen(cmd, cwd=str(ROOT))
    try:
        if _wait_until_up():
            print(f"\nGitLab Health & Engineering Intelligence: {URL}\n")
            if "--no-open" not in sys.argv:
                webbrowser.open(URL)
        return proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
