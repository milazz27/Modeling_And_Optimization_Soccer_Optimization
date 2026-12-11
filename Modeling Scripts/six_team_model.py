"""
Solve the six-team 2025 single round robin with Gurobi
"""

import argparse
from contextlib import nullcontext
import json
import math
from numbers import Integral
from pathlib import Path

import pandas as pd

from model import DATA_DIR, RESULTS_FOLDER, matchup_metrics, route_legs, schedule_table, stadium_metrics
from schedule_model import add_schedule_constraints

TEAMS_CSV = DATA_DIR / "Model Test Sets" / "test_file2025_six_team.csv"
OUTPUT_DIR = RESULTS_FOLDER / "six_team"
RIVALRY_MATCHUP = (2, 14)  # Colo-Colo and Universidad de Chile
DERBY_RIVALRY = 5
ROUNDS = range(1, 6)
DEFAULT_FEATURED_ROUND = 3
DEFAULT_HOST_PREFERENCE_WEIGHT = 1.0


class NoFeasibleSchedule(RuntimeError):
    def __init__(self, solver_status):
        self.solver_status = solver_status
        super().__init__(f"Gurobi ended with {solver_status} and no feasible six-team schedule.")


def normalized_rank_points(ranks):
    worst_rank = ranks.max()
    rank_range = worst_rank - ranks.min()
    # Lower rank numbers are better. Equal ranks contribute zero when the roster is tied.
    return (worst_rank - ranks) / (rank_range or 1)


def team_appeal(teams):
    indexed = teams.set_index("team_id")
    form = indexed["win_ratio_recency"]
    return ((form / form.max() + normalized_rank_points(indexed["rank"])) / 2).to_dict()


def host_preference_scores(appeal, host_preference_weight):
    return {(i, j): host_preference_weight * (home_appeal - away_appeal)
            for i, home_appeal in appeal.items() for j, away_appeal in appeal.items() if i != j}


def six_team_matchup_metrics(teams):
    colo_colo, universidad = RIVALRY_MATCHUP
    derby = pd.DataFrame([{"team_id": colo_colo, "rival_team_id": universidad, "intensity": DERBY_RIVALRY}])
    scores, rivalry, distances = matchup_metrics(teams, derby, default_rivalry=1.0)
    rank_points = normalized_rank_points(teams.set_index("team_id")["rank"]).to_dict()
    attractiveness = {(i, j): score + (rank_points[i] + rank_points[j]) / 2 for (i, j), score in scores.items()}
    return attractiveness, rivalry, distances


def model(consecutive_away, *, featured_round=DEFAULT_FEATURED_ROUND,
          host_preference_weight=DEFAULT_HOST_PREFERENCE_WEIGHT, time_limit=300, output_dir=OUTPUT_DIR,
          solver_env=None):
    """Solve one weight combination and return the summary written alongside its CSVs."""
    consecutive_away = float(consecutive_away)
    if not math.isfinite(consecutive_away) or consecutive_away < 0:
        raise ValueError("Consecutive-game weight must be finite and nonnegative.")
    host_preference_weight = float(host_preference_weight)
    if not math.isfinite(host_preference_weight) or host_preference_weight < 0:
        raise ValueError("Host-preference weight must be finite and nonnegative.")
    if not math.isfinite(time_limit) or time_limit <= 0:
        raise ValueError("The time limit must be finite and positive.")
    if isinstance(featured_round, bool) or not isinstance(featured_round, Integral) or featured_round not in ROUNDS:
        raise ValueError("Featured round must be an integer from 1 through 5.")
    featured_round = int(featured_round)

    teams = pd.read_csv(TEAMS_CSV)
    names = teams.set_index("team_id")["team_name"].to_dict()
    if len(teams) != 6 or len(names) != 6 or not set(RIVALRY_MATCHUP).issubset(names):
        raise ValueError("The roster must have six distinct teams, including Colo-Colo and Universidad de Chile.")
    base_scores, rivalry, distances = six_team_matchup_metrics(teams)
    host_scores = host_preference_scores(team_appeal(teams), host_preference_weight)
    scores = {(i, j, k): score + host_scores[i, j] for (i, j), score in base_scores.items() for k in ROUNDS}
    if any(not math.isfinite(score) for score in scores.values()):
        raise ValueError("Attractiveness scores must be finite.")

    import gurobipy as gp
    from gurobipy import GRB

    environment = gp.Env(params={"OutputFlag": 0}) if solver_env is None else nullcontext(solver_env)
    with environment as env, gp.Model("SixTeamScheduling", env=env) as schedule:
        schedule.Params.TimeLimit = time_limit
        schedule.Params.MIPGap = 0.01
        x, home_pairs, away_pairs = add_schedule_constraints(schedule, teams, ROUNDS)
        colo_colo, universidad = RIVALRY_MATCHUP
        schedule.addConstr(x[colo_colo, universidad, featured_round] + x[universidad, colo_colo, featured_round] == 1,
                           name="fixed_derby_round")
        for team in names:
            home_games = x.sum(team, "*", "*")
            schedule.addConstr(home_games >= 2, name=f"min_home_games_{team}")
            schedule.addConstr(home_games <= 3, name=f"max_home_games_{team}")
        consecutive = home_pairs.sum() + away_pairs.sum()
        attractiveness = x.prod(scores)
        schedule.setObjective(attractiveness - consecutive_away * consecutive, GRB.MAXIMIZE)
        schedule.optimize()
        status = {
            GRB.OPTIMAL: "OPTIMAL",
            GRB.TIME_LIMIT: "TIME_LIMIT",
            GRB.INFEASIBLE: "INFEASIBLE",
            GRB.INF_OR_UNBD: "INF_OR_UNBD",
            GRB.SUBOPTIMAL: "SUBOPTIMAL",
            GRB.INTERRUPTED: "INTERRUPTED",
        }.get(schedule.Status, f"STATUS_{schedule.Status}")
        if not schedule.SolCount:
            raise NoFeasibleSchedule(status)
        fixtures = [key for key, var in x.items() if var.X > 0.5]
        consecutive_pairs = round(consecutive.getValue())
        attractiveness_total = attractiveness.getValue()
        objective = schedule.ObjVal

    fixture_table = schedule_table(fixtures, names, scores, rivalry, distances).rename(
        columns={"distance_km": "pair_distance_km"},
    )
    legs = route_legs(fixtures, ROUNDS, names, *stadium_metrics(teams))
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    prefix = (f"six_team_fixed_derby_round_{featured_round}_consecutive_{consecutive_away}"
              f"_host_preference_{host_preference_weight}")
    files = {
        "fixtures": f"{prefix}_fixtures.csv",
        "route_legs": f"{prefix}_route_legs.csv",
        "summary": f"{prefix}_summary.json",
    }
    summary = {
        "derby_rivalry": DERBY_RIVALRY,
        "consecutive_away": consecutive_away,
        "featured_round": featured_round,
        "host_preference_weight": host_preference_weight,
        "solver_status": status,
        "objective": objective,
        "objective_terms": {
            "attractiveness": attractiveness_total,
            "base_attractiveness": math.fsum(base_scores[i, j] for i, j, _ in fixtures),
            "host_preference_contribution": math.fsum(host_scores[i, j] for i, j, _ in fixtures),
            "consecutive_pairs": consecutive_pairs,
            "consecutive_penalty": consecutive_away * consecutive_pairs,
        },
        "fixture_count": len(fixtures),
        "round_count": len(ROUNDS),
        "total_route_distance_km": float(legs["distance_km"].sum()),
        "files": files,
    }
    fixture_table.to_csv(output_dir / files["fixtures"], index=False)
    legs.to_csv(output_dir / files["route_legs"], index=False)
    (output_dir / files["summary"]).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--consecutive-away", required=True, type=float)
    parser.add_argument("--featured-round", type=int, choices=ROUNDS, default=DEFAULT_FEATURED_ROUND,
                        help="Required matchday for Colo-Colo vs. Universidad de Chile")
    parser.add_argument("--host-preference-weight", type=float, default=DEFAULT_HOST_PREFERENCE_WEIGHT)
    parser.add_argument("--time-limit", default=300, type=float)
    parser.add_argument("--output-dir", default=OUTPUT_DIR, type=Path)
    args = parser.parse_args(argv)
    try:
        summary = model(args.consecutive_away,
                        featured_round=args.featured_round, host_preference_weight=args.host_preference_weight,
                        time_limit=args.time_limit, output_dir=args.output_dir)
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    print(f"{summary['solver_status']} | {summary['fixture_count']} fixtures | Objective {summary['objective']:.3f}")
    print((args.output_dir / summary["files"]["summary"]).resolve())


if __name__ == "__main__":
    main()
