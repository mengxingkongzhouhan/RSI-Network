# RSI-Network 模块化实验框架

当前五类实验模块共用一个编排入口，内置仿真后端是基于 ns-3.44 源码的 ns-3-UB；旧 ns-3.37 与 Alibaba QP 后端已移除。真实网络通过 `environments/*.yaml` 的 `kind: real_network` 与 `RealNetworkDriver` 适配器接入；本仓库提供接口和生命周期，不包含具体硬件的驱动实现。

| 可替换部分 | 实现 | 当前接口 |
|---|---|---|
| 算法 | [algorithms/formats.py](../network_rsi/algorithms/formats.py)、[builders.py](../network_rsi/builders.py) | parser 把源码转换为 `Program`，Builder 把 `Program` 转换为 `Artifact` |
| 场景 | [scenarios/catalog.py](../network_rsi/scenarios/catalog.py) | `prepare` 固化输入和种子清单，`cases` 按分组取数据 |
| 执行 | [executors/ns3.py](../network_rsi/executors/ns3.py)（ns3_ub 的共享适配器）、[executors/real_network.py](../network_rsi/executors/real_network.py) | `Environment` 的 `deploy / collect / rollback / teardown` 生命周期 |
| 评估 | [evaluation/objectives.py](../network_rsi/evaluation/objectives.py) | `score` 处理配对观测，`rescore` 读取归档重评 |
| 进化 | [core/search.py](../network_rsi/core/search.py)、[evolution/search.py](../network_rsi/evolution/search.py) | `SearchEngine` 协议只接收开发集反馈，不拥有运行和官方归档 |

[core/experiment.py](../network_rsi/core/experiment.py) 定义五个模块之间的运行时约定和冻结顺序。[core/specs.py](../network_rsi/core/specs.py) 定义 `TaskSpec`、`ScenarioSpec`、`EnvironmentSpec`、`EvaluationSpec`、`SearchSpec`、`ExperimentSpec` 以及 YAML 解析；[core/catalog.py](../network_rsi/core/catalog.py) 负责解析插件；[core/runner.py](../network_rsi/core/runner.py) 负责一次实验的执行顺序；[core/archive.py](../network_rsi/core/archive.py) 负责归档；[core/registry.py](../network_rsi/core/registry.py) 只是薄门面。示例命令见 [README](../README.md)。

### 目录与入口

代码直接从子包导入，例如 `from network_rsi.core import registry`。旧的模块导入别名、旧路径映射和旧版 ADRS 回调已移除，按文件路径加载回调仅保留 [evolution/adrs_callback.py](../network_rsi/evolution/adrs_callback.py)。

| 需要修改的内容 | 位置 |
|---|---|
| 内置场景和进化起点 | 场景配置在 `scenarios/*.json`，C++ 和 Python 初始源码统一在 [algorithms/](../network_rsi/algorithms/) |
| 算法任务与提示词 | [tasks/](../tasks/) 下的 YAML 任务定义，提示词模板在 [tasks/prompts/](../tasks/prompts/)；OpenEvolve 基础配置在 `evolution/config.yaml` |
| 运行环境 | [environments/](../environments/) 下的 YAML（当前为 `ns3_ub`；真实网络使用 `kind: real_network`），后端实现在 `executors/` |
| CLI 默认实验 | [presets/](../presets/) 下的 YAML 模板 |

仓库内 YAML 文件的相对路径以各自所在目录为基准。命令行和 YAML 中的路径直接按当前位置解析，不再做旧路径映射。

## 1. 先让单次实验独立成立

平台的最小操作是给定一个算法版本和一组场景，在指定环境中执行，保存观测，再按指定规则评价。开发者手动提交算法、批量比较基线和 ADRS 搜索都调用这一条路径。没有模型 API 也能完成前两项工作。

```mermaid
flowchart LR
    M[手动指定 / 基线对比] --> O[实验编排]
    E[进化器] -->|候选算法| O
    A[算法包与任务接口] --> O
    W[场景、拓扑与流量] --> O
    O -->|执行计划| R[执行后端]
    R -->|运行记录| D[(实验存档)]
    D --> V[独立评估]
    V -->|指标与约束| O
    O -->|仅开发集反馈| E
    V --> H[对比报告]
```

运行时的高频决策留在执行环境内部。每次收到 ACK 或需要选路时，由本地运行时调用算法。编排器、模型和评估器只参与实验级操作。将来把执行器放到另一台机器时，无需让每个包的决策跨机器请求 Python 服务。

## 2. 模块边界

| 模块 | 负责什么 | 可以独立更换的例子 |
|---|---|---|
| 算法与任务接口 `algorithms` | 任务定义可见状态、允许动作、触发事件、状态生命周期和限制。算法包实现其中一种接口，声明版本和能力要求 | 全局拥塞控制器、路径选择器、DCQCN 插件 |
| 场景 `scenarios` | 组合拓扑、工作负载、计算依赖、随机种子和开发/验证划分，生成可复用的场景清单 | MoE、Incast、流量回放 |
| 执行 `executors` | 检查目标能力、构建或装载算法、准备环境、运行、采集观测、清理或回滚 | ns3_ub、真实网络接口 |
| 评估 `evaluation` | 检查数据完整性与可比性，从存档计算指标、约束和可选的综合分 | 批次时延、FCT、链路利用率、公平性 |
| 进化 `evolution` | 生成候选，管理搜索预算、父本、岛屿、迁移、历史反馈和停止条件 | ADRS、其他搜索器、固定候选列表 |

`core` 只描述实验对象和执行顺序，管理试验编号、产物路径、失败状态、基线与验证隔离。先在一个仓库中按模块组织，只有执行环境需要隔离或跨机器时再引入进程或远程接口。

建议用 `experiments/` 下的清单组装这些模块。具体插件只在组装入口注册。核心无需出现针对具体场景或算法的分支。

## 3. 两类接口，两个时间尺度

### 实验接口

以下为调用关系示意。ADRS 已有自己的迭代循环，可以通过适配器把现有的 `evaluate(program_path)` 回调转给一次实验，无需重写其岛屿机制。

```python
cases = scenario.prepare(spec, split="development")
reference = runner.run(baseline, cases)
store.save(reference)

def evaluate_candidate(candidate):
    runner.check_compatibility(candidate, cases, evaluator.required_observations)
    record = runner.run(candidate, cases)
    store.save(record)
    return evaluator.evaluate(record, reference)

# 独立运行
result = evaluate_candidate(selected_algorithm)

# 进化运行时，只有开发集回调交给搜索器
winner = search.run(initial_algorithm, evaluate_candidate, budget)
```

验证由编排器在候选冻结后单独执行。初始算法、比较基线和最终入选算法分别记录。换搜索起点不会自动改变评分的分母。只改评分权重时，已有观测充分即可离线重算。缺少必要字段时报告缺项并安排重测。

### 算法决策接口

| 任务 | 触发事件 | 可见输入 | 允许输出 |
|---|---|---|---|
| 当前全局拥塞控制 | QP 准入、反馈更新 | 全局活跃 QP、端口遥测、接收端就绪估计 | QP 速率、首包额度、刷新间隔等 |
| 端侧 RDMA 拥塞控制 | QP 启动、非最终 ACK、定时器 | 本地 QP 状态及 ACK 携带的 CNP 标记 | 调整本 QP 速率和定时器 |
| 当前双路径负载均衡 | 每个场景开始前 | 两条路径的容量、背景流量、时延和需求 | 路径 A 的分流概率 |
| EP128 动态负载均衡 | Dispatch 或 Combine 流就绪 | 流信息、跨批次未完成包量 | 为每条跨组流选择 L1 |

每个接口应注明时间单位、采样时刻、观测延迟、字段缺失规则、作用域和决策时限。比如 `admitted` 是准入时间，首次授权宜单独提供 `is_first_grant`。前者等于零只代表仿真起点。接口描述、模型提示和测试应使用同一份字段定义。

同一任务内仍可以让 ADRS 重写完整算法。固定接口、计分规则和环境约束，不固定算法内部分组、权重或计算步骤。若将来联合进化选路与调速，可把两个入口打成一个有版本的算法包，明确事件顺序和共享状态。

## 4. 配置如何组合

以下是可执行配置。路径相对于 YAML 所在目录。将文件放在 `experiments/` 下，使用 `run.cmd --experiment 文件路径`。默认从离线预置候选中取一份，需显式指定 `--live` 才会请求模型服务。模型名、基础地址、密钥环境变量和可选的请求参数来自 [model.yaml](../model.yaml)，本机可用 `.local/model.yaml` 或 `--model-config` 覆盖。

```yaml
mode: evolve
task: cc.global.v1
algorithm:
  initial: ../network_rsi/algorithms/ep128.cpp
  baseline: ../ns3/examples/direct.cpp
scenario:
  type: moe_ep128
  spec: ../network_rsi/scenarios/moe.json
environment: ns3
evaluation: batch_latency
evolution:
  engine: adrs
  iterations: 1
  islands: 3
  migration_interval: 5
```

| 需求 | 改动范围 |
|---|---|
| 从上次冠军继续进化 | 只换 `algorithm.initial`，保留原始基线 |
| 在同一任务上比较固定算法 | 使用 `mode: compare`，比较 baseline 与 initial，还可设置 `algorithm.candidates`，例如 `{direct: ../ns3/examples/direct.cpp}` |
| 只跑部分场景 | 在 `scenario.cases` 中按 split 列出场景名；不写时使用该 `scenario.spec` 的全部场景。例如 `cases: {development: [prefill-uniform, prefill-hot], validation: [prefill-rotating]}` |
| 调整场景权重 | 用 `evaluation_weights` 给场景名设置正权重；未列出的场景默认为 1，得分按加权几何平均计算并随归档保存 |
| MoE 换成 Incast | 换流量生成器与相应指标。若算法依赖专家就绪状态，先检查新场景能否提供该信号 |
| 复用现有双路径实验 | 换为双路径任务、对应算法、场景和指标，复用试验记录和进化流程 |
| 仿真切换实机 | 先检查观测、动作、时限、部署格式和场景支持，均满足时换执行后端。否则明确需要移植的部分 |

对于负载均衡实验，工作负载给出通信需求和允许的路径集合，实际选路由算法决定。当前 MoE 数据中的 `via` 可用于固定路径对照，不能在选路实验中继续锁定决策。对于计算依赖，保存触发条件，避免把某个旧算法跑出的 Combine 时间当成所有候选的固定输入。

## 5. 为实机保留边界

建议把后端能力检查前置到第一次模型请求之前。

- **观测范围**。当前模拟器能读取全局 QP 和计算状态。若硬件只能提供本地反馈，先在仿真中使用同样的受限视角。无法提供的字段禁止默认为零或凭空补齐。
- **控制能力**。确认设备支持的调速粒度、选路方式、可编程位置和时间预算。算法源码可移植程度由实际目标决定；不同目标可能需要不同构建产物。
- **实验一致性**。记录拓扑、流量、输入哈希、种子、运行时版本、设备与固件、预热和重复次数。仿真与实机分别建立基线。实机比较报告重复测量的波动范围。
- **运行保护**。搜索器无设备凭据。实机后端仅装载已审核、可追踪的版本，先做只读观测或影子决策，再在隔离节点小范围执行。预设超时、异常停止、恢复基线与清理流程。
- **失败分类**。算法动作非法、后端掉线、遥测缺失和性能较低分别记录。基础设施故障不作为算法零分交给进化器。

建议每次实验保留算法包、输入清单和原始观测，评估结果按评分规则版本另存。若候选执行失败，优先保留错误来源和现场信息。验证集结果只进入最终报告。

## 6. 接入新任务和执行后端

| 任务 | 内置起点 | 场景 | 观测格式 | 默认评估 |
|---|---|---|---|---|
| `cc.global.v1` | `ep128` 或完整 C++ 源文件 | `moe_ep128` | `batch_times` | `batch_latency` |
| `lb.weight.v1` | `equal_split` 或受限 Python 表达式 | `two_path` | `flow_counts` | `routing_quality` |
| `lb.ep128.v1` | `trace_random` 或相同签名的 `weight_a` | `moe_ep128` | `batch_times` | `batch_latency` |
| `lb.global.v1` | `two_choice`、`random_l1` 或完整 C++ 策略文件 | `moe_ep128` | `batch_times` | `batch_latency` |

1. **换算法或流量**。已有接口只需换文件路径。场景文件沿用 [MoE](../network_rsi/scenarios/moe.json) 或 [双路径](../network_rsi/scenarios/scenarios.json) 的结构。两种拓扑目前固定在对应的 ns-3 场景中。扩展场景格式时注册 `Scenario`，清单按场景名和随机种子标识样本，开发与验证种子互斥。
2. **换执行环境**。实现 `Environment` 生命周期（默认的 `run` 可被 `deploy/collect/rollback/teardown` 覆盖），在 [core/catalog.py](../network_rsi/core/catalog.py) 的插件目录注册。每条观测附带 `case` 或 `name` 以及 `seed`，按清单顺序返回。算法错误抛出 `InvalidCandidate`，环境故障单独报错。真实网络环境实现 `RealNetworkDriver` 协议，由 `kind: real_network` 的 YAML 通过 driver 工厂加载。可替换后端示例见[测试](../tests/test_experiments.py)与[测试](../tests/test_extensions.py)。
3. **换评价规则**。在 `OBJECTIVES` 中注册规则并声明所需观测格式。批次时延默认对每个场景取算术平均，再计算基线与候选之比的几何平均。`max_batch_latency` 则对每个场景取最大值，支持运行、对比和离线重评。单跑时相对分母为自身，绝对时延见归档的 `elapsed_ns`。双路径指标直接从包计数计算。
4. **换进化器**。实现 `SearchEngine` 协议并在 `ENGINES` 注册，返回入选源码及开发观测。搜索器只消费 Runner 返回的 `TrialResult`，不拥有执行、归档或评分。任务由 [core/specs.py](../network_rsi/core/specs.py) 读取 `tasks/*.yaml`，提示词、离线候选、长度和 token 上限等写在各任务配置及其 `tasks/prompts/*.txt` 模板中。新增 parser、场景或执行后端时按各自插件接口注册。

每次运行的 `settings.json` 保存配置，`manifest.json` 保存输入哈希与分组，`observations.json` 保存原始观测、算法源码哈希和执行计时，`scores.json` 保存评分。进化模式另有 `trials/`、`search.json`、`frozen.cpp` 或 `frozen.py`。选优只用开发集，冻结后才测验证集。仿真异常退出时停止该次评估，不自动重试。Windows 上无调速回放遇到来宾段错误时另存 `guest_failure.txt`。旧实验目录未改写，`--rescore` 读取新归档格式。

### 多阶段发布与回滚

实验 YAML 可声明 `promotion` 阶段。每个阶段使用一个 `Environment`，在目标环境上分别部署基线和冻结的 winner、采集观测、按同一 `Objective` 算分；低于 `min_score` 或采集失败会调用 `rollback` 并写入 `promotion.json`。阶段按声明顺序执行，任一步失败都会停止后续阶段：

```yaml
promotion:
  - name: shadow
    environment: lab-shadow
    split: validation
    min_score: 1.0
  - name: canary
    environment: lab-canary
    split: validation
    min_score: 1.0
```

`real_network` 环境的 YAML `options` 需提供 `driver`（`module:factory` 形式）、`interfaces`、`scenario_format`、`observation_format`。driver 实现 `check/deploy/collect/rollback/teardown`，负责具体的硬件部署、遥测与恢复；框架只负责生命周期、阶段门槛和归档。

## 完整负载均衡策略

默认入口使用 [lb.global.v1](../experiments/balance_moe.yaml)。把 `algorithm.initial` 指向自己的 C++17 文件即可更换初代。整份文件交给 ADRS，允许增加辅助函数、状态、排序逻辑、代价模型和循环。策略实例在单个场景内持久化，切换场景时重建。

```cpp
struct Policy {
    void route(const State& s, const std::vector<Demand>& flows, std::vector<int>& out) {
        for (size_t i = 0; i < flows.size(); ++i) out[i] = flows[i].trace;
    }
};
```

1. **算法**遵循 [lb-api.h](../ns3/lb-api.h) 的输入输出约定。每条跨组流必须返回 0 到 7 的 L1 编号，流内路径固定。旧二选一策略的抽样、估计和决策均在[完整初代](../network_rsi/algorithms/lb-legacy.cpp)中。原始路径、配对随机偏移和概率抽样值仅为可选输入，支持旧策略精确回放。
2. **场景**仍由 MoE 生成器产生。组内直连、Expert 映射、批次释放、计算依赖和端口带宽固定。隔离进程只接收当前已就绪的流。Dispatch 每批触发，Combine 在每个专家完成时触发。无跨组流时不触发。
3. **执行**由 [ns-3 路由模块](../ns3/moe-routing.h) 在接收新流前调用[隔离进程](../ns3/lb-worker.cpp)。状态中的 up 和 down 分别按源上联和目标下联统计此前已分配、尚未送达的包数，包括等待发送的包，跨批次保留。包送达时两个计数同时扣减。当前事件内部新增预留由策略自行处理。这里假设全局计数立即可见，未建模采集和计算开销。每个方向都独立接受决策。实际路径和释放时刻见 timed_flows.csv。
4. **评估**复用 batch_latency。原始随机路径为归一化基线，校验负载、包数、ACK 和专家时序，使用同一批次流量。验证集只在程序冻结后执行。离线重评支持 max_batch_latency。
5. **进化**调用 OpenEvolve 原生采样、提示模板、候选组装、岛屿迁移、检查点和最优程序选择。默认重写整份文件。设置 `evolution.diff_based_evolution: true` 可在完整 C++ 策略上使用原生 SEARCH/REPLACE。评分回调只处理开发集。适配器核对选中程序和已评估源码，结构重复、越界路径及编译错误记录为拒绝，基础设施故障单独报错。

修改协议后，Linux 运行 `python tools/build_native.py`，Windows 运行 `tools/build_ns3_ub.py` 重建来宾镜像。协议为可替换选路策略，负载均衡回放不启用发送端调速，当前不联合进化速率控制和路由。同一 `ns3_ub` 配置在 Linux 通过 `network_rsi/native.py` 启动本机仿真程序，在 Windows 通过 `network_rsi/executors/guest.py` 启动 QEMU。两者共用输入校验与评分逻辑，缺少对应构建产物时直接报错。

## EP128 负载均衡

[旧版权重配置](../experiments/balance_moe_weights.yaml)用 [选路适配器](../network_rsi/executors/moe_balance.py)将 [旧策略](../network_rsi/algorithms/balance.py)接入 8 个 L1 交换节点。负载均衡只改跨组网络路径。Expert 选择、源和目的、计算时间和每个方向的流大小不变。

- 每个批次按生成器的源、目的顺序依次规划 Dispatch 流。A 是原流量文件中均匀随机抽到的 L1，B 从另外 7 个中均匀选取。候选共享相同的路径对和概率抽样序列。基线 `trace_random` 总选 A，可以逐字节复现原流量。
- 每条候选路径的负载 q 取本批次已预留的源上行和目的下行包数的较大值。每包在线路上为 8194 字节。为保持旧函数的 Mbps 和微秒单位，采用 2 μs 估计窗口，`cap = 400000`，`bg = min(cap, q × 32776)`，`offered = 32776 × 流包数`，`delay = 两跳传播时延 + q × 0.16388`。该窗口是建模选择。估计只看已规划流量，不包含跨批次积压或真实队列反馈。
- 以 `weight_a` 返回的概率选择 A，否则选择 B。流内所有包同路，Combine 反向走同一 L1。ns-3 实际仿真时发送端不施加额外调速，包就绪即进入队列；保留跨批次竞争与计算依赖，批次时延不计预先规划路径的 CPU 时间。
- `inputs/` 保留原始随机路径。每组 `sim/.../routed-inputs/` 保存实际注入的流量，`routing.json` 记录无调速模式和估计窗口。`observations.json` 的 `placement` 统计切换到 B 的流数、每个 L1 的包量以及单个批次内最繁忙跨组单向链路的预留包数。这些统计描述规划结果，不能当作实测队列长度。
- 进化搜索整段受限算术函数，固定抽样、特征和反向路径规则。验证集不参与选优。当前实验不能直接推断实机在线选路性能。
