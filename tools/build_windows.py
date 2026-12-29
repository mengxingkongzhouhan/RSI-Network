"""Rebuild the isolated x86-64 Linux simulator for a Windows host.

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


def compile_scenario():
    zig = str(BUILD/"ziglang/zig.exe")
    env = dict(os.environ, ZIG_LOCAL_CACHE_DIR=str(BUILD/"zig-local"),
               ZIG_GLOBAL_CACHE_DIR=str(BUILD/"zig-global"))
    def cc(*args):
        sp.run([zig,"cc","-target","x86_64-linux-gnu",*args],cwd=BUILD,env=env,check=True)
    inc = "sys/usr/include"
    headers = []
    for sub in ("c++/12","x86_64-linux-gnu/c++/12","x86_64-linux-gnu",""):
        headers += ["-isystem",inc+"/"+sub]
    cc("-O2","-DRSI_GUEST","-std=c++17","-nostdinc++",*headers,"-c","../../ns3/network-rsi.cc","-o","scenario.o")
    lib = "sys/usr/lib/x86_64-linux-gnu/"
    glib = "sys/lib/x86_64-linux-gnu/"
    cc("-nostdlib","-no-pie",lib+"crt1.o",lib+"crti.o","scenario.o",
       *(lib+"libns3-"+m+".so.37" for m in ("point-to-point","network","stats","core")),
       lib+"libstdc++.so.6.0.30",glib+"libgcc_s.so.1",glib+"libm.so.6",glib+"libc.so.6",
       lib+"crtn.o","-o","scenario")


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
        raise SystemExit("For native Linux use bash tools/build_linux.sh")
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
    compile_scenario()
    sp.run([sys.executable,str(ROOT/"tools/make_guest.py"),str(BUILD)],check=True)
    print("Ready:",GUEST)


if __name__ == "__main__":
    main()
