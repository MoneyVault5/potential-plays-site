"""Opponent-adjusted power ratings for football (NFL / NCAA).

Model (per game, two rows -- one per team's points scored)::

    home_points = mu + hfa * is_home_site
                     + rest_coef * (home_rest - away_rest)
                     + off[home] - def[away] + eps
    away_points = mu + rest_coef * (away_rest - home_rest)
                     + off[away] - def[home] + eps

``off[t]`` is team t's offensive strength (points above league average),
``def[t]`` its defensive strength (points prevented, so it enters with a
minus sign for the opponent's score). A team's overall strength is
``off[t] + def[t]``: the projected margin for H hosting A is
``hfa + (off[H] + def[H]) - (off[A] + def[A])``. Ratings are fit by weighted ridge
least squares over a training window. Games are recency-weighted
(half-life configurable, default 2 seasons) and the ridge pulls ratings
toward 0 (league average), which also resolves the off/def degeneracy
(sum off = sum def = 0 is enforced implicitly by the ridge).

Pure standard library -- no third-party dependencies -- so the module
runs anywhere Python 3.10+ runs and results are bit-for-bit reproducible
from the pinned data snapshot.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

# Unknown layout: [mu, hfa, rest_coef, off_0..off_{n-1}, def_0..def_{n-1}]
MU, HFA, REST = 0, 1, 2


@dataclass
class Ratings:
    """Fitted ratings for one training window."""

    teams: list[str]
    mu: float                      # league-average points per team-game
    hfa: float                     # home-field advantage in points
    rest_coef: float               # points per extra rest day
    off: dict[str, float] = field(default_factory=dict)
    defense: dict[str, float] = field(default_factory=dict)
    sigma_margin: float = 0.0      # residual std of (actual - predicted) margin
    sigma_total: float = 0.0       # residual std of (actual - predicted) total
    n_games: int = 0
    train_through: str = ""        # latest gameday included (ISO date)

    def projected_scores(self, home: str, away: str,
                         home_rest: float = 7.0, away_rest: float = 7.0,
                         neutral_site: bool = False) -> tuple[float, float]:
        """Projected (home_points, away_points) for a matchup."""
        hfa = 0.0 if neutral_site else self.hfa
        rest = self.rest_coef * (home_rest - away_rest)
        home_pts = (self.mu + hfa + rest
                    + self.off.get(home, 0.0) - self.defense.get(away, 0.0))
        away_pts = (self.mu - rest
                    + self.off.get(away, 0.0) - self.defense.get(home, 0.0))
        return home_pts, away_pts

    def projected_margin(self, home: str, away: str, **kw) -> float:
        """Projected home margin (positive => home team wins)."""
        h, a = self.projected_scores(home, away, **kw)
        return h - a

    def projected_total(self, home: str, away: str, **kw) -> float:
        h, a = self.projected_scores(home, away, **kw)
        return h + a


def _solve_linear(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting (dense, small n)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            raise ValueError("singular system")
        m[col], m[piv] = m[piv], m[col]
        pivval = m[col][col]
        for r in range(col + 1, n):
            factor = m[r][col] / pivval
            if factor == 0.0:
                continue
            for c in range(col, n + 1):
                m[r][c] -= factor * m[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        s = m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))
        x[r] = s / m[r][r]
    return x


def fit_ratings(games: list[dict], teams: list[str],
                half_life_days: float = 730.0,
                ridge: float = 5.0,
                ref_date: str | None = None) -> Ratings:
    """Fit ratings from a list of completed games.

    Each game dict needs: ``home_team``, ``away_team``, ``home_score``,
    ``away_score``, ``gameday`` (ISO date), ``location`` (``"Home"`` for a
    true home game, anything else treated as neutral), ``home_rest`` and
    ``away_rest`` (days; missing/blank defaults to 7).

    ``ref_date`` is the date weights are measured from (default: latest
    gameday in ``games``). Older games decay with the given half-life.
    """
    from datetime import date

    team_idx = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    k = 3 + 2 * n  # unknowns

    def parse(d: str) -> date:
        y, mo, dy = d.split("-")
        return date(int(y), int(mo), int(dy))

    if ref_date is None:
        ref = max(parse(g["gameday"]) for g in games)
    else:
        ref = parse(ref_date)

    # Normal equations A^T W A x = A^T W y, accumulated sparsely.
    # Each scoring row has <= 6 nonzeros, so accumulate only those pairs.
    ata = [[0.0] * k for _ in range(k)]
    atb = [0.0] * k

    def add_row(entries: list[tuple[int, float]], y: float, w: float) -> None:
        for i, vi in entries:
            atb[i] += w * vi * y
            row = ata[i]
            for j, vj in entries:
                row[j] += w * vi * vj

    def rest_of(g: dict, key: str) -> float:
        raw = (g.get(key) or "").strip()
        try:
            return float(raw)
        except ValueError:
            return 7.0

    train_through = ""
    for g in games:
        if g["home_team"] not in team_idx or g["away_team"] not in team_idx:
            continue
        age_days = (ref - parse(g["gameday"])).days
        w = 0.5 ** (age_days / half_life_days)
        hi, ai = team_idx[g["home_team"]], team_idx[g["away_team"]]
        neutral = (g.get("location") or "").strip() != "Home"
        hfa_val = 0.0 if neutral else 1.0
        rest_diff = rest_of(g, "home_rest") - rest_of(g, "away_rest")
        home_row = [(MU, 1.0), (HFA, hfa_val), (REST, rest_diff),
                    (3 + hi, 1.0), (3 + n + ai, -1.0)]
        away_row = [(MU, 1.0), (REST, -rest_diff),
                    (3 + ai, 1.0), (3 + n + hi, -1.0)]
        add_row(home_row, float(g["home_score"]), w)
        add_row(away_row, float(g["away_score"]), w)
        if g["gameday"] > train_through:
            train_through = g["gameday"]

    # Ridge: pull off/def toward league average (0); leave mu/hfa/rest
    # almost unpenalised (tiny stabiliser only).
    for i in range(3, k):
        ata[i][i] += ridge
    for i in range(3):
        ata[i][i] += 1e-6

    beta = _solve_linear(ata, atb)
    off = {t: beta[3 + i] for i, t in enumerate(teams)}
    defense = {t: beta[3 + n + i] for i, t in enumerate(teams)}

    ratings = Ratings(teams=teams, mu=beta[MU], hfa=beta[HFA],
                      rest_coef=beta[REST], off=off, defense=defense,
                      n_games=len(games), train_through=train_through)

    # In-sample residual sigmas (used for outcome distributions).
    margins, totals = [], []
    for g in games:
        if g["home_team"] not in team_idx or g["away_team"] not in team_idx:
            continue
        neutral = (g.get("location") or "").strip() != "Home"
        pm = ratings.projected_margin(
            g["home_team"], g["away_team"],
            home_rest=rest_of(g, "home_rest"),
            away_rest=rest_of(g, "away_rest"), neutral_site=neutral)
        pt = ratings.projected_total(
            g["home_team"], g["away_team"],
            home_rest=rest_of(g, "home_rest"),
            away_rest=rest_of(g, "away_rest"), neutral_site=neutral)
        margins.append((float(g["home_score"]) - float(g["away_score"])) - pm)
        totals.append((float(g["home_score"]) + float(g["away_score"])) - pt)
    if margins:
        ratings.sigma_margin = math.sqrt(
            sum(e * e for e in margins) / len(margins))
        ratings.sigma_total = math.sqrt(
            sum(e * e for e in totals) / len(totals))
    return ratings
