# Modeling_And_Optimization_Soccer_Optimization

past matches data source ==> [](https://footiqo.com/database/leagues/chile-liga-de-primera/)

The model and random benchmark use a single round robin. The 16 teams play 120 fixtures across 15 matchdays, with exactly one fixture per pair and either team eligible to host. The objective combines match attractiveness and a penalty for consecutive home or away games.

## Five-team prototype

Audax Italiano, Cobresal, Colo-Colo, Coquimbo Unido, and Universidad de Chile play a single round robin over five matchdays. Each matchday has two fixtures and one bye. A bye breaks a consecutive home or away streak. The back-to-back opponent restriction applies to the top two teams.

Set the rivalry score for **Colo-Colo vs. Universidad de Chile** to `1.5`, `2.0`, `2.5`, `3.0`, `3.5`, `4.0`, `4.5`, or `5.0`. That score is the fixture's attractiveness in either venue and any round. The other nine matchups score one point each. The consecutive-game penalty can be `2`, `3`, `4`, or `5`.

```powershell
python "Modeling Scripts/model.py"
```

This calls Gurobi for each of the 32 weight combinations and writes the optimal schedules under `Data/Generated Schedules`. The `weight_results.csv` index records Gurobi's status and links each combination to a file named `schedule_rivalry_<score>_consecutive_<penalty>.csv`, such as `schedule_rivalry_1.5_consecutive_2.csv`. Every matchup is mandatory, and Gurobi can select any optimal fixture order with zero consecutive same-venue pairs.

Copy `rivalry_input_template.csv` from the output folder and edit its `rivalry` value. Then look up the result with both inputs.

```powershell
python "Modeling Scripts/precompute_five_team.py" lookup --rivalries my_rivalries.csv --consecutive-weight 4
```

### Frontend and GitHub Pages

The home screen sends the two selected weights to a browser lookup against `Frontend/schedules.json`. The results show the precomputed matchdays, fixtures, and byes. The metrics sidebar displays illustrative data.

With the 32 schedule CSVs generated, package the data and serve the frontend locally.

```powershell
python "Modeling Scripts/export_frontend_schedules.py"
python -m http.server 8000 --bind 127.0.0.1 --directory Frontend
```

Open `http://127.0.0.1:8000`. On GitHub, choose **Settings → Pages → Build and deployment → Source → GitHub Actions**. The Pages workflow generates the Gurobi schedules, packages them, and deploys the static frontend on pushes to `main`. The schedule CSVs and compiled JSON are gitignored build outputs. [GitHub Pages source configuration](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

## Matchup attractiveness weights

Pass `--full-league` to run the 16-team optimizer with defaults, or pass either of the full-league weight flags shown below.

Copy `Data/matchup_weights_example.csv` and fill in team IDs from `Data/Model Test Sets/test_file2025.csv`. Each `weight` multiplies the matchup's form-and-rivalry score. Weights are nonnegative numbers. A weight of `1` keeps the original score, `2` doubles it, and `0` removes the attractiveness points for that fixture.

Each row applies to the listed hosting direction. Leave `round` blank or omit the column to apply a weight throughout the season. A row for a specific round takes priority over a season-wide row for the same hosting direction. Fixtures with no matching row use `1`. To favor the same matchday with either team hosting, list both directions.

```powershell
python "Modeling Scripts/model.py" --away-split-weight 3 --matchup-weights Data/matchup_weights_example.csv
```

The fixture CSV's `attractiveness` column shows the weighted score for the selected round. Pass the same `--matchup-weights` file to `random_benchmark.py` for a comparable objective score. Python callers can use `model(3, matchup_weights_csv="../Data/matchup_weights_example.csv")` from `Modeling Scripts`.

## Schedule and route reports

After solving, the route report measures straight-line distance from each team's home stadium to its first match, between successive match venues, and from the last match back home. Clubs that share a stadium use the same venue. The fixture CSV's `distance_km` column is the distance between the two clubs' home stadiums.

The solver writes the fixture list to `Data/Results/schedule_output_<away weight>.csv`. The console reports each team's travel subtotal by leg type and the league-wide route total.

Run a single solve from `Modeling Scripts` with `model(3, time_limit=60)`. The optional `initial_fixtures` argument accepts `(home_team_id, away_team_id, round)` tuples from a single-round-robin schedule for a Gurobi starting solution. To score a random schedule with the same consecutive-game penalty, run this from the project root.

```powershell
python "Modeling Scripts/random_benchmark.py" --seed 42 --away-split-weight 3
```

