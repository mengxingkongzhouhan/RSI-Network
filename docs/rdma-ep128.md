# EP128 上的 RDMA 拥塞控制仿真

[交互对比](../output/rdma-ep128/index.html) · [原始计数与批次时延](../output/rdma-ep128/summary.json) · [逐场景 CSV](../output/rdma-ep128/results.csv)

## 本次实测

[输入、逐批次事件与评分归档](../output/rdma-ep128/experiment.zip) 对应运行 `20261226-151718-679912-compare-cc.rdma.v1`。24 份输入与 `data/moe-ep128-v1.zip` 中的同名文件逐字节一致。每种协议完成 109,008 个 QP，收到 719,920 个数据包和同样数量的 ACK。

| 指标 | DCQCN | HPCC | TIMELY |
|---|---:|---:|---:|
| 24 批算术均值，μs | 33.789 | 35.382 | 33.789 |
| 最慢批次，μs | 94.162 | 98.878 | 94.161 |
| 验证集两场景几何平均加速比 | 1.00000 | 0.94808 | 0.99999 |
| 降速次数 | 19 | 190,295 | 0 |
| 低于线速目标时发出的包 | 1 | 39,745 | 0 |

DCQCN 和 TIMELY 总体差异不到每批 1 ns。DCQCN 仅在热点轮换时收到 43 个带 CNP 标志的 ACK。TIMELY 的最大反馈 RTT 为 32.760 μs，低于默认低阈值。这个负载以短流为主，不能据此判断重拥塞下的优劣。

HPCC 在 `prefill-rotating` 上的平均批次耗时为 94.216 μs，比 DCQCN 的 84.688 μs 高 11.25%。以专家 16 为例，DCQCN 下批次 0 在绝对时刻 30.091 μs 开算，批次 2 在 32.122 μs 收齐输入后等待。HPCC 下批次 2 在 32.122 μs 先开算，批次 0 在 39.536 μs 收齐输入，等待 17.506 μs 才能开算。专家 72 也发生了批次 1 和 3 的先后反转。这个例子展示了通信时序如何影响计算排队，不能单凭这组实验分离协议头和调速的影响。

在独立的 96 对 1 汇聚测试中，三者均有实际降速。总耗时依次为 DCQCN 4.803 ms、HPCC 2.707 ms、TIMELY 3.975 ms。该负载故意将流量集中到单个出口，仅用于验证拥塞响应。

## 复现

本机已具备交叉编译工具、Linux sysroot 和无网络的 QEMU 来宾。首次在另一台 Windows 机器部署时，先按项目 README 准备 Python、7-Zip 和依赖，执行 `python tools/build_windows.py`。本次只需在已有环境上增加一次独立构建。

```powershell
$python = "..\ADRS-main\.venv\Scripts\python.exe"
& $python tools/build_qp.py --clean
.\run.cmd --experiment experiments/rdma_moe.yaml
```

构建脚本按 SHA-256 校验 [aliyun/ns-3-alibabacloud 的 dev/qp 提交 eb45e7f](https://github.com/aliyun/ns-3-alibabacloud/tree/eb45e7f2c1340e80508e3c827989e47f15a034a9/simulation)，在 `.local/qp` 中编译 ns-3.36.1 的场景所需源码，输出 `qp-ep128`。使用单线程离散事件模拟器。不同场景可在独立虚拟机并行运行。原有 ns-3.37 模拟器仍供其他实验使用。

下面的 `$run` 选用最近一次 RDMA 对比。可直接重评分。生成报告时使用单独的输出目录以保留旧结果。压力测试独立于主实验，跳过它时报告只显示 MoE 数据。

```powershell
$run = (Get-ChildItem runs -Directory -Filter "*-compare-cc.rdma.v1" | Sort-Object Name | Select-Object -Last 1).FullName
.\run.cmd --rescore $run --objective max_batch_latency
& $python tools/qp_incast.py "$run/report/incast"
& $python tools/qp_report.py $run "$run/report"
$env:TEST_QP = "1"
& $python -m unittest discover -s tests -p test_qp.py -v
```

## 五个模块

| 模块 | 接口和文件 | 责任 |
|---|---|---|
| 算法 | `cc.rdma.v1`，`network_rsi/algorithms/formats.py` | 解析固定协议名。实际控制器由分支的 `rdma-congestion-ops.cc` 实现，模式 1、3、7 对应 MellanoxDcqcn、Hpcc、Timely |
| 场景 | `moe_ep128`，`scenarios/catalog.py` 和 `scenarios/moe.py` | 固定 Top-2 路由、流量、计算时长、发布时刻和种子，归档文件哈希 |
| 执行 | `alibaba_qp`，`executors/qp_backend.py` 和 `ns3/qp-sim.cc` | 建网、回放、逐包处理和采集观测，校验数据、路径、ACK 和完成状态 |
| 评估 | `batch_latency`，`evaluation/objectives.py` | 按场景计算 DCQCN 平均时延除以候选平均时延，再取几何平均。大于 1 表示加速。也能离线改用最慢批次 |
| 进化 | `evolution/search.py` | 本配置为固定比较，无模型调用。独立的 `cc.rdma.policy.v1` 接口支持 ADRS 整算法生成 |

## DCQCN 全算法进化

[进化实验](../experiments/dcqcn_evolve.yaml) 使用 [独立的 Incast 流量](../network_rsi/scenarios/incast.json)。[种子](../ns3/examples/dcqcn.cpp) 在独立进程中执行，使用 [事件接口](../ns3/rdma-api.h) 与 [仿真适配器](../ns3/qp-adapter.h) 交互。在 96 对 1 的测试中，可编辑种子与内置算法的逐字段输出一致。

各发送端同时经同一台 L1 发往节点 127，计算 1 μs 后原路回传。开发集使用 96 对 1 和 64 对 1，每源分别发出 512 KiB 和 192 KiB。验证集使用 80、112、32 个源，每源分别为 320、384、256 KiB。进化时只向模型提供开发集结果。每次可以替换整个 Policy，包括启动、状态、ACK 与拥塞反馈处理、三路单次定时器、降速和恢复。调度器、接收端及交换机保持固定。

在 3 岛共享总预算的实验中，按全局轮次触发 ADRS 环形迁移。首个实验由最初计划的 10 轮缩短至 3 轮，未触发第 5 轮迁移。保留初始计划以供审计，实际轮次见实验包的 `search.json`。第 3 轮沿用停止前已返回的模型代码，完成本地仿真后按开发集分数选优。报告同时列出最佳新候选与种子的验证结果。

`core/registry.py` 只组合兼容接口。运行目录中的 `baseline`、`initial`、`timely` 分别指 DCQCN、HPCC、TIMELY。每个场景的 `sim/<标签>/<分组>/<场景>/` 下有 `timed_flows.csv`、`expert_times.csv`、`batches.csv` 和 `replay.json`。完整实验有 4 个开发场景、2 个验证场景，共 24 个批次，每个算法单独回放一次。

## 拓扑、时序与统计

- 128 个 L0 节点按连续编号每 8 个一组。每个节点有 7 条组内直连和 8 条 L1 上联。8 台 L1 各接全部 L0。共 448 + 1024 条全双工链路，每方向 400 Gbps，每跳 200 ns。回环占用编号 0，不计入物理端口。
- 每个批次、阶段、源宿对建立一个独立 QP。组内直接通信，跨组使用原 `via_l1`，ACK 原路返回。专家收齐输入即进入本专家的 FIFO 计算队列，计算完成即回传，跨批次共享计算资源。只在本地的分配占用计算资源。批次计时从发布到全部计算和回传数据抵达，末尾 ACK 回收单独核验。
- 激活载荷为 8192 B。为让短流能收到中间反馈，协议载荷 MTU 选为 2048 B，逐包确认。兼容旧评估接口的 `packets`、`sent`、`rx` 和 `hops` 使用激活单位。实际数据包、交换机转发和 ACK 计数见 `rdma`。数据包包含 14 B 二层头、20 B IP、8 B UDP、10 B 序号及优先级头，以及 0 / 42 / 8 B 遥测信息。这里没有计算真实以太网线路的全部物理层开销。
- 交换机缓存 32 MiB，ECN Kmin 800 kB、Kmax 3200 kB、Pmax 0.2，PFC 关闭。每 QP 使用独立控制器，DWRR 发送，初始速率 400 Gbps。窗口取各路径估算的带宽时延积，每 ns 为 50 B，考虑传播和数据包与 ACK 的串行化。纳秒分辨率会造成取整。TIMELY 使用上游默认低高阈值 50 / 500 μs。未按本拓扑逐算法调参。
- 对每个被完整确认的 QP，上游在最后一个 ACK 结束消息。其余 ACK 才交给 `HandleAck`。DCQCN 的拥塞反馈为 ACK 里的 CNP 标志。低速发包按发包时控制器目标速率统计，无法单独证明包在网卡排队的具体原因。
- 输入使用既有合成 MoE 轨迹。压力测试固定 L1 为 0，96 个源各向 127 号节点发送 64 个激活，计算 1 μs 后反向回传，种子 301。它用于检验反馈链路，不参与 MoE 评分。

## 与原分支的差异

适配集中在 [构建脚本](../tools/build_qp.py) 和 [场景驱动](../ns3/qp-sim.cc)，保留三种算法的调速公式。下载压缩包保持不变。

1. 交换机数组按本拓扑分配 129 个索引。用源端口低 3 位携带轨迹的 L1 编号，收发两侧使用一致的路径。增加收到数据、转发、ACK、目标速率和队列采样，修复发送完成回调缺失返回值。
2. 该提交的 SimpleSeqTsHeader 已使用 64 位序号和 16 位优先级。交换机写入 INT 的偏移从旧的 6 B 改成 10 B，并通过对齐的临时对象更新。每个 HPCC ACK 校验直连 0 跳或跨组 1 跳。
3. DWRR 在没有待发数据或窗口已满时等待 ACK，不为这些 QP 计算令牌重试时间。这样避免负的令牌缺口被转换为无符号字节数。更早的可发事件会提前已有定时器。压力测试复测使用同一套修正，主结果全部来自修正后的二进制。
