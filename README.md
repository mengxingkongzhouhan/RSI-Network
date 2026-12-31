# RSI-Network　网络算法实验与进化

## Linux 原生部署（openEuler aarch64）

同一套 `run.py`、实验 YAML 和评分逻辑支持两种宿主。Linux aarch64 和 x86_64 直接运行本机编译的 ns-3-UB。Windows x64 继续使用 `run.cmd`、Zig 和 QEMU，构建说明见下文「在其他环境重建」。

在 openEuler 上用普通用户执行以下命令。仅安装系统包需要 sudo。

```bash
sudo dnf install -y git gcc gcc-c++ cmake make curl tar gzip
git clone -b fix/framework-guest-error-handling --single-branch https://github.com/mengxingkongzhouhan/RSI-Network.git
cd RSI-Network
JOBS=4 bash tools/setup_linux.sh
```

首次安装需联网。脚本创建 `.venv`，通过 pip 安装依赖，从 [GitCode](https://gitcode.com/open-usim/ns-3-ub) 获取固定提交 `b8a004745bae2995c8c6b927bf618e5547560419`，在 `.local/native/` 内编译两个仿真程序并检查 ELF 架构。随后执行拓扑探测、两个 DCQCN 用例和共享网络的双插件试跑。成功时应看到 `1920/1920` 和 `NATIVE_SMOKE_OK`。这些步骤不会调用付费模型。

- 需要支持 C++20 的 GCC 10.1 及以上版本，建议 GCC 12 和 CMake 3.20 及以上版本。内存不足可改用 `JOBS=1` 重跑。
- 使用 Python 3.11–3.13。首次安装可设置 `PYTHON=/path/to/python3.11`。aarch64 上若没有合适的解释器，脚本从 GitHub 下载 [python-build-standalone](https://github.com/astral-sh/python-build-standalone) 的 CPython 3.11，核对 SHA-256 后解压到项目内，不替换系统 Python。
- 如服务器无法直接访问 GitCode，可在首次安装前将 `NS3_UB_REPOSITORY` 设为含上述提交的 Git 镜像地址或本地仓库绝对路径。安装脚本只修改项目内的专用副本。
- 后续只需激活虚拟环境。修改仿真器 C++ 或协议头文件后运行 `python tools/build_native.py --jobs 4` 重新构建。更换候选算法无需重建仿真器。

```bash
source .venv/bin/activate
python run.py --experiment experiments/ub_dcqcn_run.yaml
python run.py --experiment experiments/balance.yaml
python run.py --moe
# 可选，运行含仿真和离线进化引擎的测试
TEST_NS3=1 TEST_ADRS=1 python -m unittest discover -s tests -v
```

结果保存在 `runs/`。**原生模式只适合可信源码。** UB 拥塞控制和负载均衡插件会加载进本机 ns-3 进程，MoE 控制器在同一账户的子进程中运行。候选代码有该用户的文件和网络访问权限。使用专用普通账户，在自动运行模型生成的 C++ 前自行配置隔离措施。

## 用同一个 UB 网络对比拥塞控制和负载均衡

直接修改 [experiments/network.yaml](experiments/network.yaml)。已部署的旧版本需要先重建一次 ns-3-UB 来安装选路接口。Linux 使用 `python tools/build_native.py --jobs 4`，Windows 使用下文的 `tools/build_ns3_ub.py`。完成后，两端都可以运行

```bash
python run.py --experiment experiments/network.yaml --mode compare
```

| 要改的内容 | YAML 字段 |
|---|---|
| 对比或进化哪一侧 | `task: load_balancing` 固定拥塞控制，`task: congestion_control` 固定选路 |
| 算法组合 | `algorithm.cc`、`algorithm.lb` 均支持内置名称和源码路径，`algorithm.baseline` 分别配置基准 |
| 拓扑 | `network.topology` 指向[拓扑 YAML](experiments/topologies/leaf_spine_4.yaml) 或已有 UB 目录 |
| 流量 | `network.traffic` 指向[默认流量 CSV](experiments/traffic/parallel.csv)，验证用例用自己的 `traffic` 指向 [Incast CSV](experiments/traffic/incast.csv) |
| 指标 | `evaluation.metrics` 选择平均、最大或 P99 完成时间、吞吐量、公平性和队列采样值，可独立加权 |

完整示例、算法接口、验证集划分、单位和重新评分命令见[共享网络实验指南](docs/shared-network.zh-CN.md)。旧的 DCQCN、EP128 和双路径实验配置继续有效。

## 模块化实验入口

进化初始源码统一放在 [network_rsi/algorithms/](network_rsi/algorithms/)。默认命令使用内置种子，指定 YAML 时由 `algorithm.initial` 选择起点。

| 任务 | 默认命令的种子 | 示例 YAML 的起点 |
|---|---|---|
| 完整负载均衡 | [lb-legacy.cpp](network_rsi/algorithms/lb-legacy.cpp) | 同左 |
| 全局拥塞控制 | [ep128.cpp](network_rsi/algorithms/ep128.cpp) | 同左 |
| 双路径权重 | [initial_program.py](network_rsi/algorithms/initial_program.py) | [balance.py](network_rsi/algorithms/balance.py) |
| EP128 权重 | — | [balance.py](network_rsi/algorithms/balance.py) |

[lb-random.cpp](network_rsi/algorithms/lb-random.cpp) 和 [trace_random.py](network_rsi/algorithms/trace_random.py) 提供随机选路对照。

进化任务由 [tasks/](tasks/) 下的 YAML 定义，每份包含 `parser`、`seeds`、`evolution`（提示词模板、离线候选、代码长度、token 上限、diff 开关等）以及可选的默认实验。新增或调整同类任务只需修改配置和 [tasks/prompts/](tasks/prompts/) 模板，不需要改 `evolution/search.py`；底层 parser 通过 `formats.PARSERS` 接口注册，场景和执行后端仍由各自插件提供。

[完整负载均衡实测报告](output/lb-full/index.html) · [逐场景与逐轮数据](output/lb-full/summary.json) · [第 10 轮入选策略](experiments/reference/balance_full.cpp)

默认 `.\run.cmd` 在 EP128 上离线进化完整 C++ 负载均衡程序，使用三个本地候选做端到端检查。加 `--live --iterations 10` 会调用[配置的模型服务](#配置模型服务)，可能产生费用。完整拥塞控制用 `--moe-evolve`。旧双路径公式实验改用 `--two-path`。两个宿主共用 `ns3_ub` 实验配置。

在项目根目录运行以下命令。配置引用项目内的历史冠军源码，可脱离原来的 `runs/` 目录重现对比。Windows 使用现有的 `run.cmd`，其他环境使用 `python run.py`。读取 YAML 需要 PyYAML。

```powershell
# 双跳等分基线和历史单岛完整控制器，六个 EP128 MoE 场景
.\run.cmd --experiment experiments/moe.yaml

# 等权分流和历史双路径策略，六个场景各三个随机种子
.\run.cmd --experiment experiments/balance.yaml

# EP128 完整 C++ 运行时选路对比，不启用发送端调速
.\run.cmd --experiment experiments/balance_moe.yaml

# 旧的 EP128 权重函数模式
.\run.cmd --experiment experiments/balance_moe_weights.yaml

# 以旧负载均衡策略为起点，调用配置的模型搜索 10 轮，可能产生费用
.\run.cmd --experiment experiments/balance_moe.yaml --mode evolve --iterations 10 --live

# 只测试 initial 指定的算法
.\run.cmd --experiment experiments/balance.yaml --mode run

# 用本地预置提案测试 ADRS，默认不联网
.\run.cmd --experiment experiments/moe.yaml --mode evolve --iterations 1

# 用上面输出的实际目录替换 RUN_DIR。无需 ns-3 或 ADRS
.\run.cmd --rescore RUN_DIR
.\run.cmd --rescore RUN_DIR --objective max_batch_latency
```

最后一条仅适用于 MoE。新入口把观测存入 `observations.json`，将评分存入 `scores.json`，重评另存到 `rescore-指标名.json`。只有进化模式加 `--live` 才调用付费 API。示例将历史冠军设为进化起点，原始算法留作独立基线。

实验 YAML 可以用 `scenario.cases` 选择实际参与的场景，`algorithm.baseline` 选择对照算法；不写 `cases` 时使用 `scenario.spec` 中该 split 的全部场景。例如只跑两个开发场景和一个验证场景：

```yaml
scenario:
  type: moe_ep128
  spec: ../network_rsi/scenarios/moe.json
  cases:
    development: [prefill-uniform, prefill-hot]
    validation: [prefill-rotating]
```

场景集合改变后，综合分只在这个集合内可比；每个场景的得分仍按基线与候选的耗时比计算。默认等权取几何平均，也可以用 `evaluation_weights` 给场景设置正权重，未列出的场景默认为 1，例如 `evaluation_weights: {prefill-uniform: 2, prefill-hot: 1}`。权重随归档保存，`--rescore` 会沿用。

[EP128 完整选路配置](experiments/balance_moe.yaml)以[旧策略的完整 C++ 迁移版](network_rsi/algorithms/lb-legacy.cpp)为起点。ADRS 默认生成整份源文件。可在 YAML 的 `evolution` 中指定 `diff_based_evolution: true` 使用 OpenEvolve 原生补丁。两种模式都能改变整个策略。候选可自行选择路径、维护状态、分别决定 Dispatch 与 Combine 的路由。组内直连、本地计算和 Expert 选择固定；负载均衡回放不启用发送端调速。[接口与限制](docs/architecture.zh-CN.md#完整负载均衡策略)。

参见[模块接口、可用配置和扩展方式](docs/architecture.zh-CN.md)。[MoE 示例](experiments/moe.yaml)和[双路径示例](experiments/balance.yaml)共用一套编排器。单独的拓扑探测也可继续使用。

旧版 EP128 权重函数的 10 轮搜索和三组随机种子实测见[交互报告](output/lb-ep128/index.html)与[逐场景数据](output/lb-ep128/summary.json)。配置中 `algorithm.candidates` 只用于对比，进化从 `algorithm.initial` 开始。

## 既有实验

本项目在现有 ADRS 的 OpenEvolve 上搜索双路径按流分配策略，或在 136 节点的 MoE 网络上以 ep128 控制器为初代进化整个拥塞控制程序。每个通过校验且未重复的候选经过 ns-3 离散事件仿真，评分回传给 OpenEvolve。开发集选出策略后，冻结程序并在验证集上复测。

## 两层 400 Gb/s 拓扑

运行 `.\run.cmd --topology`在 ns-3 中建立 136 个节点和 1,472 条全双工点对点链路。每个端口在两个方向上各有 400 Gb/s 带宽。

| 层级 | 节点 | 端口分配（编号从 0 开始） |
| --- | --- | --- |
| L0 | 0 至 127，每连续 8 个节点一组 | 0 至 6 按编号升序连接组内其他 7 个节点，7 至 14 依次连接 L1-0 至 L1-7 |
| L1 | 0 至 7 | 每台 128 个端口，端口 i 连接 L0-i |

16 个组各有 28 条组内链路，共 448 条。另有 1,024 条 L0 与 L1 之间的链路。不同组的 L0 节点间没有直连，跨组可经任一 L1 转发。L1 之间没有链路。

`ns3/l0-l1.h` 中的 `fabric::Topology` 创建物理拓扑，`egress(src, dst, via)` 选择组内直连端口或指定的 L1 上联端口。独立探测场景在各组内发 896 个单跳包，再从每个 L0 经 8 个 L1 分别转发到下一组的对应节点，共 1,024 个双跳包。每个方向各使用一次，逐端口核对带宽、接线和到达时刻。探测默认传播时延和转发处理时延为 0，每包含 PPP 头共 1,000 字节，单跳串行发送耗时 20 ns。此场景用于验证物理连接，下文的 MoE 回放与拥塞控制进化也使用这套拓扑。

结果写入 `runs/<时间>-topology/`。打开 `topology.html` 可切换分组、点击节点查看端口对应关系。`links.csv` 的每一行列出一条物理链路的两端和单向速率。`topology.json` 保存探测统计与邻接表，`peers[i][p]` 为节点 i 的端口 p 实际连接的对端节点编号，其中 128 至 135 代表 L1-0 至 L1-7。

## MoE 单层合成流量

[默认数据集与回放结果](data/moe-ep128-v1.zip) 解压到 `data` 后，可以直接读取 `data/moe/summary.csv`，或运行 `.\run.cmd --moe-replay .\data\moe\prefill-hot` 复评单个场景。

在上述 L0/L1 拓扑上模拟 128 个专家的 Top-2 路由，每个节点承载一个专家。六组负载覆盖均匀分发、专家热点、组内局部性、小批解码、轮换热点与突发解码。四组开发场景和两组验证场景使用不同种子。流量为人工构造，负载规模和计算延迟可在 [moe.json](network_rsi/scenarios/moe.json) 修改。

```powershell
.\run.cmd --moe --generate-only
.\run.cmd --moe
.\run.cmd --moe .\network_rsi\scenarios\moe.json
```

第一条只生成并校验数据，无需 ns-3。第二条还会在 136 节点拓扑上执行分组级回放。第三条用于指定自定义配置。结果位于 `runs/<时间>-moe/`，其中 `summary.csv` 汇总各场景。使用 `--moe-replay` 加场景目录路径可单独复评一组 CSV。

每组都有词元路由、通信流和专家计算量。回放后可直接使用 `timed_flows.csv` 按时间注入流量。比较调度策略时应根据分发包实际到达情况重新触发专家计算和结果回传。详见[字段说明和仿真假设](network_rsi/scenarios/moe.md)。

## 在 MoE 拓扑上用 ADRS 进化整个拥塞控制算法

`--moe-evolve` 默认将一份完整的 C++17 控制器作为一个个体。初代 `initial.cpp` 直接读取 [ep128 控制器](network_rsi/algorithms/ep128.cpp)，其中包含完整的策略实现。模型能看到并重写整个实现。每轮只对完整程序打一次综合分。可以直接从全网状态分配速率，也可以发明自己的分组、优先级、历史预测和调度流程。

```powershell
.\run.cmd --moe-evolve --iterations 3
.\run.cmd --moe-evolve --live --iterations 10
```

第一条离线验证框架，依次使用[双跳等分](ns3/examples/direct.cpp)、[队列历史与动态刷新](ns3/examples/pressure.cpp)、[剩余带宽再分配](ns3/examples/residual.cpp)三份预置程序。第二条会调用[配置的模型服务](#配置模型服务)，可能产生费用。模型收到任务、候选代码、编译或运行错误及开发指标。验证结果留在本机。完整源码的 token 用量可能高于短公式任务。

### 三岛整程序搜索

```powershell
.\run.cmd --moe-evolve --three-islands --live --iterations 50
```

上面的命令会调用配置的模型服务，可能产生费用。50 轮为三个岛合计的提案预算，初代控制器的评测和迁移副本不占预算。不加 `--three-islands` 仍为单岛。三岛配置使用总种群上限 100、档案上限 40、探索比例 0.3、利用比例 0.6。每个候选仍可重写整个 C++ 控制器。

沿用 ADRS 的岛屿调度。当三个岛中最大的代数比上次迁移时增加 5，触发一次环形迁移。每个岛按开发分数取前 20%（向下取整，至少一个），跳过已迁入的副本，将其余入选程序复制给左右邻岛。迁移不会重新请求模型。代数计数、入库岛和父程序所属岛可能不同，详见每轮 `checkpoints/checkpoint_N/metadata.json` 和 `programs/*.json`。各岛共享档案，模型也能看到最近 12 条全局开发反馈。

### 策略接口和约束

每个场景独立构造一个 `struct Policy`，实现 `void decide(const Snapshot& s, Decision& d)`，成员变量可保存跨决策状态。实际定义见 [policy-api.h](ns3/policy-api.h)；任务提示模板见 [controller.txt](tasks/prompts/controller.txt)，对应的任务配置见 [cc.global.v1.yaml](tasks/cc.global.v1.yaml)。使用 ASCII C++，标准容器和数学头文件由 [worker](ns3/policy-worker.cpp) 预先引入，禁止自定义预处理指令、汇编和外部 I/O。每轮完整替换，校验器会拒绝与已通过程序仅在空白、注释或普通十进制数值上有区别的提案，文本检查不能证明语义不同。

- `s.ports` 提供每个方向的实测发送速率、队列比特数和最近一次有效反馈时间。时间单位为秒，速率为 bit/s，字段名带 Ns 的时间为纳秒。
- `s.flows` 提供所有活跃 QP 的稳定 ID、源宿、两跳端口、组、就绪时刻、未发送和未确认包数、当前速率等。组编号仍按批次和通信阶段合成，专家就绪状态取自仿真器。策略可以忽略组编号。
- `d.grants[i].rate` 对未发完的 QP 至少为 1 bit/s，已发完的填 0，且不得超过单流上限或任何一跳的物理总容量。首包额度 `firstCredit` 取 0 到 1，1 表示获得第一次授权即可入队，真实物理端口仍按 400 Gb/s 串行发送。
- `d.refresh` 设定 ACK 刷新最短间隔（0.2 到 100 μs），新需求也会触发重算。`d.combineDelayNs` 设定后续回传合并等待上限（0 到 5000 ns）。拓扑、路径、流量、物理排队、ACK、计算依赖及评价器固定。
- Windows 上整程序模式使用 Zig 交叉编译，控制器在 QEMU 来宾系统的低权限进程中运行。Linux 通过本机 g++ 编译并直接启动控制器。两者都使用二进制管道、时间和内存限制。源码检查与编译不构成安全沙箱。

### 评分与复测

从批次释放到最后一次计算或回传完成计时。先求每个场景的平均耗时，再对四个开发场景的“基线耗时 ÷ 候选耗时”取等权几何平均，越高越好。同分保留较早结果。选定后复测基线和胜出策略的验证集表现。得分的倒数减 1 为相对耗时变化。宿主计算开销另行记录，不计入仿真时间。

输出位于 `runs/<时间>-{offline,live}-cc.global.v1/`。查看 `observations.json` 和 `scores.json`；每轮记录在 `trials/`，选中程序为 `frozen.cpp`。原始回复位于 `responses.jsonl`，详细记录见 `sim/`。以下命令在当前默认数据集上本地复测。

```powershell
$run = Get-ChildItem .\runs -Directory -Filter '*-cc.global.v1' | Where-Object { Test-Path (Join-Path $_.FullName 'frozen.cpp') } | Sort-Object Name -Descending | Select-Object -First 1
.\run.cmd --moe-evaluate (Join-Path $run.FullName 'frozen.cpp')
```

## 本机直接运行双路径 ADRS

在 PowerShell 中执行以下命令。当前机器已经构建好仿真环境。

```powershell
cd RSI-Network
.\run.cmd --two-path
```

默认使用本机回环地址的临时 HTTP 服务，依次提供三个固定公式，分别按容量、剩余容量、分流后剩余容量相等的原则分流。OpenEvolve 和 ns-3 均实际运行。无需 API Key，也不会调用云端。默认三轮，离线最多三轮。

打开最近一次的运行结果：

```powershell
$run = Get-ChildItem .\runs -Directory -Filter '*-lb.weight.v1' | Sort-Object Name -Descending | Select-Object -First 1
Get-Content (Join-Path $run.FullName 'scores.json')
```

### 配置模型服务

所有进化任务都使用同一套 OpenAI 兼容的 Chat Completions 配置。只有传入 `--live` 时才读取模型配置并请求对应服务。默认离线运行，不需要密钥。

按以下顺序选用第一份配置文件，文件之间不混合字段。

1. `--model-config PATH` 指定的 YAML，路径相对于当前工作目录。
2. `.local/model.yaml`，供本机覆盖，Git 已忽略该目录。
3. 仓库根目录的 [model.yaml](model.yaml)，保留原来的模型及其服务参数作为默认值。

例如，服务器上已有免鉴权的本地模型服务时，创建 `.local/model.yaml`。把 `model` 改成该服务实际提供的模型 ID。

```yaml
model: my-model
api_base: http://127.0.0.1:8000/v1
api_key_env: null
```

`api_base` 是服务基础地址，客户端自动追加 `/chat/completions`。需要鉴权时，将 `api_key_env` 改为存放密钥的环境变量名，例如 `RSI_API_KEY`。省略该字段时默认使用 `RSI_API_KEY`。找不到变量时终端会提示隐藏输入。不要把密钥直接写入 YAML 或 URL。旧版 `.local/deepseek.yaml` 不再自动加载，请将模型设置迁至新文件，并将密钥放进环境变量。

可选字段 `extra_body` 直接传给模型服务，用于配置该服务支持的扩展参数。切换服务时请删除不适用的字段。超时时间和生成长度仍由任务配置决定。

```bash
# Linux，使用本机或仓库默认配置
python run.py --two-path --live --iterations 1
# 单次指定另一份配置
python run.py --experiment experiments/ub_dcqcn_evolve.yaml --live --model-config .local/lab.yaml --iterations 1
```

```powershell
# Windows，参数相同
.\run.cmd --two-path --live --iterations 1
```

实际请求会发送提示词、候选程序和开发指标。建议先用一轮检查结果和费用。运行目录的 `config.yaml` 记录模型和服务地址，`search.json` 记录实际模型名，密钥不写入这些文件。

### 复评一个候选及运行测试

```powershell
.\run.cmd --evaluate .\network_rsi\algorithms\initial_program.py
$env:TEST_NS3 = '1'
$env:TEST_ADRS = '1'
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

## 结构与数据流

```text
run.py / run.cmd                解析命令行，启动实验或离线重评
openevolve/                     内置 ADRS 进化引擎，含种群管理、采样与工作进程
tasks/                          算法任务：接口、parser、提示词、种子、限制
environments/                   运行环境定义（当前 ns3_ub；真实网络用 kind: real_network）
presets/                        CLI 默认实验模板
experiments/                    YAML 实验配置
network_rsi/
  core/                         类型化配置、插件目录、执行器、归档与核心生命周期
  algorithms/                   算法解析、种子、源码检查与 C++ 编译
  scenarios/                    双路径、MoE、Incast、拓扑和场景文件
  executors/                    ns3_ub 共享适配器、真实网络接口与 Windows 来宾执行器
  native.py                     Linux 本机编译与进程管理
  builders.py                   源码 Program → Artifact 的编译/转换
  evaluation/                   评分函数和历史观测重评
  evolution/                    ADRS 搜索、模型配置、回调和历史反馈
ns3/                            C++ 场景、策略接口和示例程序
tools/                          构建脚本与 Windows 依赖哈希
tests/                          策略、指标和仿真回归测试
runs/                           运行记录，Git 忽略
.local/                         本机编译依赖与虚拟机，Git 忽略
```

一次实验的入口是 `ExperimentSpec`（[core/specs.py](network_rsi/core/specs.py)），由 `parse_experiment()` 从 YAML 生成；[core/catalog.py](network_rsi/core/catalog.py) 负责把任务名解析到算法解析器、场景和运行环境；[core/runner.py](network_rsi/core/runner.py) 的 `ExperimentRunner` 控制 baseline、候选、阶段和冻结 winner；[core/experiment.py](network_rsi/core/experiment.py) 负责单次执行与生命周期；[core/archive.py](network_rsi/core/archive.py) 统一写入运行归档；评分在 [evaluation/objectives.py](network_rsi/evaluation/objectives.py)。[core/registry.py](network_rsi/core/registry.py) 只是保留旧 import 位置的薄门面。

候选源码经 `Algorithm.parse` 变成 `Program`，再由 [builders.py](network_rsi/builders.py) 的 `Builder` 变成可执行的 `Artifact`。`Environment` 使用 `deploy → collect → rollback(失败时) → teardown` 生命周期；搜索器实现 [core/search.py](network_rsi/core/search.py) 的 `SearchEngine` 协议。真实网络环境实现 [executors/real_network.py](network_rsi/executors/real_network.py) 的 `RealNetworkDriver` 并在 `environments/*.yaml` 中配置。实验 YAML 的 `promotion` 阶段可以声明 shadow/canary 环境、`split` 和 `min_score`；Runner 会按顺序复测基线与 winner，低于门槛即触发 `rollback`，阶段记录写入 `promotion.json`。

### 双路径公式搜索

运行时，ADRS 选择父代并请求候选。评估器读取候选源码，用 AST 逐项解释表达式，不导入、不执行模型产生的 Python 文件。候选只能定义一个 weight_a 函数，保留初始函数的参数名和顺序。允许局部变量、有限数值、四则运算、min、max、abs 及单个 return。策略不允许访问文件、导入模块、循环或运行命令。输出为 [0,1] 内的 A 路径概率，B 使用剩余概率。非法候选记零分；没有有效子代时该次实验失败。

### 候选校验、去重与反馈

- 源码上限为 4,096 个字符，抽象语法树（AST）上限为 300 个节点。超限时记录实际数量与限制，算术错误会标明触发错误的开发场景。保留原有的运算白名单。
- 每次实验单独去重，等权基线也参与。结构指纹忽略空白、注释、局部变量改名和等值数字写法。它不判断任意两个表达式是否数学等价。仅在有限场景上输出相同的不同公式仍可参评。
- 重复或非法候选占用本轮，记零分并跳过 ns-3。下一次请求会附上最近的拒绝原因，重复时还会提示原策略与原分数。成功后清除上一条提示。不会为此额外发起模型请求。最后一轮的原因保存在记录中。
- 当前使用单个评估进程和完整函数生成。ADRS 可能预排父代，因此在模型请求发出前读取本次实验的最新开发记录。独立验证和单独复评不使用去重结果。
- 查看 `trials/` 中的 `rejection` 和 `duplicate_of`；`search.json` 的 `valid_children` 记录有效子代数。

### C++ 结构搜索和参数调优

运行 C++ 任务前在项目环境中执行 `python -m pip install -r requirements.txt`，安装 Tree-sitter 和 C++ 语法包。在实验 YAML 的 `evolution` 下设置 `cpp_dedup`，可选两种模式。

| 模式 | 哪些候选会进入仿真 |
|---|---|
| `structure`（缺省） | 尚未成功评估过的结构。仅修改数值的候选会被拒绝。 |
| `parameters`（DCQCN 进化示例） | 新结构和已有结构的新参数组合。重复的组合仍会被拒绝。 |

指纹会忽略注释、空白和常见的类名、形参、局部变量重命名，保留外部接口、运算符和字符串。调参模式还会归一化等值的十进制浮点写法。语法树无法完整解析时退回源码哈希，交给编译器判断有效性。这类去重无法证明程序语义等价。

`trials/*.json` 中成功评估的 C++ 候选带有 `change_kind`。首次出现的结构记为 `structure`，与本次实验中已有有效结构相同的数值变体记为 `parameters`。种子单列为 `seed`。`search.json` 分别统计 `structural_children` 和 `parameter_children`。这些数量描述语法差异，不能直接当作算法创新数量。

在安装了本机 ADRS 依赖的 Python 环境中同时设置 `TEST_ADRS=1` 和 `TEST_NS3=1`，再运行上面的测试命令即可覆盖请求反馈和真实仿真。测试不会调用付费 API。

## 仿真模型与评分

- 两个节点、两条并行全双工点对点链路，每条链路只用一个方向。发送端使用 ns-3 PointToPointNetDevice、DropTail 队列和真实事件调度。载荷是 1,200 字节的定长包，仿真时长为 300 ms 加队列排空时间。无 TCP、重传、RDMA 或动态路由。
- 每条路径有固定速率的背景流。前景总负载平均分给多条流，流起始相位随机。相同种子固定各流的哈希与到达序列；哈希小于 A 权重则整条流走 A。策略在场景开始前计算一次，不在传包过程中改路。按流哈希可能导致实际流数比例偏离目标。
- scenarios.json 中 cap、bg、offered 的单位为 Mbit/s，delay 单位为微秒，queue 单位为包。开发集包含 A 忙、B 忙、非对称容量，验证集包含平衡负载、反向非对称和过载。每个场景三个种子，示例使用缩小的带宽以便在笔记本上复现。
- 单次综合分 = 0.45 × 前景包交付率 + 0.25 / (1 + P99毫秒数) + 0.15 × Jain 公平性 + 0.15 × 背景包交付率。Jain 指数按各前景流收包数计算。有效吞吐量是最终收到的前景载荷比特数除以发送窗口长度。丢包与交付率在 JSON 中以 0 到 1 表示。
- 每个场景和种子等权，报告的 P99 是各次已接收前景包时延 P99 的均值。验证集不参与选择。评分是本实验的设计选择，可以通过 --rescore 对新归档重新计算，不要混用不同规则的分数。

## 结果和追踪

每次实验独立创建 `runs/<时间>-<模式>-<任务>/`。`settings.json` 和 `experiment.json` 保存配置与计划，`manifest.json` 保存输入哈希与分组，`observations.json` 保存原始观测、源码哈希和执行计时，`scores.json` 保存评分。进化模式另有 `trials/`、`search.json`、`checkpoints/`、`best/` 以及冻结的 `frozen.cpp` 或 `frozen.py`。

本机离线验收覆盖 54 次仿真，即开发集 4 个策略 × 3 场景 × 3 种子，以及验证集 2 个策略 × 3 场景 × 3 种子。结果仅代表预设候选与这组负载，不能推断真实网络性能或大模型优化能力。

## 在其他环境重建

仓库已内置 [ADRS 版 OpenEvolve](openevolve/README.md)，推荐 Python 3.12。只需安装 [requirements.txt](requirements.txt) 中的运行依赖，无需单独安装进化引擎。Windows 启动器优先使用项目自己的 `.venv`，找不到时使用 PATH 中的 Python。

**Windows x64** 使用独立 Linux 来宾系统。已在当前机器配置好 .local/guest/，无需 WSL、管理员权限或系统配置变更。每批次由 QEMU 以软件模拟方式启动一次，无网卡、共享文件夹或持久磁盘。当前唯一的内置仿真后端是从 ns-3-UB / ns-3.44 源码交叉构建的 `ns3_ub`；旧的 ns-3.37 和 Alibaba QP 后端已移除。真实网络通过 `kind: real_network` 接口接入。

修改 C++ 后，或在另一台 Windows 机器首次安装时，用 Python 3.12、7-Zip 与系统 tar 运行以下命令：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tools\build_windows.py
```

构建器使用 tools/windows-lock.json 锁定的 QEMU、Zig、Linux 内核和 Debian 依赖。首次运行需联网下载数百 MB，建议预留 2 GB。上游若移除某版本或替换内核，需核对来源并更新版本锁，构建器会拒绝不匹配的文件。当前主机用已校验的本机缓存复建。克隆仓库不会自动携带 .local/。

准备好 `.local/linux` 和 `.local/guest/kernel` 后，指定本机 ns-3-UB 源码目录，构建运行所需的两份来宾镜像。

```powershell
.\.venv\Scripts\python.exe -m pip install cmake ninja
.\.venv\Scripts\python.exe tools\build_ns3_ub.py --ns3-home "D:\code\ns-3-ub-main"  # 按本机路径修改
.\run.cmd
```

脚本用 Zig 交叉编译 ns-3-UB 的 core/network/stats/point-to-point/unified-bus 模块、本项目场景和 `ub-quick-example`，生成 `.local/ns3-ub/network-rsi`（来宾内仿真可执行文件）、`.local/guest/ns3ub.cpio` 与 `.local/guest/ns3ub_cc.cpio`。它还会给 ns-3-UB 的 `UbCongestionControl::Create` 增加可选的 `RSI_UB_CC_PLUGIN` 动态插件入口；未设置该环境变量时仍使用原生 CAQM/DCQCN。宿主机上的实验 YAML 使用 `environment: ns3_ub`；仓库提供 [ns3_ub_balance.yaml](experiments/ns3_ub_balance.yaml) 和 [ns3_ub_moe.yaml](experiments/ns3_ub_moe.yaml) 两个对照配置。

Windows 的 `--evaluate`、`--moe-evaluate`、`--moe`、`--moe-replay` 和 `--topology` 使用 `ns3ub.cpio`。UB 场景使用 `ns3ub_cc.cpio`，由 `RSI_UB_CC_PLUGIN` 和 `RSI_UB_LB_PLUGIN` 分别指定拥塞控制和选路插件。未指定选路插件时沿用仿真器原有逻辑。Linux 原生运行不需要来宾镜像。

### ns-3-UB DCQCN 算法替换

`ub.dcqcn.v1` 任务把候选源码编译为 Linux 共享库，由 ns-3-UB 的 `RSI_UB_CC_PLUGIN` 入口加载。候选继承 `ns3::UbHostDcqcn` / `ns3::UbSwitchDcqcn`，可重写 DCQCN 的发送端、接收端和交换机 hook；种子是原版 DCQCN 的空子类封装，见 [ub_dcqcn_seed.cc](network_rsi/algorithms/ub_dcqcn_seed.cc)。快速验证：

```powershell
# 旧版两种子快速复现
.\.venv\Scripts\python.exe run.py --experiment experiments\ub_dcqcn_smoke.yaml
# 默认开发集和跨场景验证集
.\.venv\Scripts\python.exe run.py --experiment experiments\ub_dcqcn_run.yaml
# 以下进化命令调用付费模型
.\.venv\Scripts\python.exe run.py --experiment experiments\ub_dcqcn_evolve.yaml --live --iterations 3
```

默认 [ub.json](network_rsi/scenarios/ub.json) 使用 2 个开发用例和 8 个验证用例。进化时只将开发数据反馈给模型，冻结入选源码后再复测基线和入选算法。各组链路传播时延均为 100 ns，持续拥塞场景仿真上限为 40 ms，其余为 20 ms，表中 MB 按 1,000,000 字节计算。

| 集合 | 发送端 / 交换机 | 链路速率 | 负载 | 种子 |
|---|---|---|---|---|
| 开发 | 2 / 1 | 40 Gbps | 每端 20 MB，间隔 1 ms 启动 | 1、3 |
| 验证 | 4 / 1 | 40 Gbps | 持续拥塞，每端 12 MB，间隔 1 ms 启动 | 31、32 |
| 验证 | 4 / 1 | 100 Gbps | 每端 4 MB，同时向同一接收端发送 | 41、42 |
| 验证 | 8 / 1 | 200 Gbps | 8、2、0.5、0.125 MB 长短流混合，两批间隔 50 μs | 81、82 |
| 验证 | 16 / 3 | 400 Gbps | 经两台接入交换机汇聚，每端 1 MB，两批间隔 80 μs | 161、162 |

每个用例必须完成全部任务。分别计算基线与候选平均任务完成时延的比值，再对同一集合内各用例等权取几何平均。每组种子数相同，四种验证负载默认各占四分之一。建议同时查看逐用例分数，识别局部退化。每组仅两个种子，适合回归和初步泛化检查。历史对照请使用 [ub_smoke.json](network_rsi/scenarios/ub_smoke.json) 的原始种子 1、2，避免直接比较不同场景集合的总分。

插件工厂签名为 `extern "C" ns3::UbCongestionControl* rsi_create_cc(int nodeType)`。参数为节点类型，返回指针携带一个由加载器接管的引用。

UB 场景筛选沿用原始 JSON 所在目录解析 `dir`。复评 UB 归档时，程序会根据每个任务的起止时间重新计算平均时延，核对任务 ID、数量和汇总值。缺少任务明细或数据不一致的归档会被拒绝。
