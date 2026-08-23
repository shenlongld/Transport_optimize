"""Run the full 30/250/10000 TSCFLP benchmark with uniform measurements.

The script is an incremental test driver.  It does not modify the repository
model or benchmark data.  Each method runs in a fresh process, writes a stage
JSON, and has the same thread count and wall-time limit.  A 2001-variable
preflight prevents launching the 2.5-million-variable Gurobi methods under a
size-limited license; OR-Tools fixed-facility flow remains runnable.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
import traceback
from pathlib import Path

import gurobipy as gp
import numpy as np


HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
sys.path.insert(0, str(HERE))

from benders_exact import (  # noqa: E402
    MemorySampler,
    model_sizes,
    solve_benders,
    solve_full_milp,
)
from ortools_equivalence import (  # noqa: E402
    cost_breakdown,
    infer_unified_scale,
    json_ready,
    load_data,
    load_fixed_facilities,
    original_constraint_violations,
    solve_flow,
)


DEFAULT_DATA = (
    PROJECT_ROOT / "dataset" / "dataset-30-250-10000" / "class_1" / "data_1.xlsx"
)
DEFAULT_PLANTS = (
    PROJECT_ROOT
    / "baseline-5-BRKGA"
    / "results"
    / "dataset-30-250-10000"
    / "class_1"
    / "data_1"
    / "BRKGA_Open_Plants.csv"
)
DEFAULT_DEPOTS = DEFAULT_PLANTS.with_name("BRKGA_Open_Depots.csv")
DEFAULT_OUTPUT = HERE / "big_benchmark_test_result.json"
METHODS = ("fixed-flow", "full-milp", "benders-lp", "benders-flow")
EXACT_METHODS = frozenset({"full-milp", "benders-lp", "benders-flow"})


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(json_ready(value), ensure_ascii=False, indent=2), encoding="utf-8")


def license_preflight() -> dict:
    """Test the installed license without constructing the large business model."""
    env = model = None
    started = time.perf_counter()
    try:
        env = gp.Env(empty=True)
        env.setParam("OutputFlag", 0)
        env.start()
        model = gp.Model("LicensePreflight2001", env=env)
        model.Params.OutputFlag = 0
        model.addMVar(2001, lb=0.0, ub=0.0, name="probe")
        model.setObjective(0.0)
        model.optimize()
        return {
            "allows_large_models": True,
            "status": "PASS",
            "probe_variables": 2001,
            "gurobi_version": ".".join(map(str, gp.gurobi.version())),
            "seconds": time.perf_counter() - started,
        }
    except gp.GurobiError as exc:
        text = str(exc)
        limited = "Model too large for size-limited license" in text
        return {
            "allows_large_models": False,
            "status": "SIZE_LIMITED" if limited else "GUROBI_ERROR",
            "probe_variables": 2001,
            "gurobi_version": ".".join(map(str, gp.gurobi.version())),
            "error_code": int(exc.errno),
            "message": text,
            "seconds": time.perf_counter() - started,
        }
    finally:
        if model is not None:
            model.dispose()
        if env is not None:
            env.dispose()


def run_fixed_flow(args: argparse.Namespace, data, load_seconds: float) -> dict:
    with MemorySampler() as memory:
        method_start = time.perf_counter()
        preprocess_start = time.perf_counter()
        fixed = load_fixed_facilities(data, args.open_plants, args.open_depots)
        scale, places = infer_unified_scale(
            [data.b, data.f, data.p, data.g, data.q, data.c, data.d]
        )
        preprocess_seconds = time.perf_counter() - preprocess_start

        flow_call_start = time.perf_counter()
        answer = solve_flow(data, fixed, scale)
        flow_call_seconds = time.perf_counter() - flow_call_start
        if answer["status"] != "OPTIMAL":
            raise RuntimeError(f"OR-Tools fixed flow status: {answer['status']}")
        solution_recovery_seconds = max(
            0.0,
            flow_call_seconds
            - float(answer["build_time_seconds"])
            - float(answer["solve_time_seconds"]),
        )

        validation_start = time.perf_counter()
        violations = original_constraint_violations(data, fixed, answer["u"], answer["v"])
        costs = cost_breakdown(data, fixed, answer["u"], answer["v"])
        validation_seconds = time.perf_counter() - validation_start
        method_seconds = time.perf_counter() - method_start
    result = {
        "method": "Fixed BRKGA structure + OR-Tools Flow",
        "status": "OPTIMAL",
        "objective": float(answer["objective"]),
        "data_load_time_seconds": load_seconds,
        "total_time_seconds_excluding_data": method_seconds,
        "end_to_end_time_seconds": load_seconds + method_seconds,
        "preprocess_time_seconds": preprocess_seconds,
        "model_build_time_seconds": float(answer["build_time_seconds"]),
        "pure_solve_time_seconds": float(answer["solve_time_seconds"]),
        "solution_recovery_time_seconds": solution_recovery_seconds,
        "validation_time_seconds": validation_seconds,
        "nodes": int(answer["nodes"]),
        "arcs": int(answer["arcs"]),
        "open_plants": int(np.sum(fixed[: data.O])),
        "open_depots": int(np.sum(fixed[data.O :])),
        "costs": costs,
        "constraint_violations": violations,
        "fixed_point": {
            "decimal_places": places,
            "quantity_scale": scale,
            "unit_cost_scale": scale,
            "objective_scale": scale * scale,
            "lossless": True,
        },
    }
    result.update(memory.metrics())
    return result


def run_worker(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    try:
        load_start = time.perf_counter()
        data = load_data(args.data, None)
        load_seconds = time.perf_counter() - load_start
        print(
            f"[{args.worker}] loaded {data.O}/{data.I}/{data.J} in {load_seconds:.3f}s",
            flush=True,
        )
        if args.worker == "fixed-flow":
            result = run_fixed_flow(args, data, load_seconds)
        elif args.worker == "full-milp":
            result = solve_full_milp(data, args.threads).result
            result["data_load_time_seconds"] = load_seconds
            result["end_to_end_time_seconds"] = load_seconds + result["total_time_seconds"]
        elif args.worker in {"benders-lp", "benders-flow"}:
            mode = "lp" if args.worker == "benders-lp" else "flow"
            result = solve_benders(
                data,
                mode=mode,
                threads=args.threads,
                tolerance=args.tolerance,
                max_iterations=args.max_iterations,
            ).result
            result["data_load_time_seconds"] = load_seconds
            result["end_to_end_time_seconds"] = load_seconds + result["total_time_seconds"]
        else:
            raise ValueError(args.worker)
        result["scope"] = model_sizes(data)
        result["worker_wall_time_seconds"] = time.perf_counter() - started
        write_json(args.worker_output, result)
        print(
            f"[{args.worker}] {result['status']} objective={result.get('objective')} "
            f"wall={result['worker_wall_time_seconds']:.3f}s",
            flush=True,
        )
        return 0
    except Exception as exc:
        failure = {
            "method": args.worker,
            "status": "ERROR",
            "error_type": type(exc).__name__,
            "message": str(exc),
            "traceback": traceback.format_exc(),
            "worker_wall_time_seconds": time.perf_counter() - started,
        }
        write_json(args.worker_output, failure)
        print(f"[{args.worker}] ERROR: {exc}", flush=True)
        return 1


def stage_path(output: Path, method: str) -> Path:
    return output.with_name(f"{output.stem}.{method}{output.suffix}")


def summary_row(method: str, result: dict) -> dict:
    return {
        "method": method,
        "status": result.get("status"),
        "objective": result.get("objective"),
        "final_gap": result.get("final_gap"),
        "data_load_time_seconds": result.get("data_load_time_seconds"),
        "total_time_seconds_excluding_data": result.get(
            "total_time_seconds_excluding_data", result.get("total_time_seconds")
        ),
        "end_to_end_time_seconds": result.get("end_to_end_time_seconds"),
        "model_build_time_seconds": result.get("model_build_time_seconds"),
        "preprocess_time_seconds": result.get("preprocess_time_seconds"),
        "solution_recovery_time_seconds": result.get("solution_recovery_time_seconds"),
        "validation_time_seconds": result.get("validation_time_seconds"),
        "master_solve_time_seconds": result.get("master_solve_time_seconds"),
        "subproblem_build_time_seconds": result.get("subproblem_build_time_seconds"),
        "subproblem_solve_time_seconds": result.get("subproblem_solve_time_seconds"),
        "cut_dual_solve_time_seconds": result.get("cut_dual_solve_time_seconds"),
        "pure_solve_time_seconds": result.get("pure_solve_time_seconds"),
        "cuts": result.get("cuts"),
        "benders_iterations": result.get("benders_iterations"),
        "peak_rss_mb": result.get("peak_rss_mb"),
        "peak_rss_delta_mb": result.get("peak_rss_delta_mb"),
        "max_constraint_violation": result.get("constraint_violations", {}).get("max"),
        "message": result.get("message"),
    }


def run_parent(args: argparse.Namespace) -> int:
    args.output.parent.mkdir(parents=True, exist_ok=True)
    preflight = license_preflight()
    report = {
        "environment": {
            "python": sys.version,
            "platform": platform.platform(),
            "conda_environment": "transport",
            "threads": args.threads,
            "method_timeout_seconds": args.method_timeout,
            "timing": "perf_counter wall time; data loading reported separately",
        },
        "inputs": {
            "data": str(args.data.resolve()),
            "open_plants": str(args.open_plants.resolve()),
            "open_depots": str(args.open_depots.resolve()),
        },
        "license_preflight": preflight,
        "requested_methods": args.methods,
        "methods": {},
    }
    print(json.dumps(preflight, ensure_ascii=False), flush=True)
    write_json(args.output, report)

    for method in METHODS:
        if method not in args.methods:
            continue
        if method in EXACT_METHODS and not preflight["allows_large_models"]:
            report["methods"][method] = {
                "method": method,
                "status": "SKIPPED_LICENSE",
                "message": preflight.get("message"),
            }
            write_json(args.output, report)
            print(f"[{method}] skipped: installed Gurobi license is size-limited", flush=True)
            continue

        method_output = stage_path(args.output, method)
        command = [
            sys.executable,
            str(Path(__file__).resolve()),
            "--worker",
            method,
            "--worker-output",
            str(method_output),
            "--data",
            str(args.data),
            "--open-plants",
            str(args.open_plants),
            "--open-depots",
            str(args.open_depots),
            "--threads",
            str(args.threads),
            "--tolerance",
            str(args.tolerance),
            "--max-iterations",
            str(args.max_iterations),
        ]
        print(f"[{method}] starting", flush=True)
        try:
            completed = subprocess.run(command, timeout=args.method_timeout, check=False)
            if method_output.exists():
                result = json.loads(method_output.read_text(encoding="utf-8"))
            else:
                result = {
                    "method": method,
                    "status": "PROCESS_ERROR",
                    "message": f"worker exit code {completed.returncode} without stage JSON",
                }
        except subprocess.TimeoutExpired:
            result = {
                "method": method,
                "status": "TIMEOUT",
                "message": f"exceeded {args.method_timeout} seconds",
            }
        report["methods"][method] = result
        write_json(args.output, report)

    rows = [summary_row(method, report["methods"][method]) for method in report["methods"]]
    report["summary"] = rows
    write_json(args.output, report)
    print(json.dumps(rows, ensure_ascii=False, indent=2), flush=True)
    return 0 if all(row["status"] in {"OPTIMAL", "SKIPPED_LICENSE"} for row in rows) else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--open-plants", type=Path, default=DEFAULT_PLANTS)
    parser.add_argument("--open-depots", type=Path, default=DEFAULT_DEPOTS)
    parser.add_argument("--methods", nargs="+", choices=METHODS, default=list(METHODS))
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--tolerance", type=float, default=1e-5)
    parser.add_argument("--max-iterations", type=int, default=500)
    parser.add_argument("--method-timeout", type=float, default=7200.0)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--worker", choices=METHODS, help=argparse.SUPPRESS)
    parser.add_argument("--worker-output", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker and args.worker_output is None:
        parser.error("--worker-output is required with --worker")
    return args


def main() -> int:
    args = parse_args()
    return run_worker(args) if args.worker else run_parent(args)


if __name__ == "__main__":
    raise SystemExit(main())
