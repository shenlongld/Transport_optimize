# SP-TSCFLP 文件说明

本文件仅说明目录中各文件的用途。重复生成的数据、日志和结果文件按命名规则合并说明。

## 根目录

| 文件 | 作用 |
| --- | --- |
| `.python-version` | 指定项目使用的 Python 3.10.11。 |
| `command.txt` | 保存各基线算法、C++ 编译脚本和收敛曲线脚本的冒烟测试命令。 |
| `baseline-1-CPLEX.py` | 用 CPLEX 建立并精确求解 TSCFLP 混合整数模型，导出设施开关、两级流量、汇总和收敛结果。 |
| `baseline-2-Gurobi.py` | 用 Gurobi 的稀疏矩阵接口精确求解 TSCFLP，并记录 incumbent 收敛过程及节点文件。 |
| `baseline-3-GA.py` | 用 Geatpy 实现遗传算法；以工厂/中转站开关为染色体，经 MIH 修复后调用 Gurobi 求固定设施下的最优流量。 |
| `baseline-4-HEAFA.py` | 实现带 ELM 代理适应度、精确精英评估、局部搜索和重启机制的 HEA/FA 混合进化算法。 |
| `baseline-5-BRKGA.py` | Python 启动器；组装参数并调用 C++ BRKGA 可执行文件，再整理汇总与收敛结果。 |
| `baseline-6-CS-Gurobi.py` | 配置并启动 CS 设施搜索，随后用 Gurobi 精确计算该设施组合的两级流量。 |
| `baseline-7-CS-ALNS-LB.py` | 配置并启动 CS-ALNS-LB 设施搜索，随后用 Gurobi 精确计算该设施组合的两级流量。 |
| `baseline-8-MFSS.py` | 实现 Matheuristic Fixed Set Search：生成解种群、固定高频设施决策、求解受限 MILP 子问题并自适应扩大搜索。 |
| `baseline--P-ALNS-LB.py` | 实现种群式 ALNS 与 Local Branching：图结构初始化、破坏/修复、自适应算子、精英池和 Gurobi 局部精修。 |
| `convergence_logger.py` | 把不同算法的“时间-最好成本”记录统一写入 `收敛过程` 下的 Excel 工作簿。 |
| `cs_matheuristic_runner.py` | Baseline 6/7 的公共桥接层：读取 Excel、生成 C++ 输入、运行可执行文件、修复设施容量、调用 Gurobi 并导出结果。 |
| `gurobi_matrix_utils.py` | 构造 TSCFLP 稀疏约束矩阵，并提供完整 MILP 与固定设施流量 LP 的公共 Gurobi 求解函数。 |
| `plot_baseline_convergence.py` | 汇总各基线的收敛工作簿，生成完整尺度和局部放大尺度的对比曲线。 |
| `GGHA_algorithm.md` | 说明 GGHA 图结构引导启发式的评分、初始化、容量修复、精确流量和局部搜索设计。 |
| `PALNS_LB_algorithm.md` | 说明 P-ALNS-LB 的数学模型、算子、精英池、退火接受、Local Branching 和输出字段。 |

## `.vscode/`

| 文件 | 作用 |
| --- | --- |
| `c_cpp_properties.json` | 配置 VS Code 的 GCC 路径、头文件搜索和 C/C++ IntelliSense。 |
| `launch.json` | 保存 C++ 可执行文件的 GDB 调试启动配置。 |
| `settings.json` | 保存 Python 环境管理器及 C/C++ Runner 的编译器、警告和调试设置。 |

## `dataset/`

| 文件或模式 | 作用 |
| --- | --- |
| `dataset-50-5/class_{1..5}/data_{1..5}.xlsx` | 50 个工厂、100 个中转站、200 个客户的 25 个标准算例。 |
| `dataset-100-5/class_{1..5}/data_{1..5}.xlsx` | 100 个工厂、200 个中转站、400 个客户的 25 个标准算例。 |
| `dataset-200-5/class_{1..5}/data_{1..5}.xlsx` | 200 个工厂、400 个中转站、800 个客户的 25 个标准算例。 |
| `dataset-400-5/class_{1..5}/data_{1..5}.xlsx` | 400 个工厂、800 个中转站、1600 个客户的 25 个标准算例。 |
| `dataset-30-250-10000/class_1/data_1.xlsx` | 30 个工厂、250 个中转站、10000 个客户的大规模算例。 |

每个算例工作簿都包含以下文件内结构：

| 工作表 | 作用 |
| --- | --- |
| `I` | 保存工厂编号、容量和固定开启成本。 |
| `J` | 保存中转站编号、容量和固定开启成本。 |
| `K` | 保存客户编号和需求量。 |
| `C` | 保存工厂到中转站的单位运输成本矩阵。 |
| `D` | 保存中转站到客户的单位运输成本矩阵。 |

## `baseline-5-BRKGA/`

### 控制与构建文件

| 文件 | 作用 |
| --- | --- |
| `command.txt` | 保存不同规模算例的 C++ BRKGA 调用命令。 |
| `config.conf` | 设置种群、精英、变异、父代偏置、多种群、路径重连、扰动和停止条件。 |
| `Makefile` | 编译 BRKGA 求解器并链接 OpenMP、线程库和 zlib。 |
| `test.cpp` | 检查 BRKGA 头文件和最小化枚举能否正常编译。 |
| `tscflp_brkga.exe` | 已编译的 Windows BRKGA 求解器。 |

### `src/`

| 文件 | 作用 |
| --- | --- |
| `main.cpp` | 解析命令行、创建 BRKGA、执行进化与局部搜索、验证最优解并导出 CSV。 |
| `tscflp_instance.hpp` | 声明 TSCFLP 算例的数据结构和节点规模接口。 |
| `tscflp_instance.cpp` | 从五个 Excel 工作表读取节点、容量、需求、固定成本和两级运输成本。 |
| `tscflp_solution.hpp` | 定义设施开关、两级流量、分项成本、总成本和可行性状态。 |
| `tscflp_decoder.hpp` | 声明随机键染色体的解码、缓存、局部搜索和结果验证接口。 |
| `tscflp_decoder.cpp` | 将染色体转成设施与配送方案，计算适应度，并执行一、二级流量局部改进。 |
| `xlsx_reader.hpp` | 声明轻量级 XLSX 工作簿和工作表读取接口。 |
| `xlsx_reader.cpp` | 直接解析 XLSX 的 ZIP/XML 内容、共享字符串和单元格。 |
| `*.o` | 对应 `.cpp` 文件的中间目标文件，供链接生成可执行程序。 |

### `brkga_mp_ipr/`

| 文件 | 作用 |
| --- | --- |
| `brkga_mp_ipr.hpp` | BRKGA-MP-IPR 的核心模板实现。 |
| `chromosome.hpp` | 定义随机键染色体类型。 |
| `fitness_type.hpp` | 定义单目标/多目标适应度类型及其比较规则。 |
| `third_part/enum_io.hpp` | 为 BRKGA 枚举提供字符串读写辅助。 |

### `results/`

`bucket_sort_test/`、`exact_sort_test/`、`dataset-100-5/class_1/data_1/`、`dataset-200-5/class_1/data_1/` 和 `dataset-30-250-10000/class_1/data_1/` 保存不同解码排序方案或算例的 BRKGA 输出：

| 文件 | 作用 |
| --- | --- |
| `BRKGA_Plant_to_Depot.csv` | 保存非零的工厂到中转站流量及其成本。 |
| `BRKGA_Depot_to_Customer.csv` | 保存非零的中转站到客户流量及其成本。 |
| `BRKGA_Open_Plants.csv` | 保存工厂开启状态、容量和固定成本。 |
| `BRKGA_Open_Depots.csv` | 保存中转站开启状态、容量和固定成本。 |
| `BRKGA_Summary.csv` | 保存算例规模、分项成本、总成本、迭代次数、耗时和可行性检查。 |

## `baseline-6-7-CS-matheuristics/`

| 文件 | 作用 |
| --- | --- |
| `cs_matheuristic.cpp` | 实现 CS 与 CS-ALNS-LB 共用的 C++ 设施组合搜索、贪心评估、扰动和局部搜索。 |
| `build.ps1` | 用同一份 C++ 源码编译两种模式的 Windows 可执行文件。 |
| `tscflp_cs_gurobi.exe` | Baseline 6 使用的已编译 CS 搜索程序。 |
| `tscflp_cs_alns_lb.exe` | Baseline 7 使用的已编译 CS-ALNS-LB 搜索程序。 |

`_runtime/cs/` 与 `_runtime/cs-alns-lb/` 是两种模式的临时交换目录：

| 文件 | 作用 |
| --- | --- |
| `input/plants.csv` | 向 C++ 程序传递工厂索引、编号、容量和固定成本。 |
| `input/depots.csv` | 向 C++ 程序传递中转站索引、编号、容量和固定成本。 |
| `input/customers.csv` | 向 C++ 程序传递客户索引、编号和需求。 |
| `input/c.csv` | 向 C++ 程序传递一级运输成本矩阵。 |
| `input/d.csv` | 向 C++ 程序传递二级运输成本矩阵。 |
| `output/facility_mask.csv` | 返回工厂和中转站的开启/关闭组合。 |
| `output/cpp_convergence.csv` | 记录 C++ 搜索过程中的近似最好成本与时间。 |
| `output/cpp_summary.csv` | 记录搜索模式、近似成本和迭代次数。 |

## `gurobi_flow/`

| 文件 | 作用 |
| --- | --- |
| `data_genertor.py` | 按文献的五类参数分布生成标准规模 TSCFLP Excel 算例。 |
| `bigdata_genertor.py` | 用空间坐标、紧容量和异质需求生成可配置的大规模 TSCFLP 算例。 |
| `gurobi_flow_time_benchmark.py` | 每次重新创建普通 Gurobi 变量与约束，测试固定设施流量模型的读取、建模和求解时间。 |
| `gurobi_flow_time_active_matrix_benchmark.py` | 仅为开启设施构造 SciPy 稀疏矩阵，测试矩阵化建模的时间。 |
| `gurobi_flow_time_reuse_benchmark.py` | 预建完整稀疏模型并只更新设施容量右端项，测试模型复用的时间。 |
| `gurobi_flow_time_benchmark.xlsx` | 保存普通建模方案在各数据规模、各试验中的计时和目标值。 |
| `gurobi_flow_time_active_matrix_benchmark.xlsx` | 保存活跃设施矩阵方案的计时和目标值。 |
| `gurobi_flow_time_reuse_benchmark.xlsx` | 保存复用模型方案的基础构建、单次更新和求解计时。 |
| `gurobi_flow_time_boxplot.png` | 可视化普通建模方案的耗时分布。 |
| `gurobi_flow_time_active_matrix_boxplot.png` | 可视化活跃设施矩阵方案的耗时分布。 |
| `gurobi_flow_time_reuse_boxplot.png` | 可视化复用模型方案的耗时分布。 |

## `Result/`

各算法结果目录与其来源如下：

| 目录 | 作用 |
| --- | --- |
| `gurobi_results/` | 保存 Baseline 2 的 Gurobi 精确解。 |
| `geatpy_results/` | 保存 Baseline 3 的 GA 解。 |
| `HEAFA_results/`、`hea_fa_results/` | 保存 Baseline 4 在不同运行批次/目录命名下的 HEA/FA 解。 |
| `BRKGA_results/` | 保存 Baseline 5 的正式 BRKGA 解。 |
| `BRKGA_wrapper_smoke/` | 保存 Python 包装器冒烟测试产生的 BRKGA 解。 |
| `CS_Gurobi_results/` | 保存 Baseline 6 的 CS + Gurobi 解。 |
| `CS_ALNS_LB_results/` | 保存 Baseline 7 的 CS-ALNS-LB + Gurobi 解。 |
| `mfss_results/` | 保存 Baseline 8 的 MFSS 解。 |
| `graph_guided_results/` | 保存 GGHA 图结构引导启发式的历史结果。 |
| `palns_lb_results/` | 保存 P-ALNS-LB 的结果。 |

上述目录中的通用结果文件：

| 文件模式 | 作用 |
| --- | --- |
| `*_Plant_to_Depot.csv` | 保存一级网络中的非零运输流、单位成本和总成本。 |
| `*_Depot_to_Customer.csv` | 保存二级网络中的非零运输流、单位成本和总成本。 |
| `*_Open_Plants.csv` | 保存被选中的工厂及其容量/固定成本。 |
| `*_Open_Depots.csv` | 保存被选中的中转站及其容量/固定成本。 |
| `*_Summary.csv` | 保存目标值、耗时、设施数量、状态和可行性校验等汇总指标。 |
| `*_Convergence.csv` | 保存算法迭代过程中最好目标值随时间的变化。 |

算法专用结果文件：

| 文件 | 作用 |
| --- | --- |
| `mfss_results/MFSS_Population.csv` | 保存 MFSS 最终种群的排名、目标值、设施数量、来源和染色体。 |
| `palns_lb_results/PALNSLB_ElitePool.csv` | 保存 P-ALNS-LB 最终精英解池。 |
| `palns_lb_results/PALNSLB_OperatorLog.csv` | 保存每次破坏/修复算子的选择、奖励、接受状态和温度。 |

根目录下的图像文件：

| 文件模式 | 作用 |
| --- | --- |
| `baseline_convergence_<dataset>_class_1_data_1.png` | 对比指定数据集上各基线的完整收敛曲线。 |
| `baseline_convergence_<dataset>_class_1_data_1_zoom.png` | 显示同一收敛曲线的末段局部放大图。 |

## `收敛过程/`

| 文件或模式 | 作用 |
| --- | --- |
| `baseline--GGHA-dataset-{100,200}-5.xlsx` | 保存 GGHA 在对应数据规模上的时间-成本轨迹。 |
| `baseline--P-ALNS-LB-dataset-{100,200,400}-5.xlsx`、`baseline--P-ALNS-LB-dataset-30-250-10000.xlsx` | 保存 P-ALNS-LB 的时间-成本轨迹。 |
| `baseline-2-Gurobi-dataset-*.xlsx` | 保存 Gurobi incumbent 的时间-成本轨迹。 |
| `baseline-3-GA-dataset-*.xlsx` | 保存 GA 每代最好成本的时间轨迹。 |
| `baseline-4-HEAFA-dataset-*.xlsx` | 保存 HEA/FA 精确最好成本的时间轨迹。 |
| `baseline-5-BRKGA-dataset-*.xlsx` | 保存 BRKGA 迭代最好成本的时间轨迹。 |
| `baseline-6-CS-Gurobi-dataset-*.xlsx` | 保存 CS + Gurobi 最终精确成本与耗时。 |
| `baseline-7-CS-ALNS-LB-dataset-*.xlsx` | 保存 CS-ALNS-LB + Gurobi 最终精确成本与耗时。 |
| `baseline-8-MFSS-dataset-*.xlsx` | 保存 MFSS 迭代最好成本的时间轨迹。 |
| `BRKGA_100.txt`、`BRKGA_200.txt`、`BRKGA_30-250-10000.txt` | 保存对应规模 BRKGA 运行的控制台文本日志。 |
| `Gurobi_30-250-10000.txt` | 预留的大规模 Gurobi 文本日志；当前文件为空。 |

每个收敛工作簿以 `class_*` 为工作表，使用成对的 `<data_n>_cost` 与 `<data_n>_time` 列保存同一算例的目标值和耗时。

## `gurobi_results/`

该目录是位于 `Result/gurobi_results/` 之外的一份历史 Gurobi 输出副本：

| 文件 | 作用 |
| --- | --- |
| `Gurobi_Plant_to_Depot.csv` | 保存工厂到中转站的非零流量与成本。 |
| `Gurobi_Depot_to_Customer.csv` | 保存中转站到客户的非零流量与成本。 |
| `Gurobi_Open_Plants.csv` | 保存开启的工厂。 |
| `Gurobi_Open_Depots.csv` | 保存开启的中转站。 |

## `brkga_mp_ipr_cpp/`

该目录是完整的第三方 BRKGA-MP-IPR C++ 3.1.1 源码与文档副本。

| 文件或目录 | 作用 |
| --- | --- |
| `README.md` | 说明第三方库的版本、功能、API 和变更记录。 |
| `LICENSE.md` | 保存第三方库的授权与引用要求。 |
| `CONTRIBUTING.md` | 说明第三方库的代码风格、测试和贡献规则。 |
| `.gitignore` | 定义第三方库不纳入版本管理的构建文件。 |
| `.git/` | 保存第三方库自身的 Git 历史与索引元数据。 |
| `brkga_mp_ipr/brkga_mp_ipr.hpp` | 第三方 BRKGA-MP-IPR 核心算法头文件。 |
| `brkga_mp_ipr/chromosome.hpp` | 第三方染色体类型定义。 |
| `brkga_mp_ipr/fitness_type.hpp` | 第三方适应度类型定义。 |
| `brkga_mp_ipr/third_part/enum_io.hpp` | 第三方枚举序列化辅助。 |

### `test/`

| 文件 | 作用 |
| --- | --- |
| `test_brkga_mp_ipr.cpp` | 测试 BRKGA 核心初始化与运行行为。 |
| `test_run.cpp` | 测试进化执行流程。 |
| `test_ipr.cpp` | 测试隐式路径重连。 |
| `test_params.cpp` | 测试参数读取和合法性检查。 |
| `test_readfile.cpp` | 测试配置文件读取。 |
| `test_custom_bias_function.cpp` | 测试自定义父代偏置函数。 |
| `decoders.cpp`、`decoders.hpp` | 提供测试使用的解码器实现与声明。 |
| `module_a.cpp`、`module_b.cpp` | 检查头文件在多个编译单元中的链接行为。 |
| `config_test.conf`、`config_full.conf`、`test.conf` | 提供不同覆盖范围的测试参数。 |
| `prop_dists.txt` | 保存测试使用的概率分布数据。 |
| `Makefile` | 编译并运行第三方库测试。 |

### `examples/`

| 文件或模式 | 作用 |
| --- | --- |
| `tsp/instances/*.dat` | 提供 Burma14、Brazil58、RD400、VM1084 等 TSP 示例算例。 |
| `tsp/src/single_obj/main_*.cpp` | 演示单目标 BRKGA 的最小、完整和限定迭代次数用法。 |
| `tsp/src/multi_obj/main_*.cpp` | 演示多目标 BRKGA 的最小和完整用法。 |
| `tsp/src/*/tsp/tsp_instance.*` | 读取并保存 TSP 算例。 |
| `tsp/src/*/decoders/*` | 把随机键染色体解码为 TSP 路径。 |
| `tsp/src/*/heuristics/greedy_tour.*` | 生成 TSP 贪心初始路径。 |
| `tsp/src/*/brkga_mp_ipr/*` | 示例工程内自带的 BRKGA 头文件副本。 |
| `tsp/src/*/third_part/docopt/*` | 示例命令行解析库及其测试、许可证和示例。 |
| `tsp/src/*/config.conf` | 保存示例算法参数。 |
| `tsp/src/*/Makefile` | 编译对应示例。 |
| `tsp/src/*/test.txt` | 保存示例运行命令或测试记录。 |

### `src_docs/` 与 `docs/`

| 文件或模式 | 作用 |
| --- | --- |
| `src_docs/Doxyfile` | 配置 Doxygen 从 C++ 头文件提取 API。 |
| `src_docs/doxyrest-config.lua` | 配置 Doxyrest 将 Doxygen 输出转成 RST。 |
| `src_docs/Makefile` | 构建第三方库文档。 |
| `src_docs/src/markdown/*.md` | 保存指南、贡献说明和引用构建说明的 Markdown 源稿。 |
| `src_docs/src/rst*/**/*.rst` | 保存类、枚举、命名空间、功能组和页面的 Sphinx/RST 源稿。 |
| `src_docs/src/rst*/_static/*` | 保存 RST 文档构建时使用的主题样式和辅助脚本。 |
| `src_docs/**/references.*` | 保存文档引用的 BibTeX/RIS 参考文献数据。 |
| `src_docs/src/assets/*` | 保存文档 Logo、图标和参考文献文件。 |
| `docs/*.html` | 生成后的类、枚举、命名空间、功能组和说明页面。 |
| `docs/_sources/*` | 保存生成站点对应的 RST 文本源。 |
| `docs/_static/*` | 保存生成站点使用的 CSS、JavaScript、字体和图像。 |
| `docs/_downloads/*` | 保存文档站点提供下载的参考文献副本。 |
| `docs/searchindex.js`、`docs/objects.inv` | 保存文档站点的搜索和跨文档索引。 |

## 运行期与缓存目录

| 文件或目录 | 作用 |
| --- | --- |
| `gurobi_nodefiles/` | Gurobi 在内存压力下写出分支定界节点文件的目录；当前为空。 |
| `__pycache__/*.pyc` | Python 解释器为各模块生成的字节码缓存，不参与模型定义。 |
| `__pycache__/convergence_test/baseline-9-dataset-50-5.xlsx` | 收敛记录器测试留下的工作簿样本，不属于正式 Baseline 1-8 结果。 |
