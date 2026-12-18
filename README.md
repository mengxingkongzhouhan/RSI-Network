# RSI-Network　ADRS + ns-3 内层实验

本项目在现有 ADRS 的 OpenEvolve 上搜索双路径按流分配策略。每个候选经过真实 ns-3 离散事件仿真，评分回传给 OpenEvolve。最后冻结开发集最优策略，再与等权基线一起跑验证集。外层 Agent、ADRS 自身优化及真实交换机配置不在本次范围。

## 本机直接运行

在 PowerShell 中执行以下命令。当前机器已经构建好仿真环境。

```powershell
cd D:\code\RSI-Network
.\run.cmd
```

默认使用本机回环地址的临时 HTTP 服务，依次提供三个固定公式，分别按容量、剩余容量、分流后剩余容量相等的原则分流。OpenEvolve 和 ns-3 均实际运行。无需 API Key，也不会调用云端。上游 ADRS 的客户端即使接入离线服务也会打印 DeepSeek Debug，以启动时的 offline 标志和 summary.json 的 mode 为准。默认三轮，离线最多三轮。

打开最近一次的报告：

```powershell
$run = Get-ChildItem .\runs -Directory | Sort-Object Name -Descending | Select-Object -First 1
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
