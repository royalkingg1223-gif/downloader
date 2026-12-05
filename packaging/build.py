import subprocess
import sys
from pathlib import Path

from fetch_binaries import fetch
from icons import generate

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    fetch()
    generate(ROOT)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "packaging/app.spec"], cwd=ROOT, check=True)
