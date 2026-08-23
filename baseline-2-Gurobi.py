import pandas as pd
import gurobipy as gp
from gurobipy import GRB
import argparse
import numpy as np
import os
import time

from convergence_logger import write_convergence_records
from gurobi_matrix_utils import build_full_tscflp_matrix


def solve_tscflp(
    file_path,
    out_dir="Result/gurobi_results",
    write_convergence=True,
    convergence_dir="收敛过程",
    mip_gap=0.0,
    threads=8,
    time_limit=0.0,
    nodefile_start=0.5,
    nodefile_dir="gurobi_nodefiles",
    soft_mem_limit=0.0,
):
    print(f"\n{'='*50}")
    print(f"Loading data from {file_path} ...")
    
    # Read data
    I_df = pd.read_excel(file_path, sheet_name='I', header=1)
    J_df = pd.read_excel(file_path, sheet_name='J', header=1)
    K_df = pd.read_excel(file_path, sheet_name='K', header=1)
    
    C_df = pd.read_excel(file_path, sheet_name='C', header=1, index_col=0)
    D_df = pd.read_excel(file_path, sheet_name='D', header=1, index_col=0)
    
    plants = I_df['Plant_ID'].tolist()
    depots = J_df['Depot_ID'].tolist()
    customers = K_df['Customer_ID'].tolist()
    b = I_df['Capacity_b'].to_numpy(dtype=float)
    f = I_df['FixedCost_f'].to_numpy(dtype=float)
    p = J_df['Capacity_p'].to_numpy(dtype=float)
    g = J_df['FixedCost_g'].to_numpy(dtype=float)
    q = K_df['Demand_q'].to_numpy(dtype=float)
    c_matrix = C_df.to_numpy(dtype=float)
    d_matrix = D_df.to_numpy(dtype=float)
    
    print(f"Nodes: {len(plants)} Plants, {len(depots)} Depots, {len(customers)} Customers")
    O, I, J = len(plants), len(depots), len(customers)
    
    print('Building model...')
    model = gp.Model("TSCFLP")
    model.setParam('OutputFlag', 1) 
    model.setParam('MIPGap', float(mip_gap))
    model.setParam('Threads', int(threads))
    if time_limit and time_limit > 0:
        model.setParam('TimeLimit', float(time_limit))
    if nodefile_start is not None and nodefile_start >= 0:
        os.makedirs(nodefile_dir, exist_ok=True)
        model.setParam('NodefileStart', float(nodefile_start))
        model.setParam('NodefileDir', nodefile_dir)
    if soft_mem_limit and soft_mem_limit > 0:
        model.setParam('SoftMemLimit', float(soft_mem_limit))

    matrix, sense, offsets, num_vars = build_full_tscflp_matrix(O, I, J, b, p)
    x_offset, y_offset, u_offset, v_offset = offsets
    lb = np.zeros(num_vars, dtype=float)
    ub = np.full(num_vars, GRB.INFINITY, dtype=float)
    ub[x_offset:y_offset] = 1.0
    ub[y_offset:u_offset] = 1.0
    vtype = np.array([GRB.CONTINUOUS] * num_vars)
    vtype[x_offset:y_offset] = GRB.BINARY
    vtype[y_offset:u_offset] = GRB.BINARY
    cost = np.concatenate([f, g, c_matrix.reshape(-1), d_matrix.reshape(-1)])
    rhs = np.concatenate([np.zeros(O + 2 * I, dtype=float), q])

    z = model.addMVar(num_vars, lb=lb, ub=ub, vtype=vtype, name="z")
    model.setObjective(cost @ z, GRB.MINIMIZE)
    model.addMConstr(matrix, z, sense, rhs, name="tscflp_constr")
    model.update()
        
    print('Optimizing...')
    convergence_records = []

    def record_incumbent(model, where):
        if where == GRB.Callback.MIPSOL:
            obj_val = model.cbGet(GRB.Callback.MIPSOL_OBJ)
            runtime = model.cbGet(GRB.Callback.RUNTIME)
            if not convergence_records or obj_val < convergence_records[-1][0] - 1e-7:
                convergence_records.append((obj_val, runtime))

    t_start = time.time()
    optimize_error = None
    try:
        model.optimize(record_incumbent)
    except gp.GurobiError as exc:
        optimize_error = exc
        print(f"Gurobi optimize interrupted: {exc}")
    t_end = time.time()
    
    if model.SolCount > 0:
        elapsed = t_end - t_start
        if not convergence_records or abs(convergence_records[-1][0] - model.ObjVal) > 1e-7:
            convergence_records.append((model.ObjVal, elapsed))
        if write_convergence:
            write_convergence_records(2, file_path, convergence_records, convergence_dir)

        print(f"\nOptimization Status: {model.status}")
        if optimize_error is not None:
            print("Exporting the best incumbent solution available before interruption.")
        print(f"Objective Value (Total Cost): {model.ObjVal:,.2f}")
        if hasattr(model, "ObjBound"):
            print(f"Best Bound: {model.ObjBound:,.2f}")
            print(f"MIP Gap: {model.MIPGap:.4%}")
        print(f"Solving Time: {elapsed:.2f} seconds")

        values = np.asarray(z.X, dtype=float)
        x_val = values[x_offset:y_offset]
        y_val = values[y_offset:u_offset]
        u_val = values[u_offset:v_offset].reshape(O, I)
        v_val = values[v_offset:].reshape(I, J)

        open_plant_idx = [i for i in range(O) if x_val[i] > 0.5]
        open_depot_idx = [j for j in range(I) if y_val[j] > 0.5]
        open_plants = [plants[i] for i in open_plant_idx]
        open_depots = [depots[j] for j in open_depot_idx]
        print(f"Open Plants: {len(open_plants)} / {len(plants)}")
        print(f"Open Depots: {len(open_depots)} / {len(depots)}")
        
        os.makedirs(out_dir, exist_ok=True)
        
        res_u = []
        for i in range(O):
            for j in range(I):
                val = u_val[i, j]
                if val > 1e-3:
                    res_u.append({
                        "Plant_ID": plants[i],
                        "Depot_ID": depots[j],
                        "Flow": val,
                        "Unit_Cost": c_matrix[i, j],
                        "Total_Cost": val * c_matrix[i, j]
                    })
        if res_u:
            pd.DataFrame(res_u).to_csv(os.path.join(out_dir, "Gurobi_Plant_to_Depot.csv"), index=False, encoding='utf-8-sig')
            
        res_v = []
        for j in range(I):
            for k in range(J):
                val = v_val[j, k]
                if val > 1e-3:
                    res_v.append({
                        "Depot_ID": depots[j],
                        "Customer_ID": customers[k],
                        "Flow": val,
                        "Unit_Cost": d_matrix[j, k],
                        "Total_Cost": val * d_matrix[j, k]
                    })
        if res_v:
            pd.DataFrame(res_v).to_csv(os.path.join(out_dir, "Gurobi_Depot_to_Customer.csv"), index=False, encoding='utf-8-sig')
            
        # 导出设施开放情况
        res_x = [{"Plant_ID": plants[i], "Is_Open": 1, "Fixed_Cost": f[i]} for i in open_plant_idx]
        if res_x:
            pd.DataFrame(res_x).to_csv(os.path.join(out_dir, "Gurobi_Open_Plants.csv"), index=False, encoding='utf-8-sig')
            
        res_y = [{"Depot_ID": depots[j], "Is_Open": 1, "Fixed_Cost": g[j]} for j in open_depot_idx]
        if res_y:
            pd.DataFrame(res_y).to_csv(os.path.join(out_dir, "Gurobi_Open_Depots.csv"), index=False, encoding='utf-8-sig')
            
        print(f"Results successfully exported to: {out_dir}/")
        
        return model.ObjVal
    else:
        if optimize_error is not None:
            raise optimize_error
        print(f"Failed to find optimal solution. Status code: {model.status}")
        return None


def parse_args():
    parser = argparse.ArgumentParser(description="Gurobi exact baseline for TSCFLP.")
    parser.add_argument("--data", default=os.path.join("dataset", "dataset-50-5", "class_1", "data_1.xlsx"))
    parser.add_argument("--out-dir", default=os.path.join("Result", "Gurobi_results"))
    parser.add_argument("--convergence-dir", default="收敛过程")
    parser.add_argument("--no-convergence-xlsx", action="store_true")
    parser.add_argument("--mip-gap", type=float, default=0.0)
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--time-limit", type=float, default=0.0)
    parser.add_argument("--nodefile-start", type=float, default=0.5)
    parser.add_argument("--nodefile-dir", default="gurobi_nodefiles")
    parser.add_argument("--soft-mem-limit", type=float, default=0.0)
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    if os.path.exists(args.data):
        solve_tscflp(
            args.data,
            out_dir=args.out_dir,
            write_convergence=not args.no_convergence_xlsx,
            convergence_dir=args.convergence_dir,
            mip_gap=args.mip_gap,
            threads=args.threads,
            time_limit=args.time_limit,
            nodefile_start=args.nodefile_start,
            nodefile_dir=args.nodefile_dir,
            soft_mem_limit=args.soft_mem_limit,
        )
    else:
        print(f"File not found: {args.data}")
