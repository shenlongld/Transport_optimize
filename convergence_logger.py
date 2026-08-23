import os
import re

import pandas as pd


INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")


MODEL_NAME_BY_BASELINE = {
    1: "CPLEX",
    2: "Gurobi",
    3: "GA",
    4: "HEAFA",
    5: "BRKGA",
    6: "CS-Gurobi",
    7: "CS-ALNS-LB",
    8: "MFSS",
}


def get_model_name(baseline_id, model_name=None):
    if model_name:
        return str(model_name)
    try:
        return MODEL_NAME_BY_BASELINE[int(baseline_id)]
    except (TypeError, ValueError, KeyError):
        return f"model{baseline_id}"


def parse_convergence_target(data_path):
    parts = [part for part in str(data_path).replace("\\", "/").split("/") if part and part != "."]
    if not parts:
        return "dataset", "class_1", "data_1"

    instance_name = os.path.splitext(parts[-1])[0] or "data_1"
    class_index = next(
        (idx for idx, part in enumerate(parts) if part.lower().startswith("class_")),
        None,
    )
    if class_index is None:
        class_name = "class_1"
        dataset_name = parts[-3] if len(parts) >= 3 else "dataset"
    else:
        class_name = parts[class_index]
        dataset_name = parts[class_index - 1] if class_index > 0 else "dataset"

    return dataset_name, class_name, instance_name


def safe_sheet_name(name):
    sheet_name = INVALID_SHEET_CHARS.sub("_", str(name)).strip()
    return (sheet_name or "class_1")[:31]


def write_convergence_records(
    baseline_id,
    data_path,
    records,
    convergence_dir="收敛过程",
    model_name=None,
):
    clean_records = [
        (float(cost), float(elapsed))
        for cost, elapsed in records
        if cost is not None and elapsed is not None
    ]
    if not clean_records:
        return None

    dataset_name, class_name, instance_name = parse_convergence_target(data_path)
    model_name = get_model_name(baseline_id, model_name)
    os.makedirs(convergence_dir, exist_ok=True)
    output_path = os.path.join(
        convergence_dir,
        f"baseline-{baseline_id}-{model_name}-{dataset_name}.xlsx",
    )
    sheet_name = safe_sheet_name(class_name)
    cost_col = f"{instance_name}_cost"
    time_col = f"{instance_name}_time"
    new_df = pd.DataFrame(clean_records, columns=[cost_col, time_col])

    if os.path.exists(output_path):
        sheets = pd.read_excel(output_path, sheet_name=None, engine="openpyxl")
    else:
        sheets = {}

    old_df = sheets.get(sheet_name, pd.DataFrame())
    existing_cols = list(old_df.columns)
    replace_cols = {cost_col, time_col}
    existing_positions = [
        idx for idx, col in enumerate(existing_cols) if col in replace_cols
    ]
    insert_at = min(existing_positions) if existing_positions else len(existing_cols)
    kept_cols = [col for col in existing_cols if col not in replace_cols]
    left_cols = kept_cols[:insert_at]
    right_cols = kept_cols[insert_at:]
    updated_df = pd.concat(
        [
            old_df.loc[:, left_cols].reset_index(drop=True),
            new_df.reset_index(drop=True),
            old_df.loc[:, right_cols].reset_index(drop=True),
        ],
        axis=1,
    )
    sheets[sheet_name] = updated_df

    with pd.ExcelWriter(output_path, engine="openpyxl", mode="w") as writer:
        for name, df in sheets.items():
            df.to_excel(writer, sheet_name=safe_sheet_name(name), index=False)

    print(f"Convergence records written to: {output_path} [{sheet_name}]")
    return output_path


def records_from_rows(rows, cost_key, time_key):
    return [
        (row.get(cost_key), row.get(time_key))
        for row in rows
        if row.get(cost_key) is not None and row.get(time_key) is not None
    ]
