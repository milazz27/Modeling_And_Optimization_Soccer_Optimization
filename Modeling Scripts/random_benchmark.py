"""Generate a feasible random 2025 schedule and score it like the optimizer."""

import argparse
import random
from itertools import combinations
from pathlib import Path

import pandas as pd

from model import (
    DATA_DIR, RESULTS_FOLDER, TOP_K, MatchupWeightsError, fixture_attractiveness,
    matchup_metrics, route_legs, schedule_table, stadium_metrics,
)


def _random_round_order(pairings, top_teams, rng):
    # A non-top team may not face top teams in two successive rounds.
    faces_top = [
        {i for a, b in games for i, j in ((a, b), (b, a)) if i not in top_teams and j in top_teams}
        for games in pairings
    ]
    order = [0]
    remaining = list(range(1, len(pairings)))
    while remaining:
        choices = [
            round_id for round_id in remaining
            if faces_top[round_id].isdisjoint(faces_top[order[-1]])
        ]
        if not choices:
            return None
        next_round = rng.choice(choices)
        order.append(next_round)
        remaining.remove(next_round)
    return [pairings[round_id] for round_id in order]


def _assign_venues(pairings, team_ids, city_groups, rng):
    round_count = len(pairings)
    fixtures = [(i, j, k) for k, games in enumerate(pairings, 1) for i, j in games]
    # Each fixture has one Boolean choice for the home side.
    home = {}
    for index, (i, j, k) in enumerate(fixtures):
        home[i, k] = (index, True)
        home[j, k] = (index, False)

    # A clause is satisfied when at least one of its venue choices holds.
    clauses = [
        tuple(home[i, k + offset] for offset in range(3))
        for i in team_ids for k in range(1, round_count - 1)
    ]
    for members in city_groups:
        for i, j in combinations(members, 2):
            for k in range(1, round_count + 1):
                first, first_home = home[i, k]
                second, second_home = home[j, k]
                clauses.append(((first, not first_home), (second, not second_home)))

    choices = [bool(rng.getrandbits(1)) for _ in fixtures]
    # Repair a randomly selected violation without using the scheduling objective.
    for _ in range(2_000):
        violated = [
            clause for clause in clauses
            if not any(choices[index] == required for index, required in clause)
        ]
        if not violated:
            return [
                (i, j, k) if i_hosts else (j, i, k)
                for (i, j, k), i_hosts in zip(fixtures, choices, strict=True)
            ]
        index, required = rng.choice(rng.choice(violated))
        choices[index] = required
    return None


def random_fixtures(teams_df, seed):
    """Sample a single round robin with legal round order and venues."""
    team_ids = teams_df["team_id"].tolist()
    n = len(team_ids)
    if n < 2 or n % 2 or len(set(team_ids)) != n:
        raise ValueError("The benchmark needs an even number of distinct teams.")

    top_teams = set(teams_df.nsmallest(TOP_K, "rank")["team_id"])
    city_groups = teams_df.groupby("city")["team_id"].agg(list).tolist()
    rng = random.Random(seed)
    for _ in range(100):
        # Rotating the shuffled field gives one game per team per round and each pair once.
        rotation = rng.sample(team_ids, n)
        pairings = []
        for _ in range(n - 1):
            pairings.append(list(zip(rotation[:n // 2], reversed(rotation[n // 2:]))))
            rotation = [rotation[0], rotation[-1], *rotation[1:-1]]

        ordered = _random_round_order(pairings, top_teams, rng)
        if ordered is not None:
            fixtures = _assign_venues(ordered, team_ids, city_groups, rng)
            if fixtures is not None:
                return fixtures

    raise ValueError("Could not generate a feasible schedule for this seed. Try a different seed.")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--seed", type=int, default=42, help="Reproducible random seed")
    parser.add_argument("--away-split-weight", type=int, choices=(3, 4, 5), default=3,
                        help="Optimizer penalty per consecutive same-venue pair")
    parser.add_argument("--matchup-weights", type=Path, help="CSV of matchup attractiveness multipliers")
    parser.add_argument("--output", type=Path,
                        help="CSV path (default is Data/Results/random_benchmark_2025_seed<seed>.csv)")
    args = parser.parse_args(argv)

    teams = pd.read_csv(DATA_DIR / "Model Test Sets" / "test_file2025.csv")
    try:
        fixtures = random_fixtures(teams, args.seed)
    except ValueError as error:
        parser.error(str(error))

    names = dict(zip(teams["team_id"], teams["team_name"]))
    rounds = list(range(1, len(names)))
    base_scores, rivalry, dist = matchup_metrics(teams, pd.read_csv(DATA_DIR / "rivalries.csv"))
    try:
        a = fixture_attractiveness(base_scores, rounds, args.matchup_weights)
    except MatchupWeightsError as error:
        parser.error(str(error))
    schedule = schedule_table(fixtures, names, a, rivalry, dist)
    home_venues, venue_names, venue_distances = stadium_metrics(teams)
    legs = route_legs(fixtures, rounds, names, home_venues, venue_names, venue_distances)
    output = args.output or RESULTS_FOLDER / f"random_benchmark_2025_seed{args.seed}.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    schedule.to_csv(output, index=False)

    home_rounds = {(i, k) for i, _, k in fixtures}
    away_rounds = {(j, k) for _, j, k in fixtures}
    consecutive = sum((i, k + 1) in venue for venue in (home_rounds, away_rounds) for i, k in venue)
    attractiveness = sum(a[fixture] for fixture in fixtures)
    travel_km = legs["distance_km"].sum()
    objective = attractiveness - args.away_split_weight * consecutive

    print(f"Random 2025 benchmark (seed {args.seed})")
    print(f"  Fixtures      {len(fixtures):,} matches in {schedule['round'].nunique()} rounds")
    print(f"  Objective     {objective:,.2f}")
    print(f"  Attractiveness {attractiveness:,.2f}")
    print(f"  Consecutive   {consecutive:,} same-venue pairs at {args.away_split_weight} per pair")
    print(f"  Route travel  {travel_km:,.1f} km")
    print(f"  Fixtures CSV  {output.resolve()}")


if __name__ == "__main__":
    main()
