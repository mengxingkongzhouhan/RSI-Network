"""Run a batch in a disposable Linux guest. No NIC, shared folders or persistent disk."""
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from network_rsi.simulator import VM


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


def run_guest(batch):
    def valid(line):
        # Static routing jobs have 11 fields. IACC has a numeric header and
        # six fields per QP. Keep the guest's numeric-only input boundary.
        iacc = (18 <= len(line) <= 12 + 6*32 and line[0] == "0"
                and (len(line)-12) % 6 == 0)
        return (len(line) == 11 or iacc) and all(
            re.fullmatch(r"[0-9.+eE-]{1,32}", x) for x in line)

    if not all(valid(line) for line in batch):
        raise ValueError("invalid simulator arguments")
    jobs = "".join(" ".join(line)+"\n" for line in batch).encode()
    with tempfile.TemporaryDirectory(dir=VM) as td:
        initrd=Path(td)/"batch.cpio"
        initrd.write_bytes((VM/"base.cpio").read_bytes()+cpio([("jobs",0o100444,jobs)]))
        qemu=VM/"qemu"/"qemu-system-x86_64.exe"
        env={k:v for k,v in os.environ.items() if k.upper() in
             {"SYSTEMROOT","WINDIR","TEMP","TMP","PATH","USERPROFILE","APPDATA","LOCALAPPDATA"}}
        cmd=[str(qemu),"-machine","pc,accel=tcg","-cpu","max","-m","256",
             "-display","none","-nic","none","-monitor","none","-serial","stdio",
             "-nodefaults","-no-reboot","-kernel",str(VM/"kernel"),"-initrd",str(initrd),
             "-append","console=ttyS0 quiet panic=1 rdinit=/init random.trust_cpu=on"]
        p=subprocess.run(cmd,cwd=qemu.parent,capture_output=True,env=env,
                         timeout=25+10*len(batch),stdin=subprocess.DEVNULL)
    output=p.stdout.decode("utf-8","replace").replace("\r","")
    rows=[json.loads(line) for line in output.splitlines() if line.startswith('{"sent":')]
    if p.returncode or len(rows)!=len(batch) or "BATCH_OK" not in output:
        raise RuntimeError(f"Linux VM failed ({p.returncode}): {output[-750:]} {p.stderr[-400:]!r}")
    return rows
