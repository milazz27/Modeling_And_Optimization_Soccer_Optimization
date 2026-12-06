"""List the teams that appear in matches.csv for each season."""

import csv
from collections import defaultdict
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "Data"
MATCHES_PATH = DATA_DIR / "matches.csv"
OUTPUT_PATH = DATA_DIR / "teams_by_season.csv"
TEAM_COLUMNS = (("homeTeam", "home_team_id"), ("awayTeam", "away_team_id"))


def collect_teams_by_season(matches_path: Path) -> dict[str, list[tuple[str, str]]]:
    teams_by_season: dict[str, set[str]] = defaultdict(set)
    team_ids: dict[str, str] = {}
    with matches_path.open(encoding="utf-8-sig", newline="") as file:
        matches = csv.DictReader(file)
        required_columns = {"Season"} | {column for pair in TEAM_COLUMNS for column in pair}
        missing_columns = required_columns.difference(matches.fieldnames or [])
        if missing_columns:
            raise ValueError(f"{matches_path} is missing columns: {', '.join(sorted(missing_columns))}")

        for match in matches:
            season = (match["Season"] or "").strip()
            if not season:
                continue
            for name_column, id_column in TEAM_COLUMNS:
                team = (match[name_column] or "").strip()
                if not team:
                    continue
                teams_by_season[season].add(team)

                team_id = (match[id_column] or "").strip()
                if team_id and team_ids.setdefault(team, team_id) != team_id:
                    raise ValueError(f"Conflicting IDs for {team}: {team_ids[team]} and {team_id}")

    return {
        season: [(team, team_ids.get(team, "")) for team in sorted(teams, key=str.casefold)]
        for season, teams in sorted(teams_by_season.items())
    }


def main():
    teams_by_season = collect_teams_by_season(MATCHES_PATH)
    with OUTPUT_PATH.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["Season", "Team", "team_id"])
        for season, teams in teams_by_season.items():
            writer.writerows((season, team, team_id) for team, team_id in teams)

    print(f"Wrote teams for {len(teams_by_season)} seasons to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
