"""Package the precomputed optimal schedules as static data for the frontend."""

import csv
import json
from itertools import product
from pathlib import Path

from precompute_five_team import CONSECUTIVE_WEIGHTS, DATA_DIR, OUTPUT_DIR, RIVALRY_VALUES


def export_schedules():
    with (DATA_DIR / "Model Test Sets" / "test_file2025.csv").open(encoding="utf-8-sig", newline="") as source:
        stadiums = {team["team_id"]: team["stadium"] for team in csv.DictReader(source)}

    expected = set(product(RIVALRY_VALUES, CONSECUTIVE_WEIGHTS))
    schedules = {}
    with (OUTPUT_DIR / "weight_results.csv").open(encoding="utf-8", newline="") as index:
        for result in csv.DictReader(index):
            weights = float(result["rivalry"]), int(result["consecutive_weight"])
            if weights not in expected or result["solver_status"] != "OPTIMAL":
                raise ValueError(f"Unexpected, repeated, or nonoptimal result for weights {weights}.")
            expected.remove(weights)

            rivalry, consecutive = weights
            filename = f"schedule_rivalry_{rivalry:.1f}_consecutive_{consecutive}.csv"
            if result["schedule_file"] != filename:
                raise ValueError(f"Unexpected schedule filename for weights {weights}.")

            rounds = {}
            with (OUTPUT_DIR / filename).open(encoding="utf-8", newline="") as source:
                for fixture in csv.DictReader(source):
                    number = int(fixture["round"])
                    matchday = rounds.setdefault(number, {"number": number, "bye": fixture["bye"], "games": []})
                    if matchday["bye"] != fixture["bye"] or int(fixture["consecutive_weight"]) != consecutive:
                        raise ValueError(f"Conflicting matchday or weight data in {filename}.")
                    matchday["games"].append({
                        "home": fixture["home"],
                        "away": fixture["away"],
                        "stadium": stadiums[fixture["home_team_id"]],
                        "attractiveness": float(fixture["attractiveness"]),
                    })

            if set(rounds) != set(range(1, 6)) or any(len(day["games"]) != 2 for day in rounds.values()):
                raise ValueError(f"Expected five matchdays with two fixtures each in {filename}.")
            schedules[f"{rivalry:.1f}|{consecutive}"] = [rounds[number] for number in sorted(rounds)]

    if expected:
        raise ValueError(f"Missing {len(expected)} weight combinations. Run model.py to regenerate the results.")

    output = Path(__file__).resolve().parents[1] / "Frontend" / "schedules.json"
    output.write_text(json.dumps(schedules, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Packed {len(schedules)} schedules into {output}")


if __name__ == "__main__":
    export_schedules()
