"""Package the six-team sweep as static data for the frontend."""

import csv
import json
from itertools import product
from pathlib import Path

from six_team_model import DATA_DIR, RIVALRY_MATCHUP, ROUNDS, TEAMS_CSV
from sweep_six_team import CONSECUTIVE_WEIGHTS, HOST_PREFERENCE_WEIGHTS, OUTPUT_DIR, schedule_filename

FRONTEND_DATA = Path(__file__).resolve().parents[1] / "docs" / "six-team-schedules.json"
RANK_SEASON = "2024"


def ranking_name(name):
    return " ".join(name.casefold().replace("-", " ").split())


def team_metadata(roster):
    with (DATA_DIR / "fotmob_rankings.csv").open(encoding="utf-8-sig", newline="") as source:
        ranks = {
            ranking_name(row["team_name"]): int(row["rank"])
            for row in csv.DictReader(source) if row["season"] == RANK_SEASON and row["rank"]
        }
    with (DATA_DIR / "teams.csv").open(encoding="utf-8-sig", newline="") as source:
        capacities = {
            (row["name"], row["stadium"]): int(row["capacity"])
            for row in csv.DictReader(source) if row["capacity"]
        }
    return {
        team["team_name"]: {
            "previousRank": ranks.get(ranking_name(team["team_name"])),
            "stadium": {
                "name": team["stadium"],
                "city": team["city"],
                "latitude": float(team["latitude"]) if team["latitude"] else None,
                "longitude": float(team["longitude"]) if team["longitude"] else None,
                "capacity": capacities.get((team["team_name"], team["stadium"])),
            },
        }
        for team in roster
    }


def export_schedules(results_dir=OUTPUT_DIR, output=FRONTEND_DATA):
    with TEAMS_CSV.open(encoding="utf-8-sig", newline="") as source:
        roster = list(csv.DictReader(source))
    teams = team_metadata(roster)
    derby = {team["team_name"] for team in roster if int(team["team_id"]) in RIVALRY_MATCHUP}

    expected = set(product(CONSECUTIVE_WEIGHTS, ROUNDS, HOST_PREFERENCE_WEIGHTS))
    schedules = {}
    with (results_dir / "weight_results.csv").open(encoding="utf-8", newline="") as index:
        for result in csv.DictReader(index):
            weights = (int(result["consecutive_away"]), int(result["featured_round"]),
                       float(result["host_preference_weight"]))
            if weights not in expected:
                raise ValueError(f"Unexpected or repeated result for inputs {weights}.")
            expected.remove(weights)
            consecutive, featured_round, host_preference = weights
            key = f"{consecutive}|{featured_round}|{host_preference:.1f}"

            feasibility = result["feasibility"]
            if feasibility in {"INFEASIBLE", "UNKNOWN"}:
                schedules[key] = {"feasibility": feasibility}
                continue
            if feasibility != "FEASIBLE":
                raise ValueError(f"Unexpected feasibility status for inputs {weights}: {feasibility}.")

            filename = schedule_filename(*weights)
            if result["schedule_file"] != filename:
                raise ValueError(f"Unexpected schedule filename for inputs {weights}.")

            rounds = {number: [] for number in ROUNDS}
            derby_rounds = []
            with (results_dir / filename).open(encoding="utf-8", newline="") as source:
                for fixture in csv.DictReader(source):
                    number = int(fixture["round"])
                    home, away = fixture["home"], fixture["away"]
                    if number not in rounds or home not in teams or away not in teams:
                        raise ValueError(f"Unexpected round or team in {filename}.")
                    if {home, away} == derby:
                        derby_rounds.append(number)
                    rounds[number].append({
                        "home": home,
                        "away": away,
                        "attractiveness": float(fixture["attractiveness"]),
                    })

            if any(len(games) != 3 for games in rounds.values()) or derby_rounds != [featured_round]:
                raise ValueError(f"Expected five matchdays with three fixtures each and the derby in "
                                 f"round {featured_round} in {filename}.")
            schedules[key] = {
                "feasibility": feasibility,
                "rounds": [{"number": number, "games": games} for number, games in rounds.items()],
            }

    if expected:
        raise ValueError(f"Missing {len(expected)} combinations. Run sweep_six_team.py with no filters.")

    data = {"rankSeason": int(RANK_SEASON), "teams": teams, "derbyTeams": sorted(derby), "schedules": schedules}
    output.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Packed {len(schedules)} six-team results into {output}")


if __name__ == "__main__":
    export_schedules()
