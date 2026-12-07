# Six-team soccer schedule optimizer

Gurobi schedules Audax Italiano, Cobresal, Colo-Colo, Coquimbo Unido, Deportes Iquique, and Universidad de Chile in a single round robin. The season has 15 matches over five rounds.

## Decision variables

All decision variables are binary. The streak variables cover the four transitions between rounds.

- $x_{ijk}$ is 1 if team $i$ hosts team $j$ in round $k$, and 0 otherwise.
- $y_{ik}$ is 1 if team $i$ plays at home in both rounds $k$ and $k+1$.
- $z_{ik}$ is 1 if team $i$ plays away in both rounds $k$ and $k+1$.

## Objective

Maximize fixture attractiveness and host preference, minus the penalty for consecutive home or away matches.

$$
\max \quad
\sum_{i\ne j,\,k} \bigl[b_{ij}+\eta(q_i-q_j)\bigr]x_{ijk}
-
P\sum_{i,\,k=1}^{4}(y_{ik}+z_{ik}).
$$

- $b_{ij}$ adds the two teams' average normalized recent form, average normalized rank points, and $0.2$ times the rivalry score. The Colo-Colo–Universidad de Chile rivalry scores 5. Every other pairing scores 1.
- $q_i$ is the average of team $i$'s normalized recent form and rank points. The host-preference weight $\eta$ rewards the higher-appeal team for hosting.
- The consecutive-game weight $P$ penalizes every pair of back-to-back home matches or back-to-back away matches.

Recent form is each team's recent win ratio divided by the highest ratio in the roster. Rank points scale from 0 for the worst rank to 1 for the best.

Every pair plays once, so the base attractiveness total is fixed. Host preference and the consecutive-game penalty determine how feasible schedules are scored. Travel distance is calculated after the solve for reporting.

## Constraints

- Each pair of teams meets exactly once, with either team allowed to host.
- Each team plays exactly once per round, so every round has three matches.
- Each team hosts two or three matches over the season and hosts at least once in every three consecutive rounds.
- At most one team with the same city value in the roster can host in a given round.
- Colo-Colo and Universidad de Chile must meet in the selected derby round.
- The streak indicators equal 1 exactly when the corresponding two rounds are both home or both away for that team.
