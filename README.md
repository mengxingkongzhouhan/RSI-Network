# RSI-Network　网络算法实验与进化

## 模块化实验入口

[DCQCN 整算法进化报告](output/dcqcn-incast/index.html) · [进化配置](experiments/dcqcn_evolve.yaml) · [拥塞流量定义](network_rsi/scenarios/incast.json)

在上面配置中使用 `cc.rdma.policy.v1` 进化完整的每 QP 发送端算法。先按 [RDMA 部署说明](docs/rdma-ep128.md) 构建带 `qp-adapter.h` 的版本。运行 `.\run.cmd --experiment experiments/dcqcn_evolve.yaml --mode run` 可在本地测量 DCQCN 种子。加速比使用原始耗时除以新耗时，开发集按耗时 80%、峰值队列 20% 的加权几何平均选优。运行 `.\run.cmd --experiment experiments/dcqcn_evolve.yaml --live` 会重新发起 3 轮付费请求。

[EP128 RDMA 实测报告](output/rdma-ep128/index.html) · [部署与口径](docs/rdma-ep128.md) · [三种控制器配置](experiments/rdma_moe.yaml)

已构建 Alibaba `dev/qp` 的 Windows 环境可运行 `.\run.cmd --experiment experiments/rdma_moe.yaml`。该配置比较 DCQCN、HPCC 和 TIMELY，使用独立的 `alibaba_qp` 执行器。

[完整负载均衡实测报告](output/lb-full/index.html) · [逐场景与逐轮数据](output/lb-full/summary.json) · [第 10 轮入选策略](experiments/reference/balance_full.cpp)

默认 `.\run.cmd` 在 EP128 上离线进化完整 C++ 负载均衡程序，使用三个本地候选做端到端检查。加 `--live --iterations 10` 会调用真实 DeepSeek API。完整拥塞控制用 `--moe-evolve`。旧双路径公式实验改用 `--two-path`。使用旧来宾镜像的机器请先执行 `python tools/build_windows.py` 重建。

在项目根目录运行以下命令。配置引用项目内的历史冠军源码，可脱离原来的 `runs/` 目录重现对比。Windows 使用现有的 `run.cmd`，其他环境使用 `python run.py`。读取 YAML 需要 PyYAML。

```powershell
# 原始 IACC 和历史单岛完整控制器，六个 EP128 MoE 场景
.\run.cmd --experiment experiments/moe.yaml

# 等权分流和历史双路径策略，六个场景各三个随机种子
.\run.cmd --experiment experiments/balance.yaml

# EP128 完整 C++ 运行时选路对比，固定原始 IACC
.\run.cmd --experiment experiments/balance_moe.yaml

# 旧的 EP128 权重函数模式
.\run.cmd --experiment experiments/balance_moe_weights.yaml

# 以旧负载均衡策略为起点，真实 DeepSeek API 搜索 10 轮，会产生费用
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

[EP128 完整选路配置](experiments/balance_moe.yaml)以[旧策略的完整 C++ 迁移版](ns3/examples/lb-legacy.cpp)为起点。ADRS 默认生成整份源文件。可在 YAML 的 `evolution` 中指定 `diff_based_evolution: true` 使用 OpenEvolve 原生补丁。两种模式都能改变整个策略。候选可自行选择路径、维护状态、分别决定 Dispatch 与 Combine 的路由。组内直连、本地计算、Expert 选择和 IACC 固定。[接口与限制](docs/architecture.zh-CN.md#完整负载均衡策略)。

参见[模块接口、可用配置和扩展方式](docs/architecture.zh-CN.md)。[MoE 示例](experiments/moe.yaml)和[双路径示例](experiments/balance.yaml)共用一套编排器。旧命令仍支持原有报告格式，原单独的拓扑探测和双链路 IACC 诊断也可继续使用。

旧版 EP128 权重函数的 10 轮搜索和三组随机种子实测见[交互报告](output/lb-ep128/index.html)与[逐场景数据](output/lb-ep128/summary.json)。配置中 `algorithm.candidates` 只用于对比，进化从 `algorithm.initial` 开始。

两组原有示例的实测值、历史结果核对与已知差异见[重构回归报告](output/modular-regression.md)。

## 既有实验

本项目在现有 ADRS 的 OpenEvolve 上搜索双路径按流分配策略，或在 136 节点的 MoE 网络上以 IACC 为初代进化整个拥塞控制程序。每个通过校验且未重复的候选经过 ns-3 离散事件仿真，评分回传给 OpenEvolve。开发集选出策略后，冻结参数并在验证集上复测。

## 两层 400 Gb/s 拓扑

运行 `.\run.cmd --topology`（Linux 下用 `python run.py --topology`）在 ns-3 中建立 136 个节点和 1,472 条全双工点对点链路。每个端口在两个方向上各有 400 Gb/s 带宽。使用旧仿真程序的机器需要先按下文重建。

| 层级 | 节点 | 端口分配（编号从 0 开始） |
| --- | --- | --- |
| L0 | 0 至 127，每连续 8 个节点一组 | 0 至 6 按编号升序连接组内其他 7 个节点，7 至 14 依次连接 L1-0 至 L1-7 |
| L1 | 0 至 7 | 每台 128 个端口，端口 i 连接 L0-i |

16 个组各有 28 条组内链路，共 448 条。另有 1,024 条 L0 与 L1 之间的链路。不同组的 L0 节点间没有直连，跨组可经任一 L1 转发。L1 之间没有链路。

`ns3/l0-l1.h` 中的 `fabric::Topology` 创建物理拓扑，`egress(src, dst, via)` 选择组内直连端口或指定的 L1 上联端口。独立探测场景在各组内发 896 个单跳包，再从每个 L0 经 8 个 L1 分别转发到下一组的对应节点，共 1,024 个双跳包。每个方向各使用一次，逐端口核对带宽、接线和到达时刻。探测默认传播时延和转发处理时延为 0，每包含 PPP 头共 1,000 字节，单跳串行发送耗时 20 ns。此场景用于验证物理连接，下文的 MoE 回放与 IACC 进化也使用这套拓扑。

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

`--moe-evolve` 默认将一份完整的 C++17 控制器作为一个个体。初代 `initial.cpp` 由 [原始 IACC](ns3/iacc.h) 和[接口适配代码](ns3/seed-adapter.inc) 合成，模型能看到并重写整个实现。每轮只对完整程序打一次综合分。可以直接从全网状态分配速率，也可以发明自己的分组、优先级、历史预测和调度流程。原始 IACC 的容量估计、Group 选择、带宽让渡和加权分配均可删除。

```powershell
.\run.cmd --moe-evolve --iterations 3
.\run.cmd --moe-evolve --live --iterations 10
```

第一条离线验证框架，依次使用[双跳等分](ns3/examples/direct.cpp)、[队列历史与动态刷新](ns3/examples/pressure.cpp)、[剩余带宽再分配](ns3/examples/residual.cpp)三份预置程序。第二条会调用 DeepSeek 官方 API 并计费。优先读取进程变量 `DEEPSEEK_API_KEY`，其次读取 `ADRS_HOME/deepseek.yaml` 中指向官方地址的凭据，缺失时在终端隐藏输入。模型收到任务、候选代码、编译或运行错误及开发指标。验证结果留在本机。完整源码的 token 用量可能高于原参数模式。

### 三岛整程序搜索

```powershell
.\run.cmd --moe-evolve --three-islands --live --iterations 50
```

上面的命令会调用真实 DeepSeek API 并计费。50 轮为三个岛合计的提案预算，初始 IACC 的评测和迁移副本不占预算。不加 `--three-islands` 仍为单岛。三岛配置使用总种群上限 100、档案上限 40、探索比例 0.3、利用比例 0.6。每个候选仍可重写整个 C++ 控制器。

沿用 ADRS 的岛屿调度。当三个岛中最大的代数比上次迁移时增加 5，触发一次环形迁移。每个岛按开发分数取前 20%（向下取整，至少一个），跳过已迁入的副本，将其余入选程序复制给左右邻岛。迁移不会重新请求模型。代数计数、入库岛和父程序所属岛可能不同，详见每轮 `checkpoints/checkpoint_N/metadata.json` 和 `programs/*.json`。各岛共享档案，模型也能看到最近 12 条全局开发反馈。

### 策略接口和约束

每个场景独立构造一个 `struct Policy`，实现 `void decide(const Snapshot& s, Decision& d)`，成员变量可保存跨决策状态。实际定义见 [policy-api.h](ns3/policy-api.h) 和 [模型提示词](network_rsi/evolution/prompts.py)。使用 ASCII C++，标准容器和数学头文件由 [worker](ns3/policy-worker.cpp) 预先引入，禁止自定义预处理指令、汇编和外部 I/O。每轮完整替换，校验器会拒绝与已通过程序仅在空白、注释或普通十进制数值上有区别的提案，文本检查不能证明语义不同。

- `s.ports` 提供每个方向的实测发送速率、队列比特数和最近一次有效反馈时间。时间单位为秒，速率为 bit/s，字段名带 Ns 的时间为纳秒。
- `s.flows` 提供所有活跃 QP 的稳定 ID、源宿、两跳端口、组、就绪时刻、未发送和未确认包数、当前速率等。组编号仍按批次和通信阶段合成，专家就绪状态取自仿真器。策略可以忽略组编号。
- `d.grants[i].rate` 对未发完的 QP 至少为 1 bit/s，已发完的填 0，且不得超过单流上限或任何一跳的物理总容量。首包额度 `firstCredit` 取 0 到 1，1 表示获得第一次授权即可入队，真实物理端口仍按 400 Gb/s 串行发送。
- `d.refresh` 设定 ACK 刷新最短间隔（0.2 到 100 μs），新需求也会触发重算。`d.combineDelayNs` 设定后续回传合并等待上限（0 到 5000 ns）。拓扑、路径、流量、物理排队、ACK、计算依赖及评价器固定。
- 当前整程序模式使用 Windows 上的 Zig 交叉编译和无网络、无持久盘的 Linux QEMU 客体。旧环境先用 `python tools/build_windows.py` 重建并取消 `NS3_BINARY` 覆盖。候选可执行文件只在客体内的独立低权限进程运行，使用限时、限内存和二进制管道。宿主负责源码检查与编译，不能将此视为对恶意编译输入的完整沙箱。原生 Linux 入口仍支持参数模式。

### 评分与复测

从批次释放到最后一次计算或回传完成计时。先求每个场景的平均耗时，再对四个开发场景的“原始 IACC 耗时 ÷ 候选耗时”取等权几何平均，越高越好。同分保留较早结果。选定后用两个独立场景对比原始、胜出和不限速三种策略。报告中的相对耗时变化为得分的倒数减 1。宿主计算开销另行记录，不计入仿真时间。

输出位于 `runs/<时间>-moe-controller-{offline,deepseek}/`。查看 `report.html` 和 `rounds.csv`。每轮源码存入 `programs/`，选中程序为 `frozen.cpp`。原始回复位于 `responses.jsonl`，详细记录见 `trials/`、`sim/` 和 `validation/`。以下命令在当前默认数据集上本地复测。

```powershell
$run = Get-ChildItem .\runs -Directory -Filter '*-moe-controller-*' | Where-Object { Test-Path (Join-Path $_.FullName 'frozen.cpp') } | Sort-Object Name -Descending | Select-Object -First 1
.\run.cmd --moe-evaluate (Join-Path $run.FullName 'frozen.cpp')
```

原六参数搜索保留在 `--moe-evolve --params-only`，输出仍为 `frozen.py`。可用 `.\run.cmd --moe-evaluate .\network_rsi\algorithms\iacc_seed.py` 回放初始参数。单独运行 `--moe` 是不限速对照。

## IACC 推理感知拥塞控制基线

按论文 *Inference-Aware Congestion Control for Distributed MoE Inference*（arXiv:2611.32083v1）实现的独立速率控制实验。它复用本项目的双链路 ns-3 后端，固定每条流的路径，在传输过程中调整各队列对（QP）的发包速率。原来的 ADRS 搜索仍优化静态分流概率，两种实验的指标分开记录。

本机已重建仿真程序。其他机器如果使用旧程序，请按下文先重建一次。

```powershell
.\run.cmd --iacc
# 使用自己的负载或参数文件
.\run.cmd --iacc .\network_rsi\scenarios\iacc.json
```

每次在 `runs/<时间>-iacc/iacc-results.json` 保存完整配置和逐场景结果。按配置中的消费端顺序编号，从 0 开始。消费端的最后一份输入到达时刻记为 F，前序计算就绪时刻记为 R。下一阶段最早开始时刻为 max(R,F)，等待时间为 max(0,F−R)。终端打印每个场景的消费端平均等待时间和最晚开始时刻，单位均为微秒。JSON 另含各 QP 首次刷新时的目标速率、链路最低预算、遥测样本数、刷新次数和收发确认计数。

| 默认场景 | 主要检查内容 |
| --- | --- |
| figure-1 | 参考论文图 1。两组分别发送 60 和 40 包，A 已就绪，B 在 12 ms 就绪。首次分配从 48/48 变成 72/24 Mb/s |
| slack-donation | 有余量的组继续让出带宽，保留初始份额的下限 |
| two-links | 同一集合通信组横跨两条链路，在同一竞争连通分量内协调优先级 |
| skew-and-cap | 组内 QP 工作量和消费端就绪时刻不同，一个 QP 受 32 Mb/s 端点上限约束 |

**算法与对照**　`ns3/iacc.h` 用设备发送速率和队列占用计算链路预算（式 6、7），按未发送及未确认的线上比特数估算排空时间，结合受阻消费端数量选择优先组，按计算余量重新分配预算（算法 1）。组内按剩余数据量和阻塞情况加权，触及端点上限的 QP 先冻结，再分配其余份额（算法 2）。`ns3/iacc-scenario.h` 在确认事件中刷新绝对速率，刷新间沿用上次结果（算法 3 的简化实现）。等分对照使用完全相同的链路预算、反馈、端点约束与负载，先在链路上等分给活跃组，再在组内等权分给 QP。

**修改配置**　`network_rsi/scenarios/iacc.json` 中两条有向链路按 0、1 编号。`capacity_mbps` 和 `delay_us` 为各自的容量和单程时延。每个消费端指定集合通信组 `group`、前序计算就绪时刻 `ready_us` 和必需输入 `inputs`。每份输入是一个 QP，指定链路 `link`、包数 `packets` 和可选端点上限 `limit_mbps`（默认链路容量）。每个场景支持 1 至 32 个 QP。默认参数为本项目的实验取值。

| 参数 | 默认值 | 含义 |
| --- | ---: | --- |
| alpha | 3 | 优先组相对权重 |
| beta | 2 | 非阻塞 QP 的权重除数 |
| rho | 0.2 | 让出带宽后保留的初始份额比例下限 |
| eta | 1 | 可分配的有效链路容量比例 |
| guard_us | 20 | 计算余量的保护间隔（μs） |
| refresh_us | 40 | 相邻两次速率刷新的最短间隔（μs） |

**仿真边界**　所有 QP 在 0 时刻以端点上限启动，每包载荷 1200 字节，另计 PPP 头 2 字节。每条 QP 只经过一条链路。发送设备在开始串行发送时采样队列和累计发送量，接收端收到包后经一次反向传播时延触发模拟 ACK。观测有效期 1 ms，排空时间窗取 100 μs 与四倍基础 RTT 中较大者。队列上限 512 包，溢出即报错，避免以丢包换取更短完成时间。实验未建模真实 RDMA/INT 报文、重传、动态请求到达或 GPU 执行队列。预设就绪时刻用于模拟计算重叠，等待时间不能直接当作论文中的 TTFT、TPOT，也不能据此推断相对 HPCC 的收益。

## 本机直接运行双路径 ADRS

在 PowerShell 中执行以下命令。当前机器已经构建好仿真环境。

```powershell
cd D:\code\RSI-Network
.\run.cmd --two-path
```

默认使用本机回环地址的临时 HTTP 服务，依次提供三个固定公式，分别按容量、剩余容量、分流后剩余容量相等的原则分流。OpenEvolve 和 ns-3 均实际运行。无需 API Key，也不会调用云端。上游 ADRS 的客户端即使接入离线服务也会打印 DeepSeek Debug，以启动时的 offline 标志和 summary.json 的 mode 为准。默认三轮，离线最多三轮。

打开最近一次的报告：

```powershell
$run = Get-ChildItem .\runs -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'report.html') } | Sort-Object Name -Descending | Select-Object -First 1
Invoke-Item (Join-Path $run.FullName 'report.html')
```

### 启用 DeepSeek 生成候选（按 API 使用量计费）

```powershell
.\run.cmd --two-path --live --iterations 1
```

在本机终端隐藏输入 Key，或预先设置进程环境变量 DEEPSEEK_API_KEY。不要写入配置、提交到 Git 或发到聊天中。实际调用会发送提示词、候选程序和开发指标。默认模型 deepseek-flash，API 地址固定为 https://api.deepseek.com。建议先用一轮检查模型输出和费用。有效候选数为零时启动器返回错误，检查 logs 与 trials 中的拒绝原因。完全离线验证不证明账户权限、余额或云端响应正常。

### 复评一个候选及运行测试

```powershell
.\run.cmd --evaluate .\network_rsi\algorithms\initial_program.py
$env:TEST_NS3 = '1'
python -X utf8 -m unittest discover -s tests -v
```

## 结构与数据流

```text
run.py / run.cmd                解析命令行，启动实验或离线重评
experiments/                    YAML 实验配置与参考算法
network_rsi/
  core/                         实验接口、执行顺序、模块注册与路径解析
  algorithms/                   算法解析、种子、源码检查与 C++ 编译
  scenarios/                    双路径、MoE、Incast、拓扑和场景文件
  executors/                    原生 ns-3、Alibaba QP 与 QEMU 运行环境
  evaluation/                   评分函数和历史观测重评
  evolution/                    ADRS 搜索、模型配置、回调和历史反馈
  reports/                      双路径与 MoE 报告生成
  legacy/                       旧命令入口与旧模块导入兼容
ns3/                            C++ 场景、策略接口和示例程序
tools/                          构建脚本与 Windows 依赖哈希
tests/                          策略、指标和仿真回归测试
runs/                           运行记录，Git 忽略
.local/                         本机编译依赖与虚拟机，Git 忽略
```

从 [core/registry.py](network_rsi/core/registry.py) 的 `launch()` 和 [core/experiment.py](network_rsi/core/experiment.py) 的 `run_experiment()` 可以跟踪一次实验。新代码使用子包路径，例如 `from network_rsi.executors import qp_backend`。旧的 Python 模块导入、按文件名加载的 ADRS 回调、命令行和 YAML 中原有的内置场景与种子路径仍可使用。直接用文件系统读取配置或源码的脚本请更新路径，例如 `network_rsi/scenarios/moe.json`、`network_rsi/algorithms/iacc_seed.py` 和 `network_rsi/evolution/config.yaml`。

### 双路径公式搜索

运行时，ADRS 选择父代并请求候选。评估器读取候选源码，用 AST 逐项解释表达式，不导入、不执行模型产生的 Python 文件。候选只能定义一个 weight_a 函数，保留初始函数的参数名和顺序。允许局部变量、有限数值、四则运算、min、max、abs 及单个 return。策略不允许访问文件、导入模块、循环或运行命令。输出为 [0,1] 内的 A 路径概率，B 使用剩余概率。非法候选记零分；没有有效子代时该次实验失败。

### 候选校验、去重与反馈

- 源码上限为 4,096 个字符，抽象语法树（AST）上限为 300 个节点。超限时记录实际数量与限制，算术错误会标明触发错误的开发场景。保留原有的运算白名单。
- 每次实验单独去重，等权基线也参与。结构指纹忽略空白、注释、局部变量改名和等值数字写法。它不判断任意两个表达式是否数学等价。仅在有限场景上输出相同的不同公式仍可参评。
- 重复或非法候选占用本轮，记零分并跳过 ns-3。下一次请求会附上最近的拒绝原因，重复时还会提示原策略与原分数。成功后清除上一条提示。不会为此额外发起模型请求。最后一轮的原因保存在记录中。
- 当前使用单个评估进程和完整函数生成。ADRS 可能预排父代，因此在模型请求发出前读取本次实验的最新开发记录。独立验证和单独复评不使用去重结果。
- 查看 `trials/` 中的 `rejection` 和 `duplicate_of`，或打开报告的“跳过仿真的候选”。`summary.json` 中 `valid_children`、`duplicate_children`、`rejected_children` 分别统计实测的新候选、重复候选与其他被拒候选。

在安装了本机 ADRS 依赖的 Python 环境中同时设置 `TEST_ADRS=1` 和 `TEST_NS3=1`，再运行上面的测试命令即可覆盖请求反馈和真实仿真。测试不会调用付费 API。

## 仿真模型与评分

- 两个节点、两条并行全双工点对点链路，每条链路只用一个方向。发送端使用 ns-3 PointToPointNetDevice、DropTail 队列和真实事件调度。载荷是 1,200 字节的定长包，仿真时长为 300 ms 加队列排空时间。无 TCP、重传、RDMA 或动态路由。
- 每条路径有固定速率的背景流。前景总负载平均分给多条流，流起始相位随机。相同种子固定各流的哈希与到达序列；哈希小于 A 权重则整条流走 A。策略在场景开始前计算一次，不在传包过程中改路。按流哈希可能导致实际流数比例偏离目标。
- scenarios.json 中 cap、bg、offered 的单位为 Mbit/s，delay 单位为微秒，queue 单位为包。开发集包含 A 忙、B 忙、非对称容量，验证集包含平衡负载、反向非对称和过载。每个场景三个种子，示例使用缩小的带宽以便在笔记本上复现。
- 单次综合分 = 0.45 × 前景包交付率 + 0.25 / (1 + P99毫秒数) + 0.15 × Jain 公平性 + 0.15 × 背景包交付率。Jain 指数按各前景流收包数计算。有效吞吐量是最终收到的前景载荷比特数除以发送窗口长度。丢包与交付率在 JSON 中以 0 到 1 表示。
- 每个场景和种子等权，报告的 P99 是各次已接收前景包时延 P99 的均值。验证集不参与选择。评分是本实验的设计选择，可以通过 --rescore 对新归档重新计算，不要混用不同规则的分数。

## 结果和追踪

每次独立创建 runs/日期时间-模式/。report.html 为汇总报告，observations.csv 为逐场景数据。trials/ 保存每个候选源码、分数和原始包计数。checkpoints/ 是 OpenEvolve 检查点，best/best_program.py 为开发集最优程序。validation.json 包含冻结后的基线及最优策略复测数据。summary.json 记录实验模式、得分与有效候选数。配置和场景文件会复制到结果目录。

本机离线验收覆盖 54 次仿真，即开发集 4 个策略 × 3 场景 × 3 种子，以及验证集 2 个策略 × 3 场景 × 3 种子。两次完整运行的 observations.csv 内容相同。结果仅代表预设候选与这组负载，不能推断真实网络性能或大模型优化能力。

## 在其他环境重建

仓库使用本地已有的 ADRS 变体。默认查找同级 ADRS-main 的 openevolve/，也可用 ADRS_HOME 指定其根目录。上游代码及模型密钥均未复制到仓库。Windows 启动器优先使用 ADRS 的 .venv。Python 推荐 3.12。

**Windows x64** 使用独立 Linux 来宾系统。已在当前机器配置好 .local/guest/，无需 WSL、管理员权限或系统配置变更。每批次由 QEMU 以软件模拟方式启动一次，无网卡、共享文件夹或持久磁盘。Linux 客户机只接收校验过的数字列表。本地构建的原生 Windows ns-3.44 程序受到系统应用控制限制，本项目验收实际使用 Debian 12 的 ns-3.37。

修改 C++ 后，或在另一台 Windows 机器首次安装时，用 Python 3.12、7-Zip 与系统 tar 运行以下命令：

```powershell
python tools\build_windows.py
.\run.cmd
```

构建器使用 tools/windows-lock.json 锁定的 QEMU、Zig、Linux 内核和 Debian 依赖。首次运行需联网下载数百 MB，建议预留 2 GB。上游若移除某版本或替换内核，需核对来源并更新版本锁，构建器会拒绝不匹配的文件。当前主机用已校验的本机缓存复建。克隆仓库不会自动携带 .local/。

**Linux / WSL** 可直接用系统 ns-3。Debian 12 可安装 g++、pkg-config、libns3-dev、libgsl-dev、python3-dev、python3-venv。先设置 ADRS_HOME，进入本项目目录：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e "$ADRS_HOME"
bash tools/build_linux.sh
python run.py --two-path
```

若使用独立 ns-3 源码树，将 NS3_HOME 设为专用构建目录的源码根路径，脚本会把本项目场景复制到 scratch/ 并配置构建。也可用 NS3_BINARY 指定已编译的本项目场景二进制文件。Linux 原生启动脚本未在本机单独实测。
