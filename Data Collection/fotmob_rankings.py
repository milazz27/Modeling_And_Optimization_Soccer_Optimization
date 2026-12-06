"""Export league standings from the URLs in fotmob_urls.txt."""

import csv
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import requests
from bs4 import BeautifulSoup

URLS_PATH = Path(__file__).with_name("fotmob_urls.txt")
OUTPUT_PATH = URLS_PATH.resolve().parent.parent / "Data" / "fotmob_rankings.csv"


def season_year(season: str) -> int:
    # Split-year seasons use their starting year in the export.
    match = re.fullmatch(r"(\d{4})(?:[/-]\d{2}(?:\d{2})?)?", season)
    if not match:
        raise ValueError(f"Unrecognized season: {season!r}")
    return int(match[1])


def extract_rankings(html: bytes, url: str) -> list[tuple[int, str, int]]:
    page = BeautifulSoup(html, "html.parser")
    data = page.find("script", id="__NEXT_DATA__")
    if data is None or data.string is None:
        raise ValueError("FotMob standings data was not found in the page")

    props = json.loads(data.string)["props"]["pageProps"]
    season = season_year(props["details"]["selectedSeason"])
    requested_season = parse_qs(urlsplit(url).query).get("season")
    if requested_season and season_year(requested_season[0]) != season:
        raise ValueError(f"FotMob returned {season} for requested season {requested_season[0]}")

    rankings = [
        (season, team["name"], team["idx"])
        for standings in props["table"]
        for team in standings["data"]["table"]["all"]
    ]
    if not rankings:
        raise ValueError("FotMob returned an empty standings table")
    return rankings


def main():
    urls = dict.fromkeys(
        line for line in map(str.strip, URLS_PATH.read_text(encoding="utf-8-sig").splitlines())
        if line and not line.startswith("#")
    )
    if not urls:
        raise SystemExit(f"Add at least one standings URL to {URLS_PATH}")

    rankings = []
    with requests.Session() as session:
        for url in urls:
            try:
                response = session.get(url, timeout=30)
                response.raise_for_status()
                rankings.extend(extract_rankings(response.content, url))
            except (requests.RequestException, KeyError, TypeError, ValueError) as error:
                raise SystemExit(f"Could not scrape {url}: {error}") from error

    with OUTPUT_PATH.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["season", "team_name", "rank"])
        writer.writerows(rankings)

    print(f"Wrote {len(rankings)} rankings to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
