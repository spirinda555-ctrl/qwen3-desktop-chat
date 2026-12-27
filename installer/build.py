#!/usr/bin/env python3
"""Build the Windows installer and portable ZIP from an explicit list of public files."""
import argparse
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = "1.1.0"
ROOT_FILES = [
    ".gitignore", "LICENSE", "README.md", "README.ru.md",
    "launch_qwen_app.vbs", "qwen_app.ico", "qwen_app.py", "qwen_ui.html",
    "requirements.txt", "run-chat-app.bat", "setup.bat",
]

def public_files():
    files = [ROOT / name for name in ROOT_FILES]
    files += sorted((ROOT / "skills").glob("*.md"))
    # Documentation images are hosted in the GitHub repository to keep downloads small.
    files += [ROOT / "installer" / "installer.nsi", ROOT / "installer" / "start.vbs", ROOT / "installer" / "build.py"]
    for f in files:
        if not f.is_file():
            raise SystemExit(f"Missing file: {f.relative_to(ROOT)}")
    return files

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=str(ROOT / "installer" / "output"))
    args = parser.parse_args()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    files = public_files()
    archive = output / f"qwen3-desktop-chat-v{VERSION}.zip"
    exe = output / f"qwen3-desktop-chat-setup-v{VERSION}.exe"

    with tempfile.TemporaryDirectory(prefix="qwen-build-") as tmp:
        stage = Path(tmp)
        for f in files:
            dst = stage / f.relative_to(ROOT)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dst)
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for f in files:
                rel = f.relative_to(ROOT).as_posix()
                z.write(stage / rel, f"qwen3-desktop-chat-v{VERSION}/{rel}")
        makensis = shutil.which("makensis")
        if not makensis:
            raise SystemExit("makensis not found. Install NSIS.")
        subprocess.run([
            makensis, "-V2", "-WX",
            f"-DSTAGEDIR={stage}",
            f"-DOUTFILE={exe}",
            str(ROOT / "installer" / "installer.nsi"),
        ], check=True, cwd=ROOT / "installer")
    for f in (exe, archive):
        print(f"{f} ({f.stat().st_size} bytes)")

if __name__ == "__main__":
    main()
