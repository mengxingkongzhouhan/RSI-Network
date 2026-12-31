# RSI-Network · UB 网络算法进化

在 ns-3-UB 上进化拥塞控制或负载均衡插件。两个插件同时参与仿真，每轮只改其中一侧。主入口 `run.py` 负责进化，独立的 [replay/](replay/README.md) 负责回放。两者共用现有流量 CSV、仿真器和测量逻辑。

## 进化

已部署的机器在仓库根目录运行。Linux 先执行 `source .venv/bin/activate`。Windows 可将 `python run.py` 替换成 `.\run.cmd`。

```bash
# 默认用已有候选做一轮离线进化，验证完整流程
python run.py

# 用现有 DCQCN 多场景数据进化拥塞控制
python run.py --experiment experiments/ub_dcqcn_evolve.yaml

# 使用模型产生新候选，可能产生费用
python run.py --experiment experiments/network.yaml --live --iterations 20
```

默认使用 [experiments/network.yaml](experiments/network.yaml)。在这一份配置中切换 `task` 即可复用相同的拓扑和流量。详见[配置和指标](docs/shared-network.zh-CN.md)。

| 任务 | 进化对象 | 固定对象 |
|---|---|---|
| `load_balancing` | `algorithm.lb` | `algorithm.cc` |
| `congestion_control` | `algorithm.cc` | `algorithm.lb` |

只有 `--live` 会调用模型。默认优先读取 `.local/model.yaml`，其次读取 [model.yaml](model.yaml)。可以用 `--model-config 路径` 指定配置。将 API 密钥放入 `api_key_env` 指定的环境变量。离线模式支持 1–3 轮，使用仓库中已有插件作为候选。在线模式支持 1–100 轮。

搜索只使用开发集。选定算法后先保存源码，再与基准一起跑验证集。每次进化写入独立的 `runs/<时间戳>-<任务>/` 目录。

| 文件 | 内容 |
|---|---|
| `initial.cc`、`baseline.cc` | 进化起点和评分基准 |
| `frozen.cc`、`fixed.cc` | 进化选中的算法和固定侧算法 |
| `inputs/`、`ub.json`、`manifest.json` | 仿真输入快照、用例清单和文件哈希 |
| `scores.json`、`observations.json` | 相对评分、绝对测量值和逐任务观测 |
| `search.json`、`trials/` | 搜索结果和候选记录 |

## 独立回放

```bash
python -m replay
python -m replay --run runs/<进化目录名>
```

第一条命令运行默认配置中的算法组合。第二条重跑保存的两个插件和输入快照。结果写入 `replays/`，全程无需模型。

## 首次部署

### openEuler aarch64 和 Linux x86_64

在 openEuler 上用普通用户执行以下命令。仅安装系统包需要 sudo。

```bash
sudo dnf install -y git gcc gcc-c++ cmake make curl tar gzip
git clone -b fix/framework-guest-error-handling --single-branch https://github.com/mengxingkongzhouhan/RSI-Network.git
cd RSI-Network
JOBS=4 bash tools/setup_linux.sh
```

安装脚本在 `.local/native/` 编译 [ns-3-UB](https://gitcode.com/open-usim/ns-3-ub) 的固定提交 `b8a004745bae2995c8c6b927bf618e5547560419`，检查 ELF 架构并回放默认用例。成功时输出 `NATIVE_SMOKE_OK`。Linux 直接运行本机 UB 仿真器。

- 需要支持 C++20 的 GCC 10.1 及以上版本，建议 GCC 12 和 CMake 3.20 及以上版本。内存不足可改用 `JOBS=1` 重跑。
- 使用 Python 3.11–3.13。首次安装可设置 `PYTHON=/path/to/python3.11`。aarch64 上若没有合适的解释器，脚本从 GitHub 下载 [python-build-standalone](https://github.com/astral-sh/python-build-standalone) 的 CPython 3.11，核对 SHA-256 后解压到项目内，不替换系统 Python。
- 如服务器无法直接访问 GitCode，可在首次安装前将 `NS3_UB_REPOSITORY` 设为含上述提交的 Git 镜像地址或本地仓库绝对路径。安装脚本只修改项目内的专用副本。

原生模式会将两个 C++ 插件加载进本机进程。请使用专用普通账户，仅运行可信源码，自动运行模型生成的代码前请配置隔离。更换算法、流量或指标无需重编 ns-3。仿真器接口有改动时运行 `python tools/build_native.py --jobs 4`。

### Windows x64

首次安装需要 Python 3.12、7-Zip 与系统 tar。在仓库根目录执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tools\build_windows.py
```

将同一版本的 ns-3-UB 源码准备到独立构建目录。以下命令会在该目录安装插件接口，生成 `.local/guest/ns3ub_cc.cpio` 并运行默认回放。将路径替换成本机目录。

```powershell
.\.venv\Scripts\python.exe -m pip install cmake ninja
.\.venv\Scripts\python.exe tools\build_ns3_ub.py --ns3-home "D:\code\ns-3-ub-main"
.\run.cmd
```

Windows 使用 Zig 编译 Linux 插件，QEMU 来宾执行仿真。两种平台都使用仓库内的 OpenEvolve 引擎。

## 测试

```bash
python -m unittest discover -s tests -v
# Linux 上额外运行两种任务的完整离线进化和回放
TEST_NS3=1 TEST_ADRS=1 python -m unittest discover -s tests -v
```

Windows PowerShell 可先设置 `$env:TEST_NS3=1` 和 `$env:TEST_ADRS=1` 再运行测试。`output/` 是历史归档，运行时不依赖其中的文件。
