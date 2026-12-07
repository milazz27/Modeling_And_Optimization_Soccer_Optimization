"""Precompute five-team schedules for Colo-Colo vs. Universidad de Chile rivalry weights."""

import argparse
from decimal import Decimal, InvalidOperation
from itertools import product
from pathlib import Path

import pandas as pd

from schedule_model import add_schedule_constraints

DATA_DIR = Path(__file__).resolve().parents[1] / "Data"
TEAM_IDS = (0, 1, 2, 3, 14)
ADJUSTABLE_MATCHUP = (2, 14)  # Colo-Colo vs. Universidad de Chile
RIVALRY_VALUES = tuple(half_steps / 2 for half_steps in range(3, 11))
DEFAULT_RIVALRY = RIVALRY_VALUES[0]
CONSECUTIVE_WEIGHTS = range(2, 6)
OUTPUT_DIR = DATA_DIR / "Generated Schedules"


def solve_combinations(teams):
    """Solve each rivalry and consecutive-penalty combination in Gurobi."""
    import gurobipy as gp
    from gurobipy import GRB

    rounds = list(range(1, 6))
    names = teams.set_index("team_id")["team_name"].to_dict()
    derby = set(ADJUSTABLE_MATCHUP)
    solved = []
    with gp.Model("FiveTeamScheduling") as m:
        m.Params.OutputFlag = 0
        m.Params.MIPGap = 0
        m.Params.MIPGapAbs = 0
        x, consecutive_home, consecutive_away = add_schedule_constraints(m, teams, rounds, top_k=2)
        consecutive = consecutive_home.sum() + consecutive_away.sum()
        for schedule_id, (rivalry, penalty) in enumerate(product(RIVALRY_VALUES, CONSECUTIVE_WEIGHTS), 1):
            scores = {key: rivalry if {key[0], key[1]} == derby else 1.0 for key in x}
            m.setObjective(x.prod(scores) - penalty * consecutive, GRB.MAXIMIZE)
            m.optimize()
            if m.Status != GRB.OPTIMAL:
                raise ValueError(
                    f"Gurobi could not prove optimality for rivalry {rivalry:.1f}, "
                    f"consecutive weight {penalty} (status {m.Status})."
                )

            fixtures = [key for key, var in x.items() if var.X > 0.5]
            byes = {
                k: next(iter(set(names) - {team for i, j, day in fixtures if day == k for team in (i, j)}))
                for k in rounds
            }
            schedule = pd.DataFrame([
                {"schedule_id": schedule_id, "round": k, "home_team_id": i, "home": names[i],
                 "away_team_id": j, "away": names[j], "bye_team_id": byes[k], "bye": names[byes[k]],
                 "attractiveness": scores[i, j, k], "consecutive_weight": penalty}
                for i, j, k in fixtures
            ]).sort_values(["round", "home"])
            filename = f"schedule_rivalry_{rivalry:.1f}_consecutive_{penalty}.csv"
            result = {
                "rivalry": rivalry,
                "consecutive_weight": penalty,
                "attractiveness": sum(scores[key] for key in fixtures),
                "consecutive_pairs": round(consecutive.getValue()),
                "objective": m.ObjVal,
                "schedule_id": schedule_id,
                "schedule_file": filename,
                "solver_status": "OPTIMAL",
            }
            solved.append((result, schedule))
    return solved


def precompute(output_dir):
    season = pd.read_csv(DATA_DIR / "Model Test Sets" / "test_file2025.csv")
    teams = season.loc[season["team_id"].isin(TEAM_IDS)]
    if len(teams) != len(TEAM_IDS) or set(teams["team_id"]) != set(TEAM_IDS):
        raise ValueError("The season data must include all five prototype teams exactly once.")
    solved = solve_combinations(teams)
    names = teams.set_index("team_id")["team_name"].to_dict()
    a, b = ADJUSTABLE_MATCHUP
    template = pd.DataFrame([
        {"team_a_id": a, "team_a": names[a], "team_b_id": b, "team_b": names[b], "rivalry": DEFAULT_RIVALRY}
    ])

    output_dir.mkdir(parents=True, exist_ok=True)
    template.to_csv(output_dir / "rivalry_input_template.csv", index=False)
    for result, schedule in solved:
        schedule.to_csv(output_dir / result["schedule_file"], index=False)
    pd.DataFrame([result for result, _ in solved]).to_csv(output_dir / "weight_results.csv", index=False)
    print(f"Gurobi solved all {len(solved)} weight combinations to optimality.")
    print(output_dir.resolve())


def lookup(output_dir, rivalry_csv, penalty):
    rivalry = DEFAULT_RIVALRY
    if rivalry_csv is not None:
        inputs = pd.read_csv(rivalry_csv, dtype=str)
        if len(inputs) != 1 or not {"team_a_id", "team_b_id", "rivalry"}.issubset(inputs.columns):
            raise ValueError("The rivalry CSV needs one row with team_a_id, team_b_id, and rivalry.")
        row = inputs.iloc[0]
        matchup = {int(row["team_a_id"]), int(row["team_b_id"])}
        if matchup != set(ADJUSTABLE_MATCHUP):
            raise ValueError("The adjustable matchup is Colo-Colo vs. Universidad de Chile.")
        range_error = "Rivalry must be between 1.5 and 5 in increments of 0.5."
        try:
            rating = Decimal(row["rivalry"])
        except (InvalidOperation, TypeError) as error:
            raise ValueError(range_error) from error
        if not rating.is_finite() or rating not in RIVALRY_VALUES:
            raise ValueError(range_error)
        rivalry = float(rating)

    results = pd.read_csv(output_dir / "weight_results.csv")
    matches = results.loc[results["consecutive_weight"].eq(penalty) & results["rivalry"].eq(rivalry)]
    if len(matches) != 1:
        raise ValueError("Expected one row for this combination. Run precompute to regenerate the results.")
    row = matches.iloc[0]
    schedule_file = output_dir / row["schedule_file"]
    if not schedule_file.is_file():
        raise ValueError(f"Missing schedule {schedule_file.name}. Run precompute to regenerate it.")
    print(row.to_string())
    print(schedule_file.resolve())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=("precompute", "lookup"), default="precompute")
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--rivalries", type=Path, help="Rivalry input CSV for a lookup")
    parser.add_argument("--consecutive-weight", type=int, choices=CONSECUTIVE_WEIGHTS, default=3)
    args = parser.parse_args(argv)
    try:
        if args.command == "precompute":
            precompute(args.output_dir)
            if args.rivalries is not None:
                lookup(args.output_dir, args.rivalries, args.consecutive_weight)
        else:
            lookup(args.output_dir, args.rivalries, args.consecutive_weight)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
