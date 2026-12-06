"""
Soccer League Scheduling — Maximization Model

Objective
    max  sum_{i!=j,k} a[i,j] * x[i,j,k]
       - P    * sum_{i,k} (consec_home[i,k] + consec_away[i,k])
       - lam  * sum_{i,j,k} t[i,j,k]

"""

import math
from pathlib import Path

import gurobipy as gp
import pandas as pd
from gurobipy import GRB

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "Data"
RESULTS_FOLDER = PROJECT_ROOT / "Data" / "Results"


def haversine(la1, lo1, la2, lo2):
    R = 6371.0
    p1, p2 = math.radians(la1), math.radians(la2)
    dp = math.radians(la2 - la1)
    dl = math.radians(lo2 - lo1)
    a2 = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2 * R * math.asin(math.sqrt(a2))


def report_infeasibility(m, team_count, round_count):
    print("\nSchedule is infeasible.")

    # Each match uses two team slots and covers one ordered home/away pair.
    matches_in_rounds = team_count * round_count // 2
    required_matches = team_count * (team_count - 1)
    if matches_in_rounds != required_matches:
        print(
            f"  one_match requires {matches_in_rounds} matches across {round_count} rounds, "
            f"but pair requires {required_matches} matches (one per ordered pair)."
        )

    print("Computing a Gurobi infeasibility report (IIS)...", flush=True)
    try:
        m.computeIIS()
    except gp.GurobiError as error:
        print(f"Gurobi could not compute an IIS ({error}).")
        return

    if m.IISMinimal:
        print("\nConflicting constraints and variable bounds in one IIS")
    else:
        print("\nConflicting constraints and variable bounds found before IIS computation stopped")

    for constraint in m.getConstrs():
        if constraint.IISConstr:
            print(f"  {constraint.ConstrName}")

    for var in m.getVars():
        if var.IISLB:
            print(f"  {var.VarName} >= {var.LB:g} (lower bound)")
        if var.IISUB:
            print(f"  {var.VarName} <= {var.UB:g} (upper bound)")

    report_path = Path("schedule_infeasibility.ilp").resolve()
    m.write(str(report_path))
    print(f"Infeasibility report saved to {report_path}")


def pretty_print(schedule, sequences, *, status, objective, objective_terms):
    """Print the objective, fixtures by round, and consecutive games by team."""
    status_label = {
        GRB.OPTIMAL: "Optimal",
        GRB.TIME_LIMIT: "Time limit reached (feasible schedule)",
        GRB.SUBOPTIMAL: "Suboptimal (feasible schedule)",
    }.get(status, str(status))

    print("\nSchedule result")
    print(f"  Status      {status_label}")
    print(f"  Objective   {objective:,.2f}")
    print(f"  Fixtures    {len(schedule):,} matches in {schedule['round'].nunique()} rounds")

    print("\nObjective breakdown")
    for label, contribution, detail in objective_terms:
        print(f"  {label:<20} {contribution:+z12,.2f}  {detail}".rstrip())

    fixture_labels = {
        "home": "Home",
        "away": "Away",
        "attractiveness": "Attractiveness",
        "rivalry": "Rivalry",
        "distance_km": "Distance (km)",
    }
    for round_number, matches in schedule.groupby("round"):
        print(f"\nRound {round_number}")
        table = matches[list(fixture_labels)].rename(columns=fixture_labels)
        print(table.to_string(index=False, formatters={
            "Attractiveness": "{:.3f}".format,
            "Rivalry": "{:g}".format,
            "Distance (km)": "{:,.1f}".format,
        }))

    print("\nConsecutive games by team")
    print(sequences.sort_values("Team").to_string(index=False, formatters={
        "Home-home": "{:.0f}".format,
        "Away-away": "{:.0f}".format,
    }))


def model(away_split_weight, travel_split_weight):
    # ============================================================
    # 1. LOAD DATA
    # ============================================================

    test_file_2022 = DATA_DIR / "Model Test Sets" / "test_file2022.csv"
    rivalry_file = DATA_DIR / "rivalries.csv"

    with open(test_file_2022, "r", encoding="utf-8") as f:
        for i, line in enumerate(f, start=1):
            if 20 <= i <= 32:
                print(i, repr(line))
    
    teams_df = pd.read_csv(test_file_2022)
    riv_df   = pd.read_csv(rivalry_file).rename(
        columns={"team_id": "team_a", "rival_team_id": "team_b"}
    )

    team_ids  = teams_df["team_id"].tolist()
    names     = dict(zip(teams_df["team_id"], teams_df["team_name"]))
    wrr       = dict(zip(teams_df["team_id"], teams_df["win_ratio_recency"]))
    placement = dict(zip(teams_df["team_id"], teams_df["rank"]))
    lat       = dict(zip(teams_df["team_id"], teams_df["latitude"]))
    lon       = dict(zip(teams_df["team_id"], teams_df["longitude"]))
    #region    = dict(zip(teams_df["team_id"], teams_df["region"]))

    n = len(team_ids)
    if n % 2 != 0:
        raise ValueError("Need an even number of teams for everyone to play each round.")

    # Each team plays every opponent twice, once at home and once away.
    rounds = list(range(1, 2 * (n - 1) + 1))

    # ============================================================
    # 2. DISTANCES
    # ============================================================
    dist = {(i, j): haversine(lat[i], lon[i], lat[j], lon[j])
            for i in team_ids for j in team_ids if i != j}

    # ============================================================
    # 3. ATTRACTIVENESS a[i,j]  (form + rivalry)
    # ============================================================
    rivalry = {(i, j): 0.0 for i in team_ids for j in team_ids if i != j}
    for _, r in riv_df.iterrows():
        rivalry[(r.team_a, r.team_b)] = float(r.intensity)
        rivalry[(r.team_b, r.team_a)] = float(r.intensity)

    max_wrr = max(wrr[t] for t in team_ids)
    W_FORM, W_RIV = 1.0, 2.0
    a = {}
    for i in team_ids:
        for j in team_ids:
            if i == j:
                continue
            form_score = (wrr[i] + wrr[j]) / (2 * max_wrr)
            a[i, j] = W_FORM * form_score + W_RIV * (rivalry[i, j] / 10.0)

    # ============================================================
    # 4. MODEL
    # ============================================================
    m = gp.Model("SoccerScheduling_Max")
    m.Params.TimeLimit = 300
    m.Params.MIPGap    = 0.01

    # Core: x[i,j,k] = 1 if team i hosts j in round k
    x = m.addVars(
        [(i, j, k) for i in team_ids for j in team_ids if i != j for k in rounds],
        vtype=GRB.BINARY, name="x"
    )

    # ============================================================
    # 5. AUXILIARY VARIABLES  ( y, z, t)
    # ============================================================
    # y[i,k] = consec_home[i,k] = 1 if i plays at home in BOTH k and k+1
    # z[i,k] = consec_away[i,k] = 1 if i plays away in BOTH k and k+1
    consec_home = m.addVars(
        [(i, k) for i in team_ids for k in rounds if k + 1 in rounds],
        vtype=GRB.BINARY, name="y_consec_home"
    )
    consec_away = m.addVars(
        [(i, k) for i in team_ids for k in rounds if k + 1 in rounds],
        vtype=GRB.BINARY, name="z_consec_away"
    )

    # t[i,j,k] = travel distance incurred when i hosts j in round k
    # (continuous, non-negative; zero if match not played)
    t = m.addVars(
        [(i, j, k) for i in team_ids for j in team_ids if i != j for k in rounds],
        lb=0.0, vtype=GRB.CONTINUOUS, name="t"
    )

    # ============================================================
    # 6. CORE CONSTRAINTS
    # ============================================================
    # (C1) Each team plays exactly once per round
    for i in team_ids:
        for k in rounds:
            m.addConstr(
                gp.quicksum(x[i, j, k] + x[j, i, k]
                            for j in team_ids if j != i) == 1,
                name=f"one_match_{i}_{k}")

    # (C2) Each ordered pair (i home, j away) exactly once
    for i in team_ids:
        for j in team_ids:
            if i != j:
                m.addConstr(
                    gp.quicksum(x[i, j, k] for k in rounds) == 1,
                    name=f"pair_{i}_{j}")

    # (C3) Security: same-city teams cannot both be home in same round
    city_groups = teams_df.groupby("city")["team_id"].apply(list).to_dict()
    for city, members in city_groups.items():
        if len(members) > 1:
            for k in rounds:
                m.addConstr(
                    gp.quicksum(x[i, j, k]
                                for i in members
                                for j in team_ids if j != i) <= 1,
                    name=f"security_{city}_{k}")

    # (C4) Cash-flow: at least one home game in any 3 consecutive rounds
    for i in team_ids:
        for k in rounds:
            window = [k, k + 1, k + 2]
            if all(w in rounds for w in window):
                m.addConstr(
                    gp.quicksum(x[i, j, w]
                                for j in team_ids if j != i
                                for w in window) >= 1,
                    name=f"cashflow_{i}_{k}")

    # (C5) Avoid back-to-back vs top-K (by last season placement)
    TOP_K = 3
    top_tier = sorted(team_ids, key=lambda tt: placement[tt])[:TOP_K]
    for i in team_ids:
        if i in top_tier:
            continue
        for k in rounds:
            if k + 1 in rounds:
                this_k = gp.quicksum(x[j, i, k]   + x[i, j, k]   for j in top_tier)
                next_k = gp.quicksum(x[j, i, k+1] + x[i, j, k+1] for j in top_tier)
                m.addConstr(this_k + next_k <= 1, name=f"avoid_top_{i}_{k}")

    # ============================================================
    # 7. LINKING CONSTRAINTS FOR y, z, t
    # ============================================================
    # Home indicator per (i,k)
    home_now   = lambda i, k: gp.quicksum(x[i, j, k] for j in team_ids if j != i)
    away_now   = lambda i, k: gp.quicksum(x[j, i, k] for j in team_ids if j != i)

    # y[i,k] = 1  ⇔  i home in k AND i home in k+1
    for i in team_ids:
        for k in rounds:
            if k + 1 in rounds:
                m.addConstr(consec_home[i, k] <= home_now(i, k),
                            name=f"consec_home_first_{i}_{k}")
                m.addConstr(consec_home[i, k] <= home_now(i, k + 1),
                            name=f"consec_home_next_{i}_{k}")
                m.addConstr(consec_home[i, k] >= home_now(i, k) + home_now(i, k + 1) - 1,
                            name=f"consec_home_both_{i}_{k}")

    # z[i,k] = 1  ⇔  i away in k AND i away in k+1
    for i in team_ids:
        for k in rounds:
            if k + 1 in rounds:
                m.addConstr(consec_away[i, k] <= away_now(i, k),
                            name=f"consec_away_first_{i}_{k}")
                m.addConstr(consec_away[i, k] <= away_now(i, k + 1),
                            name=f"consec_away_next_{i}_{k}")
                m.addConstr(consec_away[i, k] >= away_now(i, k) + away_now(i, k + 1) - 1,
                            name=f"consec_away_both_{i}_{k}")

    # t[i,j,k] >= dist[i,j] * x[i,j,k]   (pay distance when the match is played)
    # Since we MINIMIZE the penalty (i.e. subtract lam*t), and t is continuous >= 0,
    # the solver will drive t to the smallest feasible value → t = dist[i,j]*x[i,j,k].
    for i in team_ids:
        for j in team_ids:
            if i != j:
                for k in rounds:
                    m.addConstr(t[i, j, k] >= dist[i, j] * x[i, j, k],
                                name=f"travel_link_{i}_{j}_{k}")

    # ============================================================
    # 8. OBJECTIVE
    # ============================================================
    # Weights

    # matches user-side value to actual weight for model to use
    travel_weight_mappings = {1: 0.0005, 2: 0.0006, 3: 0.0007, 4: 0.0008, 5: 0.0009, 6: 0.001, 7: 0.0011, 
                              8: 0.0012, 9: 0.0013, 10: 0.0014, 11: 0.0015}

    # weights between 3-5 from user side, no need to perform conversion
    P_AWAY    = away_split_weight      # P: penalty per consecutive same-venue sequence

    LAMBDA    = travel_weight_mappings[travel_split_weight]    # λ: weight on travel distance
    # (λ is small because distances are in km, whereas a-values are O(1) and
    #  consec counts are small integers. Tune per your report.)

    print("TRAVEL WEIGHT!!", LAMBDA)
    attractiveness = gp.quicksum(
        a[i, j] * x[i, j, k]
        for i in team_ids for j in team_ids if i != j for k in rounds
    )

    consec_penalty = gp.quicksum(
        consec_home[i, k] + consec_away[i, k]
        for i in team_ids for k in rounds if k + 1 in rounds
    )

    travel = gp.quicksum(
        t[i, j, k]
        for i in team_ids for j in team_ids if i != j for k in rounds
    )

    m.setObjective(
        attractiveness - P_AWAY * consec_penalty - LAMBDA * travel,
        GRB.MAXIMIZE)

    # ============================================================
    # 9. SOLVE
    # ============================================================
    m.optimize()
    if m.Status == GRB.INF_OR_UNBD:
        m.Params.DualReductions = 0
        m.reset()
        m.optimize()

    # ============================================================
    # 10. EXPORT & REPORT
    # ============================================================
    if m.Status == GRB.INFEASIBLE:
        report_infeasibility(m, n, len(rounds))
    elif m.Status in (GRB.OPTIMAL, GRB.TIME_LIMIT, GRB.SUBOPTIMAL) and m.SolCount:
        attract_val = sum(a[i, j] * x[i, j, k].X
                        for i in team_ids for j in team_ids if i != j
                        for k in rounds)
        travel_val  = sum(t[i, j, k].X
                        for i in team_ids for j in team_ids if i != j
                        for k in rounds)

        sched = []
        for k in rounds:
            for i in team_ids:
                for j in team_ids:
                    if i != j and x[i, j, k].X > 0.5:
                        sched.append({
                            "round": k,
                            "home": names[i],
                            "away": names[j],
                            "attractiveness": round(a[i, j], 3),
                            "rivalry": rivalry[i, j],
                            "distance_km": round(dist[i, j], 1),
                        })

        result_file = "schedule_output_" + str(P_AWAY) + '_' + str(LAMBDA) + '.csv' 
        RESULT_FILE_PATH = RESULTS_FOLDER / result_file
        out = pd.DataFrame(sched).sort_values(["round", "home"])
        out.to_csv(RESULT_FILE_PATH, index=False)

        sequences = pd.DataFrame([
            {
                "Team": names[i],
                "Home-home": sum(consec_home[i, k].X for k in rounds if k + 1 in rounds),
                "Away-away": sum(consec_away[i, k].X for k in rounds if k + 1 in rounds),
            }
            for i in team_ids
        ])
        sequence_count = sequences[["Home-home", "Away-away"]].to_numpy().sum()
        pretty_print(
            out,
            sequences,
            status=m.Status,
            objective=m.ObjVal,
            objective_terms=[
                ("Attractiveness", attract_val, ""),
                ("Consecutive penalty", -P_AWAY * sequence_count, f"({sequence_count:.0f} pairs)"),
                ("Travel penalty", -LAMBDA * travel_val, f"({travel_val:,.0f} km)"),
            ],
        )
    else:
        print(f"No solution found. Gurobi status = {m.Status}")


if __name__ == "__main__":
    # Weights that can be inputted to the model
    # 1 -- Away Split Weight: 3, 4, 5
    # Travel Weight: 1-11

    print('Batch #1')
    model(3,1)
    model(3,2)
    model(3,3)
    model(3,4)
    model(3,5)
    model(3,6)
    model(3,7)
    model(3,8)
    model(3,9)
    model(3,10)
    model(3,11)
    print('Batch #1 Complete!! ====================================')

    print('Batch #2')
    model(4,1)
    model(4,2)
    model(4,3)
    model(4,4)
    model(4,5)
    model(4,6)
    model(4,7)
    model(4,8)
    model(4,9)
    model(4,10)
    model(4,11)
    print('Batch #2 Complete!! ====================================')

    print('Batch #3')
    model(5,1)
    model(5,2)
    model(5,3)
    model(5,4)
    model(5,5)
    model(5,6)
    model(5,7)
    model(5,8)
    model(5,9)
    model(5,10)
    model(5,11)
    print('Batch #3 Complete!! ====================================')
