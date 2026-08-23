"""Exact Full MILP / Benders+LP / Benders+Flow comparison for TSCFLP.

The repository's actual model has plant/depot opening binaries and two continuous
flow stages.  No route binary, inventory, or lateral-transfer variable exists.
All benchmark views below are lossless prefixes of an original workbook and stay
inside the installed Gurobi size-limited license.
"""

from __future__ import annotations

import argparse
import gc
import json
import math
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import gurobipy as gp
import numpy as np
import pandas as pd
import psutil
from gurobipy import GRB
from ortools.graph.python import min_cost_flow


HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
sys.path.insert(0, str(PROJECT_ROOT))

from gurobi_matrix_utils import build_full_tscflp_matrix, status_name  # noqa: E402
from ortools_equivalence import (  # noqa: E402
    Data,
    infer_unified_scale,
    load_data,
    original_constraint_violations,
    scale_exact,
)


DEFAULT_DATA = PROJECT_ROOT / "dataset" / "dataset-50-5" / "class_1" / "data_1.xlsx"
DEFAULT_OUTPUT = HERE / "benders_benchmark_summary.json"
INT64_MAX = np.iinfo(np.int64).max
BENCHMARKS = {
    "small": (6, 8, 20),
    "medium": (10, 15, 50),
    "large": (14, 22, 74),
}


@dataclass
class TimedResult:
    result: dict
    u: np.ndarray | None = None
    v: np.ndarray | None = None


class MemorySampler:
    def __init__(self, interval_seconds: float = 0.005):
        self.interval = interval_seconds
        self.process = psutil.Process(os.getpid())
        self.baseline = 0
        self.peak = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def __enter__(self):
        self.baseline = self.process.memory_info().rss
        self.peak = self.baseline

        def sample():
            while not self._stop.wait(self.interval):
                self.peak = max(self.peak, self.process.memory_info().rss)

        self._thread = threading.Thread(target=sample, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_):
        self.peak = max(self.peak, self.process.memory_info().rss)
        self._stop.set()
        if self._thread is not None:
            self._thread.join()

    def metrics(self) -> dict[str, float]:
        unit = 1024.0 * 1024.0
        return {
            "baseline_rss_mb": self.baseline / unit,
            "peak_rss_mb": self.peak / unit,
            "peak_rss_delta_mb": (self.peak - self.baseline) / unit,
        }


def prefix_view(data: Data, plants: int, depots: int, customers: int) -> Data:
    if plants > data.O or depots > data.I or customers > data.J:
        raise ValueError("Requested benchmark prefix exceeds workbook dimensions.")
    view = Data(
        plants=data.plants[:plants],
        depots=data.depots[:depots],
        customers=data.customers[:customers],
        b=data.b[:plants].copy(),
        f=data.f[:plants].copy(),
        p=data.p[:depots].copy(),
        g=data.g[:depots].copy(),
        q=data.q[:customers].copy(),
        c=data.c[:plants, :depots].copy(),
        d=data.d[:depots, :customers].copy(),
    )
    demand = float(np.sum(view.q))
    if float(np.sum(view.b)) + 1e-9 < demand or float(np.sum(view.p)) + 1e-9 < demand:
        raise ValueError("Benchmark prefix is capacity-infeasible even with every facility open.")
    return view


def model_sizes(data: Data) -> dict[str, int]:
    continuous = data.O * data.I + data.I * data.J
    return {
        "plants": data.O,
        "depots": data.I,
        "customers": data.J,
        "binary_variables": data.O + data.I,
        "continuous_variables": continuous,
        "full_milp_variables": data.O + data.I + continuous,
        "full_milp_constraints": data.O + 2 * data.I + data.J,
    }


def cost_breakdown(data: Data, x: np.ndarray, y: np.ndarray, u: np.ndarray, v: np.ndarray) -> dict:
    fixed_plants = float(data.f @ x)
    fixed_depots = float(data.g @ y)
    first_stage = float(np.sum(data.c * u))
    second_stage = float(np.sum(data.d * v))
    return {
        "fixed_plants": fixed_plants,
        "fixed_depots": fixed_depots,
        "plant_to_depot": first_stage,
        "depot_to_customer": second_stage,
        "transport": first_stage + second_stage,
        "total": fixed_plants + fixed_depots + first_stage + second_stage,
    }


def make_env() -> gp.Env:
    env = gp.Env(empty=True)
    env.setParam("OutputFlag", 0)
    env.start()
    return env


def solve_full_milp(data: Data, threads: int) -> TimedResult:
    gc.collect()
    with MemorySampler() as memory:
        total_start = time.perf_counter()
        build_start = time.perf_counter()
        env = make_env()
        model = gp.Model("TSCFLP_Full_GroundTruth", env=env)
        model.Params.OutputFlag = 0
        model.Params.Threads = threads
        model.Params.MIPGap = 0.0
        matrix, sense, offsets, num_vars = build_full_tscflp_matrix(
            data.O, data.I, data.J, data.b, data.p
        )
        x_offset, y_offset, u_offset, v_offset = offsets
        lb = np.zeros(num_vars)
        ub = np.full(num_vars, GRB.INFINITY)
        ub[x_offset:y_offset] = 1.0
        ub[y_offset:u_offset] = 1.0
        vtype = np.full(num_vars, GRB.CONTINUOUS)
        vtype[x_offset:y_offset] = GRB.BINARY
        vtype[y_offset:u_offset] = GRB.BINARY
        objective = np.concatenate(
            [data.f, data.g, data.c.reshape(-1), data.d.reshape(-1)]
        )
        rhs = np.concatenate([np.zeros(data.O + 2 * data.I), data.q])
        variables = model.addMVar(num_vars, lb=lb, ub=ub, vtype=vtype, name="z")
        model.setObjective(objective @ variables, GRB.MINIMIZE)
        model.addMConstr(matrix, variables, sense, rhs, name="tscflp_constr")
        model.update()
        build_seconds = time.perf_counter() - build_start

        solve_start = time.perf_counter()
        model.optimize()
        solve_seconds = time.perf_counter() - solve_start
        if model.Status != GRB.OPTIMAL:
            raise RuntimeError(f"Full MILP did not solve to optimality: {status_name(model.Status)}")
        values = np.asarray(variables.X)
        x = np.rint(values[x_offset:y_offset]).astype(int)
        y = np.rint(values[y_offset:u_offset]).astype(int)
        u = values[u_offset:v_offset].reshape(data.O, data.I)
        v = values[v_offset:].reshape(data.I, data.J)
        costs = cost_breakdown(data, x, y, u, v)
        violations = original_constraint_violations(data, np.concatenate([x, y]), u, v)
        result = {
            "method": "Full Gurobi MILP",
            "status": "OPTIMAL",
            "objective": float(model.ObjVal),
            "final_gap": float(model.MIPGap),
            "total_time_seconds": time.perf_counter() - total_start,
            "model_build_time_seconds": build_seconds,
            "master_solve_time_seconds": 0.0,
            "subproblem_build_time_seconds": 0.0,
            "subproblem_solve_time_seconds": 0.0,
            "cut_dual_solve_time_seconds": 0.0,
            "pure_solve_time_seconds": solve_seconds,
            "cuts": 0,
            "feasibility_cuts": 0,
            "optimality_cuts": 0,
            "benders_iterations": 0,
            "open_plants": int(x.sum()),
            "open_depots": int(y.sum()),
            "costs": costs,
            "constraint_violations": violations,
        }
        model.dispose()
        env.dispose()
    result.update(memory.metrics())
    return TimedResult(result, u, v)


class GurobiNetworkLP:
    """Reusable primal network LP; Pi values supply exact Benders cuts."""

    def __init__(self, data: Data, threads: int, name: str):
        start = time.perf_counter()
        self.data = data
        self.env = make_env()
        self.model = gp.Model(name, env=self.env)
        self.model.Params.OutputFlag = 0
        self.model.Params.Threads = threads
        self.model.Params.Method = 1  # dual simplex is effective after RHS changes
        self.u = self.model.addVars(data.O, data.I, lb=0.0, name="u")
        self.v = self.model.addVars(data.I, data.J, lb=0.0, name="v")
        self.model.setObjective(
            gp.quicksum(data.c[i, j] * self.u[i, j] for i in range(data.O) for j in range(data.I))
            + gp.quicksum(data.d[j, k] * self.v[j, k] for j in range(data.I) for k in range(data.J)),
            GRB.MINIMIZE,
        )
        self.plant_cap = [
            self.model.addConstr(self.u.sum(i, "*") <= 0.0, name=f"PlantCap_{i}")
            for i in range(data.O)
        ]
        self.depot_cap = [
            self.model.addConstr(self.v.sum(j, "*") <= 0.0, name=f"DepotCap_{j}")
            for j in range(data.I)
        ]
        self.balance = [
            self.model.addConstr(self.u.sum("*", j) == self.v.sum(j, "*"), name=f"FlowBal_{j}")
            for j in range(data.I)
        ]
        self.demand = [
            self.model.addConstr(self.v.sum("*", k) == data.q[k], name=f"Demand_{k}")
            for k in range(data.J)
        ]
        self.model.update()
        self.build_seconds = time.perf_counter() - start
        self.solve_seconds = 0.0
        self.update_seconds = 0.0
        self.calls = 0

    def solve(self, x: np.ndarray, y: np.ndarray, return_flows: bool = False) -> dict:
        update_start = time.perf_counter()
        for i, constr in enumerate(self.plant_cap):
            constr.RHS = float(self.data.b[i] * x[i])
        for j, constr in enumerate(self.depot_cap):
            constr.RHS = float(self.data.p[j] * y[j])
        self.model.update()
        self.update_seconds += time.perf_counter() - update_start
        solve_start = time.perf_counter()
        self.model.optimize()
        elapsed = time.perf_counter() - solve_start
        self.solve_seconds += elapsed
        self.calls += 1
        if self.model.Status != GRB.OPTIMAL:
            return {"status": status_name(self.model.Status), "solve_seconds": elapsed}

        alpha = np.array([constr.Pi for constr in self.plant_cap])
        beta = np.array([constr.Pi for constr in self.depot_cap])
        gamma = np.array([constr.Pi for constr in self.balance])
        delta = np.array([constr.Pi for constr in self.demand])
        constant = float(self.data.q @ delta)
        coeff_x = self.data.b * alpha
        coeff_y = self.data.p * beta
        dual_value = constant + float(coeff_x @ x) + float(coeff_y @ y)
        objective = float(self.model.ObjVal)
        if abs(objective - dual_value) > 1e-5 * max(1.0, abs(objective)):
            raise AssertionError(
                f"Network LP primal/dual mismatch: primal={objective}, dual={dual_value}"
            )
        answer = {
            "status": "OPTIMAL",
            "objective": objective,
            "solve_seconds": elapsed,
            "cut_constant": constant,
            "cut_x": coeff_x,
            "cut_y": coeff_y,
            "dual": {"alpha": alpha, "beta": beta, "gamma": gamma, "delta": delta},
        }
        if return_flows:
            answer["u"] = np.array(
                [[self.u[i, j].X for j in range(self.data.I)] for i in range(self.data.O)]
            )
            answer["v"] = np.array(
                [[self.v[j, k].X for k in range(self.data.J)] for j in range(self.data.I)]
            )
        return answer

    def close(self):
        self.model.dispose()
        self.env.dispose()


class OrToolsNetwork:
    def __init__(self, data: Data):
        self.data = data
        self.scale, self.decimal_places = infer_unified_scale(
            [data.b, data.f, data.p, data.g, data.q, data.c, data.d]
        )
        self.b = scale_exact(data.b, self.scale, "plant capacity")
        self.p = scale_exact(data.p, self.scale, "depot capacity")
        self.q = scale_exact(data.q, self.scale, "customer demand")
        self.c = scale_exact(data.c, self.scale, "plant-depot cost")
        self.d = scale_exact(data.d, self.scale, "depot-customer cost")
        self.total_demand = sum(int(value) for value in self.q)
        max_path_cost = int(np.max(np.abs(self.c))) + int(np.max(np.abs(self.d)))
        self.objective_abs_bound = self.total_demand * max_path_cost
        max_plant_depot_product = max(
            min(int(self.b[i]), int(self.p[j]), self.total_demand) * abs(int(self.c[i, j]))
            for i in range(data.O)
            for j in range(data.I)
        )
        max_depot_customer_product = max(
            int(self.q[k]) * abs(int(self.d[j, k]))
            for j in range(data.I)
            for k in range(data.J)
        )
        self.max_arc_product = max(max_plant_depot_product, max_depot_customer_product)
        scaled_fixed_cost_bound = sum(abs(int(value)) for value in scale_exact(
            np.concatenate([data.f, data.g]), self.scale, "fixed cost"
        ))
        audited = {
            "total_demand": self.total_demand,
            "objective_abs_bound": self.objective_abs_bound,
            "max_arc_capacity_cost_product": self.max_arc_product,
            "scaled_fixed_cost_bound": scaled_fixed_cost_bound,
        }
        overflowed = {name: value for name, value in audited.items() if value > INT64_MAX}
        if overflowed:
            raise OverflowError(f"OR-Tools int64 audit failed: {overflowed}")
        self.build_seconds = 0.0
        self.solve_seconds = 0.0
        self.calls = 0

    def solve(self, x: np.ndarray, y: np.ndarray, return_flows: bool = False) -> dict:
        active_plants = np.flatnonzero(x)
        active_depots = np.flatnonzero(y)
        if sum(int(self.b[i]) for i in active_plants) < self.total_demand:
            return {"status": "INFEASIBLE", "reason": "plant_capacity"}
        if sum(int(self.p[j]) for j in active_depots) < self.total_demand:
            return {"status": "INFEASIBLE", "reason": "depot_capacity"}

        build_start = time.perf_counter()
        solver = min_cost_flow.SimpleMinCostFlow()
        source = 0
        plant_node = {i: 1 + pos for pos, i in enumerate(active_plants)}
        depot_in_start = 1 + len(active_plants)
        depot_in = {j: depot_in_start + pos for pos, j in enumerate(active_depots)}
        depot_out_start = depot_in_start + len(active_depots)
        depot_out = {j: depot_out_start + pos for pos, j in enumerate(active_depots)}
        customer_start = depot_out_start + len(active_depots)
        customer_node = {k: customer_start + k for k in range(self.data.J)}
        paid_arcs: list[tuple[str, int, int, int]] = []

        for i in active_plants:
            solver.add_arc_with_capacity_and_unit_cost(source, plant_node[i], int(self.b[i]), 0)
        for i in active_plants:
            for j in active_depots:
                arc = solver.add_arc_with_capacity_and_unit_cost(
                    plant_node[i], depot_in[j],
                    min(int(self.b[i]), int(self.p[j]), self.total_demand), int(self.c[i, j])
                )
                if return_flows:
                    paid_arcs.append(("u", i, j, arc))
        for j in active_depots:
            solver.add_arc_with_capacity_and_unit_cost(
                depot_in[j], depot_out[j], int(self.p[j]), 0
            )
        for j in active_depots:
            for k in range(self.data.J):
                arc = solver.add_arc_with_capacity_and_unit_cost(
                    depot_out[j], customer_node[k], int(self.q[k]), int(self.d[j, k])
                )
                if return_flows:
                    paid_arcs.append(("v", j, k, arc))
        solver.set_node_supply(source, self.total_demand)
        for k in range(self.data.J):
            solver.set_node_supply(customer_node[k], -int(self.q[k]))
        build_elapsed = time.perf_counter() - build_start
        solve_start = time.perf_counter()
        status = solver.solve()
        solve_elapsed = time.perf_counter() - solve_start
        self.build_seconds += build_elapsed
        self.solve_seconds += solve_elapsed
        self.calls += 1
        if status != solver.OPTIMAL:
            return {"status": str(status), "build_seconds": build_elapsed, "solve_seconds": solve_elapsed}

        answer = {
            "status": "OPTIMAL",
            "objective": int(solver.optimal_cost()) / (self.scale * self.scale),
            "build_seconds": build_elapsed,
            "solve_seconds": solve_elapsed,
            "nodes": customer_start + self.data.J,
            "arcs": solver.num_arcs(),
        }
        if return_flows:
            u = np.zeros((self.data.O, self.data.I))
            v = np.zeros((self.data.I, self.data.J))
            for kind, first, second, arc in paid_arcs:
                value = solver.flow(arc) / self.scale
                if kind == "u":
                    u[first, second] = value
                else:
                    v[first, second] = value
            answer["u"] = u
            answer["v"] = v
        return answer


def add_dual_cut(master: gp.Model, theta, x_vars, y_vars, dual: dict, index: int):
    expr = dual["cut_constant"]
    expr += gp.quicksum(float(dual["cut_x"][i]) * x_vars[i] for i in range(len(x_vars)))
    expr += gp.quicksum(float(dual["cut_y"][j]) * y_vars[j] for j in range(len(y_vars)))
    master.addConstr(theta >= expr, name=f"OptCut_{index}")


def solve_benders(data: Data, mode: str, threads: int, tolerance: float, max_iterations: int) -> TimedResult:
    if mode not in {"lp", "flow"}:
        raise ValueError(mode)
    gc.collect()
    with MemorySampler() as memory:
        total_start = time.perf_counter()
        master_build_start = time.perf_counter()
        env = make_env()
        master = gp.Model(f"TSCFLP_Benders_{mode}", env=env)
        master.Params.OutputFlag = 0
        master.Params.Threads = threads
        master.Params.MIPGap = 0.0
        x_vars = master.addVars(data.O, vtype=GRB.BINARY, name="x")
        y_vars = master.addVars(data.I, vtype=GRB.BINARY, name="y")
        theta = master.addVar(lb=0.0, name="theta")
        master.setObjective(
            gp.quicksum(data.f[i] * x_vars[i] for i in range(data.O))
            + gp.quicksum(data.g[j] * y_vars[j] for j in range(data.I))
            + theta,
            GRB.MINIMIZE,
        )
        master.update()
        master_build_seconds = time.perf_counter() - master_build_start

        dual_lp = GurobiNetworkLP(data, threads, f"TSCFLP_Benders_{mode}_DualLP")
        flow_solver = OrToolsNetwork(data) if mode == "flow" else None
        master_solve_seconds = 0.0
        feasibility_cuts = 0
        optimality_cuts = 0
        best_ub = math.inf
        best_x = best_y = best_u = best_v = None
        lower_bound = -math.inf
        iteration_log = []
        total_demand = float(np.sum(data.q))

        for iteration in range(1, max_iterations + 1):
            solve_start = time.perf_counter()
            master.optimize()
            master_solve_seconds += time.perf_counter() - solve_start
            if master.Status != GRB.OPTIMAL:
                raise RuntimeError(f"Master status: {status_name(master.Status)}")
            lower_bound = float(master.ObjVal)
            x = np.rint([x_vars[i].X for i in range(data.O)]).astype(int)
            y = np.rint([y_vars[j].X for j in range(data.I)]).astype(int)
            theta_value = float(theta.X)
            added_feasibility = False
            if float(data.b @ x) + tolerance < total_demand:
                master.addConstr(
                    gp.quicksum(data.b[i] * x_vars[i] for i in range(data.O)) >= total_demand,
                    name="FeasCut_PlantCapacity",
                )
                feasibility_cuts += 1
                added_feasibility = True
            if float(data.p @ y) + tolerance < total_demand:
                master.addConstr(
                    gp.quicksum(data.p[j] * y_vars[j] for j in range(data.I)) >= total_demand,
                    name="FeasCut_DepotCapacity",
                )
                feasibility_cuts += 1
                added_feasibility = True
            if added_feasibility:
                iteration_log.append({
                    "iteration": iteration, "master_lb": lower_bound, "theta": theta_value,
                    "subproblem": "INFEASIBLE_CAPACITY_MIN_CUT",
                })
                continue

            flow_answer = None
            if mode == "flow":
                flow_answer = flow_solver.solve(x, y, return_flows=True)
                if flow_answer["status"] != "OPTIMAL":
                    raise RuntimeError(f"OR-Tools subproblem status: {flow_answer['status']}")
            dual = dual_lp.solve(x, y, return_flows=(mode == "lp"))
            if dual["status"] != "OPTIMAL":
                raise RuntimeError(f"Dual-support LP status: {dual['status']}")
            subproblem_objective = (
                float(flow_answer["objective"]) if flow_answer is not None else float(dual["objective"])
            )
            if flow_answer is not None and abs(subproblem_objective - dual["objective"]) > tolerance:
                raise AssertionError(
                    f"OR-Tools/Gurobi subproblem mismatch: {subproblem_objective} vs {dual['objective']}"
                )
            fixed_cost = float(data.f @ x + data.g @ y)
            candidate_ub = fixed_cost + subproblem_objective
            if candidate_ub < best_ub - tolerance:
                best_ub = candidate_ub
                best_x, best_y = x.copy(), y.copy()
                source = flow_answer if flow_answer is not None else dual
                best_u, best_v = source["u"].copy(), source["v"].copy()

            violation = subproblem_objective - theta_value
            iteration_log.append({
                "iteration": iteration,
                "master_lb": lower_bound,
                "best_ub": best_ub,
                "theta": theta_value,
                "subproblem_objective": subproblem_objective,
                "cut_violation": violation,
            })
            if violation <= tolerance:
                break
            optimality_cuts += 1
            add_dual_cut(master, theta, x_vars, y_vars, dual, optimality_cuts)
        else:
            raise RuntimeError(f"Benders exceeded {max_iterations} iterations")

        if best_x is None or best_u is None:
            raise RuntimeError("Benders terminated without a feasible incumbent.")
        total_seconds = time.perf_counter() - total_start
        gap = max(0.0, best_ub - lower_bound) / max(1.0, abs(best_ub))
        fixed = np.concatenate([best_x, best_y])
        violations = original_constraint_violations(data, fixed, best_u, best_v)
        costs = cost_breakdown(data, best_x, best_y, best_u, best_v)
        method_name = "Benders+Gurobi LP" if mode == "lp" else "Benders+OR-Tools Flow"
        flow_build = flow_solver.build_seconds if flow_solver is not None else 0.0
        flow_solve = flow_solver.solve_seconds if flow_solver is not None else 0.0
        result = {
            "method": method_name,
            "status": "OPTIMAL",
            "objective": best_ub,
            "final_gap": gap,
            "total_time_seconds": total_seconds,
            "model_build_time_seconds": master_build_seconds,
            "master_solve_time_seconds": master_solve_seconds,
            "subproblem_build_time_seconds": dual_lp.build_seconds if mode == "lp" else flow_build,
            "subproblem_solve_time_seconds": dual_lp.solve_seconds if mode == "lp" else flow_solve,
            "cut_dual_build_time_seconds": 0.0 if mode == "lp" else dual_lp.build_seconds,
            "cut_dual_solve_time_seconds": 0.0 if mode == "lp" else dual_lp.solve_seconds,
            "pure_solve_time_seconds": master_solve_seconds + dual_lp.solve_seconds + flow_solve,
            "cuts": feasibility_cuts + optimality_cuts,
            "feasibility_cuts": feasibility_cuts,
            "optimality_cuts": optimality_cuts,
            "benders_iterations": len(iteration_log),
            "open_plants": int(best_x.sum()),
            "open_depots": int(best_y.sum()),
            "costs": costs,
            "constraint_violations": violations,
            "iteration_log": iteration_log,
            "fixed_point": None if flow_solver is None else {
                "decimal_places": flow_solver.decimal_places,
                "quantity_scale": flow_solver.scale,
                "unit_cost_scale": flow_solver.scale,
                "objective_scale": flow_solver.scale * flow_solver.scale,
                "lossless": True,
                "int64_max": INT64_MAX,
                "objective_abs_bound": flow_solver.objective_abs_bound,
                "max_arc_capacity_cost_product": flow_solver.max_arc_product,
                "overflow_check_pass": True,
                "lower_bound_edges_in_actual_model": 0,
            },
        }
        dual_lp.close()
        master.dispose()
        env.dispose()
    result.update(memory.metrics())
    return TimedResult(result, best_u, best_v)


def run_benchmark(data: Data, name: str, args: argparse.Namespace) -> dict:
    sizes = model_sizes(data)
    if sizes["full_milp_variables"] > args.license_variable_limit:
        raise ValueError(f"{name} has {sizes['full_milp_variables']} variables, above license limit.")
    runs = [
        solve_full_milp(data, args.threads),
        solve_benders(data, "lp", args.threads, args.tolerance, args.max_iterations),
        solve_benders(data, "flow", args.threads, args.tolerance, args.max_iterations),
    ]
    objectives = [run.result["objective"] for run in runs]
    reference = objectives[0]
    objective_differences = [abs(value - reference) for value in objectives]
    max_violations = [run.result["constraint_violations"]["max"] for run in runs]
    correctness = {
        "all_optimal": all(run.result["status"] == "OPTIMAL" for run in runs),
        "objective_differences_from_full_milp": objective_differences,
        "max_constraint_violations": max_violations,
        "tolerance": args.tolerance,
        "pass": max(objective_differences) <= args.tolerance
        and max(max_violations) <= args.constraint_tolerance,
    }
    return {
        "benchmark": name,
        "source_workbook": str(args.data.resolve()),
        "view": sizes,
        "model_semantics": {
            "binary_variables": ["plant_open_x", "depot_open_y"],
            "continuous_variables": ["plant_to_depot_u", "depot_to_customer_v"],
            "continuous_constraints": [
                "plant_capacity", "depot_capacity", "depot_flow_balance",
                "customer_exact_demand", "flow_nonnegativity",
            ],
            "omitted_constraints": [],
            "route_inventory_transfer_variables_present": False,
        },
        "correctness": correctness,
        "methods": [run.result for run in runs],
    }


def summary_rows(reports: list[dict]) -> list[dict]:
    rows = []
    for report in reports:
        for method in report["methods"]:
            rows.append({
                "benchmark": report["benchmark"],
                "full_milp_variables": report["view"]["full_milp_variables"],
                "method": method["method"],
                "status": method["status"],
                "objective": method["objective"],
                "final_gap": method["final_gap"],
                "total_time_seconds": method["total_time_seconds"],
                "master_solve_time_seconds": method["master_solve_time_seconds"],
                "subproblem_build_time_seconds": method["subproblem_build_time_seconds"],
                "subproblem_solve_time_seconds": method["subproblem_solve_time_seconds"],
                "cut_dual_solve_time_seconds": method["cut_dual_solve_time_seconds"],
                "pure_solve_time_seconds": method["pure_solve_time_seconds"],
                "cuts": method["cuts"],
                "benders_iterations": method["benders_iterations"],
                "peak_rss_mb": method["peak_rss_mb"],
                "peak_rss_delta_mb": method["peak_rss_delta_mb"],
                "max_constraint_violation": method["constraint_violations"]["max"],
            })
    return rows


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--benchmarks", nargs="+", choices=BENCHMARKS, default=list(BENCHMARKS))
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--tolerance", type=float, default=1e-5)
    parser.add_argument("--constraint-tolerance", type=float, default=1e-8)
    parser.add_argument("--max-iterations", type=int, default=500)
    parser.add_argument("--license-variable-limit", type=int, default=2000)
    return parser.parse_args()


def main():
    args = parse_args()
    full_data = load_data(args.data, None)
    reports = []
    for name in args.benchmarks:
        dims = BENCHMARKS[name]
        print(f"Running {name}: plants={dims[0]}, depots={dims[1]}, customers={dims[2]}", flush=True)
        report = run_benchmark(prefix_view(full_data, *dims), name, args)
        reports.append(report)
        print(f"  correctness={report['correctness']['pass']}", flush=True)
    output = {
        "measurement": {
            "environment": "conda transport",
            "threads": args.threads,
            "timing_clock": "time.perf_counter wall time around identical solver API boundaries",
            "peak_memory": "same-process RSS sampled every 5 ms; delta is relative to each method start",
            "data_loading_excluded": True,
            "license_variable_limit": args.license_variable_limit,
        },
        "benchmarks": reports,
        "summary": summary_rows(reports),
        "all_correct": all(report["correctness"]["pass"] for report in reports),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    pd.DataFrame(output["summary"]).to_csv(args.output.with_suffix(".csv"), index=False)
    print(json.dumps(output["summary"], ensure_ascii=False, indent=2))
    if not output["all_correct"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
