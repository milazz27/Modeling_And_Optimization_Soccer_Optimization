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


def haversine(la1, lo1, la2, lo2):
    R = 6371.0
    p1, p2 = math.radians(la1), math.radians(la2)
    dp = math.radians(la2 - la1)
    dl = math.radians(lo2 - lo1)
    a2 = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2 * R * math.asin(math.sqrt(a2))


def model():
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
        raise ValueError("Need even teams for a single round-robin.")
    rounds = list(range(1, n))        # k
    half   = len(rounds) // 2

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
                m.addConstr(consec_home[i, k] <= home_now(i, k))
                m.addConstr(consec_home[i, k] <= home_now(i, k + 1))
                m.addConstr(consec_home[i, k] >= home_now(i, k) + home_now(i, k + 1) - 1)

    # z[i,k] = 1  ⇔  i away in k AND i away in k+1
    for i in team_ids:
        for k in rounds:
            if k + 1 in rounds:
                m.addConstr(consec_away[i, k] <= away_now(i, k))
                m.addConstr(consec_away[i, k] <= away_now(i, k + 1))
                m.addConstr(consec_away[i, k] >= away_now(i, k) + away_now(i, k + 1) - 1)

    # t[i,j,k] >= dist[i,j] * x[i,j,k]   (pay distance when the match is played)
    # Since we MINIMIZE the penalty (i.e. subtract lam*t), and t is continuous >= 0,
    # the solver will drive t to the smallest feasible value → t = dist[i,j]*x[i,j,k].
    for i in team_ids:
        for j in team_ids:
            if i != j:
                for k in rounds:
                    m.addConstr(t[i, j, k] >= dist[i, j] * x[i, j, k])

    # ============================================================
    # 8. OBJECTIVE
    # ============================================================
    # Weights
    P_AWAY    = 5.0      # P: penalty per consecutive same-venue sequence
    LAMBDA    = 0.001    # λ: weight on travel distance
    # (λ is small because distances are in km, whereas a-values are O(1) and
    #  consec counts are small integers. Tune per your report.)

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

    # ============================================================
    # 10. EXPORT & REPORT
    # ============================================================
    if m.Status in (GRB.OPTIMAL, GRB.TIME_LIMIT, GRB.SUBOPTIMAL):
        print(f"\nStatus: {m.Status}   Objective: {m.ObjVal:,.2f}")

        attract_val = sum(a[i, j] * x[i, j, k].X
                        for i in team_ids for j in team_ids if i != j
                        for k in rounds)
        penalty_val = sum(consec_home[i, k].X + consec_away[i, k].X
                        for i in team_ids for k in rounds if k + 1 in rounds)
        travel_val  = sum(t[i, j, k].X
                        for i in team_ids for j in team_ids if i != j
                        for k in rounds)

        print(f"  Attractiveness term:  +{attract_val:,.2f}")
        print(f"  Consecutive penalty:  -{P_AWAY * penalty_val:,.2f}  "
            f"(raw count = {penalty_val:.0f})")
        print(f"  Travel penalty:       -{LAMBDA * travel_val:,.2f}  "
            f"(raw km = {travel_val:,.0f})")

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

        out = pd.DataFrame(sched).sort_values(["round", "home"])
        out.to_csv("schedule_output.csv", index=False)
        print("\n" + out.to_string(index=False))

        # Consecutive-sequence breakdown per team
        print("\n" + "=" * 60)
        print("CONSECUTIVE SEQUENCES PER TEAM")
        print("=" * 60)
        for i in team_ids:
            ch = sum(consec_home[i, k].X for k in rounds if k + 1 in rounds)
            ca = sum(consec_away[i, k].X for k in rounds if k + 1 in rounds)
            print(f"  {names[i]:30s}  home-home: {ch:2.0f}   away-away: {ca:2.0f}")
    else:
        print(f"No solution found. Gurobi status = {m.Status}")

if __name__ == "__main__":
    model()
