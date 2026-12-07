import itertools
import unittest

import pandas as pd

from model import DATA_DIR, TOP_K, haversine, route_legs, stadium_metrics
from random_benchmark import random_fixtures


class RouteTravelTests(unittest.TestCase):
    def setUp(self):
        # Equatorial stadiums at known separations make the route sums easy to check.
        self.teams = pd.DataFrame({
            "team_id": [1, 2, 3, 4],
            "team_name": ["A", "B", "C", "D"],
            "stadium": ["Ground A", "Ground B", "Ground C", "Ground D"],
            "latitude": [0, 0, 0, 0],
            "longitude": [0, 1, 3, 7],
        })
        self.rounds = [1, 2, 3]
        self.names = self.teams.set_index("team_id")["team_name"].to_dict()
        baseline = [(1, 2, 1), (3, 4, 1), (1, 3, 2), (2, 4, 2), (1, 4, 3), (2, 3, 3)]
        reordered = [(i, j, {1: 2, 2: 1}.get(k, k)) for i, j, k in baseline]
        self.schedules = (baseline, reordered)
        self.one_degree = haversine(0, 0, 0, 1)

    def test_route_changes_with_round_order_and_fixed_pair_distance_does_not(self):
        homes, stadiums, distances = stadium_metrics(self.teams)
        for fixtures, route_degrees in zip(self.schedules, (22, 30), strict=True):
            with self.subTest(route_degrees=route_degrees):
                pair_distance = sum(distances[homes[i], homes[j]] for i, j, _ in fixtures)
                self.assertAlmostEqual(pair_distance, 23 * self.one_degree)
                legs = route_legs(fixtures, self.rounds, self.names, homes, stadiums, distances)
                self.assertAlmostEqual(legs["distance_km"].sum(), route_degrees * self.one_degree)
                for name, team_legs in legs.groupby("team"):
                    self.assertEqual(team_legs["attributed_round"].tolist(), [1, 2, 3, 3])
                    self.assertEqual(team_legs.iloc[0]["from_venue"], f"Ground {name}")
                    self.assertEqual(team_legs.iloc[-1]["to_venue"], f"Ground {name}")
                    self.assertEqual(team_legs.iloc[0]["leg"], "home_to_first")
                    self.assertEqual(team_legs.iloc[-1]["leg"], "last_to_home")
                    self.assertTrue(pd.isna(team_legs.iloc[0]["from_round"]))
                    self.assertTrue(pd.isna(team_legs.iloc[-1]["to_round"]))

    def test_route_report_combines_shared_stadiums(self):
        self.teams.loc[1, ["stadium", "longitude"]] = [" ground a ", 0]
        homes, stadiums, distances = stadium_metrics(self.teams)
        self.assertEqual(homes[1], homes[2])
        self.assertEqual(len(stadiums), 3)
        legs = route_legs(self.schedules[0], self.rounds, self.names, homes, stadiums, distances)
        self.assertAlmostEqual(legs["distance_km"].sum(), 20 * self.one_degree)
        self.assertEqual(legs.loc[legs["team"] == "B", "distance_km"].sum(), 0)

    def test_2025_benchmark_satisfies_all_core_constraints(self):
        teams = pd.read_csv(DATA_DIR / "Model Test Sets" / "test_file2025.csv")
        team_ids = teams["team_id"].tolist()
        rounds = range(1, len(team_ids))
        fixtures = random_fixtures(teams, 42)
        city = teams.set_index("team_id")["city"].to_dict()
        top = set(teams.nsmallest(TOP_K, "rank")["team_id"])
        self.assertCountEqual(
            [frozenset((i, j)) for i, j, _ in fixtures],
            map(frozenset, itertools.combinations(team_ids, 2)),
        )
        self.assertCountEqual(
            [(team, k) for i, j, k in fixtures for team in (i, j)],
            itertools.product(team_ids, rounds),
        )
        city_home_rounds = [(city[i], k) for i, _, k in fixtures]
        self.assertEqual(len(set(city_home_rounds)), len(city_home_rounds))
        home_rounds = {(i, k) for i, _, k in fixtures}
        self.assertTrue(all(
            any((i, k + offset) in home_rounds for offset in range(3))
            for i in team_ids for k in rounds[:-2]
        ))
        vs_top = {
            (team, k) for i, j, k in fixtures for team, opponent in ((i, j), (j, i))
            if team not in top and opponent in top
        }
        self.assertTrue(all((i, k + 1) not in vs_top for i, k in vs_top))


if __name__ == "__main__":
    unittest.main()
