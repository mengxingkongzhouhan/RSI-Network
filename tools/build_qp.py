"""Build the pinned Alibaba ns-3 tree for the isolated Linux guest on Windows."""

import hashlib
import os
import re
import subprocess as sp
import sys
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / ".local/linux"
OUT = ROOT / ".local/qp"
SRC = OUT / "simulation/src"
REV = "eb45e7f2c1340e80508e3c827989e47f15a034a9"
SHA = "4b8df2537e3eda821f32781a9d9bb7512bc1e793b0612278af1416ac2880854a"


def update(path, data):
    if not path.exists() or path.read_bytes() != data:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def adapt(rel, data):
    # Only in this private build. Route data and ACKs on the trace's L1 index.
    edits = {
        "qbb-net-device.cc": [
            # Only QPs waiting for tokens need a retry timer. Otherwise
            # token_per_round - tokens can wrap at the uint32_t API boundary.
            (
                "qp->UpdateRate();",
                """qp->UpdateRate();
        if (!qp->GetBytesLeft() || qp->IsWinBound()) continue;""",
            ),
            (
                "if(m_nextSend.IsExpired() && t <",
                """if (t > Simulator::Now()) UpdateNextAvail(t);
      if(m_nextSend.IsExpired() && t <""",
            ),
        ],
        "rdma-hw.cc": [
            ("congTypeId = MellanoxDcqcn::GetTypeId();",
             "extern TypeId RsiDcqcnType(); congTypeId = RsiDcqcnType();"),
            ("qp->GetHash() % v.size()", "qp->sport % v.size()"),
            ("q->GetHash() % v.size()", "q->dport % v.size()"),
            ("  SendComplete(qp);\n}", "  SendComplete(qp);\n  return 0;\n}"),
            (
                "if (x == 1 || x == 2)",
                """if (x == 1) {
    extern void RsiReceive(unsigned,unsigned,unsigned,unsigned,unsigned,unsigned);
    RsiReceive(m_node->GetId(),ch.sip,ch.udp.sport,payload_size,ecnbits,p->GetSize());
  }
  if (x == 1 || x == 2)""",
            ),
            (
                "if (qp->IsCurMessageFinished()) {",
                """extern void RsiAck(bool,bool,uint64_t);
    if (m_cc_mode == 3 && ch.ack.ih.nhop != unsigned(qp->m_src/8 != qp->m_dest/8))
      throw std::runtime_error("unexpected INT hop count");
    RsiAck(qp->IsCurMessageFinished(),cnp,m_cc_mode == 7 ? Simulator::Now().GetTimeStep()-ch.ack.ih.ts : 0);
    if (qp->IsCurMessageFinished()) {""",
            ),
            (
                "qp->lastPktSize = pkt->GetSize();",
                """extern void RsiSent(bool);
  RsiSent(qp->m_congestionControl->m_ccRate < qp->m_max_rate);
  qp->lastPktSize = pkt->GetSize();""",
            ),
        ],
        "rdma-congestion-ops.cc": [
            (
                "if (old_rate != m_ccRate) {",
                """if (old_rate != m_ccRate) {
    extern void RsiRate(bool);
    RsiRate(m_ccRate < old_rate);""",
            ),
        ],
        "switch-node.cc": [
            # dev/qp widened SimpleSeqTsHeader::m_seq to uint64_t. The old
            # 6-byte offset overwrites the sequence and priority group.
            ("+ 20 + 8 + 6]", "+ 20 + 8 + 10]"),
            (
                "ih->PushHop(",
                """IntHeader aligned;
                std::memcpy(&aligned, ih, IntHeader::GetStaticSize());
                aligned.PushHop(""",
            ),
            (
                "dev->GetDataRate().GetBitRate());\n\t\t\t}else if (m_ccMode == 10)",
                """dev->GetDataRate().GetBitRate());
                std::memcpy(ih, &aligned, IntHeader::GetStaticSize());
            }else if (m_ccMode == 10)""",
            ),
            (
                "if (m_ccMode == 3){ // HPCC",
                """extern void RsiSwitch(unsigned,unsigned,unsigned,unsigned);
            RsiSwitch(m_id, t.GetFlowId(), ifIndex, dev->GetQueue()->GetNBytesTotal());
            if (m_ccMode == 3){ // HPCC""",
            ),
        ],
    }
    for before, after in edits.get(Path(rel).name, []):
        assert before.encode() in data, (rel, before)
        data = data.replace(before.encode(), after.encode())
    return data


def prepare():
    OUT.mkdir(parents=True, exist_ok=True)
    archive = OUT / "src.zip"
    if not archive.exists():
        urllib.request.urlretrieve(
            "https://codeload.github.com/aliyun/ns-3-alibabacloud/zip/" + REV, archive
        )
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA:
        raise ValueError("Unexpected Alibaba archive digest")
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            rel = name.partition("/")[2]
            if not re.match(
                r"simulation/src/[^/]+/(model/|utils/|helper/|CMakeLists.txt)", rel
            ) or name.endswith("/"):
                continue
            data = z.read(name)
            if rel.endswith(("switch-node.h", "switch-mmu.h")):
                data = data.replace(b"pCnt = 1025;", b"pCnt = 129;")
            update(OUT / rel, adapt(rel, data))
    inc = OUT / "include/ns3"
    for h in SRC.glob("*/*/*.h"):
        update(inc / h.name, f'#include "{h.as_posix()}"\n'.encode())
    update(
        inc / "core-config.h",
        (BUILD / "sys/usr/include/ns3/core-config.h").read_bytes(),
    )
    update(
        OUT / "pre.h",
        b"#include <cstdint>\n#include <limits>\n#include <array>\n#include <iostream>\n#include <cstring>\n#include <algorithm>\n",
    )


def sources():
    for module in ("point-to-point", "network", "core"):
        cmake = (SRC / module / "CMakeLists.txt").read_text()
        for name in dict.fromkeys(
            re.findall(r"(?m)^\s*((?:model|utils)/[\w-]+\.cc)", cmake)
        ):
            if re.search(
                "remote-channel|rdma-driver|nvswitch|int64x64-cairo|realtime-|wall-clock-synchronizer|/test.cc|length.cc|/system-thread|/system-mutex|/system-condition|pcap|radiotap|/packet-socket|packet-probe|packet-data-calculators|packetbb|/simple-|/error-channel|/trickle-timer|/unix-fd-reader",
                name,
            ):
                continue
            yield SRC / module / name
    for file in (
        "network/utils/simple-drop-tail-queue",
        "internet/model/ipv4",
        "internet/model/ipv4-interface-address",
        "internet/model/udp-header",
        "internet/model/ipv4-header",
        "internet/model/loopback-net-device",
        "applications/model/simple-seq-ts-header",
    ):
        yield SRC / (file + ".cc")
    yield ROOT / "ns3/qp-sim.cc"


def main():
    prepare()
    env = dict(
        os.environ,
        ZIG_LOCAL_CACHE_DIR=str(BUILD / "zig-local"),
        ZIG_GLOBAL_CACHE_DIR=str(BUILD / "zig-global"),
    )
    cc = [str(BUILD / "ziglang/zig.exe"), "cc", "-target", "x86_64-linux-gnu"]
    flags = [
        "-O2",
        "-g0",
        "-std=c++17",
        "-nostdinc++",
        "-DNS3_BUILD_PROFILE_RELEASE",
        "-ffunction-sections",
        "-fdata-sections",
        "-Iinclude",
        "-include",
        "pre.h",
    ]
    for d in ("c++/12", "x86_64-linux-gnu/c++/12", "x86_64-linux-gnu", ""):
        flags += ["-isystem", str(BUILD / "sys/usr/include" / d)]
    (OUT / "obj").mkdir(exist_ok=True)

    def compile_one(src):
        obj = Path("obj") / (src.stem + ".o")
        log = (OUT / obj).with_suffix(".log")
        if (
            (OUT / obj).exists()
            and (OUT / obj).stat().st_mtime > src.stat().st_mtime
            and src.name != "qp-sim.cc"
            and "--clean" not in sys.argv
        ):
            return obj
        with log.open("wb") as f:
            ret = sp.run(
                cc + flags + ["-c", src, "-o", obj],
                cwd=OUT,
                env=env,
                stdout=f,
                stderr=f,
            )
        if ret.returncode:
            print(src.name, log.read_text(errors="replace")[-450:], flush=True)
            return None
        return obj

    with ThreadPoolExecutor(6) as pool:
        objs = list(pool.map(compile_one, sources()))
    if None in objs:
        sys.exit(f"{objs.count(None)} compilation failures")
    lib = BUILD / "sys/usr/lib/x86_64-linux-gnu"
    glib = BUILD / "sys/lib/x86_64-linux-gnu"
    sp.run(
        cc
        + [
            "-nostdlib",
            "-no-pie",
            "-Wl,--gc-sections",
            lib / "crt1.o",
            lib / "crti.o",
            *objs,
            lib / "libstdc++.so.6.0.30",
            glib / "libgcc_s.so.1",
            glib / "libm.so.6",
            glib / "libc.so.6",
            lib / "crtn.o",
            "-o",
            "qp-ep128",
        ],
        cwd=OUT,
        env=env,
        check=True,
    )


if __name__ == "__main__":
    main()
