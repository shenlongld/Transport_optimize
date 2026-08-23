# OR-Tools Network Flow 等价性校验

本目录是增量实现，不修改仓库现有模型、benchmark 生成器或数据。校验脚本直接调用
`../gurobi_matrix_utils.py` 中的固定设施 Gurobi LP，并用同一工作簿与同一组设施开关构造
`ortools.graph.python.min_cost_flow.SimpleMinCostFlow`。

## 当前仓库模型的严格网络映射

| 原 LP 约束 | 网络表达 |
| --- | --- |
| 工厂产能 `sum_j u[i,j] <= b[i] x[i]` | `source -> plant_i` Gate 边 |
| 仓库吞吐 `sum_k v[j,k] <= p[j] y[j]` | 节点拆分后的 `depot_in_j -> depot_out_j` Gate 边 |
| 仓库流守恒 `sum_i u[i,j] = sum_k v[j,k]` | 拆分仓库节点上的流守恒 |
| 客户需求 `sum_j v[j,k] = q[k]` | 客户节点 supply 为 `-q[k]` |
| 非负连续流 | 所有边 lower bound 为 0 |

代码包含通用 lower-bound transformation：对边 `lower <= x <= upper` 令
`x = lower + residual`，边容量改为 `upper-lower`，同时调整首尾节点 supply。当前原 LP
没有正下界，所以本 benchmark 的 `lower_bound_edges` 为 0，但转换没有被省略。

## Fixed-point

脚本扫描实际加载的数量、单位运输费和固定费用，统一采用覆盖其最大小数位数的十进制
缩放。本仓库小 benchmark 最多两位小数，因此：

- 数量 scale = 100；
- 单位费用 scale = 100；
- OR-Tools 运输目标 scale = 10000；
- 固定费用是固定离散结构对应的常数，以 scale = 100 无损加入总目标。

每个数必须在该 scale 下严格整数化，否则脚本拒绝求解；同时检查容量、单条边
`capacity * abs(unit_cost)` 和保守总目标上界均不超过 `int64`。

## 运行

```powershell
conda run -n transport python SP-TSCFLP/network_flow/ortools_equivalence.py
```

默认使用 `dataset-50-5/class_1/data_1.xlsx`、现有 Gurobi 结果中的 12 个工厂/22 个仓库
开关，以及前 50 个客户做 correctness-only 视图。这保留原工作簿数值且不写回数据，变量数
也能落在当前 Gurobi restricted license 的规模上限内。`--customer-limit 0` 可请求完整 200
客户模型（需要容量足够的 Gurobi license）。结果写入 `correctness_result.json`。

## 仓库范围差异

当前仓库实现的是 TSCFLP（工厂→仓库→客户），只有工厂和仓库开关两组 0-1 变量。
模型/数据中没有油库库存、接卸、周转、付油、横向调拨约束，也没有“油库-加油站配送关系”
或“横调关系”0-1 变量。因此本目录只能对仓库中实际存在的连续 LP 给出严格等价结论，不能
声称已经验证了这些仓库中不存在的油品模型约束。

## Exact Benders 对比

`benders_exact.py` 在实际 TSCFLP 语义上比较以下三种全局精确方法：

1. 原稀疏矩阵 Full Gurobi MILP；
2. Gurobi Master + 可复用 Gurobi 网络 LP 子问题；
3. Gurobi Master + OR-Tools `SimpleMinCostFlow` 原始子问题，同时调用同一 Gurobi
   网络 LP 提取对偶 cut（OR-Tools Python API 不提供本实现所需的对偶/Farkas 接口）。

Master 仅包含原模型的 `plant_open_x`、`depot_open_y` 和运输成本下界 `theta`。完整二级
网络下，子问题可行的充要条件是开启工厂总产能和开启仓库总吞吐均覆盖总需求；两条容量
最小割作为精确 feasibility cuts。对可行子问题，设工厂容量、仓库容量、仓库平衡和客户
需求约束的对偶分别为 `alpha <= 0`、`beta <= 0`、`gamma free`、`delta free`，加入：

```text
theta >= sum_k q[k] delta[k]
       + sum_i b[i] alpha[i] x[i]
       + sum_j p[j] beta[j] y[j]
```

每次加 cut 前均检查 Gurobi 子问题 primal/dual 强对偶；Benders+Flow 还逐轮检查 OR-Tools
与同一 Gurobi 网络 LP 的子问题目标一致。最终流量重新代入原连续约束。

当前 size-limited license 最多允许 2000 变量，因此使用原 `dataset-50` 工作簿的无损前缀：

| 档位 | 工厂 | 仓库 | 客户 | Full MILP 变量 |
| --- | ---: | ---: | ---: | ---: |
| small | 6 | 8 | 20 | 222 |
| medium | 10 | 15 | 50 | 925 |
| large | 14 | 22 | 74 | 1972 |

运行：

```powershell
conda run -n transport python SP-TSCFLP/network_flow/benders_exact.py
```

JSON 保存逐迭代 correctness、分项成本、时间和内存；同名 CSV 保存统一性能表。数据读取
不计时，所有 solver 纯求解时间均用 `perf_counter` 紧贴求解 API 测量，线程数统一为 1；
RSS 用同一进程、同一 5 ms 周期采样，并同时记录方法开始时基线和增量峰值。
