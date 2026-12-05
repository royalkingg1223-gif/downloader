import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, copy_metadata, collect_submodules

root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from app import __version__

datas = [(str(root/"static"), "static"), (str(root/"build/bin"), "bin"),
         (str(root/"static/licenses"), "LICENSES")]
hidden = collect_submodules("uvicorn")
for package in ("yt_dlp_ejs", "webview"):
    data, libs, imports = collect_all(package)
    datas.extend(data)
    hidden.extend(imports)
for package in ("yt-dlp", "yt-dlp-ejs", "opentelemetry-api"):
    datas.extend(copy_metadata(package))
a = Analysis([str(root/"desktop/main.py")], pathex=[str(root)], datas=datas,
             hiddenimports=hidden, excludes=["pytest","tkinter","PyQt5","PySide6"])
pyz = PYZ(a.pure)
icon = str(root/"build"/("app.ico" if sys.platform == "win32" else "app.icns"))
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MediaConverter", console=False, icon=icon)
coll = COLLECT(exe, a.binaries, a.datas, name="MediaConverter")
if sys.platform == "darwin":
    bundle = BUNDLE(coll, name="Media Converter.app", icon=icon, bundle_identifier="lab.scaleone.mediaconverter",
                    info_plist={"CFBundleShortVersionString": __version__, "CFBundleVersion": __version__,
                                "NSHumanReadableCopyright": "Scale One Lab"})
