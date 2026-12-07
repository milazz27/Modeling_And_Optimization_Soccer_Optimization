"""
Soccer League Scheduling — Maximization Model

Objective
    max  sum_{i!=j,k} a[i,j,k] * x[i,j,k]
       - P    * sum_{i,k} (consec_home[i,k] + consec_away[i,k])

"""

import argparse
import csv
import math
from itertools import pairwise
from pathlib import Path

import pandas as pd

from schedule_model import add_schedule_constraints

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "Data"
RESULTS_FOLDER = PROJECT_ROOT / "Data" / "Results"
TOP_K = 3


def haversine(la1, lo1, la2, lo2):
    R = 6371.0
    p1, p2 = math.radians(la1), math.radians(la2)
    dp = math.radians(la2 - la1)
    dl = math.radians(lo2 - lo1)
    a2 = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2 * R * math.asin(math.sqrt(a2))


def matchup_metrics(teams_df, riv_df, *, default_rivalry=0.0, rivalry_weights=None):
    teams = teams_df.set_index("team_id")
    coordinates = dict(zip(teams.index, zip(teams["latitude"], teams["longitude"])))
    dist = {
        (i, j): haversine(*coordinates[i], *coordinates[j])
        for i in teams.index for j in teams.index if i != j
    }
    rivalry = dict.fromkeys(dist, default_rivalry)
    for row in riv_df.itertuples(index=False):
        rivalry[row.team_id, row.rival_team_id] = float(row.intensity)
        rivalry[row.rival_team_id, row.team_id] = float(row.intensity)

    form = teams["win_ratio_recency"].to_dict()
    max_form = max(form.values())
    rivalry_weights = rivalry_weights or {}
    attractiveness = {
        (i, j): (form[i] + form[j]) / (2 * max_form)
        + 2.0 * (rivalry[i, j] * rivalry_weights.get((i, j), 1.0) / 10.0)
        for i, j in dist
    }
    return attractiveness, rivalry, dist


class MatchupWeightsError(ValueError):
    """Invalid matchup weights file."""


def fixture_attractiveness(base_scores, rounds, weights_csv=None):
    """Apply round overrides, then matchup weights, then the default multiplier of 1."""
    weights = {}
    if weights_csv is not None:
        try:
            with Path(weights_csv).open(encoding="utf-8-sig", newline="") as source:
                reader = csv.DictReader(source, strict=True)
                required = {"home_team_id", "away_team_id", "weight"}
                columns = reader.fieldnames or []
                missing = required.difference(columns)
                if missing:
                    raise MatchupWeightsError(f"{weights_csv}: missing columns {', '.join(sorted(missing))}.")
                if len(columns) != len(set(columns)):
                    raise MatchupWeightsError(f"{weights_csv}: column names must be unique.")

                for row in reader:
                    entry = f"{weights_csv}:{reader.line_num}"
                    if None in row:
                        raise MatchupWeightsError(f"{entry}: more values than columns.")
                    try:
                        i = int(row["home_team_id"])
                        j = int(row["away_team_id"])
                        round_value = (row.get("round") or "").strip()
                        k = int(round_value) if round_value else None
                        weight = float(row["weight"])
                    except (TypeError, ValueError) as error:
                        raise MatchupWeightsError(
                            f"{entry}: expected integer team IDs, a number for weight, and an optional integer round."
                        ) from error

                    if (i, j) not in base_scores:
                        raise MatchupWeightsError(f"{entry}: use two different team IDs from the season data.")
                    if k is not None and k not in rounds:
                        raise MatchupWeightsError(f"{entry}: round {k} is outside the season.")
                    if not math.isfinite(weight) or weight < 0 or not math.isfinite(base_scores[i, j] * weight):
                        raise MatchupWeightsError(f"{entry}: expected a finite, nonnegative multiplier and score.")
                    if (i, j, k) in weights:
                        raise MatchupWeightsError(f"{entry}: duplicate weight for this matchup and round.")
                    weights[i, j, k] = weight
        except (OSError, UnicodeError, csv.Error) as error:
            raise MatchupWeightsError(f"Could not read matchup weights from {weights_csv}: {error}") from error

    return {
        (i, j, k): score * weights.get((i, j, k), weights.get((i, j, None), 1.0))
        for (i, j), score in base_scores.items() for k in rounds
    }


def stadium_metrics(teams_df):
    """Map teams sharing a stadium name to one physical venue."""
    home_venues = {}
    venue_ids = {}
    venue_names = {}
    coordinates = {}
    for team in teams_df.itertuples(index=False):
        if not isinstance(team.stadium, str) or not team.stadium.strip():
            raise ValueError(f"Missing stadium for {team.team_name}.")
        if not (math.isfinite(team.latitude) and math.isfinite(team.longitude)):
            raise ValueError(f"Missing stadium coordinates for {team.team_name}.")

        stadium = " ".join(team.stadium.split())
        venue = venue_ids.setdefault(stadium.casefold(), len(venue_ids))
        home_venues[team.team_id] = venue
        venue_names.setdefault(venue, stadium)
        coordinates.setdefault(venue, (team.latitude, team.longitude))

    distances = {
        (u, v): haversine(*origin, *destination)
        for u, origin in coordinates.items() for v, destination in coordinates.items()
    }
    return home_venues, venue_names, distances


def route_legs(fixtures, rounds, names, home_venues, venue_names, distances):
    """Attribute each leg to its arrival round, with the return leg in the final round."""
    match_venues = {}
    for home, away, k in fixtures:
        match_venues[home, k] = home_venues[home]
        match_venues[away, k] = home_venues[home]

    rows = []
    for team, name in names.items():
        home = home_venues[team]
        path = [home, *(match_venues[team, k] for k in rounds), home]
        for (from_round, to_round), (u, v) in zip(
            pairwise([None, *rounds, None]), pairwise(path), strict=True,
        ):
            if from_round is None:
                leg = "home_to_first"
            elif to_round is None:
                leg = "last_to_home"
            else:
                leg = "between_rounds"
            rows.append({
                "team": name,
                "leg": leg,
                "from_round": from_round,
                "to_round": to_round,
                "attributed_round": to_round if to_round is not None else rounds[-1],
                "from_venue": venue_names[u],
                "to_venue": venue_names[v],
                "distance_km": distances[u, v],
            })
    return pd.DataFrame(rows).astype({"from_round": "Int64", "to_round": "Int64"})


def schedule_table(fixtures, names, attractiveness, rivalry, dist):
    rows = [
        {
            "round": k,
            "home": names[i],
            "away": names[j],
            "attractiveness": round(attractiveness[i, j, k], 3),
            "rivalry": rivalry[i, j],
            "distance_km": round(dist[i, j], 1),
        }
        for i, j, k in fixtures
    ]
    return pd.DataFrame(rows).sort_values(["round", "home"])


def report_infeasibility(m, team_count, round_count):
    import gurobipy as gp

    print("\nSchedule is infeasible.")

    # Each match uses two team slots and covers one pair of teams.
    matches_in_rounds = team_count * round_count // 2
    required_matches = team_count * (team_count - 1) // 2
    if matches_in_rounds != required_matches:
        print(
            f"  one_match requires {matches_in_rounds} matches across {round_count} rounds, "
            f"but pair requires {required_matches} matches (one per pair of teams)."
        )

    print("Computing a Gurobi infeasibility report (IIS)...", flush=True)
    try:
        m.computeIIS()
    except gp.GurobiError as error:
        print(f"Gurobi could not compute an IIS ({error}).")
        return

    if m.IISMinimal:
        print("\nConflicting constraints and variable bounds in one IIS")
    else:
        print("\nConflicting constraints and variable bounds found before IIS computation stopped")

    for constraint in m.getConstrs():
        if constraint.IISConstr:
            print(f"  {constraint.ConstrName}")

    for var in m.getVars():
        if var.IISLB:
            print(f"  {var.VarName} >= {var.LB:g} (lower bound)")
        if var.IISUB:
            print(f"  {var.VarName} <= {var.UB:g} (upper bound)")

    report_path = Path("schedule_infeasibility.ilp").resolve()
    m.write(str(report_path))
    print(f"Infeasibility report saved to {report_path}")


def pretty_print(schedule, sequences, *, status, objective, objective_terms):
    """Print the objective, fixtures by round, and consecutive games by team."""
    from gurobipy import GRB

    status_label = {
        GRB.OPTIMAL: "Optimal",
        GRB.TIME_LIMIT: "Time limit reached (feasible schedule)",
        GRB.SUBOPTIMAL: "Suboptimal (feasible schedule)",
    }.get(status, str(status))

    print("\nSchedule result")
    print(f"  Status      {status_label}")
    print(f"  Objective   {objective:,.2f}")
    print(f"  Fixtures    {len(schedule):,} matches in {schedule['round'].nunique()} rounds")

    print("\nObjective breakdown")
    for label, contribution, detail in objective_terms:
        print(f"  {label:<20} {contribution:+z12,.2f}  {detail}".rstrip())

    fixture_labels = {
        "home": "Home",
        "away": "Away",
        "attractiveness": "Attractiveness",
        "rivalry": "Rivalry",
        "distance_km": "Pair distance (km)",
    }
    for round_number, matches in schedule.groupby("round"):
        print(f"\nRound {round_number}")
        table = matches[list(fixture_labels)].rename(columns=fixture_labels)
        print(table.to_string(index=False, formatters={
            "Attractiveness": "{:.3f}".format,
            "Rivalry": "{:g}".format,
            "Pair distance (km)": "{:,.1f}".format,
        }))

    print("\nConsecutive games by team")
    print(sequences.sort_values("Team").to_string(index=False, formatters={
        "Home-home": "{:.0f}".format,
        "Away-away": "{:.0f}".format,
    }))


def model(away_split_weight, *, matchup_weights_csv=None, time_limit=300, initial_fixtures=None):
    """Solve the schedule, optionally seeded with (home_id, away_id, round) tuples."""
    P_AWAY = away_split_weight

    # ============================================================
    # 1. LOAD DATA
    # ============================================================

    test_file_2022 = DATA_DIR / "Model Test Sets" / "test_file2025.csv"
    rivalry_file = DATA_DIR / "rivalries.csv"

    with open(test_file_2022, "r", encoding="utf-8") as f:
        for i, line in enumerate(f, start=1):
            if 20 <= i <= 32:
                print(i, repr(line))
    
    teams_df = pd.read_csv(test_file_2022)
    riv_df = pd.read_csv(rivalry_file)

    team_ids  = teams_df["team_id"].tolist()
    names     = dict(zip(teams_df["team_id"], teams_df["team_name"]))
    #region    = dict(zip(teams_df["team_id"], teams_df["region"]))

    n = len(team_ids)
    if n < 2 or n % 2 != 0:
        raise ValueError("Need at least two teams and an even team count for everyone to play each round.")

    # Each team plays every opponent once, with either team hosting.
    rounds = list(range(1, n))

    # ============================================================
    # 2–3. DISTANCES AND ATTRACTIVENESS (form + rivalry)
    # ============================================================
    base_scores, rivalry, dist = matchup_metrics(teams_df, riv_df)
    a = fixture_attractiveness(base_scores, rounds, matchup_weights_csv)

    # ============================================================
    # 4. MODEL
    # ============================================================
    import gurobipy as gp
    from gurobipy import GRB

    m = gp.Model("SoccerScheduling_Max")
    m.Params.TimeLimit = time_limit
    m.Params.MIPGap    = 0.01

    x, consec_home, consec_away = add_schedule_constraints(m, teams_df, rounds, top_k=TOP_K)

    # ============================================================
    # 8. OBJECTIVE
    # ============================================================
    attractiveness = x.prod(a)

    consec_penalty = consec_home.sum() + consec_away.sum()

    m.setObjective(
        attractiveness - P_AWAY * consec_penalty,
        GRB.MAXIMIZE)

    # ============================================================
    # 9. SOLVE
    # ============================================================
    if initial_fixtures is not None:
        initial_fixtures = set(initial_fixtures)
        for key, fixture in x.items():
            fixture.Start = int(key in initial_fixtures)
    m.optimize()
    if m.Status == GRB.INF_OR_UNBD:
        m.Params.DualReductions = 0
        m.reset()
        m.optimize()

    # ============================================================
    # 10. EXPORT & REPORT
    # ============================================================
    if m.Status == GRB.INFEASIBLE:
        report_infeasibility(m, n, len(rounds))
    elif m.Status in (GRB.OPTIMAL, GRB.TIME_LIMIT, GRB.SUBOPTIMAL) and m.SolCount:
        fixtures = [(i, j, k) for i, j, k in x if x[i, j, k].X > 0.5]
        attract_val = sum(a[fixture] for fixture in fixtures)
        home_venues, venue_names, venue_distances = stadium_metrics(teams_df)
        legs = route_legs(fixtures, rounds, names, home_venues, venue_names, venue_distances)
        travel_val = legs["distance_km"].sum()

        suffix = f"{P_AWAY}.csv"
        RESULTS_FOLDER.mkdir(parents=True, exist_ok=True)
        out = schedule_table(fixtures, names, a, rivalry, dist)
        out.to_csv(RESULTS_FOLDER / f"schedule_output_{suffix}", index=False)

        sequences = pd.DataFrame([
            {
                "Team": names[i],
                "Home-home": sum(consec_home[i, k].X for k in rounds if k + 1 in rounds),
                "Away-away": sum(consec_away[i, k].X for k in rounds if k + 1 in rounds),
            }
            for i in team_ids
        ])
        sequence_count = sequences[["Home-home", "Away-away"]].to_numpy().sum()
        pretty_print(
            out,
            sequences,
            status=m.Status,
            objective=m.ObjVal,
            objective_terms=[
                ("Attractiveness", attract_val, ""),
                ("Consecutive penalty", -P_AWAY * sequence_count, f"({sequence_count:.0f} pairs)"),
            ],
        )
        leg_labels = {
            "home_to_first": "Home to first (km)",
            "between_rounds": "Between rounds (km)",
            "last_to_home": "Last to home (km)",
        }
        route_summary = (
            legs.groupby(["team", "leg"])["distance_km"].sum().unstack()
            .reindex(columns=leg_labels, fill_value=0).rename(columns=leg_labels)
        )
        route_summary["Total (km)"] = route_summary.sum(axis=1)
        print("\nSeason route by team")
        print(route_summary.to_string(float_format="{:,.1f}".format))
        print(f"Season route total {travel_val:,.1f} km")
    else:
        print(f"No solution found. Gurobi status = {m.Status}")

def batch1(*, matchup_weights_csv=None):
    print('Batch #1')
    model(3, matchup_weights_csv=matchup_weights_csv)
    print('Batch #1 Complete!! ====================================')

def batch2(*, matchup_weights_csv=None):

    print('Batch #2')
    model(4, matchup_weights_csv=matchup_weights_csv)
    print('Batch #2 Complete!! ====================================')

def batch3(*, matchup_weights_csv=None):
    print('Batch #3')
    model(5, matchup_weights_csv=matchup_weights_csv)
    print('Batch #3 Complete!! ====================================')

def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate all five-team prototype schedules by default.")
    batches = {3: batch1, 4: batch2, 5: batch3}
    parser.add_argument("--full-league", action="store_true", help="Run the 16-team optimizer")
    parser.add_argument("--away-split-weight", type=int, choices=batches, help="Run the full league with this penalty")
    parser.add_argument("--matchup-weights", type=Path, help="Run the full league with matchup multipliers from this CSV")
    args = parser.parse_args(argv)
    if args.full_league or args.away_split_weight is not None or args.matchup_weights is not None:
        try:
            batches[args.away_split_weight or 3](matchup_weights_csv=args.matchup_weights)
        except MatchupWeightsError as error:
            parser.error(str(error))
    else:
        from precompute_five_team import OUTPUT_DIR, precompute

        try:
            precompute(OUTPUT_DIR)
        except (OSError, ValueError) as error:
            parser.error(str(error))


if __name__ == "__main__":
    main()
