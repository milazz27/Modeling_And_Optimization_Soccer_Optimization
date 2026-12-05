"""Scrape Liga de Primera teams, stadiums, and past champions."""

import argparse
import csv
import logging
import os
import re
from dataclasses import asdict, dataclass, field, fields
from itertools import permutations
from pathlib import Path
from unicodedata import normalize
from urllib.parse import unquote, urldefrag, urljoin

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "Data"
HTML_PATH = DATA_DIR / "raw" / "liga_primera.html"
WIKI_LINK = "https://en.wikipedia.org/wiki/Liga_de_Primera"
SEASON_2020_URL = "https://es.wikipedia.org/wiki/Primera_Divisi%C3%B3n_de_Chile_2020"


@dataclass
class Team:
    name: str
    city: str
    stadium: str
    capacity: int | None
    stadium_url: str | None = None
    stadium_coords: tuple[float, float] | None = None
    rival_teams: list[str] = field(default_factory=list)

    def add_stadium_link(self, url):
        self.stadium_url = url

    def add_coords(self, coords):
        self.stadium_coords = coords


@dataclass
class Championship:
    year: int
    season: str
    tournament: str
    edition: int
    champion: str
    title_count: int | None
    runner_up: str
    winning_manager: str
    leading_goalscorers: str


TEAM_DICT: dict[str, Team] = {}
CHAMPIONS_DICT: dict[int, list[Championship]] = {}


def cell_text(cell):
    return " ".join(cell.get_text().split())


def wiki_url(link, page_url=WIKI_LINK):
    return urldefrag(urljoin(page_url, link["href"])).url


def section_element(page, heading_id, tag_name):
    section = page.select_one(f'section[aria-labelledby="{heading_id}"]')
    if section is not None:
        element = section.find(tag_name)
    else:
        heading = page.find(id=heading_id)
        element = heading.find_next(tag_name) if heading is not None else None
    if element is None:
        raise ValueError(f"Could not find {tag_name} in the {heading_id} section")
    return element


def scrape_team_info(page):
    table = section_element(page, "Stadia_and_locations", "table")
    teams = {}
    team_names_by_url = {}
    for row in table.find_all("tr"):
        cells = row.find_all("td", recursive=False)
        if not cells:
            continue
        name, city, stadium, capacity = map(cell_text, cells)
        capacity = capacity.replace(",", "").replace(" ", "")
        team = Team(name, city, stadium, int(capacity) if capacity.isdecimal() else None)
        stadium_link = cells[2].find("a", href=True)
        if stadium_link is not None:
            team.add_stadium_link(wiki_url(stadium_link))
        teams[name] = team
        team_link = cells[0].find("a", href=True)
        if team_link is not None:
            team_names_by_url[unquote(wiki_url(team_link))] = name

    rivalries = section_element(page, "Rivalries", "ul")
    for item in rivalries.find_all("li"):
        clubs = [
            team_names_by_url.get(unquote(wiki_url(link)), cell_text(link))
            for link in item.find_all("a", href=True, recursive=False)
        ]
        for name, rival in permutations(dict.fromkeys(clubs), 2):
            if name in teams and rival not in teams[name].rival_teams:
                teams[name].rival_teams.append(rival)

    TEAM_DICT.clear()
    TEAM_DICT.update(teams)
    return TEAM_DICT


def table_by_headers(page, required_headers):
    for table in page.find_all("table"):
        header = table.find("tr")
        if header is None:
            continue
        columns = {
            cell_text(cell).casefold(): index
            for index, cell in enumerate(header.find_all(["th", "td"], recursive=False))
        }
        if required_headers <= columns.keys():
            return columns, header.find_next_siblings("tr")
    raise ValueError(f"Could not find a table with headers {', '.join(sorted(required_headers))}")


def scrape_2020_teams(page, existing_names):
    columns, rows = table_by_headers(page, {"equipo", "entrenador", "estadio", "capacidad"})
    _, location_rows = table_by_headers(page, {"equipo", "región", "ciudad"})
    cities = {}
    city = ""
    for row in location_rows:
        cells = row.find_all(["th", "td"], recursive=False)
        if not cells:
            continue
        # A shared city cell spans multiple club rows in the location table.
        if len(cells) > 1:
            city = cell_text(cells[-1])
        cities[cell_text(cells[0])] = city

    seen = {normalize("NFC", name).casefold() for name in existing_names}
    teams = {}
    for row in rows:
        cells = row.find_all(["th", "td"], recursive=False)
        name = cell_text(cells[columns["equipo"]])
        name_key = normalize("NFC", name).casefold()
        if not name or name_key in seen:
            continue

        stadium_cell = cells[columns["estadio"]]
        capacity = re.sub(r"[.\s]", "", cell_text(cells[columns["capacidad"]]))
        team = Team(name, cities.get(name, ""), cell_text(stadium_cell),
                    int(capacity) if capacity.isdecimal() else None)
        stadium_link = stadium_cell.find("a", href=True)
        if stadium_link is not None:
            team.add_stadium_link(wiki_url(stadium_link, SEASON_2020_URL))
        teams[name] = team
        seen.add(name_key)
    return teams


def scrape_past_champions(table):
    champions = {}
    season = ""
    for row in table.find_all("tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        if len(cells) < 6 or not cell_text(cells[0]).isdecimal():
            continue
        edition = int(cell_text(cells[0]))
        season_cells = [cell_text(cell) for cell in cells[1:-4]]
        # In split seasons, Wikipedia spans the year across both tournament rows.
        if re.match(r"\d{4}", season_cells[0]):
            season = season_cells.pop(0)
        tournament = season_cells[0] if season_cells else ""
        champion, runner_up, manager, scorers = cells[-4:]
        champion_text = cell_text(champion)
        if not champion_text:
            continue

        year = int(season[:4])
        if len(season) > 4 and tournament.casefold() == "clausura":
            # Clausura takes place in the second calendar year of a split-year season.
            year += (int(season[-2:]) - year) % 100

        title = re.fullmatch(r"(.+?)\s*\((\d+)\)", champion_text)
        for line_break in scorers.find_all("br"):
            line_break.replace_with(" | ")
        record = Championship(
            year=year,
            season=season,
            tournament=tournament,
            edition=edition,
            champion=title[1] if title else champion_text,
            title_count=int(title[2]) if title else None,
            runner_up=cell_text(runner_up),
            winning_manager=cell_text(manager),
            leading_goalscorers=cell_text(scorers),
        )
        champions.setdefault(year, []).append(record)

    CHAMPIONS_DICT.clear()
    CHAMPIONS_DICT.update(champions)
    return CHAMPIONS_DICT


def extract_coordinates(page):
    for selector in ("#coordinates .geo", ".infobox .geo", ".geo"):
        for coordinate in page.select(selector):
            try:
                latitude, longitude = map(float, re.split(r"[;,]", coordinate.get_text()))
            except ValueError:
                continue
            if -90 <= latitude <= 90 and -180 <= longitude <= 180:
                return latitude, longitude
    return None


def scrape_stadium_coordinates(teams, session):
    coordinates_by_url = {}
    for team in teams.values():
        url = team.stadium_url
        if url is None:
            continue
        if url not in coordinates_by_url:
            coordinates = None
            try:
                response = session.get(url, timeout=30)
                response.raise_for_status()
                coordinates = extract_coordinates(BeautifulSoup(response.text, "html.parser"))
                if coordinates is None:
                    logging.warning("No coordinates found on %s", url)
            except requests.RequestException as error:
                logging.warning("Could not fetch stadium %s: %s", url, error)
            coordinates_by_url[url] = coordinates
        team.add_coords(coordinates_by_url[url])


def fetch_2020_teams(session, existing_names):
    response = session.get(SEASON_2020_URL, timeout=30)
    response.raise_for_status()
    page = BeautifulSoup(response.content, "html.parser")
    for annotation in page.select("sup.reference, .noprint"):
        annotation.decompose()
    teams = scrape_2020_teams(page, existing_names)
    scrape_stadium_coordinates(teams, session)
    return teams


def request_handler(session):
    """Download and cache the league page when the snapshot is missing."""
    response = session.get(WIKI_LINK, timeout=30)
    response.raise_for_status()
    HTML_PATH.parent.mkdir(parents=True, exist_ok=True)
    HTML_PATH.write_text(response.text, encoding="utf-8")


def write_csv(filename, columns, rows):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with (DATA_DIR / filename).open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        writer.writerows(rows)


def team_csv_row(team):
    return (
        team.name, team.city, team.stadium, team.capacity, team.stadium_url,
        *(team.stadium_coords or (None, None)), " | ".join(team.rival_teams),
    )


def append_2020_teams(session):
    path = DATA_DIR / "teams.csv"
    with path.open(encoding="utf-8", newline="") as file:
        existing_names = {row["name"] for row in csv.DictReader(file)}

    teams = fetch_2020_teams(session, existing_names)
    if teams:
        with path.open("a", encoding="utf-8", newline="") as file:
            csv.writer(file).writerows(team_csv_row(team) for team in teams.values())
    return len(teams)


def export_csvs(teams, champions):
    write_csv(
        "teams.csv",
        ["name", "city", "stadium", "capacity", "stadium_url", "latitude", "longitude", "rival_teams"],
        (team_csv_row(team) for team in teams.values()),
    )
    columns = [column.name for column in fields(Championship)]
    write_csv(
        "past_champions.csv",
        columns,
        (asdict(record).values() for year in sorted(champions) for record in champions[year]),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--add-2020-teams", action="store_true",
                        help="Append missing 2020 teams to the existing teams.csv")
    args = parser.parse_args()
    load_dotenv(PROJECT_ROOT / ".env")
    email = os.getenv("WIKI_EMAIL")
    contact = f"; {email}" if email else ""
    user_agent = (
        "RPIScraper/1.0 "
        f"(https://github.com/milazz27/Modeling_And_Optimization_Soccer_Optimization{contact})"
    )
    with requests.Session() as session:
        session.headers.update({"User-Agent": user_agent})
        if args.add_2020_teams:
            print(f"Added {append_2020_teams(session)} teams to teams.csv.")
            return

        if not HTML_PATH.exists():
            request_handler(session)
        page = BeautifulSoup(HTML_PATH.read_text(encoding="utf-8"), "html.parser")
        for annotation in page.select("sup.reference, .noprint"):
            annotation.decompose()

        teams = scrape_team_info(page)
        champions = scrape_past_champions(section_element(page, "List_of_champions", "table"))
        scrape_stadium_coordinates(teams, session)
        teams.update(fetch_2020_teams(session, teams))
        export_csvs(teams, champions)

    print(f"Exported {len(teams)} teams and {sum(map(len, champions.values()))} championships.")


if __name__ == "__main__":
    main()
