"""Isolated QEMU guest for the Windows UB runner."""

import os
import subprocess
import tempfile
from pathlib import Path

from network_rsi.core.paths import ROOT

VM = ROOT / ".local/guest"


def cpio(entries):
    # Linux 'newc' format, aligned to 4 bytes.
    data = bytearray()
    for i, (name, mode, content) in enumerate([*entries, ("TRAILER!!!", 0, b"")], 1):
        path = name.encode() + b"\0"
        fields = (i, mode, 0, 0, 1, 0, len(content), 0, 0, 0, 0, len(path), 0)
        data.extend(b"070701" + b"".join(b"%08x" % v for v in fields))
        data.extend(path)
        data.extend(bytes(-len(data) % 4))
        data.extend(content)
        data.extend(bytes(-len(data) % 4))
    data.extend(bytes(-len(data) % 512))
    return data


def boot_text(image, timeout, memory=256):
    with tempfile.TemporaryDirectory(dir=VM) as td:
        initrd = Path(td) / "batch.cpio"
        initrd.write_bytes(image)
        qemu = VM / "qemu" / "qemu-system-x86_64.exe"
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "SYSTEMROOT",
                "WINDIR",
                "TEMP",
                "TMP",
                "PATH",
                "USERPROFILE",
                "APPDATA",
                "LOCALAPPDATA",
            }
        }
        cmd = [
            str(qemu),
            "-machine",
            "pc,accel=tcg",
            "-cpu",
            "max",
            "-m",
            str(memory),
            "-display",
            "none",
            "-nic",
            "none",
            "-monitor",
            "none",
            "-serial",
            "stdio",
            "-nodefaults",
            "-no-reboot",
            "-kernel",
            str(VM / "kernel"),
            "-initrd",
            str(initrd),
            "-append",
            "console=ttyS0 quiet panic=1 rdinit=/init random.trust_cpu=on",
        ]
        p = subprocess.run(
            cmd,
            cwd=qemu.parent,
            capture_output=True,
            env=env,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    output = p.stdout.decode("utf-8", "replace").replace("\r", "")
    return p.returncode, output, p.stderr
