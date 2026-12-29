"""Bundle a local Debian 12 amd64 sysroot and compiled ns-3.37 program into initramfs."""
from pathlib import Path
import shutil
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from network_rsi.executors.guest import cpio, VM

INIT = b"""#!/bin/busybox sh
export LD_LIBRARY_PATH=/lib
ok=1
while read -r args; do
    /lib/ld-linux-x86-64.so.2 /scenario $args || { ok=0; break; }
done < /jobs
if [ "$ok" = 1 ]; then echo BATCH_OK; fi
/bin/busybox reboot -f
"""
if __name__ == "__main__":
    src = Path(sys.argv[1])
    VM.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(src/"virt",VM/"kernel")
    entries=[("lib",0o040755,b""),("bin",0o040755,b""),
             ("init",0o100755,INIT),
             ("bin/busybox",0o100755,(src/"sys/bin/busybox").read_bytes()),
             ("scenario",0o100755,(src/"scenario").read_bytes())]
    for name in ("libstdc++.so.6","libgcc_s.so.1","libgsl.so.27","libgslcblas.so.0",
                 "libc.so.6","libm.so.6","ld-linux-x86-64.so.2","libsqlite3.so.0",
                 "libns3-core.so.37","libns3-network.so.37","libns3-stats.so.37",
                 "libns3-point-to-point.so.37"):
        path=next((src/"sys").glob("**/x86_64-linux-gnu/"+name+"*"))
        entries.append(("lib/"+name,0o100755,path.read_bytes()))
    (VM/"base.cpio").write_bytes(cpio(entries))
