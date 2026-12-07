from collections import Counter
from importlib.util import find_spec
from itertools import combinations, product
import json
from pathlib import Path
import tempfile
import unittest

import pandas as pd

from model import matchup_metrics
from schedule_model import add_schedule_constraints
from six_team_model import (
    DATA_DIR, TEAMS_CSV, host_preference_scores, model, six_team_matchup_metrics, team_appeal,
)


class SixTeamInputTests(unittest.TestCase):
    def setUp(self):
        self.teams = pd.read_csv(TEAMS_CSV)

    def test_roster_contains_the_first_five_rows_and_universidad(self):
        season = pd.read_csv(DATA_DIR / "Model Test Sets" / "test_file2025.csv")
        columns = ["team_id", "team_name", "city", "rank", "win_ratio_recency", "latitude", "longitude", "stadium"]
        expected = pd.concat([season.head(5), season.loc[season["team_name"] == "Universidad de Chile"]])
        pd.testing.assert_frame_equal(self.teams, expected[columns].reset_index(drop=True))

    def test_baseline_attractiveness_includes_form_rank_and_rivalry(self):
        form = self.teams.set_index("team_id")["win_ratio_recency"]
        derby_form = (form[2] + form[14]) / (2 * form.max())
        scores, rivalry, _ = six_team_matchup_metrics(self.teams)
        self.assertEqual(rivalry[2, 14], 5)
        self.assertEqual(rivalry[14, 2], 5)
        self.assertAlmostEqual(scores[2, 14], derby_form + 23 / 24 + 1)
        self.assertEqual(scores[14, 2], scores[2, 14])
        self.assertAlmostEqual(scores[0, 2], (form[0] + form[2]) / (2 * form.max()) + 5 / 8 + 0.2)

    def test_featured_round_must_be_an_integer_between_one_and_five(self):
        for featured_round in (0, 6, 2.5, "3", True):
            with self.subTest(featured_round=featured_round):
                with self.assertRaisesRegex(ValueError, "Featured round must be an integer from 1 through 5"):
                    model(3, featured_round=featured_round)

    def test_consecutive_weight_must_be_finite_and_nonnegative(self):
        for weight in (-1, float("inf"), float("nan")):
            with self.subTest(weight=weight):
                with self.assertRaisesRegex(ValueError, "Consecutive-game weight must be finite and nonnegative"):
                    model(weight)

    def test_host_preference_is_directional_and_uses_normalized_form_and_rank(self):
        form = self.teams.set_index("team_id")["win_ratio_recency"]
        appeal = team_appeal(self.teams)
        self.assertAlmostEqual(appeal[2], (form[2] / form.max() + 1) / 2)
        self.assertAlmostEqual(appeal[1], (form[1] / form.max()) / 2)
        scores = host_preference_scores(appeal, host_preference_weight=2)
        self.assertAlmostEqual(scores[2, 1], 2 * (appeal[2] - appeal[1]))
        self.assertGreater(scores[2, 1], 0)
        self.assertEqual(scores[1, 2], -scores[2, 1])
        self.assertTrue(all(score == 0 for score in host_preference_scores(appeal, 0).values()))

    def test_host_preference_weight_must_be_finite_and_nonnegative(self):
        for weight in (-0.5, float("inf"), float("-inf"), float("nan")):
            with self.subTest(weight=weight):
                with self.assertRaisesRegex(ValueError, "Host-preference weight must be finite and nonnegative"):
                    model(3, host_preference_weight=weight)

    def test_tied_ranks_leave_form_and_rivalry_scores_intact(self):
        teams = self.teams.assign(rank=1)
        form = teams.set_index("team_id")["win_ratio_recency"]
        scores, _, _ = six_team_matchup_metrics(teams)
        self.assertAlmostEqual(scores[2, 14], (form[2] + form[14]) / (2 * form.max()) + 1)

    def test_derby_rivalry_is_fixed_at_five_and_other_matchups_score_one(self):
        _, rivalry, distances = six_team_matchup_metrics(self.teams)
        self.assertEqual(set(rivalry), set(distances))
        self.assertEqual(len(rivalry), 30)
        self.assertTrue(all(value == (5 if set(pair) == {2, 14} else 1) for pair, value in rivalry.items()))

    def test_full_league_default_rivalry_and_form_calculation(self):
        form = self.teams.set_index("team_id")["win_ratio_recency"]
        scores, rivalry, _ = matchup_metrics(self.teams, pd.read_csv(DATA_DIR / "rivalries.csv"))
        self.assertEqual(rivalry[0, 2], 0)
        self.assertAlmostEqual(scores[0, 2], (form[0] + form[2]) / (2 * form.max()))
        self.assertAlmostEqual(scores[2, 14], (form[2] + form[14]) / (2 * form.max()) + 1)


@unittest.skipUnless(find_spec("gurobipy") is not None, "Gurobi is required for the six-team solver tests")
class SixTeamSolverTests(unittest.TestCase):
    def test_short_solve_writes_a_complete_schedule_and_route_reports(self):
        teams = pd.read_csv(TEAMS_CSV).set_index("team_name")
        names = teams.index.tolist()
        rounds = range(1, 6)
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp) / "six_team"
            summary = model(consecutive_away=3, time_limit=15, output_dir=output_dir)
            prefix = "six_team_fixed_derby_round_3_consecutive_3.0_host_preference_1.0"
            self.assertEqual({path.name for path in output_dir.iterdir()}, {
                f"{prefix}_fixtures.csv", f"{prefix}_route_legs.csv", f"{prefix}_summary.json",
            })
            self.assertEqual(summary, json.loads((output_dir / summary["files"]["summary"]).read_text()))
            fixtures = pd.read_csv(output_dir / summary["files"]["fixtures"])
            legs = pd.read_csv(output_dir / summary["files"]["route_legs"])

        self.assertEqual((summary["fixture_count"], summary["round_count"]), (15, 5))
        self.assertEqual(summary["solver_status"], "OPTIMAL")
        self.assertEqual((summary["derby_rivalry"], summary["consecutive_away"]), (5, 3))
        self.assertEqual(summary["featured_round"], 3)
        self.assertEqual(summary["host_preference_weight"], 1.0)
        games = list(fixtures[["home", "away", "round"]].itertuples(index=False, name=None))
        self.assertCountEqual([frozenset((i, j)) for i, j, _ in games], map(frozenset, combinations(names, 2)))
        self.assertCountEqual([(team, k) for i, j, k in games for team in (i, j)], product(names, rounds))
        home_counts = Counter(i for i, _, _ in games)
        self.assertEqual(set(home_counts), set(names))
        self.assertTrue(all(2 <= count <= 3 for count in home_counts.values()))
        self.assertTrue(all(count == 1 for count in Counter((teams.loc[i, "city"], k) for i, _, k in games).values()))
        home = {(i, k) for i, _, k in games}
        away = {(j, k) for _, j, k in games}
        self.assertTrue(all(any((i, k + offset) in home for offset in range(3)) for i in names for k in range(1, 4)))
        consecutive = sum((i, k + 1) in venue for venue in (home, away) for i, k in venue)
        terms = summary["objective_terms"]
        base, _, _ = six_team_matchup_metrics(teams.reset_index())
        ids = teams["team_id"].to_dict()
        appeal = team_appeal(teams.reset_index())
        self.assertAlmostEqual(terms["base_attractiveness"], sum(base[ids[i], ids[j]] for i, j, _ in games))
        self.assertAlmostEqual(terms["host_preference_contribution"], sum(appeal[ids[i]] - appeal[ids[j]] for i, j, _ in games))
        self.assertAlmostEqual(terms["attractiveness"],
                               terms["base_attractiveness"] + terms["host_preference_contribution"])
        self.assertEqual(terms["consecutive_pairs"], consecutive)
        self.assertEqual(terms["consecutive_penalty"], 3 * consecutive)
        self.assertAlmostEqual(summary["objective"], terms["attractiveness"] - terms["consecutive_penalty"])
        self.assertTrue(fixtures["pair_distance_km"].ge(0).all())
        self.assertEqual(legs["leg"].value_counts().to_dict(), {"between_rounds": 24, "home_to_first": 6, "last_to_home": 6})
        self.assertAlmostEqual(summary["total_route_distance_km"], legs["distance_km"].sum())

    def test_host_preference_gives_the_three_most_appealing_teams_the_extra_home_game(self):
        teams = pd.read_csv(TEAMS_CSV)
        appeal = team_appeal(teams)
        top_ids = sorted(appeal, key=appeal.get, reverse=True)[:3]
        top_names = set(teams.loc[teams["team_id"].isin(top_ids), "team_name"])
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            disabled = model(0, host_preference_weight=0, time_limit=15, output_dir=output_dir)
            weighted = model(0, host_preference_weight=10, time_limit=15, output_dir=output_dir)
            fixtures = pd.read_csv(output_dir / weighted["files"]["fixtures"])
            self.assertEqual(len(list(output_dir.iterdir())), 6)
        counts = fixtures["home"].value_counts()
        self.assertEqual(set(counts[counts == 3].index), top_names)
        self.assertEqual(counts.sort_values().tolist(), [2, 2, 2, 3, 3, 3])
        self.assertEqual(disabled["objective_terms"]["host_preference_contribution"], 0)
        self.assertGreater(weighted["objective_terms"]["host_preference_contribution"], 0)

    def test_hard_derby_requirement_is_feasible_in_all_five_rounds(self):
        derby = {"Colo-Colo", "Universidad de Chile"}
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            for featured_round in range(1, 6):
                with self.subTest(featured_round=featured_round):
                    summary = model(3, featured_round=featured_round, time_limit=15, output_dir=output_dir)
                    self.assertEqual(summary["solver_status"], "OPTIMAL")
                    fixtures = pd.read_csv(output_dir / summary["files"]["fixtures"])
                    is_derby = fixtures["home"].isin(derby) & fixtures["away"].isin(derby)
                    match = fixtures.loc[is_derby]
                    self.assertEqual(match["round"].tolist(), [featured_round])
                    self.assertEqual(match["rivalry"].tolist(), [5])
                    self.assertTrue(fixtures.loc[~is_derby, "rivalry"].eq(1).all())
            self.assertEqual(len(list(output_dir.iterdir())), 15)

    def test_six_team_constraints_allow_consecutive_top_opponents(self):
        import gurobipy as gp

        with gp.Env(params={"OutputFlag": 0}) as env, gp.Model(env=env) as schedule:
            x, _, _ = add_schedule_constraints(schedule, pd.read_csv(TEAMS_CSV), list(range(1, 6)))
            schedule.addConstr(x[0, 2, 1] + x[2, 0, 1] == 1)
            schedule.addConstr(x[0, 14, 2] + x[14, 0, 2] == 1)
            schedule.optimize()
            self.assertEqual(schedule.Status, gp.GRB.OPTIMAL)


if __name__ == "__main__":
    unittest.main()
