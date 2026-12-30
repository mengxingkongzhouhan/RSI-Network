"""Run a batch in a disposable Linux guest. No NIC, shared folders or persistent disk."""
from contextlib import contextmanager
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from network_rsi.executors.simulator import VM


DEFAULT_IMAGE = VM / "ns3ub.cpio"
DEFAULT_MEMORY = 1024
_ACTIVE_IMAGE = DEFAULT_IMAGE
_ACTIVE_MEMORY = DEFAULT_MEMORY


@contextmanager
def use_guest(image, *, memory=DEFAULT_MEMORY):
    """Select the initramfs used by this process's guest runs.

    The runner dispatches candidates sequentially; worker threads inside
    ``measure`` inherit the same process-wide selection.
    """
    global _ACTIVE_IMAGE, _ACTIVE_MEMORY
    previous = _ACTIVE_IMAGE, _ACTIVE_MEMORY
    _ACTIVE_IMAGE, _ACTIVE_MEMORY = Path(image), int(memory)
    try:
        yield
    finally:
        _ACTIVE_IMAGE, _ACTIVE_MEMORY = previous


def cpio(entries):
    # Linux 'newc' format, aligned to 4 bytes.
    data = bytearray()
    for i,(name,mode,content) in enumerate([*entries,("TRAILER!!!",0,b"")],1):
        path = name.encode()+b"\0"
        fields = (i,mode,0,0,1,0,len(content),0,0,0,0,len(path),0)
        data.extend(b"070701" + b"".join(b"%08x" % v for v in fields))
        data.extend(path)
        data.extend(bytes(-len(data)%4))
        data.extend(content)
        data.extend(bytes(-len(data)%4))
    data.extend(bytes(-len(data)%512))
    return data


def run_guest(batch, *, moe_data=None, controller=None):
    def valid(line):
        if line == ["-1"]:  # L0/L1 topology and port probes
            return True
        return len(line) == 11 and all(
            re.fullmatch(r"[0-9.+eE-]{1,32}", x) for x in line)

    extra = []
    if moe_data is not None:
        if batch != [["-2"]] or not re.fullmatch(rb"[0-9 \n]+", moe_data):
            raise ValueError("invalid MoE trace")
        extra.append(("moe.dat", 0o100400, moe_data))
    elif not all(valid(line) for line in batch):
        raise ValueError("invalid simulator arguments")
    if controller is not None:
        if not moe_data or not moe_data.startswith(b"0 0 ") or not controller.startswith(b"\x7fELF"):
            raise ValueError("expected Linux controller and matching policy trace")
        extra.append(("controller", 0o100555, controller))
    jobs = "".join(" ".join(line)+"\n" for line in batch).encode()
    try:
        image = _ACTIVE_IMAGE.read_bytes()
    except FileNotFoundError as exc:
        raise RuntimeError(f"Missing guest {_ACTIVE_IMAGE}; run tools/build_ns3_ub.py first") from exc
    image += cpio([("jobs",0o100400,jobs), *extra])
    return boot(
        image,
        len(batch),
        120 if controller else 300 if extra else 25+10*len(batch),
        memory=_ACTIVE_MEMORY,
    )


def boot_text(image, timeout, memory=256):
    with tempfile.TemporaryDirectory(dir=VM) as td:
        initrd=Path(td)/"batch.cpio"
        initrd.write_bytes(image)
        qemu=VM/"qemu"/"qemu-system-x86_64.exe"
        env={k:v for k,v in os.environ.items() if k.upper() in
             {"SYSTEMROOT","WINDIR","TEMP","TMP","PATH","USERPROFILE","APPDATA","LOCALAPPDATA"}}
        cmd=[str(qemu),"-machine","pc,accel=tcg","-cpu","max","-m",str(memory),
             "-display","none","-nic","none","-monitor","none","-serial","stdio",
             "-nodefaults","-no-reboot","-kernel",str(VM/"kernel"),"-initrd",str(initrd),
             "-append","console=ttyS0 quiet panic=1 rdinit=/init random.trust_cpu=on"]
        p=subprocess.run(cmd,cwd=qemu.parent,capture_output=True,env=env,
                         timeout=timeout,stdin=subprocess.DEVNULL)
    output=p.stdout.decode("utf-8","replace").replace("\r","")
    return p.returncode, output, p.stderr


def boot(image, count, timeout, memory=256):
    code, output, stderr = boot_text(image, timeout, memory=memory)
    rows=[json.loads(line) for line in output.splitlines() if line.startswith('{"sent":')]
    if code or len(rows)!=count or "BATCH_OK" not in output:
        raise RuntimeError(f"Linux VM failed ({code}): {output[-750:]} {stderr[-400:]!r}")
    return rows
