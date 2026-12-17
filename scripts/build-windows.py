"""Build and test the portable Windows x64 release with a clean runtime PATH."""
import hashlib
import os
from pathlib import Path
import platform
import subprocess
import sys
import zipfile


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


def main():
    if sys.platform != "win32" or platform.machine().lower() != "amd64" or sys.maxsize <= 2**32:
        raise SystemExit("Build on x64 Windows with x64 Python.")
    os.chdir(ROOT)
    os.environ["PYINSTALLER_CONFIG_DIR"] = str(ROOT / "build" / "pyinstaller-cache")
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--onefile", "--console", "--name", "LineBackup",
        "--specpath", "build", "--noupx", "--add-data", f"{ROOT / 'ui'}:ui",
        "--add-data", f"{ROOT / 'LICENSE'}:.", "--recursive-copy-metadata", "pymobiledevice3",
        "--collect-data", "pymobiledevice3", "--exclude-module", "IPython", "--exclude-module", "pytest",
        str(ROOT / "app.py"),
    ], check=True)
    app = DIST / "LineBackup.exe"
    subprocess.run([app, "--self-test"], check=True, timeout=120)
    subprocess.run([sys.executable, "scripts/smoke.py", app], check=True, timeout=180)
    package = DIST / "LineBackup-Windows-x64.zip"
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.write(app, app.name)
        for name in ("README.md", "PRIVACY.md", "VERSION", "LICENSE"):
            bundle.write(ROOT / name, name)
    with package.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    package.with_suffix(".zip.sha256").write_text(f"{checksum}  {package.name}\n", encoding="ascii", newline="\n")
    print(f"Verified {package.name}  {checksum}")


if __name__ == "__main__":
    main()
