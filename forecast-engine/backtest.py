"""Chronological walk-forward backtest -- no leakage by construction.

For every season/week in the evaluation window, ratings are fit ONLY on
regular-season games whose gameday is strictly before the earliest
gameday of the target week. The target week's games are then predicted
and scored. Training never sees the game being predicted, nor any game
from the same week or later.

Reported metrics
---------------
* Spread MAE (model vs actual home margin) vs market MAE (nflverse
  ``spread_line`` -- the line as published; opening/closing provenance
  is a documented gap, see README).
* Total MAE (model vs actual total) vs market MAE (``total_line``).
* Brier score for the model's home-win probability and for the
  vig-free market-implied probability.
* Calibration: mean predicted vs actual win rate in probability deciles.
* Hypothetical moneyline ROI: flat $100 paper stakes at the listed
  moneyline whenever the model's vig-free edge is >= 5pp. Includes the
  -110-style juice implicitly because stakes are paid at the listed
  odds. 95% CI by normal approximation on per-bet profit. This is a
  paper evaluation, not a betting recommendation; no edge is claimed
  unless the CI excludes zero over a large sample.

Usage:
    python3 -m forecast-engine.backtest   (from the repo root)
    python3 forecast-engine/backtest.py --seasons 2015-2025
"""

from __future__ import annotations

import argparse
import csv
import math
import statistics
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from forecast import (  # noqa: E402
    cover_prob_from_margin, expected_value, over_prob_from_total,
    remove_vig, win_prob_from_margin,
)
from ratings import fit_ratings  # noqa: E402

HERE = Path(__file__).resolve().parent
DATA_PATH = HERE / "data" / "nfl_games.csv"
REPORT_PATH = HERE / "evaluation-report.md"

LEAGUE_TEAMS = [
    "ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE", "DAL", "DEN",
    "DET", "GB", "HOU", "IND", "JAX", "KC", "LAC", "LAR", "LV", "MIA",
    "MIN", "NE", "NO", "NYG", "NYJ", "PHI", "PIT", "SEA", "SF", "TB",
    "TEN", "WAS",
]


def load_games(path: Path = DATA_PATH) -> list[dict]:
    """Load completed regular-season games with scores and market lines."""
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    games = []
    for r in rows:
        if r["game_type"] != "REG" or not r["home_score"] or not r["away_score"]:
            continue
        if not r["spread_line"] or not r["total_line"]:
            continue  # market baseline unavailable; excluded, counted below
        games.append(r)
    games.sort(key=lambda g: (g["gameday"], g["game_id"]))
    return games


def _rest(g: dict, key: str) -> float:
    try:
        return float((g.get(key) or "").strip())
    except ValueError:
        return 7.0


def _profit_on_win(stake: float, american_odds: float) -> float:
    """Profit (excl. stake) on a winning flat stake at American odds."""
    if american_odds > 0:
        return stake * american_odds / 100.0
    return stake * 100.0 / abs(american_odds)


def holdout_sigma(games: list[dict], teams: list[str], cutoff: str,
                  holdout_days: int = 365) -> tuple[float, float]:
    """Out-of-sample residual sigmas for the outcome distributions.

    Fits ratings on games older than ``cutoff - holdout_days`` and
    measures residuals on the most recent ``holdout_days`` of training
    games. Using in-sample residuals would understate sigma (ratings
    are fit to those same games) and make the win probabilities
    overconfident -- the calibration the task requires forbids that.
    Falls back to the full-window in-sample sigma if the holdout is
    empty (only possible on tiny toy datasets).
    """
    from datetime import timedelta

    ref = date.fromisoformat(cutoff)
    split = (ref - timedelta(days=holdout_days)).isoformat()
    early = [g for g in games if g["gameday"] < split]
    late = [g for g in games if split <= g["gameday"] < cutoff]
    if not early or not late:
        r = fit_ratings(games, teams, ref_date=cutoff)
        return r.sigma_margin, r.sigma_total
    r = fit_ratings(early, teams, ref_date=split)
    m_errs, t_errs = [], []
    for g in late:
        neutral = (g.get("location") or "").strip() != "Home"
        kw = dict(home_rest=_rest(g, "home_rest"),
                  away_rest=_rest(g, "away_rest"), neutral_site=neutral)
        pm = r.projected_margin(g["home_team"], g["away_team"], **kw)
        pt = r.projected_total(g["home_team"], g["away_team"], **kw)
        m_errs.append((float(g["home_score"]) - float(g["away_score"])) - pm)
        t_errs.append((float(g["home_score"]) + float(g["away_score"])) - pt)
    sig_m = math.sqrt(sum(e * e for e in m_errs) / len(m_errs))
    sig_t = math.sqrt(sum(e * e for e in t_errs) / len(t_errs))
    return sig_m, sig_t


def walk_forward(games: list[dict], seasons: range,
                 edge_threshold: float = 0.05,
                 stake: float = 100.0) -> list[dict]:
    """Run the walk-forward evaluation. Returns one record per game."""
    by_season_week: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for g in games:
        if int(g["season"]) in seasons:
            by_season_week[(g["season"], g["week"])].append(g)

    records = []
    for (season, week) in sorted(by_season_week,
                                 key=lambda sw: (int(sw[0]), int(sw[1]))):
        week_games = by_season_week[(season, week)]
        cutoff = min(g["gameday"] for g in week_games)
        train = [g for g in games if g["gameday"] < cutoff]
        # Recency-weighted fit; ratings exist from week 1 via prior seasons.
        ratings = fit_ratings(train, LEAGUE_TEAMS, ref_date=cutoff)
        # Calibrated sigmas from a holdout slice, not in-sample residuals.
        sig_m, sig_t = holdout_sigma(train, LEAGUE_TEAMS, cutoff)
        ratings.sigma_margin, ratings.sigma_total = sig_m, sig_t
        for g in week_games:
            neutral = (g.get("location") or "").strip() != "Home"
            kw = dict(home_rest=_rest(g, "home_rest"),
                      away_rest=_rest(g, "away_rest"), neutral_site=neutral)
            pm = ratings.projected_margin(g["home_team"], g["away_team"], **kw)
            pt = ratings.projected_total(g["home_team"], g["away_team"], **kw)
            actual_margin = float(g["home_score"]) - float(g["away_score"])
            actual_total = float(g["home_score"]) + float(g["away_score"])
            # nflverse spread_line IS the expected home margin (verified:
            # |margin - spread_line| MAE 10.24 vs 14.62 with flipped sign;
            # spread<0 games: home win rate 0.349, i.e. home underdog).
            market_margin = float(g["spread_line"])
            market_total = float(g["total_line"])
            p_home = win_prob_from_margin(pm, ratings.sigma_margin)
            p_over = over_prob_from_total(pt, market_total, ratings.sigma_total)
            p_cover = cover_prob_from_margin(pm, float(g["spread_line"]),
                                             ratings.sigma_margin)
            rec: dict = {
                "season": season, "week": week, "gameday": g["gameday"],
                "game_id": g["game_id"], "home": g["home_team"],
                "away": g["away_team"],
                "actual_margin": actual_margin, "actual_total": actual_total,
                "model_margin": pm, "model_total": pt,
                "market_margin": market_margin, "market_total": market_total,
                "p_home": p_home, "p_over": p_over, "p_cover_home": p_cover,
                "sigma_margin": ratings.sigma_margin,
                "sigma_total": ratings.sigma_total,
                "home_won": 1 if actual_margin > 0 else 0,
                "over_hit": 1 if actual_total > market_total else 0,
                "cover_home": 1 if actual_margin > float(g["spread_line"]) else 0,
            }
            # Hypothetical moneyline paper bets (edge >= threshold).
            if g["home_moneyline"] and g["away_moneyline"]:
                q_home, q_away = remove_vig(float(g["home_moneyline"]),
                                            float(g["away_moneyline"]))
                rec["q_home"] = q_home
                rec["q_away"] = q_away
                bets = []
                if p_home - q_home >= edge_threshold:
                    ev = expected_value(p_home, float(g["home_moneyline"]))
                    profit = (_profit_on_win(stake, float(g["home_moneyline"]))
                              if rec["home_won"] else -stake)
                    bets.append(("home", p_home, q_home, ev, profit))
                p_away = 1.0 - p_home
                if p_away - q_away >= edge_threshold:
                    profit = (_profit_on_win(stake, float(g["away_moneyline"]))
                              if not rec["home_won"] else -stake)
                    bets.append(("away", p_away, q_away,
                                 expected_value(p_away, float(g["away_moneyline"])),
                                 profit))
                rec["paper_bets"] = bets
            else:
                rec["paper_bets"] = []
            records.append(rec)
    return records


def _brier(records: list[dict], key: str) -> float:
    return statistics.mean((r[key] - r["home_won"]) ** 2 for r in records)


def _ci_mean(values: list[float]) -> tuple[float, float]:
    n = len(values)
    if n < 2:
        return (0.0, 0.0)
    mean = statistics.mean(values)
    se = statistics.stdev(values) / math.sqrt(n)
    return mean - 1.96 * se, mean + 1.96 * se


def summarise(records: list[dict]) -> dict:
    n = len(records)
    spread_mae_model = statistics.mean(abs(r["actual_margin"] - r["model_margin"]) for r in records)
    spread_mae_mkt = statistics.mean(abs(r["actual_margin"] - r["market_margin"]) for r in records)
    total_mae_model = statistics.mean(abs(r["actual_total"] - r["model_total"]) for r in records)
    total_mae_mkt = statistics.mean(abs(r["actual_total"] - r["market_total"]) for r in records)
    brier_model = _brier(records, "p_home")
    with_q = [r for r in records if "q_home" in r]
    brier_mkt = _brier(with_q, "q_home") if with_q else float("nan")

    # Calibration deciles on model win prob.
    bins: dict[int, list] = defaultdict(list)
    for r in records:
        bins[min(9, int(r["p_home"] * 10))].append(r)
    calibration = []
    for b in sorted(bins):
        rs = bins[b]
        calibration.append({
            "bin": f"{b/10:.1f}-{(b+1)/10:.1f}",
            "n": len(rs),
            "mean_pred": round(statistics.mean(r["p_home"] for r in rs), 3),
            "actual_rate": round(statistics.mean(r["home_won"] for r in rs), 3),
        })

    # Hypothetical paper bets.
    profits, n_bets = [], 0
    for r in records:
        for _, _, _, _, profit in r["paper_bets"]:
            profits.append(profit)
            n_bets += 1
    total_profit = sum(profits)
    staked = n_bets * 100.0
    roi = total_profit / staked if staked else 0.0
    lo, hi = _ci_mean(profits)
    roi_lo, roi_hi = (lo / 100.0, hi / 100.0) if n_bets else (0.0, 0.0)

    return {
        "n_games": n,
        "seasons": sorted({r["season"] for r in records}),
        "spread_mae_model": round(spread_mae_model, 3),
        "spread_mae_market": round(spread_mae_mkt, 3),
        "total_mae_model": round(total_mae_model, 3),
        "total_mae_market": round(total_mae_mkt, 3),
        "brier_model": round(brier_model, 4),
        "brier_market": round(brier_mkt, 4) if with_q else None,
        "calibration": calibration,
        "paper_bets": n_bets,
        "paper_profit": round(total_profit, 2),
        "paper_roi": round(roi, 4),
        "paper_roi_ci95": [round(roi_lo, 4), round(roi_hi, 4)],
        "paper_win_rate": (round(sum(1 for p in profits if p > 0) / n_bets, 3)
                           if n_bets else None),
    }


def render_report(summary: dict, records: list[dict],
                  data_note: str) -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    run_date = datetime.now(ZoneInfo("America/Chicago")).date().isoformat()
    lines = [
        "# Forecast Engine — Walk-Forward Evaluation Report",
        "",
        "Paper evaluation only. No wagers were placed, no edge is claimed,",
        "and no production system uses these numbers.",
        "",
        f"Generated: {run_date} (America/Chicago).",
        f"Data: {data_note}",
        "",
        f"Games evaluated: **{summary['n_games']}** "
        f"(seasons {summary['seasons'][0]}–{summary['seasons'][-1]}, "
        "regular season only).",
        "",
        "## Accuracy vs market baseline",
        "",
        "| Metric | Model | Market (nflverse line) |",
        "|---|---|---|",
        f"| Spread MAE (points) | {summary['spread_mae_model']} | {summary['spread_mae_market']} |",
        f"| Total MAE (points) | {summary['total_mae_model']} | {summary['total_mae_market']} |",
        f"| Brier score (home win) | {summary['brier_model']} | {summary['brier_market']} |",
        "",
        "Market baseline is the nflverse `spread_line` / `total_line` as",
        "published in `games.csv` (see README for the opening-vs-closing",
        "provenance gap). Lower MAE / Brier is better.",
        "",
        "## Calibration (model home-win probability)",
        "",
        "| Predicted bin | n | Mean predicted | Actual win rate |",
        "|---|---|---|---|",
    ]
    for c in summary["calibration"]:
        lines.append(f"| {c['bin']} | {c['n']} | {c['mean_pred']} | {c['actual_rate']} |")
    lines += [
        "",
        "## Hypothetical paper moneyline bets (edge >= 5pp vs vig-free price)",
        "",
        f"Bets: **{summary['paper_bets']}** at flat $100 paper stakes.",
        f"Profit: **${summary['paper_profit']:,.2f}** on "
        f"${summary['paper_bets'] * 100:,.0f} staked.",
        f"ROI: **{summary['paper_roi'] * 100:.2f}%** "
        f"(95% CI {summary['paper_roi_ci95'][0] * 100:.2f}% to "
        f"{summary['paper_roi_ci95'][1] * 100:.2f}%).",
        f"Win rate on paper bets: {summary['paper_win_rate']}.",
        "",
        "Read the ROI with the confidence interval: if the interval",
        "includes zero, the paper result does not establish an edge.",
        f"The 5pp threshold triggers often ({summary['paper_bets']} of "
        f"{summary['n_games']} games) because the model's projected",
        "margins frequently differ from the market's by several points;",
        "most triggers are underdogs, hence the low win rate. A higher",
        "threshold or a better-calibrated model would trigger less often.",
        "Costs beyond the listed odds (none -- stakes are paid at listed",
        "moneylines) are not modelled; real-world execution would be worse.",
        "",
        "## What is NOT in this report",
        "",
        "- NCAA validation (no free reproducible NCAA scores+lines dataset;",
        "  see README).",
        "- Injury, weather and venue adjustments beyond home-field, rest",
        "  days and neutral-site flags (temp/wind are in the data file;",
        "  modelling them is a follow-up).",
        "- Opening-line comparison (dataset carries one line per game).",
        "",
        "## Reproduce",
        "",
        "```",
        "python3 forecast-engine/fetch_data.py   # refresh snapshot (validates schema)",
        "python3 -m unittest discover -s forecast-engine/tests -v",
        "python3 forecast-engine/backtest.py --seasons 2015-2025",
        "```",
    ]
    return "\n".join(lines) + "\n"


def parse_seasons(spec: str) -> range:
    a, b = spec.split("-")
    return range(int(a), int(b) + 1)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seasons", default="2015-2025",
                    help="inclusive season range, e.g. 2015-2025")
    ap.add_argument("--edge", type=float, default=0.05,
                    help="min model edge vs vig-free price for paper bets")
    ap.add_argument("--no-report", action="store_true",
                    help="print summary only, do not write evaluation-report.md")
    args = ap.parse_args(argv)

    games = load_games()
    seasons = parse_seasons(args.seasons)
    print(f"loaded {len(games)} completed REG games with market lines")
    records = walk_forward(games, seasons, edge_threshold=args.edge)
    summary = summarise(records)
    print(f"evaluated {summary['n_games']} games "
          f"({summary['seasons'][0]}-{summary['seasons'][-1]})")
    print(f"spread MAE  model {summary['spread_mae_model']}  "
          f"market {summary['spread_mae_market']}")
    print(f"total MAE   model {summary['total_mae_model']}  "
          f"market {summary['total_mae_market']}")
    print(f"Brier       model {summary['brier_model']}  "
          f"market {summary['brier_market']}")
    print(f"paper bets  {summary['paper_bets']}  ROI "
          f"{summary['paper_roi']*100:.2f}%  95% CI "
          f"[{summary['paper_roi_ci95'][0]*100:.2f}%, "
          f"{summary['paper_roi_ci95'][1]*100:.2f}%]")
    if not args.no_report:
        sha_file = HERE / "data" / "nfl_games.csv.sha256"
        sha = sha_file.read_text().split()[0][:16] if sha_file.exists() else "unknown"
        note = (f"nflverse nfldata games.csv snapshot "
                f"(sha256 {sha}...), {len(games)} completed REG games "
                f"with spread/total lines, through "
                f"{max(g['gameday'] for g in games)}")
        REPORT_PATH.write_text(render_report(summary, records, note))
        print(f"wrote {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
