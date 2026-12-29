# RSI-Network · MoE 单层合成流量 v1

本数据集为 128 个 L0 节点和 8 个 L1 节点的 400 Gb/s 全双工拓扑构造。参数是仿真假设，数据不来自生产环境或论文实测。每个批次独立进入一个 MoE 层。prefill 和 decode 分别代表大批量和小批量负载，未模拟完整模型、请求生成或 KV 传输。

## 使用方式

- 做按时刻注入的网络模拟时，直接读取场景目录下的 `timed_flows.csv`，以 ns 为时间单位，按行释放整条流。该文件已包含 dispatch 和 combine。切勿再额外反向生成一次。
- 做调度或拥塞控制对比时，读取 `case.json`、`routes.csv`、`flows.csv` 和 `experts.csv`。由实际到达时间触发计算和后续回传。不要沿用基线测得的 combine 时刻，否则可能在新策略尚未收齐输入时提前发送。
- `summary.csv` 每行一个场景。先使用 development 场景优化，冻结参数后再用 validation 评测。每个场景内时间都从 0 开始，跨场景没有依赖。

## 路由和流量

每个 L0 节点对应一个 rank 和一个专家，编号均为 0 至 127，按连续 8 个编号组成 Full Mesh。每个词元选择两个不同专家。一个专家分配携带一个 4096 维 BF16 向量，单方向 8192 字节。每个专家返回同样大小的结果，不计门控权重、填充、压缩或协议控制流量。每批中同一源、宿和阶段的远端分配聚合成一条流。同一节点上的分配只消耗计算资源。源与宿在同组时走直连，跨组时按节点对用独立伪随机序列选择 0 至 7 的 L1 节点，回程沿同一路径。每个方向的物理端口速率为 400 Gb/s。

| 默认场景 | 用途 | 批次 | 每批每 rank 词元数 | 路由 |
|---|---|---:|---:|---|
| prefill-uniform | 开发 | 2 | 32 | 全局均匀抽取 |
| prefill-hot | 开发 | 2 | 32 | 每次抽样有 55% 概率从 8 个固定热点中选择 |
| prefill-local | 开发 | 2 | 32 | 每次抽样有 80% 概率从所在的 8 个节点中选择 |
| decode-small | 开发 | 6 | 4 | 全局均匀抽取，批次间隔 6000 ns |
| prefill-rotating | 验证 | 4 | 24 | 65% 热点偏置，热点集合逐批移动 8 个编号，在两组热点间交替 |
| decode-burst | 验证 | 8 | 6 | 40% 热点偏置，每 4 批形成一次突发 |

偏置以外的抽样从全体专家中选择，可能再次命中热点或本组。第二个专家与第一个相同时重抽，因此配置概率和最终比例存在差别。固定热点为 0、16、32、48、64、80、96、112。每个场景的随机种子和批次发布时间见 `case.json`。

## 文件和字段

| 文件 | 一行代表什么 | 关键字段 |
|---|---|---|
| routes.csv | 一个词元 | (batch, src, token) 唯一标识词元，expert_0、expert_1 为两个专家 |
| flows.csv | 一条有向网络流 | batch、phase、src、dst、via_l1、assignments、payload_bytes。via_l1 为 -1 表示组内直连 |
| experts.csv | 一个批次的一个专家 | assignments 含本地与远端分配，local 为本地分配数，compute_ns 为计算耗时 |
| timed_flows.csv | 基线回放中的一条网络流 | 在 flows.csv 前增加 release_ns，表示可进入发送队列的时刻，按其排序 |
| expert_times.csv | 一次专家执行 | inputs_ready_ns 为输入收齐时刻，start_ns 为计算开始，done_ns 为计算结束 |
| batches.csv | 一个批次 | bytes_per_network_phase 为单方向载荷，dispatch_done_ns、compute_done_ns 是各阶段最晚完成时刻，finish_ns 为整批结束时刻，elapsed_ns 为总耗时 |
| replay.json | 整个场景 | sent、rx 为端到端包数，hops 为链路传输次数，expert_times_ns 按专家编号存储输入收齐与计算结束时刻 |

汇总表中的 local_assignments、direct_assignments、cross_assignments 分别统计本地、组内远端、跨组专家分配，三者之和等于词元数的 2 倍。payload_bytes 统计两阶段的端到端有效载荷，不重复计入第二跳。peak_expert_assignments 为单批单专家最大分配数。max_batch_ns 为该场景最慢批次的单层耗时。

## 回放模型

每个专家在本批所需的分发数据全部到达后进入自己的先进先出计算队列。默认非空计算耗时为 800 ns 加每份分配 45 ns。无分配的专家不占用计算资源。本批其他专家无需等待最慢专家即可回传。各批次可以重叠，均按绝对时刻进入系统。

ns-3 使用 8192 字节载荷的巨帧，每包另加 2 字节 PPP 头。每跳传播时延默认 200 ns，L1 收齐包后转发，未另加处理时延。每端口 DropTail 队列最多容纳 2048 包，溢出即报错。时间内部按皮秒模拟，依赖事件向上取整到纳秒。未实现 RDMA、重传或动态限速。回放结果只适合作为该配置下的流量基线，不能解释为 TTFT、TPOT 或 IACC 性能。

## 复现

在 RSI-Network 根目录执行以下命令。Linux 下将 `.\run.cmd` 替换为 `python run.py`。使用旧版仿真程序时需先重建。

```powershell
.\run.cmd --moe
.\run.cmd --moe --generate-only
.\run.cmd --moe .\network_rsi\scenarios\moe.json
.\run.cmd --moe-replay .\data\moe\prefill-hot
```

最后一条假设数据解压在 `data/moe`。回放时修改 flows.csv 的跨组路径需同时修改对应的正反两行。当前回放器每个场景支持 1 至 128 个批次和至多 200000 份专家分配。默认六个场景可全部在本机运行。
