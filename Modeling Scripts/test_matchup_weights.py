from pathlib import Path
import tempfile
import unittest

from model import MatchupWeightsError, fixture_attractiveness


class MatchupWeightsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "weights.csv"
        self.baseline = {(2, 14): 2.5, (14, 2): 2.5, (2, 19): 1.0}
        self.rounds = (1, 2, 3)

    def test_round_override_takes_priority_and_host_directions_are_independent(self):
        self.path.write_text(
            "home_team_id,away_team_id,weight,round\n2,14,1.5,\n2,14,0,2\n14,2,2,3\n",
            encoding="utf-8-sig",
        )
        scores = fixture_attractiveness(self.baseline, self.rounds, self.path)
        self.assertEqual([scores[2, 14, k] for k in self.rounds], [3.75, 0, 3.75])
        self.assertEqual([scores[14, 2, k] for k in self.rounds], [2.5, 2.5, 5])
        self.assertEqual([scores[2, 19, k] for k in self.rounds], [1, 1, 1])

    def test_season_weight_can_omit_round_column_and_weights_are_optional(self):
        self.path.write_text("home_team_id,away_team_id,weight\n2,14,2\n", encoding="utf-8")
        scores = fixture_attractiveness(self.baseline, self.rounds, self.path)
        self.assertEqual([scores[2, 14, k] for k in self.rounds], [5, 5, 5])
        defaults = fixture_attractiveness(self.baseline, self.rounds)
        for (i, j), score in self.baseline.items():
            self.assertEqual([defaults[i, j, k] for k in self.rounds], [score] * 3)

    def test_invalid_rows_are_rejected(self):
        header = "home_team_id,away_team_id,weight,round\n"
        for rows, message in [
            ("2,14,1,\n2,14,2,\n", "duplicate weight"),
            ("2,14,1,4\n", "round 4 is outside"),
            ("2,2,1,\n", "two different team IDs"),
            ("2,15,1,\n", "two different team IDs"),
            ("2,14,-1,\n", "nonnegative"),
            ("2,14,nan,\n", "finite"),
        ]:
            with self.subTest(rows=rows):
                self.path.write_text(header + rows, encoding="utf-8")
                with self.assertRaisesRegex(MatchupWeightsError, message):
                    fixture_attractiveness(self.baseline, self.rounds, self.path)


if __name__ == "__main__":
    unittest.main()
