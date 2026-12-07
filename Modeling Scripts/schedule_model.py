"""Shared Gurobi variables and constraints for the single round robin."""

from itertools import combinations, pairwise


def add_schedule_constraints(m, teams, rounds, *, top_k=0):
    import gurobipy as gp
    from gurobipy import GRB

    team_ids = teams["team_id"].tolist()
    round_pairs = list(pairwise(rounds))
    has_byes = len(team_ids) % 2 == 1
    x = m.addVars(
        [(i, j, k) for i in team_ids for j in team_ids if i != j for k in rounds],
        vtype=GRB.BINARY, name="x",
    )
    consecutive_keys = [(i, k) for i in team_ids for k, _ in round_pairs]
    consecutive_home = m.addVars(consecutive_keys, vtype=GRB.BINARY, name="y_consec_home")
    consecutive_away = m.addVars(consecutive_keys, vtype=GRB.BINARY, name="z_consec_away")

    home = {(i, k): x.sum(i, "*", k) for i in team_ids for k in rounds}
    away = {(i, k): x.sum("*", i, k) for i in team_ids for k in rounds}

    for i in team_ids:
        for k in rounds:
            appearances = home[i, k] + away[i, k]
            if has_byes:
                m.addConstr(appearances <= 1, name=f"one_match_{i}_{k}")
            else:
                m.addConstr(appearances == 1, name=f"one_match_{i}_{k}")
    if has_byes:
        for k in rounds:
            m.addConstr(x.sum("*", "*", k) == len(team_ids) // 2, name=f"one_bye_{k}")

    for i, j in combinations(team_ids, 2):
        m.addConstr(x.sum(i, j, "*") + x.sum(j, i, "*") == 1, name=f"pair_{i}_{j}")

    for city, members in teams.groupby("city")["team_id"]:
        if len(members) > 1:
            for k in rounds:
                m.addConstr(gp.quicksum(home[i, k] for i in members) <= 1, name=f"security_{city}_{k}")

    for i in team_ids:
        for first, second, third in zip(rounds, rounds[1:], rounds[2:]):
            m.addConstr(home[i, first] + home[i, second] + home[i, third] >= 1,
                        name=f"cashflow_{i}_{first}")

    if top_k:
        top_tier = teams.sort_values("rank", kind="stable").head(top_k)["team_id"].tolist()
        for i in team_ids:
            if i in top_tier:
                continue
            for k, next_round in round_pairs:
                top_games = gp.quicksum(x[i, j, day] + x[j, i, day] for j in top_tier for day in (k, next_round))
                m.addConstr(top_games <= 1, name=f"avoid_top_{i}_{k}")

    # A bye sets both home and away indicators to zero and breaks the streak.
    for consecutive, venue, label in ((consecutive_home, home, "home"), (consecutive_away, away, "away")):
        for i in team_ids:
            for k, next_round in round_pairs:
                pair = consecutive[i, k]
                first, second = venue[i, k], venue[i, next_round]
                m.addConstr(pair <= first, name=f"consec_{label}_first_{i}_{k}")
                m.addConstr(pair <= second, name=f"consec_{label}_next_{i}_{k}")
                m.addConstr(pair >= first + second - 1, name=f"consec_{label}_both_{i}_{k}")

    return x, consecutive_home, consecutive_away
