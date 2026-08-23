import argparse
import os

import numpy as np
import pandas as pd


def normalized_lognormal_weights(size, sigma, rng):
    weights = rng.lognormal(mean=0.0, sigma=sigma, size=size)
    return weights / np.sum(weights)


def euclidean_cost_matrix(src_xy, dst_xy, scale, base, noise_ratio, rng):
    diff = src_xy[:, None, :] - dst_xy[None, :, :]
    dist = np.sqrt(np.sum(diff * diff, axis=2))
    noise = rng.uniform(1.0 - noise_ratio, 1.0 + noise_ratio, size=dist.shape)
    return base + scale * dist * noise


def generate_tscflp_dataset(
    num_plants=30,
    num_depots=250,
    num_customers=10000,
    num_instances=1,
    base_dir=None,
    target_plant_utilization=0.90,
    target_depot_utilization=0.78,
    seed=42,
):
    if not (0.0 < target_plant_utilization < 1.0):
        raise ValueError("target_plant_utilization must be in (0, 1).")
    if not (0.0 < target_depot_utilization < 1.0):
        raise ValueError("target_depot_utilization must be in (0, 1).")

    I = int(num_plants)
    J = int(num_depots)
    K = int(num_customers)
    rng = np.random.default_rng(seed)

    if base_dir is None:
        base_dir = f"dataset-{I}-{J}-{K}"
    os.makedirs(base_dir, exist_ok=True)

    class_dir = os.path.join(base_dir, "class_1")
    os.makedirs(class_dir, exist_ok=True)

    for inst in range(1, num_instances + 1):
        file_path = os.path.join(class_dir, f"data_{inst}.xlsx")
        print(f"Generating {file_path} ...")

        # Demand is moderately heterogeneous but bounded, so no single customer dominates the network.
        q = rng.gamma(shape=5.0, scale=2.0, size=K) + rng.uniform(0.5, 2.0, size=K)
        q = np.clip(q, 4.0, 24.0)
        total_q = float(np.sum(q))

        # Plant capacity is deliberately tight: total capacity ~= demand / 0.90.
        # This makes selected plants highly utilized and discourages excessive spare capacity.
        total_plant_capacity = total_q / target_plant_utilization
        plant_weights = normalized_lognormal_weights(I, sigma=0.10, rng=rng)
        b = total_plant_capacity * plant_weights

        # Depot capacity is a little looser than plant capacity, so the first stage remains the bottleneck.
        total_depot_capacity = total_q / target_depot_utilization
        depot_weights = normalized_lognormal_weights(J, sigma=0.25, rng=rng)
        p = total_depot_capacity * depot_weights

        # Coordinates create spatially coherent costs instead of unstructured uniform noise.
        plant_xy = rng.uniform(0.0, 100.0, size=(I, 2))
        depot_xy = rng.uniform(0.0, 100.0, size=(J, 2))
        customer_xy = rng.uniform(0.0, 100.0, size=(K, 2))

        c_matrix = euclidean_cost_matrix(
            plant_xy, depot_xy, scale=0.55, base=8.0, noise_ratio=0.08, rng=rng
        )
        d_matrix = euclidean_cost_matrix(
            depot_xy, customer_xy, scale=0.85, base=12.0, noise_ratio=0.10, rng=rng
        )

        # Fixed costs are tied to capacity with mild noise. The first-stage fixed cost is not too high,
        # so the tight capacity design drives high plant utilization rather than closing many plants.
        f = 9000.0 + 2.4 * b + rng.normal(0.0, 900.0, I)
        g = 2500.0 + 1.6 * p + rng.normal(0.0, 350.0, J)
        f = np.maximum(f, 3000.0)
        g = np.maximum(g, 800.0)

        plant_ids = [f"I{i + 1}" for i in range(I)]
        depot_ids = [f"J{j + 1}" for j in range(J)]
        customer_ids = [f"K{k + 1}" for k in range(K)]

        df_plants = pd.DataFrame(
            {
                "Plant_ID": plant_ids,
                "Capacity_b": np.round(b, 2),
                "FixedCost_f": np.round(f, 2),
            }
        )
        df_depots = pd.DataFrame(
            {
                "Depot_ID": depot_ids,
                "Capacity_p": np.round(p, 2),
                "FixedCost_g": np.round(g, 2),
            }
        )
        df_cust = pd.DataFrame(
            {
                "Customer_ID": customer_ids,
                "Demand_q": np.round(q, 2),
            }
        )
        df_c = pd.DataFrame(
            np.round(c_matrix, 2),
            index=plant_ids,
            columns=depot_ids,
        )
        df_d = pd.DataFrame(
            np.round(d_matrix, 2),
            index=depot_ids,
            columns=customer_ids,
        )

        with pd.ExcelWriter(file_path, engine="openpyxl") as writer:
            df_plants.to_excel(writer, sheet_name="I", startrow=1, index=False)
            df_depots.to_excel(writer, sheet_name="J", startrow=1, index=False)
            df_cust.to_excel(writer, sheet_name="K", startrow=1, index=False)
            df_c.to_excel(writer, sheet_name="C", startrow=1, index=True)
            df_d.to_excel(writer, sheet_name="D", startrow=1, index=True)

        print(
            "Generated summary: "
            f"demand={total_q:,.2f}, "
            f"plant_capacity={np.sum(b):,.2f}, "
            f"plant_util_target={total_q / np.sum(b):.2%}, "
            f"depot_capacity={np.sum(p):,.2f}, "
            f"depot_util_target={total_q / np.sum(p):.2%}"
        )

    print(f"Dataset saved in: {base_dir}")


def parse_args():
    parser = argparse.ArgumentParser(
        description="Generate TSCFLP data with tight plant capacity for high plant utilization."
    )
    parser.add_argument("--plants", type=int, default=30)
    parser.add_argument("--depots", type=int, default=250)
    parser.add_argument("--customers", type=int, default=10000)
    parser.add_argument("--instances", type=int, default=1)
    parser.add_argument("--base-dir", default=None)
    parser.add_argument("--plant-util", type=float, default=0.90)
    parser.add_argument("--depot-util", type=float, default=0.78)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    generate_tscflp_dataset(
        num_plants=args.plants,
        num_depots=args.depots,
        num_customers=args.customers,
        num_instances=args.instances,
        base_dir=args.base_dir,
        target_plant_utilization=args.plant_util,
        target_depot_utilization=args.depot_util,
        seed=args.seed,
    )