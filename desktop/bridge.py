import json
import os
import shutil
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

from app import __version__, proc
from app.paths import DIRS
from app.presets import SUPPORTED_FORMATS, QUALITY_LIMITS
from app.acquire import sanitize_title


def load_preferences():
    try:
        return json.loads((DIRS.user_data_path / "settings.json").read_text("utf8"))
    except (OSError, ValueError):
        return {}


class Bridge:
    def __init__(self, jobs, health):
        self._jobs = jobs
        self._health = health
        self._window = None
        self._prefs = load_preferences()
        self._lock = threading.RLock()
        self._picked = None
        self._saved = set()

    def _persist(self, **changes):
        with self._lock:
            self._prefs.update(changes)
            dest = DIRS.user_data_path / "settings.json"
            tmp = dest.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._prefs), "utf8")
            tmp.replace(dest)

    def _dialog(self, kind, **options):
        from webview import FileDialog
        value = self._window.create_file_dialog(getattr(FileDialog, kind), **options)
        if value:
            return Path(value if isinstance(value, str) else value[0])

    def _ask(self):
        # New installs save straight to the chosen folder; "ask every time" is opt-in.
        return bool(self._prefs.get("ask", False))

    def app_info(self):
        info = {**self._health, **self._prefs, "version": __version__,
                "folder": self._prefs.get("folder", str(Path.home() / "Downloads")),
                "ask": self._ask(),
                "cookies": self._cookie().is_file(), "logs": str(DIRS.user_log_path),
                "data": str(DIRS.user_data_path), "home": str(Path.home()),
                "file_manager": "Finder" if sys.platform == "darwin" else "File Explorer"
                if os.name == "nt" else "folder"}
        encoders = getattr(self._jobs, "encoders", None)
        status = encoders.peek() if encoders is not None else None
        if status is not None:  # startup health may predate GPU detection
            info.update(encoder=status.encoder.label, encoder_hint=status.hint)
        return info

    def save_settings(self, fmt, quality, ask):
        if fmt not in SUPPORTED_FORMATS or quality not in {*QUALITY_LIMITS, "auto"}:
            raise ValueError("Invalid defaults")
        self._persist(format=fmt, quality=quality, ask=bool(ask))

    def pick_folder(self):
        path = self._dialog("FOLDER")
        if path:
            self._persist(folder=str(path))
        return self.app_info()["folder"]

    def _cookie(self):
        return DIRS.user_data_path / "secrets" / "youtube_cookies.txt"

    def cookies(self, clear=False):
        dest = self._cookie()
        if clear:
            dest.unlink(missing_ok=True)
        else:
            path = self._dialog("OPEN", file_types=("Cookies (*.txt)",))
            if path and path.resolve() != dest.resolve():
                dest.parent.mkdir(exist_ok=True, mode=0o700)
                tmp = dest.with_suffix(".tmp")
                shutil.copyfile(path, tmp)
                tmp.chmod(0o600)
                tmp.replace(dest)
        return dest.is_file()

    def pick_file(self):
        path = self._dialog("OPEN")
        if path:
            self._picked = path
            return {"native": True, "name": path.name, "size": path.stat().st_size}

    def submit_file(self, fmt, quality):
        path = self._picked
        if not path or fmt not in SUPPORTED_FORMATS or quality not in QUALITY_LIMITS:
            raise ValueError("Select a media file and format")
        if path.stat().st_size > self._jobs._settings.max_upload_bytes:
            raise ValueError("File exceeds the upload limit")
        jid, folder = self._jobs.create_job_dir()
        self._jobs.submit_upload_job(
            jid, folder, fmt, path, sanitize_title(path.stem), quality, source_is_temporary=False
        )
        return jid

    def save_output(self, job_id, choose=False):
        """Copy a validated output to the save folder; `choose` forces a Save dialog."""
        result = self._jobs.get_download_target(job_id)
        if not result or result[0] != "done":
            raise ValueError("Validated output is unavailable")
        _, source, name = result
        folder = Path(self.app_info()["folder"])
        ask = bool(choose) or self._ask()
        if not ask:
            folder.mkdir(parents=True, exist_ok=True)
        if ask:
            path = self._dialog("SAVE", directory=str(folder), save_filename=name)
            if not path:
                return None
        else:
            path = folder / name
            index = 1
            while True:
                try:
                    path.touch(exist_ok=False)
                    break
                except FileExistsError:
                    path = folder / f"{Path(name).stem} ({index}){Path(name).suffix}"
                    index += 1
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
                tmp = Path(out.name)
                with source.open("rb") as inp:
                    shutil.copyfileobj(inp, out)
            tmp.replace(path)
        except OSError:
            if not ask:
                path.unlink(missing_ok=True)
            raise
        finally:
            if "tmp" in locals():
                tmp.unlink(missing_ok=True)
        self._saved.add(str(path))
        return str(path)

    def reveal(self, path):
        if path not in self._saved:
            raise ValueError("Unknown output")
        proc.popen(["explorer.exe", "/select,", path] if os.name == "nt" else ["open", "-R", path])

    def open_logs(self):
        proc.popen(["explorer.exe" if os.name == "nt" else "open", str(DIRS.user_log_path)])

    def open_url(self, url):
        if urlsplit(url).scheme == "https":
            webbrowser.open(url)

    def update_now(self):
        from app.ytdlp_update import check
        return check(force=True)
