# Data sources

## NFL (validated, in use)

- **nflverse nfldata `games.csv`** — public GitHub raw file, free, no
  key: `https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv`
- Snapshot: `nfl_games.csv` (+ `nfl_games.csv.sha256` sidecar).
  7,147 completed regular-season games, seasons 1999–2026, through
  2026-12-03. Every game carries `spread_line` and `total_line`;
  moneylines for 5,245 games; temp/wind for 5,026 games.
- Refresh: `python3 forecast-engine/fetch_data.py` (validates schema,
  refuses to write on drift).

## NCAA (not yet sourced — documented gap)

To validate the same engine on NCAA football, a dataset must provide,
per game: season, week, gameday, home/away team, final scores,
location/neutral flag, and a timestamped spread + total line.
Candidate sources, none yet wired (each needs Marquis's review before
any paid tier or key is created):

- **CollegeFootballData.com** — free tier exists but requires a
  personal API key; lines endpoint covers spreads/totals.
- **ESPN public scoreboard API** — scores only, no lines; scraping
  terms unclear.
- **The Odds API** — timestamped opening/closing lines for NCAAF and
  NFL, but the free tier (500 credits/mo) does not cover a full
  multi-season backtest; paid tiers start at a monthly fee.

No NCAA numbers appear anywhere in this module's output until a
source above is connected and its coverage is verified.
