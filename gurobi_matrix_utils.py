import time

import gurobipy as gp
import numpy as np
import scipy.sparse as sp
from gurobipy import GRB


INF_COST = 1e12


def status_name(status):
    names = {
        GRB.OPTIMAL: "OPTIMAL",
        GRB.INFEASIBLE: "INFEASIBLE",
        GRB.UNBOUNDED: "UNBOUNDED",
        GRB.INF_OR_UNBD: "INF_OR_UNBD",
        GRB.TIME_LIMIT: "TIME_LIMIT",
        GRB.SUBOPTIMAL: "SUBOPTIMAL",
        GRB.INTERRUPTED: "INTERRUPTED",
    }
    return names.get(status, str(status))


def build_active_flow_matrix(num_plants, num_depots, num_customers):
    num_u = num_plants * num_depots
    num_v = num_depots * num_customers
    num_vars = num_u + num_v
    num_rows = num_plants + 2 * num_depots + num_customers

    depot_cap_row_offset = num_plants
    flow_row_offset = num_plants + num_depots
    demand_row_offset = num_plants + 2 * num_depots

    plant_cols = np.arange(num_u, dtype=np.int64)
    plant_rows = np.repeat(np.arange(num_plants, dtype=np.int64), num_depots)

    v_cols = num_u + np.arange(num_v, dtype=np.int64)
    depot_cap_rows = depot_cap_row_offset + np.repeat(np.arange(num_depots, dtype=np.int64), num_customers)

    flow_u_cols = np.arange(num_u, dtype=np.int64).reshape(num_plants, num_depots).T.ravel()
    flow_u_rows = flow_row_offset + np.repeat(np.arange(num_depots, dtype=np.int64), num_plants)
    flow_v_rows = flow_row_offset + np.repeat(np.arange(num_depots, dtype=np.int64), num_customers)

    demand_rows = demand_row_offset + np.tile(np.arange(num_customers, dtype=np.int64), num_depots)

    rows = np.concatenate([plant_rows, depot_cap_rows, flow_u_rows, flow_v_rows, demand_rows])
    cols = np.concatenate([plant_cols, v_cols, flow_u_cols, v_cols, v_cols])
    vals = np.concatenate(
        [
            np.ones(num_u, dtype=float),
            np.ones(num_v, dtype=float),
            np.ones(num_u, dtype=float),
            -np.ones(num_v, dtype=float),
            np.ones(num_v, dtype=float),
        ]
    )
    return sp.coo_matrix((vals, (rows, cols)), shape=(num_rows, num_vars)).tocsr()


def solve_fixed_flow_active_matrix(
    w,
    O,
    I,
    J,
    b,
    f,
    p,
    g,
    q,
    c_matrix,
    d_matrix,
    time_limit=None,
    threads=1,
    output_flag=0,
    return_flows=False,
    model_name="TSCFLP_FixedFacilities_Matrix",
):
    w = np.asarray(w, dtype=int)
    plant_open = w[:O]
    depot_open = w[O:]
    total_demand = float(np.sum(q))
    if np.sum(plant_open * b) + 1e-9 < total_demand:
        return {"objective": INF_COST, "status": -1, "status_name": "CAPACITY_INFEASIBLE"}
    if np.sum(depot_open * p) + 1e-9 < total_demand:
        return {"objective": INF_COST, "status": -1, "status_name": "CAPACITY_INFEASIBLE"}

    active_plants = np.flatnonzero(plant_open)
    active_depots = np.flatnonzero(depot_open)
    if active_plants.size == 0 or active_depots.size == 0:
        return {"objective": INF_COST, "status": -1, "status_name": "NO_ACTIVE_FACILITIES"}

    build_start = time.time()
    num_plants = active_plants.size
    num_depots = active_depots.size
    num_u = num_plants * num_depots
    num_v = num_depots * J
    num_vars = num_u + num_v

    c_active = c_matrix[np.ix_(active_plants, active_depots)]
    d_active = d_matrix[active_depots, :]
    cost = np.empty(num_vars, dtype=float)
    cost[:num_u] = c_active.reshape(-1)
    cost[num_u:] = d_active.reshape(-1)

    rhs = np.concatenate([b[active_plants], p[active_depots], np.zeros(num_depots), q])
    sense = np.array(["<"] * num_plants + ["<"] * num_depots + ["="] * num_depots + ["="] * J)
    matrix = build_active_flow_matrix(num_plants, num_depots, J)

    env = None
    model = None
    try:
        env = gp.Env(empty=True)
        env.setParam("OutputFlag", 0)
        env.start()
        model = gp.Model(model_name, env=env)
        model.setParam("OutputFlag", int(output_flag))
        model.setParam("Threads", int(threads))
        if time_limit is not None and float(time_limit) > 0:
            model.setParam("TimeLimit", float(time_limit))

        flow = model.addMVar(num_vars, lb=0.0, name="flow")
        fixed_cost = float(np.sum(plant_open * f) + np.sum(depot_open * g))
        model.setObjective(cost @ flow + fixed_cost, GRB.MINIMIZE)
        model.addMConstr(matrix, flow, sense, rhs, name="flow_constr")
        model.update()
        build_time = time.time() - build_start

        solve_start = time.time()
        try:
            model.optimize()
        except gp.GurobiError as exc:
            if model.SolCount == 0:
                return {
                    "objective": INF_COST,
                    "status": -2,
                    "status_name": f"GUROBI_ERROR: {exc}",
                    "build_time_seconds": build_time,
                    "solve_time_seconds": float(getattr(model, "Runtime", 0.0)),
                    "wall_time_seconds": time.time() - solve_start,
                    "active_plants": active_plants,
                    "active_depots": active_depots,
                }
            print(f"Gurobi fixed-flow interrupted but incumbent is available: {exc}", flush=True)
        wall_time = time.time() - solve_start

        result = {
            "objective": float(model.ObjVal) if model.SolCount > 0 else INF_COST,
            "status": int(model.status),
            "status_name": status_name(model.status),
            "build_time_seconds": build_time,
            "solve_time_seconds": float(model.Runtime),
            "wall_time_seconds": wall_time,
            "active_plants": active_plants,
            "active_depots": active_depots,
        }
        if return_flows and model.SolCount > 0:
            values = np.asarray(flow.X, dtype=float)
            u_active = values[:num_u].reshape(num_plants, num_depots)
            v_active = values[num_u:].reshape(num_depots, J)
            u_flow = np.zeros((O, I), dtype=float)
            v_flow = np.zeros((I, J), dtype=float)
            u_flow[np.ix_(active_plants, active_depots)] = u_active
            v_flow[active_depots, :] = v_active
            result["u_flow"] = u_flow
            result["v_flow"] = v_flow
        return result
    finally:
        if model is not None:
            model.dispose()
        if env is not None:
            env.dispose()


def build_full_tscflp_matrix(O, I, J, b, p):
    num_x = O
    num_y = I
    num_u = O * I
    num_v = I * J
    x_offset = 0
    y_offset = x_offset + num_x
    u_offset = y_offset + num_y
    v_offset = u_offset + num_u
    num_vars = v_offset + num_v
    num_rows = O + 2 * I + J

    depot_cap_offset = O
    flow_offset = O + I
    demand_offset = O + 2 * I

    u_cols = u_offset + np.arange(num_u, dtype=np.int64)
    v_cols = v_offset + np.arange(num_v, dtype=np.int64)

    plant_u_rows = np.repeat(np.arange(O, dtype=np.int64), I)
    plant_x_rows = np.arange(O, dtype=np.int64)
    plant_x_cols = x_offset + np.arange(O, dtype=np.int64)

    depot_v_rows = depot_cap_offset + np.repeat(np.arange(I, dtype=np.int64), J)
    depot_y_rows = depot_cap_offset + np.arange(I, dtype=np.int64)
    depot_y_cols = y_offset + np.arange(I, dtype=np.int64)

    flow_u_cols = u_offset + np.arange(num_u, dtype=np.int64).reshape(O, I).T.ravel()
    flow_u_rows = flow_offset + np.repeat(np.arange(I, dtype=np.int64), O)
    flow_v_rows = flow_offset + np.repeat(np.arange(I, dtype=np.int64), J)

    demand_rows = demand_offset + np.tile(np.arange(J, dtype=np.int64), I)

    rows = np.concatenate(
        [
            plant_u_rows,
            plant_x_rows,
            depot_v_rows,
            depot_y_rows,
            flow_u_rows,
            flow_v_rows,
            demand_rows,
        ]
    )
    cols = np.concatenate(
        [
            u_cols,
            plant_x_cols,
            v_cols,
            depot_y_cols,
            flow_u_cols,
            v_cols,
            v_cols,
        ]
    )
    vals = np.concatenate(
        [
            np.ones(num_u, dtype=float),
            -np.asarray(b, dtype=float),
            np.ones(num_v, dtype=float),
            -np.asarray(p, dtype=float),
            np.ones(num_u, dtype=float),
            -np.ones(num_v, dtype=float),
            np.ones(num_v, dtype=float),
        ]
    )
    matrix = sp.coo_matrix((vals, (rows, cols)), shape=(num_rows, num_vars)).tocsr()
    sense = np.array(["<"] * O + ["<"] * I + ["="] * I + ["="] * J)
    return matrix, sense, (x_offset, y_offset, u_offset, v_offset), num_vars
