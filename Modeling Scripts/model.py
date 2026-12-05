import math
import pandas as pd
import gurobipy as gp
from gurobipy import GRB
from pathlib import Path

# Project File Paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEAMS_DATA = PROJECT_ROOT/ "Data" / "teams.csv"

def load_data():
    # ============================================================
    # 1. LOAD DATA
    # ============================================================
    teams_df = pd.read_csv(TEAMS_DATA)
    #riv_df   = pd.read_csv("rivalries.csv")

    print(teams_df.head())

    """
    team_ids  = teams_df["team_id"].tolist()
    names     = dict(zip(teams_df["team_id"], teams_df["team_name"]))
    wrr       = dict(zip(teams_df["team_id"], teams_df["win_ratio_recency"]))
    placement = dict(zip(teams_df["team_id"], teams_df["last_placement"]))
    lat       = dict(zip(teams_df["team_id"], teams_df["latitude"]))
    lon       = dict(zip(teams_df["team_id"], teams_df["longitude"]))
    region    = dict(zip(teams_df["team_id"], teams_df["region"]))

    n = len(team_ids)
    if n % 2 != 0:
        raise ValueError("Need even teams for a single round-robin.")
    rounds = list(range(1, n))        # k
    half   = len(rounds) // 2
    """

if __name__ == "__main__":
    load_data()