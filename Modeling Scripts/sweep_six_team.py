"""Precompute six-team schedules for each combination of prototype inputs."""

import argparse
from collections import Counter
import csv
from itertools import product
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from six_team_model import DATA_DIR, ROUNDS, NoFeasibleSchedule, model


CONSECUTIVE_WEIGHTS = range(2, 6)
HOST_PREFERENCE_WEIGHTS = tuple(half_steps / 2 for half_steps in range(2, 8))
OUTPUT_DIR = DATA_DIR / "Generated Schedules" / "six_team"
RESULT_COLUMNS = (
    "consecutive_away", "featured_round", "host_preference_weight", "feasibility",
    "solver_status", "objective", "consecutive_pairs", "schedule_file",
)


def schedule_filename(consecutive, featured_round, host_preference):
    return (f"schedule_derby_round_{featured_round}_consecutive_{consecutive}"
            f"_host_preference_{host_preference:.1f}.csv")


def run_sweep(combinations, *, time_limit, output_dir, index_name):
    import gurobipy as gp

    output_dir.mkdir(parents=True, exist_ok=True)
    results = []
    with gp.Env(params={"OutputFlag": 0}) as env, TemporaryDirectory(dir=output_dir) as scratch:
        scratch_dir = Path(scratch)
        for consecutive, featured_round, host_preference in combinations:
            result = {
                "consecutive_away": consecutive,
                "featured_round": featured_round,
                "host_preference_weight": host_preference,
            }
            try:
                summary = model(consecutive, featured_round=featured_round, host_preference_weight=host_preference,
                                time_limit=time_limit, output_dir=scratch_dir, solver_env=env)
            except NoFeasibleSchedule as error:
                status = error.solver_status
                feasibility = "INFEASIBLE" if status == "INFEASIBLE" else "UNKNOWN"
                result.update(feasibility=feasibility, solver_status=status)
                print(f"{feasibility} ({status}) | consecutive {consecutive} | featured round {featured_round} "
                      f"| host preference {host_preference}")
            else:
                filename = schedule_filename(consecutive, featured_round, host_preference)
                (scratch_dir / summary["files"]["fixtures"]).replace(output_dir / filename)
                result.update(feasibility="FEASIBLE", solver_status=summary["solver_status"],
                              objective=summary["objective"],
                              consecutive_pairs=summary["objective_terms"]["consecutive_pairs"],
                              schedule_file=filename)
            results.append(result)

    index_path = output_dir / index_name
    with index_path.open("w", newline="", encoding="utf-8") as index:
        writer = csv.DictWriter(index, fieldnames=RESULT_COLUMNS)
        writer.writeheader()
        writer.writerows(results)
    counts = Counter(row["feasibility"] for row in results)
    print(f"{len(results)} combinations | {counts['FEASIBLE']} feasible | "
          f"{counts['INFEASIBLE']} infeasible | {counts['UNKNOWN']} unknown")
    print(index_path.resolve())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--consecutive-away", type=int, choices=CONSECUTIVE_WEIGHTS,
                        help="Run one consecutive-game weight (default: run all)")
    parser.add_argument("--featured-round", type=int, choices=ROUNDS,
                        help="Run one required derby round (default: run all)")
    parser.add_argument("--host-preference-weight", type=float, choices=HOST_PREFERENCE_WEIGHTS,
                        help="Run one host-preference weight (default: run all)")
    parser.add_argument("--time-limit", type=float, default=300, help="Solve time limit per combination in seconds")
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args(argv)
    if not math.isfinite(args.time_limit) or args.time_limit <= 0:
        parser.error("The time limit must be finite and positive.")

    consecutive = args.consecutive_away
    featured_round = args.featured_round
    host_preference = args.host_preference_weight
    combinations = product(
        (consecutive,) if consecutive is not None else CONSECUTIVE_WEIGHTS,
        (featured_round,) if featured_round is not None else ROUNDS,
        (host_preference,) if host_preference is not None else HOST_PREFERENCE_WEIGHTS,
    )
    index_name = "weight_results.csv"
    if any(value is not None for value in (consecutive, featured_round, host_preference)):
        index_name = (f"weight_results_derby_round_{featured_round or 'all'}_consecutive_{consecutive or 'all'}"
                      f"_host_preference_{host_preference or 'all'}.csv")
    run_sweep(combinations, time_limit=args.time_limit, output_dir=args.output_dir, index_name=index_name)


if __name__ == "__main__":
    main()
