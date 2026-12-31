# 一份 YAML 配置 UB 算法、网络和指标

从 [experiments/network.yaml](../experiments/network.yaml) 开始。所有相对路径均以实验 YAML 所在目录为起点。Linux 原生进程和 Windows 来宾使用同一份文件。

## 第一次运行

新部署按 [README](../README.md) 安装。已安装旧版本的机器需要重建一次 ns-3-UB，加入选路插件入口。之后修改算法源码、拓扑、流量、指标都只需重新运行实验。

Linux 普通用户在仓库根目录执行

```bash
source .venv/bin/activate
python tools/build_native.py --jobs 4
python run.py --experiment experiments/network.yaml --mode compare
```

Windows PowerShell 执行以下命令，将路径替换为本机用于构建的 ns-3-UB 源码目录。构建工具会在该目录中安装两个可选的插件入口。

```powershell
.\.venv\Scripts\python.exe tools\build_ns3_ub.py --ns3-home "D:\code\ns-3-ub-main"
.\run.cmd --experiment experiments/network.yaml --mode compare
```

## 一次只换一个变量

主配置只引用拓扑和流量文件。以下示例可保存为 `experiments/my_network.yaml`。两个用例共用四主机的叶脊拓扑，分别加载并行流量和 Incast 流量。

```yaml
mode: compare
task: load_balancing
algorithm:
  cc: dcqcn_early
  lb: least_queue
  baseline: {cc: dcqcn, lb: ecmp}
network:
  topology: topologies/leaf_spine_4.yaml
  traffic: traffic/parallel.csv
  stop_ms: 20
  cases:
    - {name: parallel, split: development, seed: 1}
    - {name: incast, split: validation, seed: 2, traffic: traffic/incast.csv}
evaluation:
  metrics: {mean_fct: 0.6, throughput: 0.3, fairness: 0.1}
```

```bash
python run.py --experiment experiments/my_network.yaml
```

| 想做的实验 | 修改方式 | 实际运行 |
|---|---|---|
| 对比负载均衡 | 保持 `task: load_balancing` | 固定 `dcqcn_early`，对比 `least_queue` 与 `ecmp` |
| 对比拥塞控制 | 只改 `task: congestion_control` | 固定 `least_queue`，对比 `dcqcn_early` 与 `dcqcn` |
| 只测一组组合 | `mode: run` | 同时加载 `cc` 和 `lb`，查看绝对测量值 |
| 对比多个候选 | 在 `algorithm` 下加 `candidates: {rr: round_robin}` | 额外测试轮询，适用于负载均衡任务 |
| 更换开发集流量 | 将 `network.traffic` 改为另一个 CSV 路径 | 验证集仍使用自己的 `traffic/incast.csv` |
| 修改一条链路 | 复制拓扑文件，在副本中将 `[4, 6]` 改为 `[4, 6, 20Gbps, 200ns]`，再修改 `network.topology` 指向副本 | 仅这条链路覆盖全局带宽和传播时延 |

`task` 选择参与比较或进化的一侧，另一侧始终固定。两侧可以同时运行自定义算法，每次搜索只改一侧。单个 `baseline` 字符串也可以指定当前任务的基准。所有参与对比的源码不能完全相同。命令行 `--mode` 优先于 YAML。

### 更换算法

- `cc` 可填 `dcqcn`、`dcqcn_early` 或相对源码路径。后者示例 [提前标记的 DCQCN](../network_rsi/algorithms/ub_dcqcn_early.cc) 将 Kmin 到 Kmax 的区间缩短一半。自定义实现保留 `rsi_create_cc`，参考 [DCQCN 接口](../ns3/ub-dcqcn-api.h)。
- `lb` 可填 `ecmp`、`round_robin`、`least_queue` 或相对源码路径。自定义实现参考 [最短队列](../network_rsi/algorithms/ub_least_queue.cc) 和 [选路接口](../ns3/ub-lb-api.h)。框架注入头文件，源码中无需 include。每次转发从本次合法候选中返回从 0 开始的数组下标。数据包和控制包都会调用该接口，逐包选路可能引入乱序。
- 例如复制上述源码到 `network_rsi/algorithms/my_lb.cc`，修改函数后填写 `lb: ../network_rsi/algorithms/my_lb.cc`。Linux 会把两个共享库都加载进本机仿真进程，只使用可信源码。

旧的 EP128 策略使用全局状态和批次接口，仍由 `moe.yaml`、`balance_moe.yaml` 等原配置运行。它们无法直接充当 UB 逐跳插件。旧的 `ub_case` 场景清单也可搭配 `algorithm.cc`、`algorithm.lb`，保留原来的 `scenario` 和 `environment`，省略 `network`。

### 独立替换场景文件

| 文件 | 内容 |
|---|---|
| [topologies/leaf_spine_4.yaml](../experiments/topologies/leaf_spine_4.yaml) | 主机数、默认带宽、时延和链路列表 |
| [traffic/parallel.csv](../experiments/traffic/parallel.csv) | 开发集的两条并行流，分别发给主机 2 和 3 |
| [traffic/incast.csv](../experiments/traffic/incast.csv) | 验证集的两条流，间隔 5 微秒发给主机 2 |

拓扑 YAML 的节点号从 0 开始连续编号，前 `hosts` 个为主机，每台主机接一条链路，其余为交换机。框架按链路顺序分配端口，按跳数生成全部等长最短路径。对于已有路由表的大型拓扑，可以直接引用 UB 目录。

流量 CSV 每行一个任务，保留表头，`taskId` 在文件内唯一。`sourceNode` 和 `destNode` 必须对应拓扑里的主机，`dataSize(Byte)` 使用字节，`delay` 带时间单位。框架根据流量端点和优先级生成端口 0 的传输通道。增大数据量后应留足 `stop_ms`。原有的 YAML 流量列表和内联配置仍可读取。

以下片段从四发送端场景读取物理连接，改用另一份流量 CSV。

```yaml
network:
  topology: ../network_rsi/scenarios/ub_cases/dcqcn_incast4
  traffic: ../network_rsi/scenarios/ub_cases/dcqcn_congested/traffic.csv
  stop_ms: 50
```

目录需要 `node.csv`、`topology.csv` 和 `routing_table.csv`，支持仓库内单接入端口的 UB 格式。默认采用该目录的 `network_attribute.txt`，也可用 `network.attributes` 指向独立参数文件。YAML 拓扑默认沿用仓库的 UB 参数，按拓扑带宽同步端口和 DCQCN 初始速率。自定义参数文件应自行匹配速率并开启拥塞控制和任务跟踪。单路径场景适合测拥塞控制，只有 `multipath_calls > 0` 才发生过真正的多路径选择。

省略 `network.cases` 时，两个集合使用同一场景和种子 1、2，适合快速验证。正式实验建议参照仓库示例指定独立验证流量。每个用例可覆盖整个 `topology`、`traffic`、`attributes` 或 `stop_ms`，其余沿用全局设置。两个集合都要有用例，名称唯一，种子不可跨集合重复。

## 评价与复算

`evaluation.metrics` 支持等权列表和正权重映射。每个指标按相对基准的改善倍数计分，先在用例间再在指标间取加权几何平均。顶层 `evaluation_weights` 按用例名称加权。基准分为 1，越大越好。单独运行时参考对象就是自身，此时请看 `scores.json` 中的 `measurements`。

| 字段 | 绝对测量值 | 方向 |
|---|---|---|
| `mean_fct` | 任务平均完成时间，ns | 越小越好 |
| `max_fct` | 最大完成时间，ns | 越小越好 |
| `p99_fct` | 完成时间从小到大排序后取第 ⌈0.99 × 任务数⌉ 项，ns | 越小越好 |
| `throughput` | 总有效载荷比特数除以首次任务启动至最后任务完成的时长，Gbit/s | 越大越好 |
| `fairness` | 每个任务有效载荷除以自身完成时长所得速率的 Jain 公平指数 | 越大越好 |
| `queue_bytes` | 选路时对候选端口采样，取对应优先级积压与端口发送队列字节数之和的最大值 | 越小越好，计算比值前两侧各加 1 字节 |

`queue_bytes` 只覆盖选路时刻。P99 在小样本中可能与最大值相同。`observations.json` 保存逐任务时间戳、载荷、选路次数和队列采样，`manifest.json` 记录仿真输入哈希，`fixed.cc` 保存固定侧源码。

只改 YAML 的评价项后可对已有记录重新评分。将 `RUN_DIR` 换成实际结果目录。该命令仅读取评价项和原始观测，写出 `rescore-ub_composite.json`，保留原始评分。

```bash
python run.py --rescore RUN_DIR --evaluation-config experiments/network.yaml
```

## 进化

```bash
python run.py --experiment experiments/network.yaml --mode evolve --iterations 1
```

默认使用仓库内的离线候选验证流程。加 `--live` 才会通过配置好的模型服务生成新源码，可能产生费用。搜索只看开发集，选定并冻结算法后再测验证集。
