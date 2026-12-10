"""Run the native window or exercise the packaged pipeline with --self-test."""
import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app import proc
from app.paths import DIRS


@contextmanager
def instance(data):
    with (data / "instance.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            (data / "focus").touch()
            yield False
        else:
            yield True


def smoke(base, token, work, settings, jobs=None):
    import httpx
    from app.main import js_runtime_status
    runtime = js_runtime_status(settings.deno_path, settings.node_path)
    if not runtime:
        # Without it YouTube downloads crawl or lose formats: fail the build, don't ship it.
        raise RuntimeError(f"JavaScript runtime for yt-dlp does not run (deno={settings.deno_path})")
    logging.info("JavaScript runtime: %s", runtime)
    clip = Path(work) / "smoke.mkv"
    proc.run([settings.ffmpeg_path, "-v", "error", "-f", "lavfi", "-i",
              "testsrc2=size=320x180:rate=25", "-f", "lavfi", "-i", "sine=frequency=440",
              "-t", "2", "-c:v", "mpeg4", "-c:a", "pcm_s16le", str(clip)], check=True)
    with httpx.Client(base_url=base, headers={"X-Desktop-Token": token}, trust_env=False) as client:
        with clip.open("rb") as inp:
            response = client.post("/api/jobs", files={"file": (clip.name, inp)}, data={"format": "mp4"})
        response.raise_for_status()
        route = "/api/jobs/" + response.json()["id"]
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            job = client.get(route).json()
            if job["status"] == "done":
                report = job["report"]
                downloaded = client.get(route + "/download")
                downloaded.raise_for_status()
                if report["checks_total"] == report["checks_passed"] > 0:
                    if jobs is not None:
                        _smoke_native_save(jobs, job["id"], downloaded.content, work)
                    logging.info("Smoke passed: %s", report)
                    return
            if job["status"] in ("error", "cancelled"):
                raise RuntimeError(job["error"])
            time.sleep(0.15)
        raise TimeoutError("Smoke conversion timed out")


def _smoke_native_save(jobs, job_id, expected, work):
    """Save through the desktop bridge (the code behind the Save button) into a temp folder."""
    from desktop.bridge import Bridge
    folder = Path(work) / "Saved Here"
    bridge = Bridge(jobs, {})
    bridge._prefs = {"ask": False, "folder": str(folder)}  # never touch the user's settings
    saved = Path(bridge.save_output(job_id))
    if saved.parent != folder or saved.read_bytes() != expected:
        raise RuntimeError(f"Native save wrote the wrong file: {saved}")
    logging.info("Native save passed: %s", saved)


def window_loop(app, base, token, health):
    import webview
    from desktop.bridge import Bridge
    from app.ytdlp_update import check
    bridge = Bridge(app.state.jobs, health)
    geometry = bridge._prefs.get("geometry", {})
    window = webview.create_window("Media Converter", base + "/#desktop=" + token,
                                   js_api=bridge, min_size=(560, 720),
                                   background_color="#0B0C0E", **geometry)
    bridge._window = window
    stop = threading.Event()
    def closing():
        bridge._persist(geometry=dict(width=window.width, height=window.height, x=window.x, y=window.y))
    def focus_loop():
        threading.Thread(target=check, daemon=True).start()
        signal = DIRS.user_data_path / "focus"
        while not stop.wait(0.4):
            if signal.exists():
                signal.unlink(missing_ok=True)
                window.restore()
                window.show()
    window.events.closing += closing
    try:
        webview.start(focus_loop, gui="edgechromium" if os.name == "nt" else "cocoa")
    finally:
        stop.set()


def launch(self_test):
    import uvicorn
    from app.ytdlp_update import activate
    activate()
    cache = DIRS.user_cache_path / "work"
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as work, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host = "127.0.0.1:" + str(sock.getsockname()[1])
        token = secrets.token_urlsafe(32)
        os.environ.update(DESKTOP_MODE="1", DESKTOP_HOST=host, DESKTOP_TOKEN=token, WORK_DIR=work)
        from app.main import app
        server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        base = "http://" + host
        req = Request(base + "/api/health", headers={"X-Desktop-Token": token})
        try:
            deadline = time.monotonic() + 45
            while True:
                try:
                    with urlopen(req, timeout=35) as response:
                        health = json.load(response)
                    break
                except HTTPError as exc:
                    if exc.code != 503 or self_test:
                        raise
                    health = json.load(exc)
                    break
                except URLError:
                    if not thread.is_alive() or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)
            if self_test:
                smoke(base, token, work, app.state.settings, app.state.jobs)
            else:
                window_loop(app, base, token, health)
        finally:
            server.should_exit = True
            thread.join()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    for path in (DIRS.user_data_path, DIRS.user_log_path):
        path.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, handlers=[RotatingFileHandler(
        DIRS.user_log_path / "converter.log", maxBytes=1000000, backupCount=2, encoding="utf8")])
    try:
        if args.self_test:
            launch(True)
        else:
            with instance(DIRS.user_data_path) as first:
                if first:
                    launch(False)
        return 0
    except Exception:
        logging.exception("Desktop launch failed")
        if os.name == "nt" and not args.self_test:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, "See converter.log in " + str(DIRS.user_log_path) +
                "\nWebView2 runtime: https://developer.microsoft.com/microsoft-edge/webview2/", "Media Converter", 16)
        return 1


if __name__ == "__main__":
    sys.exit(main())
