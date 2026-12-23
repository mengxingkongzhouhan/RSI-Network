# RSI-Network　ADRS + ns-3 内层实验

本项目在现有 ADRS 的 OpenEvolve 上搜索双路径按流分配策略。每个通过校验且未重复的候选经过真实 ns-3 离散事件仿真，评分回传给 OpenEvolve。最后冻结开发集最优策略，再与等权基线一起跑验证集。外层 Agent、ADRS 自身优化及真实交换机配置不在本次范围。

## IACC 推理感知拥塞控制基线

按论文 *Inference-Aware Congestion Control for Distributed MoE Inference*（arXiv:2611.32083v1）实现的独立速率控制实验。它复用本项目的双链路 ns-3 后端，固定每条流的路径，在传输过程中调整各队列对（QP）的发包速率。原来的 ADRS 搜索仍优化静态分流概率，两种实验的指标分开记录。

本机已重建仿真程序。其他机器如果使用旧程序，请按下文先重建一次。

```powershell
.\run.cmd --iacc
# 使用自己的负载或参数文件
.\run.cmd --iacc .\network_rsi\iacc.json
```

每次在 `runs/<时间>-iacc/iacc-results.json` 保存完整配置和逐场景结果。按配置中的消费端顺序编号，从 0 开始。消费端的最后一份输入到达时刻记为 F，前序计算就绪时刻记为 R。下一阶段最早开始时刻为 max(R,F)，等待时间为 max(0,F−R)。终端打印每个场景的消费端平均等待时间和最晚开始时刻，单位均为微秒。JSON 另含各 QP 首次刷新时的目标速率、链路最低预算、遥测样本数、刷新次数和收发确认计数。

| 默认场景 | 主要检查内容 |
| --- | --- |
| figure-1 | 参考论文图 1。两组分别发送 60 和 40 包，A 已就绪，B 在 12 ms 就绪。首次分配从 48/48 变成 72/24 Mb/s |
| slack-donation | 有余量的组继续让出带宽，保留初始份额的下限 |
| two-links | 同一集合通信组横跨两条链路，在同一竞争连通分量内协调优先级 |
| skew-and-cap | 组内 QP 工作量和消费端就绪时刻不同，一个 QP 受 32 Mb/s 端点上限约束 |

**算法与对照**　`ns3/iacc.h` 用设备发送速率和队列占用计算链路预算（式 6、7），按未发送及未确认的线上比特数估算排空时间，结合受阻消费端数量选择优先组，按计算余量重新分配预算（算法 1）。组内按剩余数据量和阻塞情况加权，触及端点上限的 QP 先冻结，再分配其余份额（算法 2）。`ns3/iacc-scenario.h` 在确认事件中刷新绝对速率，刷新间沿用上次结果（算法 3 的简化实现）。等分对照使用完全相同的链路预算、反馈、端点约束与负载，先在链路上等分给活跃组，再在组内等权分给 QP。

**修改配置**　`network_rsi/iacc.json` 中两条有向链路按 0、1 编号。`capacity_mbps` 和 `delay_us` 为各自的容量和单程时延。每个消费端指定集合通信组 `group`、前序计算就绪时刻 `ready_us` 和必需输入 `inputs`。每份输入是一个 QP，指定链路 `link`、包数 `packets` 和可选端点上限 `limit_mbps`（默认链路容量）。每个场景支持 1 至 32 个 QP。默认参数为本项目的实验取值。

| 参数 | 默认值 | 含义 |
| --- | ---: | --- |
| alpha | 3 | 优先组相对权重 |
| beta | 2 | 非阻塞 QP 的权重除数 |
| rho | 0.2 | 让出带宽后保留的初始份额比例下限 |
| eta | 1 | 可分配的有效链路容量比例 |
| guard_us | 20 | 计算余量的保护间隔（μs） |
| refresh_us | 40 | 相邻两次速率刷新的最短间隔（μs） |

**仿真边界**　所有 QP 在 0 时刻以端点上限启动，每包载荷 1200 字节，另计 PPP 头 2 字节。每条 QP 只经过一条链路。发送设备在开始串行发送时采样队列和累计发送量，接收端收到包后经一次反向传播时延触发模拟 ACK。观测有效期 1 ms，排空时间窗取 100 μs 与四倍基础 RTT 中较大者。队列上限 512 包，溢出即报错，避免以丢包换取更短完成时间。实验未建模真实 RDMA/INT 报文、重传、动态请求到达或 GPU 执行队列。预设就绪时刻用于模拟计算重叠，等待时间不能直接当作论文中的 TTFT、TPOT，也不能据此推断相对 HPCC 的收益。

## 本机直接运行 ADRS

在 PowerShell 中执行以下命令。当前机器已经构建好仿真环境。

```powershell
cd D:\code\RSI-Network
.\run.cmd
```

默认使用本机回环地址的临时 HTTP 服务，依次提供三个固定公式，分别按容量、剩余容量、分流后剩余容量相等的原则分流。OpenEvolve 和 ns-3 均实际运行。无需 API Key，也不会调用云端。上游 ADRS 的客户端即使接入离线服务也会打印 DeepSeek Debug，以启动时的 offline 标志和 summary.json 的 mode 为准。默认三轮，离线最多三轮。

打开最近一次的报告：

```powershell
$run = Get-ChildItem .\runs -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'report.html') } | Sort-Object Name -Descending | Select-Object -First 1
Invoke-Item (Join-Path $run.FullName 'report.html')
```

### 启用 DeepSeek 生成候选（按 API 使用量计费）

```powershell
.\run.cmd --live --iterations 1
```

在本机终端隐藏输入 Key，或预先设置进程环境变量 DEEPSEEK_API_KEY。不要写入配置、提交到 Git 或发到聊天中。实际调用会发送提示词、候选程序和开发指标。默认模型 deepseek-flash，API 地址固定为 https://api.deepseek.com。建议先用一轮检查模型输出和费用。有效候选数为零时启动器返回错误，检查 logs 与 trials 中的拒绝原因。完全离线验证不证明账户权限、余额或云端响应正常。

### 复评一个候选及运行测试

```powershell
.\run.cmd --evaluate .\network_rsi\initial_program.py
$env:TEST_NS3 = '1'
python -X utf8 -m unittest discover -s tests -v
```

## 结构与数据流

```text
run.py / run.cmd                选择离线或云端、运行 OpenEvolve、冻结并复评
network_rsi/
  initial_program.py            初始策略，A 路径概率 0.5
  config.yaml                   模型、提示词和进化参数
  policy.py                     只解释白名单内的算术表达式
  scenarios.json                开发与验证场景、随机种子
  evaluator.py                  evaluate(program_path) 返回 combined_score 等指标
  feedback.py                   在下一次模型请求中附上拒绝原因或重复提示
  simulator.py / guest.py       调用本机 Linux 程序或一次性 Linux 虚拟机
  metrics.py                    独立检查包守恒并计算分数
  offline.py                    离线的三个测试候选
  report.py                     生成本地 HTML
ns3/network-rsi.cc              两条并行点对点瓶颈链路和按流哈希
tools/                          构建脚本与 Windows 依赖哈希
tests/                          策略、指标和仿真回归测试
runs/                           运行记录，Git 忽略
.local/                         本机编译依赖与虚拟机，Git 忽略
```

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
- 每个场景和种子等权，报告的 P99 是各次已接收前景包时延 P99 的均值。验证集不参与选择。评分是本实验的设计选择，可调整 metrics.py 后重新跑基线，不要混用不同规则的分数。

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
python run.py
```

若使用独立 ns-3 源码树，将 NS3_HOME 设为专用构建目录的源码根路径，脚本会把本项目场景复制到 scratch/ 并配置构建。也可用 NS3_BINARY 指定已编译的本项目场景二进制文件。Linux 原生启动脚本未在本机单独实测。
