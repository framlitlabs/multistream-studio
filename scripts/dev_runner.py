"""Live hot-reload development runner for MultiStream Studio Pro.

Watches local Python modules for edits and automatically restarts the desktop
app cleanly (~1s) whenever changes pass syntax validation, so UI & feature
updates appear live without rebuilding the PyInstaller .exe each time.
"""

from __future__ import annotations

import os
import py_compile
import subprocess
import sys
import time

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENTRY_SCRIPT = os.path.join(PROJECT_DIR, "main.py")
POLL_INTERVAL_S = 0.5
DEBOUNCE_S = 0.25

def _watch_files() -> list[str]:
    package = os.path.join(PROJECT_DIR, "multistream")
    return ["main.py"] + [
        os.path.join("multistream", f) for f in sorted(os.listdir(package)) if f.endswith(".py")
    ]


def _snapshot_mtimes() -> dict[str, float]:
    """Capture last-modified timestamps for all watched source files."""
    mtimes: dict[str, float] = {}
    for name in _watch_files():
        path = os.path.join(PROJECT_DIR, name)
        try:
            mtimes[name] = os.stat(path).st_mtime
        except OSError:
            mtimes[name] = 0.0
    return mtimes


def _all_files_compile() -> tuple[bool, str]:
    """Verify syntax across watched modules before restarting the live window."""
    for name in _watch_files():
        path = os.path.join(PROJECT_DIR, name)
        if not os.path.isfile(path):
            continue
        try:
            py_compile.compile(path, doraise=True)
        except py_compile.PyCompileError as exc:
            return False, f"{name}: {exc.msg}"
    return True, ""


def _launch_app() -> subprocess.Popen[bytes]:
    """Start MultiStream Studio Pro directly from local Python source."""
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.Popen(
        [sys.executable, ENTRY_SCRIPT],
        cwd=PROJECT_DIR,
        env=env,
    )


def _stop_app(proc: subprocess.Popen[bytes] | None) -> None:
    """Terminate the running preview window cleanly before reload or exit."""
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=2.5)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=1.0)
        except Exception:
            pass
    except Exception:
        pass


def main() -> int:
    print("=" * 56)
    print("  MultiStream Studio Pro - Local Live Preview Mode")
    print("=" * 56)
    print(f"Watching directory: {PROJECT_DIR}")
    print("Any saved edit to .py files will auto-reload the window.")
    print("Close the app window (or press Ctrl+C) to exit.\n")

    last_mtimes = _snapshot_mtimes()
    proc: subprocess.Popen[bytes] | None = _launch_app()
    waiting_on_error = False

    try:
        while True:
            time.sleep(POLL_INTERVAL_S)

            # Check if user closed the app cleanly or it exited on error
            if proc is not None and proc.poll() is not None:
                code = proc.returncode
                proc = None
                if code == 0 and not waiting_on_error:
                    print("[INFO] App window closed cleanly. Exiting live preview.")
                    return 0
                print(
                    f"[WARN] App exited (code {code}). Waiting for file save to reload..."
                )

            current_mtimes = _snapshot_mtimes()
            changed = [
                name
                for name, mtime in current_mtimes.items()
                if mtime != last_mtimes.get(name, 0.0)
            ]
            if current_mtimes == last_mtimes:
                continue

            changed.extend(name for name in last_mtimes if name not in current_mtimes)
            # Debounce multi-file saves before validating & restarting
            time.sleep(DEBOUNCE_S)
            current_mtimes = _snapshot_mtimes()
            last_mtimes = current_mtimes

            ok, err_msg = _all_files_compile()
            if not ok:
                waiting_on_error = True
                print(f"[SKIP] Syntax error detected ({err_msg}). Keeping current state.")
                continue

            waiting_on_error = False
            print(f"[RELOAD] Change detected in: {', '.join(changed)} -> Restarting UI...")
            _stop_app(proc)
            proc = _launch_app()
    except KeyboardInterrupt:
        print("\n[INFO] Stopping live preview...")
        _stop_app(proc)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
