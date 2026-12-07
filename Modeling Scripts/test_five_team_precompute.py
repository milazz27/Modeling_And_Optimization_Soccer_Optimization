from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from importlib.util import find_spec
from itertools import combinations, product
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from model import main as model_main
from precompute_five_team import DATA_DIR, lookup, main


@unittest.skipUnless(find_spec("gurobipy") is not None, "Gurobi is required for the prototype solver tests")
class FiveTeamPrecomputeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gurobipy as gp

        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.output_dir = Path(temporary.name)
        cls.optimized_weights = []

        class TrackingModel(gp.Model):
            def optimize(self):
                self.update()
                cls.optimized_weights.append((
                    self.getVarByName("x[2,14,1]").Obj,
                    self.getVarByName("x[14,2,5]").Obj,
                    self.getVarByName("x[2,0,1]").Obj,
                    self.getVarByName("y_consec_home[2,1]").Obj,
                    self.getVarByName("z_consec_away[2,1]").Obj,
                ))
                return super().optimize()

        with (patch("precompute_five_team.OUTPUT_DIR", cls.output_dir),
              patch.object(gp, "Model", TrackingModel), redirect_stdout(StringIO())):
            model_main([])
        cls.results = pd.read_csv(cls.output_dir / "weight_results.csv")

    def test_gurobi_optimizes_each_combination_using_its_objective_coefficients(self):
        self.assertEqual(self.optimized_weights, [
            (rivalry, rivalry, 1.0, -penalty, -penalty)
            for rivalry, penalty in product((1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0), (2, 3, 4, 5))
        ])
        self.assertTrue(self.results["solver_status"].eq("OPTIMAL").all())

    def test_exports_all_32_combinations_with_weighted_filenames(self):
        combinations_expected = set(product((1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0), (2, 3, 4, 5)))
        self.assertEqual(len(self.results), 32)
        self.assertEqual(set(zip(self.results["rivalry"], self.results["consecutive_weight"])), combinations_expected)
        filenames = {
            f"schedule_rivalry_{rivalry:.1f}_consecutive_{penalty}.csv"
            for rivalry, penalty in combinations_expected
        }
        self.assertEqual(set(self.results["schedule_file"]), filenames)
        self.assertEqual({path.name for path in self.output_dir.glob("schedule_rivalry_*.csv")}, filenames)
        self.assertEqual({path.name for path in self.output_dir.iterdir()},
                         filenames | {"rivalry_input_template.csv", "weight_results.csv"})

        for result in self.results.itertuples(index=False):
            with self.subTest(rivalry=result.rivalry, penalty=result.consecutive_weight):
                filename = f"schedule_rivalry_{result.rivalry:.1f}_consecutive_{result.consecutive_weight}.csv"
                self.assertEqual(result.schedule_file, filename)
                fixtures = pd.read_csv(self.output_dir / filename)
                self.assertTrue(fixtures["schedule_id"].eq(result.schedule_id).all())
                rivalry_match = fixtures["home_team_id"].isin([2, 14]) & fixtures["away_team_id"].isin([2, 14])
                self.assertEqual(fixtures.loc[rivalry_match, "attractiveness"].tolist(), [result.rivalry])
                self.assertTrue(fixtures.loc[~rivalry_match, "attractiveness"].eq(1).all())
                self.assertTrue(fixtures["consecutive_weight"].eq(result.consecutive_weight).all())
                self.assertEqual(result.attractiveness, fixtures["attractiveness"].sum())
                self.assertEqual(result.objective, result.attractiveness - result.consecutive_weight * result.consecutive_pairs)

    def test_each_optimal_schedule_satisfies_the_prototype_constraints(self):
        teams = pd.read_csv(DATA_DIR / "Model Test Sets" / "test_file2025.csv").set_index("team_id")
        for result in self.results.itertuples(index=False):
            with self.subTest(schedule=result.schedule_file):
                schedule = pd.read_csv(self.output_dir / result.schedule_file)
                self.assertEqual(self.check_schedule(schedule, teams), result.consecutive_pairs)
                self.assertEqual(result.consecutive_pairs, 0)

    def check_schedule(self, schedule, teams):
        team_ids = {0, 1, 2, 3, 14}
        fixtures = list(schedule[["home_team_id", "away_team_id", "round"]].itertuples(index=False, name=None))
        self.assertCountEqual([frozenset((i, j)) for i, j, _ in fixtures], map(frozenset, combinations(team_ids, 2)))
        self.assertEqual(schedule["round"].unique().tolist(), [1, 2, 3, 4, 5])
        byes = []
        for _, games in schedule.groupby("round"):
            played = list(games["home_team_id"]) + list(games["away_team_id"])
            self.assertEqual(len(played), 4)
            self.assertEqual(len(set(played)), 4)
            bye, = team_ids - set(played)
            self.assertEqual(set(games["bye_team_id"]), {bye})
            byes.append(bye)
        self.assertCountEqual(byes, team_ids)

        cities = Counter((teams.loc[i, "city"], k) for i, _, k in fixtures)
        self.assertTrue(all(count == 1 for count in cities.values()))
        home = {(i, k) for i, _, k in fixtures}
        away = {(j, k) for _, j, k in fixtures}
        self.assertTrue(all(any((i, k + offset) in home for offset in range(3)) for i in team_ids for k in range(1, 4)))
        follows_top = {(i, k) for a, b, k in fixtures for i, j in ((a, b), (b, a))
                       if i not in {2, 14} and j in {2, 14}}
        self.assertTrue(all((i, k + 1) not in follows_top for i, k in follows_top))
        return sum((i, k + 1) in venue for venue in (home, away) for i, k in venue)

    def test_lookup_accepts_half_steps_and_either_team_order(self):
        template = pd.read_csv(self.output_dir / "rivalry_input_template.csv")
        self.assertEqual(template[["team_a", "team_b", "rivalry"]].values.tolist(),
                         [["Colo-Colo", "Universidad de Chile", 1.5]])
        with tempfile.TemporaryDirectory() as temporary:
            user_csv = Path(temporary) / "rivalry.csv"
            user_csv.write_text("team_a_id,team_b_id,rivalry\n14,2,2.5\n", encoding="utf-8")
            with redirect_stdout(StringIO()) as output:
                lookup(self.output_dir, user_csv, 2)
        self.assertEqual(output.getvalue().splitlines()[-1],
                         str(self.output_dir / "schedule_rivalry_2.5_consecutive_2.csv"))

    def test_lookup_rejects_other_matchups_and_off_grid_weights(self):
        with tempfile.TemporaryDirectory() as temporary:
            user_csv = Path(temporary) / "rivalry.csv"
            for row in ("2,0,2.5", "2,14,1", "2,14,5.5", "2,14,2.25", "2,14,2.00000000000000001", "2,14,nan"):
                with self.subTest(row=row):
                    user_csv.write_text(f"team_a_id,team_b_id,rivalry\n{row}\n", encoding="utf-8")
                    with self.assertRaises(ValueError):
                        lookup(self.output_dir, user_csv, 3)
        for weight in ("1", "6", "2.5"):
            with self.subTest(weight=weight), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                main(["lookup", "--output-dir", str(self.output_dir), "--consecutive-weight", weight])
            self.assertEqual(error.exception.code, 2)


class FullLeagueCommandTests(unittest.TestCase):
    def test_full_league_remains_available_through_its_cli_flags(self):
        with patch("model.batch1") as run_default:
            model_main(["--full-league"])
        run_default.assert_called_once_with(matchup_weights_csv=None)
        with patch("model.batch2") as run_weighted:
            model_main(["--away-split-weight", "4", "--matchup-weights", "weights.csv"])
        run_weighted.assert_called_once_with(matchup_weights_csv=Path("weights.csv"))


if __name__ == "__main__":
    unittest.main()
