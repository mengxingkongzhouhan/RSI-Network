# RSI-Network · UB 网络算法进化

在 ns-3-UB 上进化拥塞控制或负载均衡插件。两个插件同时参与仿真，每轮只改其中一侧。主入口 `run.py` 负责进化，独立的 [replay/](replay/README.md) 负责回放。两者共用现有流量 CSV、仿真器和测量逻辑。

## 进化

每次启动进化都必须指定实验文件 `--experiment` 和进化轮数 `--iterations`（1–100 的整数）。缺少任一参数会直接退出。请在仓库根目录运行，Linux 先执行 `source .venv/bin/activate`。

**启动进化会调用配置好的模型，可能产生费用。** 只想测试仿真环境时，运行 `python -m replay`。

模型配置按 `--model-config 路径`、`.local/model.yaml`、[model.yaml](model.yaml) 的顺序选取。将 API 密钥放入所选配置的 `api_key_env` 指定的环境变量。

```bash
# 负载均衡，进化 20 轮
python run.py --experiment experiments/ub_lb_evolve.yaml --iterations 20

# DCQCN 多场景拥塞控制，进化 20 轮
python run.py --experiment experiments/ub_dcqcn_evolve.yaml --iterations 20
```

Windows 也可通过脚本启动，例如运行 20 轮拥塞控制进化。

```powershell
.\run.cmd --experiment experiments/ub_dcqcn_evolve.yaml --iterations 20
```

在 [experiments/ub_lb_evolve.yaml](experiments/ub_lb_evolve.yaml) 中切换 `task` 即可复用相同的拓扑和流量。详见[配置和指标](docs/shared-network.zh-CN.md)。

| 任务 | 进化对象 | 固定对象 |
|---|---|---|
| `load_balancing` | `algorithm.lb` | `algorithm.cc` |
| `congestion_control` | `algorithm.cc` | `algorithm.lb` |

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
```

Windows 使用 Zig 编译 Linux 插件，QEMU 来宾执行仿真。两种平台都使用仓库内的 OpenEvolve 引擎。

## 测试

```bash
python -m unittest discover -s tests -v
# Linux 上额外使用真实 ns-3-UB 回放两种任务
TEST_NS3=1 python -m unittest discover -s tests -v
```

Windows PowerShell 可先设置 `$env:TEST_NS3=1` 再运行测试。测试套件不会向模型服务发送请求。`output/` 是历史归档，运行时不依赖其中的文件。
