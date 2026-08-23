"""Strict fixed-facility LP versus OR-Tools min-cost-flow check.

This module is intentionally independent of the repository's model/data files.  It
loads the same workbook and calls the existing Gurobi fixed-flow implementation in
``gurobi_matrix_utils.py`` without changing either one.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd
from ortools.graph.python import min_cost_flow


HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
sys.path.insert(0, str(PROJECT_ROOT))

from gurobi_matrix_utils import solve_fixed_flow_active_matrix  # noqa: E402


INT64_MAX = np.iinfo(np.int64).max
DEFAULT_DATA = PROJECT_ROOT / "dataset" / "dataset-50-5" / "class_1" / "data_1.xlsx"
DEFAULT_PLANTS = PROJECT_ROOT / "Result" / "gurobi_results" / "Gurobi_Open_Plants.csv"
DEFAULT_DEPOTS = PROJECT_ROOT / "Result" / "gurobi_results" / "Gurobi_Open_Depots.csv"
DEFAULT_REPORT = HERE / "correctness_result.json"


@dataclass(frozen=True)
class Data:
    plants: list[str]
    depots: list[str]
    customers: list[str]
    b: np.ndarray
    f: np.ndarray
    p: np.ndarray
    g: np.ndarray
    q: np.ndarray
    c: np.ndarray
    d: np.ndarray

    @property
    def O(self) -> int:
        return len(self.plants)

    @property
    def I(self) -> int:
        return len(self.depots)

    @property
    def J(self) -> int:
        return len(self.customers)


@dataclass(frozen=True)
class Edge:
    tail: int
    head: int
    lower: int
    upper: int
    unit_cost: int
    kind: str
    first: int | None = None
    second: int | None = None


def load_data(path: Path, customer_limit: int | None) -> Data:
    plant_df = pd.read_excel(path, sheet_name="I", header=1)
    depot_df = pd.read_excel(path, sheet_name="J", header=1)
    customer_df = pd.read_excel(path, sheet_name="K", header=1)
    c_df = pd.read_excel(path, sheet_name="C", header=1, index_col=0)
    d_df = pd.read_excel(path, sheet_name="D", header=1, index_col=0)
    if customer_limit is not None:
        if customer_limit <= 0 or customer_limit > len(customer_df):
            raise ValueError(f"customer_limit must be in [1, {len(customer_df)}]")
        customer_df = customer_df.iloc[:customer_limit]
        d_df = d_df.iloc[:, :customer_limit]
    return Data(
        plants=plant_df["Plant_ID"].astype(str).tolist(),
        depots=depot_df["Depot_ID"].astype(str).tolist(),
        customers=customer_df["Customer_ID"].astype(str).tolist(),
        b=plant_df["Capacity_b"].to_numpy(dtype=float),
        f=plant_df["FixedCost_f"].to_numpy(dtype=float),
        p=depot_df["Capacity_p"].to_numpy(dtype=float),
        g=depot_df["FixedCost_g"].to_numpy(dtype=float),
        q=customer_df["Demand_q"].to_numpy(dtype=float),
        c=c_df.to_numpy(dtype=float),
        d=d_df.to_numpy(dtype=float),
    )


def load_fixed_facilities(data: Data, plant_csv: Path, depot_csv: Path) -> np.ndarray:
    plant_ids = set(pd.read_csv(plant_csv)["Plant_ID"].astype(str))
    depot_ids = set(pd.read_csv(depot_csv)["Depot_ID"].astype(str))
    unknown_plants = plant_ids.difference(data.plants)
    unknown_depots = depot_ids.difference(data.depots)
    if unknown_plants or unknown_depots:
        raise ValueError(
            f"Fixed-solution IDs absent from workbook: plants={unknown_plants}, depots={unknown_depots}"
        )
    plant_open = np.array([node in plant_ids for node in data.plants], dtype=np.int64)
    depot_open = np.array([node in depot_ids for node in data.depots], dtype=np.int64)
    return np.concatenate([plant_open, depot_open])


def decimal_places(value: float) -> int:
    decimal = Decimal(str(float(value)))
    return max(0, -decimal.as_tuple().exponent)


def infer_unified_scale(arrays: Iterable[np.ndarray], max_decimal_places: int = 6) -> tuple[int, int]:
    places = max(decimal_places(value) for array in arrays for value in np.ravel(array))
    if places > max_decimal_places:
        raise ValueError(
            f"Data needs {places} decimal places; configured safety limit is {max_decimal_places}."
        )
    return 10**places, places


def scale_exact(values: np.ndarray, scale: int, label: str) -> np.ndarray:
    shape = np.asarray(values).shape
    scaled: list[int] = []
    for value in np.ravel(values):
        if not math.isfinite(float(value)):
            raise ValueError(f"{label} contains a non-finite value: {value}")
        exact = Decimal(str(float(value))) * scale
        integral = exact.to_integral_value()
        if exact != integral:
            raise ValueError(f"{label}={value} is not lossless at scale {scale}")
        integer = int(integral)
        if abs(integer) > INT64_MAX:
            raise OverflowError(f"{label} overflows int64 after scaling: {integer}")
        scaled.append(integer)
    return np.asarray(scaled, dtype=np.int64).reshape(shape)


def status_name(solver: min_cost_flow.SimpleMinCostFlow, status: object) -> str:
    names = {
        solver.OPTIMAL: "OPTIMAL",
        solver.FEASIBLE: "FEASIBLE",
        solver.INFEASIBLE: "INFEASIBLE",
        solver.UNBALANCED: "UNBALANCED",
        solver.BAD_COST_RANGE: "BAD_COST_RANGE",
        solver.BAD_CAPACITY_RANGE: "BAD_CAPACITY_RANGE",
    }
    return names.get(status, str(status))


def add_with_lower_bound(
    solver: min_cost_flow.SimpleMinCostFlow,
    edges: list[Edge],
    base_supplies: np.ndarray,
) -> tuple[list[int], np.ndarray]:
    """Apply x=l+y and return OR-Tools arc IDs and transformed supplies."""
    supplies = np.asarray(base_supplies, dtype=object).copy()
    arc_ids: list[int] = []
    for edge in edges:
        if edge.lower < 0 or edge.upper < edge.lower:
            raise ValueError(f"Invalid edge bounds: {edge}")
        arc_ids.append(
            solver.add_arc_with_capacity_and_unit_cost(
                edge.tail,
                edge.head,
                edge.upper - edge.lower,
                edge.unit_cost,
            )
        )
        supplies[edge.tail] -= edge.lower
        supplies[edge.head] += edge.lower
    if sum(int(value) for value in supplies) != 0:
        raise ValueError("Lower-bound transformation produced unbalanced node supplies.")
    for node, supply in enumerate(supplies):
        integer = int(supply)
        if abs(integer) > INT64_MAX:
            raise OverflowError(f"Node {node} supply overflows int64: {integer}")
        solver.set_node_supply(node, integer)
    return arc_ids, np.asarray(supplies, dtype=np.int64)


def solve_flow(data: Data, fixed: np.ndarray, scale: int) -> dict:
    active_plants = np.flatnonzero(fixed[: data.O])
    active_depots = np.flatnonzero(fixed[data.O :])
    b = scale_exact(data.b, scale, "plant capacity")
    p = scale_exact(data.p, scale, "depot capacity")
    q = scale_exact(data.q, scale, "customer demand")
    c = scale_exact(data.c, scale, "plant-depot unit cost")
    d = scale_exact(data.d, scale, "depot-customer unit cost")
    f = scale_exact(data.f, scale, "plant fixed cost")
    g = scale_exact(data.g, scale, "depot fixed cost")

    total_demand = sum(int(value) for value in q)
    active_plant_capacity = sum(int(b[i]) for i in active_plants)
    active_depot_capacity = sum(int(p[j]) for j in active_depots)
    for label, integer in {
        "total demand": total_demand,
        "active plant capacity": active_plant_capacity,
        "active depot capacity": active_depot_capacity,
    }.items():
        if integer > INT64_MAX:
            raise OverflowError(f"{label} overflows int64 after scaling: {integer}")
    if active_plant_capacity < total_demand:
        raise ValueError("Fixed plants do not have enough capacity.")
    if active_depot_capacity < total_demand:
        raise ValueError("Fixed depots do not have enough capacity.")

    # Node ranges: source, plants, depot-in, depot-out, customers.
    source = 0
    plant_node = {i: 1 + pos for pos, i in enumerate(active_plants)}
    depot_in_offset = 1 + len(active_plants)
    depot_in = {j: depot_in_offset + pos for pos, j in enumerate(active_depots)}
    depot_out_offset = depot_in_offset + len(active_depots)
    depot_out = {j: depot_out_offset + pos for pos, j in enumerate(active_depots)}
    customer_offset = depot_out_offset + len(active_depots)
    customer_node = {k: customer_offset + k for k in range(data.J)}
    num_nodes = customer_offset + data.J

    edges: list[Edge] = []
    for i in active_plants:
        edges.append(Edge(source, plant_node[i], 0, int(b[i]), 0, "plant_gate", i))
    for i in active_plants:
        for j in active_depots:
            upper = min(int(b[i]), int(p[j]), total_demand)
            edges.append(
                Edge(plant_node[i], depot_in[j], 0, upper, int(c[i, j]), "plant_depot", i, j)
            )
    for j in active_depots:
        edges.append(Edge(depot_in[j], depot_out[j], 0, int(p[j]), 0, "depot_gate", j))
    for j in active_depots:
        for k in range(data.J):
            edges.append(
                Edge(depot_out[j], customer_node[k], 0, int(q[k]), int(d[j, k]), "depot_customer", j, k)
            )

    max_path_cost = int(np.max(np.abs(c))) + int(np.max(np.abs(d)))
    objective_abs_bound = total_demand * max_path_cost
    max_arc_product = max((edge.upper - edge.lower) * abs(edge.unit_cost) for edge in edges)
    if objective_abs_bound > INT64_MAX or max_arc_product > INT64_MAX:
        raise OverflowError(
            f"Potential OR-Tools int64 overflow: objective_bound={objective_abs_bound}, "
            f"max_arc_product={max_arc_product}"
        )

    supplies = np.zeros(num_nodes, dtype=object)
    supplies[source] = total_demand
    for k in range(data.J):
        supplies[customer_node[k]] = -int(q[k])

    build_start = time.perf_counter()
    solver = min_cost_flow.SimpleMinCostFlow()
    arc_ids, transformed_supplies = add_with_lower_bound(solver, edges, supplies)
    build_seconds = time.perf_counter() - build_start
    solve_start = time.perf_counter()
    status = solver.solve()
    solve_seconds = time.perf_counter() - solve_start

    result = {
        "status": status_name(solver, status),
        "status_code": str(status),
        "build_time_seconds": build_seconds,
        "solve_time_seconds": solve_seconds,
        "nodes": num_nodes,
        "arcs": len(edges),
        "quantity_scale": scale,
        "unit_cost_scale": scale,
        "transport_objective_scale": scale * scale,
        "objective_abs_bound_int64": objective_abs_bound,
        "max_arc_capacity_cost_product_int64": max_arc_product,
        "int64_max": INT64_MAX,
        "lower_bound_edges": sum(edge.lower > 0 for edge in edges),
        "transformed_supply_sum": int(transformed_supplies.sum(dtype=np.int64)),
    }
    if status != solver.OPTIMAL:
        return result

    u_int = np.zeros((data.O, data.I), dtype=np.int64)
    v_int = np.zeros((data.I, data.J), dtype=np.int64)
    first_stage_int = 0
    second_stage_int = 0
    for edge, arc_id in zip(edges, arc_ids):
        flow = int(solver.flow(arc_id)) + edge.lower
        if edge.kind == "plant_depot":
            u_int[edge.first, edge.second] = flow
            first_stage_int += flow * edge.unit_cost
        elif edge.kind == "depot_customer":
            v_int[edge.first, edge.second] = flow
            second_stage_int += flow * edge.unit_cost
    if first_stage_int + second_stage_int != int(solver.optimal_cost()):
        raise AssertionError("Reconstructed flow cost differs from OR-Tools optimal_cost().")

    fixed_plant_int = sum(int(f[i]) for i in active_plants)
    fixed_depot_int = sum(int(g[j]) for j in active_depots)
    if fixed_plant_int + fixed_depot_int > INT64_MAX:
        raise OverflowError("Scaled fixed-cost constant overflows int64.")
    first_stage = first_stage_int / (scale * scale)
    second_stage = second_stage_int / (scale * scale)
    fixed_plant = fixed_plant_int / scale
    fixed_depot = fixed_depot_int / scale
    result.update(
        {
            "objective": first_stage + second_stage + fixed_plant + fixed_depot,
            "costs": {
                "fixed_plants": fixed_plant,
                "fixed_depots": fixed_depot,
                "plant_to_depot": first_stage,
                "depot_to_customer": second_stage,
                "transport": first_stage + second_stage,
            },
            "u": u_int.astype(float) / scale,
            "v": v_int.astype(float) / scale,
        }
    )
    return result


def cost_breakdown(data: Data, fixed: np.ndarray, u: np.ndarray, v: np.ndarray) -> dict[str, float]:
    fixed_plants = float(data.f @ fixed[: data.O])
    fixed_depots = float(data.g @ fixed[data.O :])
    first_stage = float(np.sum(data.c * u))
    second_stage = float(np.sum(data.d * v))
    return {
        "fixed_plants": fixed_plants,
        "fixed_depots": fixed_depots,
        "plant_to_depot": first_stage,
        "depot_to_customer": second_stage,
        "transport": first_stage + second_stage,
    }


def original_constraint_violations(
    data: Data, fixed: np.ndarray, u: np.ndarray, v: np.ndarray
) -> dict[str, float]:
    plant_cap = np.sum(u, axis=1) - data.b * fixed[: data.O]
    depot_cap = np.sum(v, axis=1) - data.p * fixed[data.O :]
    depot_balance = np.sum(u, axis=0) - np.sum(v, axis=1)
    demand = np.sum(v, axis=0) - data.q
    checks = {
        "plant_capacity": float(max(0.0, np.max(plant_cap))),
        "depot_capacity": float(max(0.0, np.max(depot_cap))),
        "depot_flow_balance": float(np.max(np.abs(depot_balance))),
        "customer_demand": float(np.max(np.abs(demand))),
        "u_nonnegative": float(max(0.0, -np.min(u))),
        "v_nonnegative": float(max(0.0, -np.min(v))),
    }
    checks["max"] = max(checks.values())
    return checks


def json_ready(value):
    if isinstance(value, dict):
        return {
            key: json_ready(item)
            for key, item in value.items()
            if key not in {"u", "v", "u_flow", "v_flow"}
        }
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (np.integer, np.floating)):
        return value.item()
    if isinstance(value, Path):
        return str(value)
    return value


def run(args: argparse.Namespace) -> dict:
    data = load_data(args.data, args.customer_limit)
    fixed = load_fixed_facilities(data, args.open_plants, args.open_depots)
    active_plants = np.flatnonzero(fixed[: data.O])
    active_depots = np.flatnonzero(fixed[data.O :])
    scale, places = infer_unified_scale([data.b, data.f, data.p, data.g, data.q, data.c, data.d])

    gurobi = solve_fixed_flow_active_matrix(
        fixed,
        data.O,
        data.I,
        data.J,
        data.b,
        data.f,
        data.p,
        data.g,
        data.q,
        data.c,
        data.d,
        threads=args.gurobi_threads,
        output_flag=int(args.gurobi_log),
        return_flows=True,
        model_name="TSCFLP_FixedFacilities_NetworkFlowCheck",
    )
    flow = solve_flow(data, fixed, scale)

    report = {
        "scope": {
            "model": "repository TSCFLP (plant -> depot -> customer)",
            "data": str(args.data.resolve()),
            "customers_used": data.J,
            "customer_prefix_view": args.customer_limit is not None,
            "fixed_structure_source": [str(args.open_plants.resolve()), str(args.open_depots.resolve())],
            "active_plants": len(active_plants),
            "active_depots": len(active_depots),
            "route_or_lateral_transfer_binaries_in_original": False,
            "inventory_receipt_turnover_dispatch_transfer_constraints_in_original": False,
        },
        "networkization_audit": {
            "continuous_constraint_families_found": [
                "plant_capacity",
                "depot_capacity",
                "depot_flow_balance",
                "customer_demand",
                "flow_nonnegativity",
            ],
            "continuous_constraint_families_omitted": [],
            "strictly_networkized": True,
        },
        "scaling": {
            "decimal_places": places,
            "quantity_scale": scale,
            "unit_cost_scale": scale,
            "fixed_cost_scale": scale,
            "transport_objective_scale": scale * scale,
            "lossless_for_loaded_decimal_data": True,
        },
        "gurobi_lp": json_ready(gurobi),
        "ortools_flow": json_ready(flow),
    }

    if gurobi.get("u_flow") is not None:
        gurobi_costs = cost_breakdown(data, fixed, gurobi["u_flow"], gurobi["v_flow"])
        report["gurobi_lp"]["costs"] = gurobi_costs
        report["gurobi_lp"]["constraint_violations"] = original_constraint_violations(
            data, fixed, gurobi["u_flow"], gurobi["v_flow"]
        )
    if flow.get("u") is not None:
        flow_violations = original_constraint_violations(data, fixed, flow["u"], flow["v"])
        report["ortools_flow"]["constraint_violations_in_original_lp"] = flow_violations

    gurobi_optimal = report["gurobi_lp"].get("status_name") == "OPTIMAL"
    flow_optimal = report["ortools_flow"].get("status") == "OPTIMAL"
    if gurobi_optimal and flow_optimal:
        objective_difference = abs(report["gurobi_lp"]["objective"] - report["ortools_flow"]["objective"])
        cost_differences = {
            name: abs(report["gurobi_lp"]["costs"][name] - report["ortools_flow"]["costs"][name])
            for name in report["gurobi_lp"]["costs"]
        }
        max_violation = report["ortools_flow"]["constraint_violations_in_original_lp"]["max"]
        report["comparison"] = {
            "statuses_match_optimal": True,
            "objective_difference": objective_difference,
            "cost_component_differences": cost_differences,
            "objective_tolerance": args.objective_tolerance,
            "constraint_tolerance": args.constraint_tolerance,
            "pass": objective_difference <= args.objective_tolerance
            and max_violation <= args.constraint_tolerance,
        }
    else:
        report["comparison"] = {
            "statuses_match_optimal": False,
            "pass": False,
            "reason": "At least one solver did not return OPTIMAL.",
        }
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--open-plants", type=Path, default=DEFAULT_PLANTS)
    parser.add_argument("--open-depots", type=Path, default=DEFAULT_DEPOTS)
    parser.add_argument(
        "--customer-limit",
        type=int,
        default=50,
        help="Use a prefix view for the correctness run; pass 0 for the full workbook.",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--gurobi-threads", type=int, default=1)
    parser.add_argument("--gurobi-log", action="store_true")
    parser.add_argument("--objective-tolerance", type=float, default=1e-5)
    parser.add_argument("--constraint-tolerance", type=float, default=1e-8)
    args = parser.parse_args()
    if args.customer_limit == 0:
        args.customer_limit = None
    return args


def main() -> None:
    args = parse_args()
    report = run(args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["comparison"]["pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
