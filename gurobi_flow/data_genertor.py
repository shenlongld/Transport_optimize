import os                                                                         # 导入操作系统接口模块，用于创建目录
import numpy as np                                                                # 导入数值计算库，用于生成随机分布数据
import pandas as pd                                                               # 导入数据处理库，用于构建数据表并导出Excel

def generate_tscflp_dataset(num_plants=400, num_instances=5):                      # 定义生成数据集的函数，默认50个工厂，5个实例
    I = num_plants                                                                # 将工厂数量赋值给变量I
    J = 2 * I                                                                     # 根据论文规则，中转站数量J是工厂数量的2倍
    K = 4 * I                                                                     # 根据论文规则，客户数量K是工厂数量的4倍

    base_dir = f"dataset-{num_plants}-{num_instances}"                              # 定义基础输出文件夹名称
    os.makedirs(base_dir, exist_ok=True)                                          # 创建dataset文件夹，如果已存在则不报错

    classes_config = {                                                            # 定义5个类别的参数配置字典
        1: ((2, 5), (35, 45), (2, 5), (55, 65)),                                  # Class 1: (b倍数范围, c范围, p倍数范围, d范围)
        2: ((5, 10), (35, 45), (5, 10), (55, 65)),                                # Class 2: (b倍数范围, c范围, p倍数范围, d范围)
        3: ((15, 25), (35, 45), (15, 25), (800, 1000)),                           # Class 3: (b倍数范围, c范围, p倍数范围, d范围)
        4: ((5, 10), (50, 100), (5, 10), (50, 100)),                              # Class 4: (b倍数范围, c范围, p倍数范围, d范围)
        5: ((5, 10), (35, 45), (5, 10), (800, 1000))                              # Class 5: (b倍数范围, c范围, p倍数范围, d范围)
    }

    np.random.seed(42)                                                            # 设置随机种子，确保每次生成的数据一致且可复现

    for class_id, config in classes_config.items():                               # 遍历每一个类别的配置
        class_dir = os.path.join(base_dir, f"class_{class_id}")                   # 拼接当前类别的文件夹路径
        os.makedirs(class_dir, exist_ok=True)                                     # 为当前类别创建单独的文件夹
        b_mult, c_range, p_mult, d_range = config                                 # 解包当前类别的参数生成范围

        for inst in range(1, num_instances + 1):                                  # 遍历当前类别下的每一个实例
            file_path = os.path.join(class_dir, f"data_{inst}.xlsx")              # 拼接当前实例的Excel文件保存路径
            with pd.ExcelWriter(file_path) as writer:                             # 创建Excel写入器对象
                
                q = np.random.uniform(10, 20, K)                                  # 生成客户需求量q_k，服从U(10, 20)
                total_q = np.sum(q)                                               # 计算所有客户的总需求量
                B = total_q / I                                                   # 计算工厂基准容量B
                P = total_q / J                                                   # 计算中转站基准容量P

                f = np.random.uniform(20000, 30000, I)                            # 生成工厂固定成本f_i，服从U(20000, 30000)
                b = np.random.uniform(b_mult[0] * B, b_mult[1] * B, I)            # 根据当前类别倍数生成工厂容量b_i

                g = np.random.uniform(8000, 12000, J)                             # 生成中转站固定成本g_j，服从U(8000, 12000)
                p = np.random.uniform(p_mult[0] * P, p_mult[1] * P, J)            # 根据当前类别倍数生成中转站容量p_j

                c_matrix = np.random.uniform(c_range[0], c_range[1], (I, J))      # 生成工厂到中转站的单位运输成本矩阵c_ij
                d_matrix = np.random.uniform(d_range[0], d_range[1], (J, K))      # 生成中转站到客户的单位运输成本矩阵d_jk

                df_cust = pd.DataFrame({                                          # 构建客户数据的数据框
                    'Customer_ID': [f'K{k+1}' for k in range(K)],                 # 生成客户编号 K1, K2...
                    'Demand_q': np.round(q, 2)                                    # 填入需求量并保留两位小数
                })
                
                df_plants = pd.DataFrame({                                        # 构建工厂数据的数据框
                    'Plant_ID':[f'I{i+1}' for i in range(I)],                     # 生成工厂编号 I1, I2...
                    'Capacity_b': np.round(b, 2),                                 # 填入工厂容量并保留两位小数
                    'FixedCost_f': np.round(f, 2)                                 # 填入工厂固定成本并保留两位小数
                })
                
                df_depots = pd.DataFrame({                                        # 构建中转站数据的数据框
                    'Depot_ID':[f'J{j+1}' for j in range(J)],                     # 生成中转站编号 J1, J2...
                    'Capacity_p': np.round(p, 2),                                 # 填入中转站容量并保留两位小数
                    'FixedCost_g': np.round(g, 2)                                 # 填入中转站固定成本并保留两位小数
                })

                df_c = pd.DataFrame(                                              # 构建一级运输成本矩阵的数据框
                    np.round(c_matrix, 2),                                        # 填入成本数据并保留两位小数
                    index=[f'I{i+1}' for i in range(I)],                          # 设置行索引为工厂编号
                    columns=[f'J{j+1}' for j in range(J)]                         # 设置列索引为中转站编号
                )
                
                df_d = pd.DataFrame(                                              # 构建二级运输成本矩阵的数据框
                    np.round(d_matrix, 2),                                        # 填入成本数据并保留两位小数
                    index=[f'J{j+1}' for j in range(J)],                          # 设置行索引为中转站编号
                    columns=[f'K{k+1}' for k in range(K)]                         # 设置列索引为客户编号
                )


                df_plants.to_excel(writer, sheet_name="I", startrow=1, index=False)  # 写入工厂数据块到Sheet2的第二行
                df_depots.to_excel(writer, sheet_name="J", startrow=1, index=False)  # 写入中转站数据块到Sheet3的第二行
                df_cust.to_excel(writer, sheet_name="K", startrow=1, index=False)    # 写入客户数据块到Sheet1的第二行
                df_c.to_excel(writer, sheet_name="C", startrow=1, index=True)        # 将一级成本矩阵写入Sheet4的第二行
                df_d.to_excel(writer, sheet_name="D", startrow=1, index=True)        # 将二级成本矩阵写入Sheet5的第二行

        print(f"Class {class_id} dataset generated successfully.")                # 打印当前类别生成成功的英文日志

    print("All benchmark datasets have been generated and saved in the 'dataset' directory.") # 打印全部完成的英文日志

if __name__ == '__main__':                                                        # 主程序入口
    generate_tscflp_dataset()