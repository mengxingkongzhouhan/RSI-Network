"""Bootstrap the pinned Windows-host guest toolchain, kernel and sysroot.

Requires Python 3.12 and 7-Zip. No installer is run; downloads stay in .local.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT/".local/linux"
GUEST = ROOT/".local/guest"
LOCK = json.loads((ROOT/"tools/windows-lock.json").read_text(encoding="utf8"))


def download(name, spec):
    dest = BUILD/name
    if not dest.exists():
        print("Downloading",name,flush=True)
        temp = dest.with_suffix(".part")
        with urllib.request.urlopen(spec["url"],timeout=120) as src, temp.open("wb") as output:
            shutil.copyfileobj(src,output)
        if hashlib.sha256(temp.read_bytes()).hexdigest()!=spec["sha256"]:
            raise RuntimeError(f"Hash changed: {name}. Check the upstream version before updating the lock.")
        temp.replace(dest)
    if hashlib.sha256(dest.read_bytes()).hexdigest()!=spec["sha256"]:
        raise RuntimeError(f"Wrong file in local cache: {dest}")
    return dest


def unpack_deb(src):
    # Extract regular files only. Debian symlinks are not needed on Windows.
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        sp.run(["tar.exe","-xf",str(src),"-C",tmp],check=True)
        with tarfile.open(next(Path(tmp).glob("data.tar.*"))) as tf:
            for item in tf:
                if item.isfile():
                    tf.extract(item,BUILD/"sys",filter="data")


def find_7zip():
    candidates = [
        os.environ.get("SEVEN_ZIP_PATH"),
        shutil.which("7z.exe"),
        shutil.which("7z"),
    ]
    for name in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        root = os.environ.get(name)
        if root:
            candidates.append(str(Path(root) / "7-Zip" / "7z.exe"))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(str(Path(local) / "Programs" / "7-Zip" / "7z.exe"))
    return next((path for path in candidates if path and Path(path).is_file()), None)


def main():
    if sys.platform!="win32":
        raise SystemExit("This host bootstrap is for Windows x64 only")
    BUILD.mkdir(parents=True,exist_ok=True)
    seven = find_7zip()
    if not seven:
        raise SystemExit("Install 7-Zip or add its folder to PATH first")
    for name,spec in LOCK.items():
        p = download(name,spec)
        if p.suffix==".deb":
            unpack_deb(p)
        if name=="zig.whl" and not (BUILD/"ziglang/zig.exe").exists():
            with zipfile.ZipFile(p) as z:
                z.extractall(BUILD)
        if name=="qemu.full" and not (GUEST/"qemu/qemu-system-x86_64.exe").exists():
            sp.run([seven,"x",str(p),"-o"+str(GUEST/"qemu"),"qemu-system-x86_64.exe",
                    "*.dll","share\\*","-y"],check=True)
    GUEST.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(BUILD/"virt",GUEST/"kernel")
    print("Ready:",GUEST)


if __name__ == "__main__":
    main()
