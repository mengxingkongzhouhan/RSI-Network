# UB 进化配置

入口和安装说明见 [README](../README.md)。[负载均衡实验](../experiments/ub_lb_evolve.yaml) 使用四主机叶脊网络。要在同一份数据上进化拥塞控制，只需改为 `task: congestion_control`。

## 算法

```yaml
task: load_balancing
algorithm:
  cc: dcqcn_early
  lb: least_queue
  baseline: {cc: dcqcn, lb: ecmp}
```

`task` 决定进化哪一侧，另一侧在所有候选中保持固定。上例从 `least_queue` 出发，以 `ecmp` 为评分基准，拥塞控制始终使用 `dcqcn_early`。基准也可写成当前任务的单个算法名，省略时使用初始算法。

- `cc` 可填 `dcqcn`、`dcqcn_early` 或相对源码路径。后者示例 [提前标记的 DCQCN](../network_rsi/algorithms/ub_dcqcn_early.cc) 将 Kmin 到 Kmax 的区间缩短一半。自定义实现保留 `rsi_create_cc`，参考 [DCQCN 接口](../ns3/ub-dcqcn-api.h)。
- `lb` 可填 `ecmp`、`round_robin`、`least_queue` 或相对源码路径。自定义实现参考 [最短队列](../network_rsi/algorithms/ub_least_queue.cc) 和 [选路接口](../ns3/ub-lb-api.h)。框架注入头文件，源码中无需 include。每次转发从本次合法候选中返回从 0 开始的数组下标。数据包和控制包都会调用该接口，逐包选路可能引入乱序。
- 例如复制上述源码到 `network_rsi/algorithms/my_lb.cc`，修改函数后填写 `lb: ../network_rsi/algorithms/my_lb.cc`。Linux 会把两个共享库都加载进本机仿真进程，只使用可信源码。

## 现成的流量文件

```yaml
network:
  topology: topologies/leaf_spine_4.yaml
  traffic: traffic/parallel.csv
  stop_ms: 20
  cases:
    - {name: parallel, split: development, seed: 1}
    - {name: incast, split: validation, seed: 2, traffic: traffic/incast.csv}
```

- 所有相对路径以实验 YAML 的所在目录为起点。默认的[并行流量](../experiments/traffic/parallel.csv)和验证集的[汇聚流量](../experiments/traffic/incast.csv)共用[叶脊拓扑](../experiments/topologies/leaf_spine_4.yaml)。
- `traffic` 只接受已有 UB CSV 路径。CSV 保留表头，每行一个任务，任务 ID 唯一，源和目的必须是拓扑中的主机。框架将文件复制到运行目录，统一编码和换行，并根据端点和优先级配置传输通道。不会生成、补写或修改源流量。
- `topology` 指向拓扑 YAML 或带有 `node.csv`、`topology.csv`、`routing_table.csv` 的 UB 目录。拓扑 YAML 中节点从 0 连续编号，前 `hosts` 个为单接入端口主机，其余为交换机。框架按链路顺序分配端口，使用等跳数最短路径。选路任务应使用存在多条候选路径的拓扑，可检查原始结果中的 `multipath_calls`。
- `network.cases` 可以逐项覆盖 `traffic`、`topology`、`attributes` 和 `stop_ms`。开发集和验证集各至少一个用例，名称唯一，随机种子不能跨集合复用。省略 `cases` 时，两个集合分别使用同一份文件和种子 1、2。
- [DCQCN 多场景实验](../experiments/ub_dcqcn_evolve.yaml)引用[五组现有 UB 数据](../network_rsi/scenarios/ub_cases/)，包括持续拥塞、四发送端汇聚、混合流量和突发流量，共 2 个开发用例、8 个验证用例。

## 评分和进化

```yaml
evaluation:
  metrics: {mean_fct: 0.5, p99_fct: 0.2, throughput: 0.2, fairness: 0.1}
evolution:
  cpp_dedup: parameters
```

指标可以使用等权列表或正权重映射。每个指标按相对基准的改善倍数计分，先在用例间、再在指标间取加权几何平均。顶层 `evaluation_weights` 可按用例名称指定权重。基准分为 1，越大越好。绝对值见 `scores.json` 中的 `measurements`。

| 字段 | 绝对测量值 | 方向 |
|---|---|---|
| `mean_fct` | 任务平均完成时间，ns | 越小越好 |
| `max_fct` | 最大完成时间，ns | 越小越好 |
| `p99_fct` | 完成时间从小到大排序后取第 ⌈0.99 × 任务数⌉ 项，ns | 越小越好 |
| `throughput` | 总有效载荷比特数除以首次任务启动至最后任务完成的时长，Gbit/s | 越大越好 |
| `fairness` | 每个任务有效载荷除以自身完成时长所得速率的 Jain 公平指数 | 越大越好 |
| `queue_bytes` | 选路时对候选端口采样，取对应优先级积压与端口发送队列字节数之和的最大值 | 越小越好，计算比值前两侧各加 1 字节 |


启动进化时必须在命令行指定实验和轮数，例如 `python run.py --experiment experiments/ub_lb_evolve.yaml --iterations 20`。旧 YAML 中的 `evolution.iterations` 不能代替命令行参数。

`cpp_dedup: parameters` 允许调整数值参数，`structure` 要求修改逻辑结构。进化使用 [tasks/](../tasks/) 中的提示词和 C++ 接口定义，只有开发集观测会反馈给模型。需要单独测量一份算法时使用[独立回放](../replay/README.md)。
