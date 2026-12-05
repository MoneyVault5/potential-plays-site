# Forecast Engine — Walk-Forward Evaluation Report

Paper evaluation only. No wagers were placed, no edge is claimed,
and no production system uses these numbers.

Generated: 2026-12-05 (America/Chicago).
Data: nflverse nfldata games.csv snapshot (sha256 1cc7c69bcd6eae5b...), 7147 completed REG games with spread/total lines, through 2026-12-03

Games evaluated: **2895** (seasons 2015–2025, regular season only).

## Accuracy vs market baseline

| Metric | Model | Market (nflverse line) |
|---|---|---|
| Spread MAE (points) | 10.539 | 9.818 |
| Total MAE (points) | 10.886 | 10.426 |
| Brier score (home win) | 0.2325 | 0.2124 |

Market baseline is the nflverse `spread_line` / `total_line` as
published in `games.csv` (see README for the opening-vs-closing
provenance gap). Lower MAE / Brier is better.

## Calibration (model home-win probability)

| Predicted bin | n | Mean predicted | Actual win rate |
|---|---|---|---|
| 0.1-0.2 | 1 | 0.197 | 0 |
| 0.2-0.3 | 72 | 0.267 | 0.25 |
| 0.3-0.4 | 280 | 0.361 | 0.393 |
| 0.4-0.5 | 646 | 0.454 | 0.415 |
| 0.5-0.6 | 845 | 0.553 | 0.554 |
| 0.6-0.7 | 701 | 0.646 | 0.645 |
| 0.7-0.8 | 300 | 0.736 | 0.71 |
| 0.8-0.9 | 50 | 0.829 | 0.92 |

## Hypothetical paper moneyline bets (edge >= 5pp vs vig-free price)

Bets: **2083** at flat $100 paper stakes.
Profit: **$-12,738.22** on $208,300 staked.
ROI: **-6.12%** (95% CI -12.38% to 0.15%).
Win rate on paper bets: 0.345.

Read the ROI with the confidence interval: if the interval
includes zero, the paper result does not establish an edge.
The 5pp threshold triggers often (2083 of 2895 games) because the model's projected
margins frequently differ from the market's by several points;
most triggers are underdogs, hence the low win rate. A higher
threshold or a better-calibrated model would trigger less often.
Costs beyond the listed odds (none -- stakes are paid at listed
moneylines) are not modelled; real-world execution would be worse.

## What is NOT in this report

- NCAA validation (no free reproducible NCAA scores+lines dataset;
  see README).
- Injury, weather and venue adjustments beyond home-field, rest
  days and neutral-site flags (temp/wind are in the data file;
  modelling them is a follow-up).
- Opening-line comparison (dataset carries one line per game).

## Reproduce

```
python3 forecast-engine/fetch_data.py   # refresh snapshot (validates schema)
python3 -m unittest discover -s forecast-engine/tests -v
python3 forecast-engine/backtest.py --seasons 2015-2025
```
