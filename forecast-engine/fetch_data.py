"""Download the reproducible NFL historical dataset (nflverse).

Source: https://github.com/nflverse/nfldata -- ``data/games.csv``.
Public, free, no key. Columns used by the engine: season, game_type,
week, gameday, away_team, away_score, home_team, home_score, location,
spread_line, total_line, home_moneyline, away_moneyline,
away_spread_odds, home_spread_odds, home_rest, away_rest, temp, wind,
roof, surface.

The script validates the schema, writes the snapshot to
``forecast-engine/data/nfl_games.csv`` with a SHA-256 sidecar, and
prints row/season coverage so any re-run can be checked for drift.
Re-running is safe: it overwrites the snapshot only after validation.
"""

from __future__ import annotations

import csv
import hashlib
import sys
import urllib.request
from pathlib import Path

URL = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"

REQUIRED_COLUMNS = {
    "season", "game_type", "week", "gameday", "away_team", "away_score",
    "home_team", "home_score", "location", "spread_line", "total_line",
    "home_moneyline", "away_moneyline", "home_rest", "away_rest",
}

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
TARGET = DATA_DIR / "nfl_games.csv"


def fetch(url: str = URL) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "potential-plays-forecast-engine/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        if resp.status != 200:
            raise RuntimeError(f"download failed: HTTP {resp.status}")
        return resp.read()


def validate(raw: bytes) -> list[dict]:
    text = raw.decode("utf-8")
    rows = list(csv.DictReader(text.splitlines()))
    if not rows:
        raise RuntimeError("downloaded file has no rows")
    missing = REQUIRED_COLUMNS - set(rows[0].keys())
    if missing:
        raise RuntimeError(f"schema drift -- missing columns: {sorted(missing)}")
    reg = [r for r in rows if r["game_type"] == "REG" and r["home_score"]]
    if len(reg) < 5000:
        raise RuntimeError(f"unexpectedly few completed REG games: {len(reg)}")
    return rows


def main() -> int:
    raw = fetch()
    rows = validate(raw)
    reg = [r for r in rows if r["game_type"] == "REG" and r["home_score"]]
    seasons = sorted({r["season"] for r in reg})
    sha = hashlib.sha256(raw).hexdigest()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TARGET.write_bytes(raw)
    (DATA_DIR / "nfl_games.csv.sha256").write_text(sha + "  nfl_games.csv\n")
    print(f"wrote {TARGET} ({len(raw)} bytes, sha256 {sha[:16]}...)")
    print(f"completed REG games: {len(reg)}, seasons {seasons[0]}-{seasons[-1]}")
    print(f"latest gameday: {max(r['gameday'] for r in reg)}")
    print(f"spread_line coverage: {sum(1 for r in reg if r['spread_line'])}/{len(reg)}")
    print(f"total_line coverage: {sum(1 for r in reg if r['total_line'])}/{len(reg)}")
    print(f"moneyline coverage: {sum(1 for r in reg if r['home_moneyline'])}/{len(reg)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
