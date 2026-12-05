# Forecast Engine — Potential Plays (isolated, NOT production)

Research-grade NFL pregame forecasting module. It lives in its own
directory, touches **no** live site files (`index.html`,
`sports-scores.js`, `live-props.js`, `sw.js`), makes no network calls
at runtime, places no wagers, and is not deployed anywhere. Review is
required before any production use.

## What it does

1. **Opponent-adjusted power ratings** (`ratings.py`) — least-squares
   offensive/defensive ratings per team with league mean, home-field
   advantage and a rest-days coefficient, fit on completed games with
   recency weighting (2-season half-life) and a ridge toward league
   average.
2. **Pregame forecasts** (`forecast.py`) — projected scores, spread and
   total; Normal outcome distributions from in-sample residual sigma;
   home-win, cover and over/under probabilities.
3. **Market comparison** — nflverse `spread_line` / `total_line` as the
   market baseline; moneyline vig removed by proportional
   normalisation; hypothetical expected value shown against the
   vig-free price only.
4. **Walk-forward backtest** (`backtest.py`) — chronological, no
   leakage: ratings for a week are fit only on games played strictly
   before that week. Reports spread/total MAE vs market, Brier score,
   calibration deciles, and hypothetical paper moneyline ROI with a
   95% confidence interval.

## Data

`data/nfl_games.csv` — nflverse nfldata `games.csv` snapshot (public,
free, no key), fetched by `fetch_data.py`, which validates the schema
and writes a SHA-256 sidecar. 7,147 completed regular-season games,
1999–2026 (through 2026-12-03), all with spread and total lines;
moneylines for 5,245 of them.

## Run it

```bash
python3 forecast-engine/fetch_data.py        # refresh + validate snapshot
python3 -m unittest discover -s forecast-engine/tests -v
python3 forecast-engine/backtest.py --seasons 2015-2025
```

The backtest writes `evaluation-report.md` with the real numbers.

## Known gaps (honest, not hidden)

- **Market line provenance.** The dataset carries one line per game
  (`spread_line` / `total_line` as published by nflverse). Whether
  that is an opening or closing line is not documented in the file, so
  the report labels it "nflverse line" and does **not** claim an
  opening-vs-closing comparison. A timestamped odds feed (e.g. The
  Odds API, paid above the free tier) is needed for that.
- **NCAA.** The engine is league-agnostic (it takes any games CSV in
  the same shape), but there is no free reproducible NCAA
  scores-plus-lines dataset: CollegeFootballData.com requires an API
  key, and scraping ESPN is fragile and unlicensed. NCAA validation
  is therefore **not done**; the data contract is documented in
  `data/SOURCES.md`.
- **Injuries / weather / venue.** Home-field, rest days and
  neutral-site flags are modelled. Temperature, wind, roof and surface
  are in the data file but not yet modelled; there is no licensed
  injury feed (timestamped injury inputs would need a paid source or
  a manual feed Marquis approves).
- **No claimed edge.** The paper ROI is reported with its confidence
  interval; if the interval includes zero, no edge is established.
  Nothing here recommends a bet.

## Architecture note (from inspecting the live site)

Potential Plays is a static GitHub Pages site: `index.html` plus
`sports-scores.js` (ESPN score display) and `live-props.js`, no
backend, no build step. That is why this module is standalone Python
with no site integration — any future display integration needs a
separate review and Marquis's approval, per the standing rule that
Potential Plays production code never changes without his explicit yes.
