# UB 算法回放

在仓库根目录使用 `python -m replay`。Windows 可以使用 `.\.venv\Scripts\python.exe -m replay`。入口与进化引擎分开，使用同一个 UB 仿真环境。

```bash
# 按配置回放 cc 和 lb
python -m replay --experiment experiments/ub_lb_evolve.yaml

# 只覆盖 task 选中的一侧，另一侧仍使用 YAML 配置
python -m replay --algorithm ecmp
python -m replay --experiment experiments/ub_dcqcn_evolve.yaml --algorithm network_rsi/algorithms/ub_dcqcn_early.cc

# 复现一次已完成的进化，替换为实际目录
python -m replay --run runs/<进化目录名>
```

- 默认读取 [experiments/ub_lb_evolve.yaml](../experiments/ub_lb_evolve.yaml)。YAML 内路径相对该文件，命令行中的源码路径相对当前工作目录。
- `--run` 直接使用保存的 `frozen.cc`、`fixed.cc` 和输入快照，不读取原实验 YAML 或原始流量目录。它会核验输入文件和已保存的源码哈希。该参数不能与 `--experiment` 或 `--algorithm` 混用。
- 如果要在新场景运行已有结果，使用 `--experiment 新配置.yaml --algorithm runs/<进化目录名>/frozen.cc`，确保任务类型和插件接口一致。
- 每次回放写入新目录 `replays/<时间戳>-<任务>/`，其中 `measurements.json` 记录各场景绝对指标，`observations.json` 记录原始任务观测。回放不调用模型，不修改原实验。
