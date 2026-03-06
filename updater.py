"""
Data path management and background update checks.

Data precedence at runtime:
  1. %APPDATA%/AL_Cost_of_Living/   - user's working copy (writable; auto-updated)
  2. Bundled data inside the .exe   - read-only fallback

TO ENABLE AUTO-UPDATES
──────────────────────
1. Create a public GitHub repository.
2. Commit data/expenses_al_counties.json and data/household_scenarios.json there.
3. Create an update_manifest.json at the repo root (use the template included
   in this project) and commit it.
4. Set UPDATE_MANIFEST_URL below to the raw GitHub URL of that manifest, e.g.:
     https://raw.githubusercontent.com/YOUR_ORG/YOUR_REPO/main/update_manifest.json
5. Rebuild the executable with build.bat.

The app will silently check for updated data on every launch and apply it
automatically. App-version updates show a one-time download prompt.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable

# ── Configuration ──────────────────────────────────────────────────────────────

APP_NAME = "AL_Cost_of_Living"
APP_VERSION = "1.0.0"

# Set this to enable automatic data + app-version updates.
# Leave empty to disable all update checks.
UPDATE_MANIFEST_URL = ""

# ── Internals ──────────────────────────────────────────────────────────────────

_DATA_FILES = ["expenses_al_counties.json", "household_scenarios.json"]
_HTTP_TIMEOUT = 6  # seconds — short so a slow connection doesn't block startup


def get_app_data_dir() -> Path:
    """Return the writable user data directory, creating it if needed."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home()))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    d = base / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_bundled_data_dir() -> Path:
    """Return the read-only bundled data directory (works in dev and frozen exe)."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "data"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent / "data"


def get_resource_path(filename: str) -> Path:
    """Return path to a bundled resource (logo, etc.) that is never user-modified."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / filename  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent / filename


def get_data_path(filename: str) -> Path:
    """
    Return the path to a data file.
    Prefers the AppData copy (may be newer) over the bundled copy.
    Always call ensure_user_data() before this to guarantee the AppData copy exists.
    """
    user_copy = get_app_data_dir() / filename
    if user_copy.exists():
        return user_copy
    return get_bundled_data_dir() / filename


def get_user_data_path(filename: str) -> Path:
    """Return the writable AppData path for saving user edits."""
    return get_app_data_dir() / filename


def ensure_user_data() -> None:
    """
    On first run, copy bundled data files to AppData so the app has a
    writable working copy for edits and auto-updates.
    Safe to call on every launch — skips files that already exist.
    """
    user_dir = get_app_data_dir()
    bundled_dir = get_bundled_data_dir()
    for name in _DATA_FILES:
        user_file = user_dir / name
        if not user_file.exists():
            src = bundled_dir / name
            if src.exists():
                user_file.write_bytes(src.read_bytes())


def check_for_updates(on_message: Callable[[str], None]) -> None:
    """
    Start a background thread that checks for updated data files and a newer
    app version.  Non-blocking — returns immediately.

    on_message(text) is called (on the background thread) with:
      • A non-empty string if something happened (data updated, app update available).
      • An empty string is never passed.

    The caller is responsible for marshalling on_message back to the UI thread
    (e.g. via root.after(0, ...)) before touching any tkinter widgets.
    """
    if not UPDATE_MANIFEST_URL:
        return

    def _worker() -> None:
        # ── 1. Fetch the manifest ──────────────────────────────────────────────
        try:
            with urllib.request.urlopen(UPDATE_MANIFEST_URL, timeout=_HTTP_TIMEOUT) as resp:
                manifest: dict = json.loads(resp.read().decode())
        except Exception:
            return  # No internet, server down, bad JSON — fail silently.

        # ── 2. Compare data version ────────────────────────────────────────────
        remote_data_version: str = manifest.get("data_version", "")
        user_dir = get_app_data_dir()
        local_manifest_path = user_dir / "update_manifest.json"

        local_data_version = ""
        if local_manifest_path.exists():
            try:
                local_data_version = json.loads(local_manifest_path.read_text()).get("data_version", "")
            except Exception:
                pass

        if remote_data_version and remote_data_version > local_data_version:
            # ── 3. Download updated data files ─────────────────────────────────
            updated: list[str] = []
            for name, url in manifest.get("files", {}).items():
                if name not in _DATA_FILES:
                    continue
                try:
                    with urllib.request.urlopen(url, timeout=_HTTP_TIMEOUT) as resp:
                        content = resp.read()
                    json.loads(content)  # Validate before saving
                    (user_dir / name).write_bytes(content)
                    updated.append(name)
                except Exception:
                    pass

            if updated:
                try:
                    local_manifest_path.write_text(json.dumps(manifest, indent=2))
                except Exception:
                    pass
                on_message(
                    f"County data updated ({remote_data_version}). "
                    "Restart the app to apply the latest data."
                )

        # ── 4. Check app version ───────────────────────────────────────────────
        remote_app_version: str = manifest.get("app_version", "")
        download_url: str = manifest.get("app_download_url", "")
        release_notes: str = manifest.get("release_notes", "")

        if remote_app_version and remote_app_version > APP_VERSION and download_url:
            on_message(
                f"__APP_UPDATE__{remote_app_version}|{download_url}|{release_notes}"
            )

    threading.Thread(target=_worker, daemon=True).start()


def parse_app_update_message(msg: str) -> tuple[str, str, str] | None:
    """
    If msg is an app-update notification, return (version, url, notes).
    Otherwise return None.
    """
    if not msg.startswith("__APP_UPDATE__"):
        return None
    parts = msg[len("__APP_UPDATE__"):].split("|", 2)
    version = parts[0] if len(parts) > 0 else ""
    url = parts[1] if len(parts) > 1 else ""
    notes = parts[2] if len(parts) > 2 else ""
    return version, url, notes
