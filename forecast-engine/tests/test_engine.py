"""Unit tests for the forecast engine (stdlib unittest only).

Run:  python3 -m unittest discover -s forecast-engine/tests -v
(from the repo root)
"""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from backtest import (  # noqa: E402
    _profit_on_win, holdout_sigma, load_games, walk_forward,
)
from forecast import (  # noqa: E402
    american_to_decimal, american_to_implied, cover_prob_from_margin,
    expected_value, over_prob_from_total, remove_vig,
    win_prob_from_margin,
)
from ratings import fit_ratings  # noqa: E402


def _synthetic_games():
    """Tiny league where A always beats B by 10 at home, 7 away, etc."""
    games = []
    gid = 0
    for home, away, hs, aws in [
        ("A", "B", 27, 17), ("B", "A", 24, 17),
        ("A", "C", 30, 20), ("C", "A", 21, 17),
        ("B", "C", 28, 21), ("C", "B", 24, 20),
    ]:
        gid += 1
        games.append({
            "game_id": f"SYN{gid}", "season": "2024", "week": "1",
            "gameday": "2024-09-08", "game_type": "REG",
            "home_team": home, "away_team": away,
            "home_score": str(hs), "away_score": str(aws),
            "location": "Home", "home_rest": "7", "away_rest": "7",
            "spread_line": "-3", "total_line": "44",
            "home_moneyline": "-150", "away_moneyline": "+130",
        })
    return games


class TestOddsMath(unittest.TestCase):
    def test_american_to_implied(self):
        self.assertAlmostEqual(american_to_implied(-110), 110 / 210)
        self.assertAlmostEqual(american_to_implied(150), 100 / 250)

    def test_remove_vig_sums_to_one(self):
        ph, pa = remove_vig(-110, -110)
        self.assertAlmostEqual(ph + pa, 1.0)
        self.assertAlmostEqual(ph, 0.5)
        ph, pa = remove_vig(-200, 170)
        self.assertAlmostEqual(ph + pa, 1.0)
        self.assertGreater(ph, pa)

    def test_american_to_decimal(self):
        self.assertAlmostEqual(american_to_decimal(150), 2.5)
        self.assertAlmostEqual(american_to_decimal(-200), 1.5)

    def test_expected_value_fair_coin(self):
        # Fair 50/50 at -110 must be negative EV (the juice).
        self.assertLess(expected_value(0.5, -110), 0)
        # At +100 (no vig) a fair coin is break-even.
        self.assertAlmostEqual(expected_value(0.5, 100), 0.0)

    def test_profit_on_win(self):
        self.assertAlmostEqual(_profit_on_win(100, 150), 150.0)
        self.assertAlmostEqual(_profit_on_win(100, -200), 50.0)
        self.assertAlmostEqual(_profit_on_win(100, -110), 100 * 100 / 110)


class TestDistributions(unittest.TestCase):
    def test_win_prob_monotone_and_bounded(self):
        self.assertAlmostEqual(win_prob_from_margin(0.0, 13.5), 0.5)
        self.assertGreater(win_prob_from_margin(7.0, 13.5), 0.5)
        self.assertLess(win_prob_from_margin(-7.0, 13.5), 0.5)
        self.assertLess(win_prob_from_margin(100.0, 13.5), 1.0)
        self.assertGreater(win_prob_from_margin(-100.0, 13.5), 0.0)

    def test_over_prob(self):
        self.assertAlmostEqual(over_prob_from_total(44.0, 44.0, 10.0), 0.5)
        self.assertGreater(over_prob_from_total(50.0, 44.0, 10.0), 0.5)

    def test_cover_prob_sign(self):
        # Line is the expected home margin: projected +7 vs a +4 line
        # covers often; vs a +10 line it rarely covers.
        p = cover_prob_from_margin(7.0, 4.0, 13.5)
        self.assertGreater(p, 0.5)
        self.assertLess(cover_prob_from_margin(7.0, 10.0, 13.5), 0.5)


class TestRatings(unittest.TestCase):
    def test_synthetic_league_ordering(self):
        games = _synthetic_games()
        r = fit_ratings(games, ["A", "B", "C"])
        # A beat everyone; B beat C. Net strength is off + defense:
        # scoring more AND allowing fewer both help (the margin equation
        # is hfa + (off[H] + def[H]) - (off[A] + def[A])).
        net = lambda t: r.off[t] + r.defense[t]
        self.assertGreater(net("A"), net("B"))
        self.assertGreater(net("B"), net("C"))
        self.assertGreater(r.mu, 15)
        self.assertLess(r.mu, 30)
        self.assertGreater(r.sigma_margin, 0)

    def test_neutral_site_removes_hfa(self):
        games = _synthetic_games()
        r = fit_ratings(games, ["A", "B", "C"])
        h_home, _ = r.projected_scores("A", "B")
        h_neut, _ = r.projected_scores("A", "B", neutral_site=True)
        self.assertAlmostEqual(h_home - h_neut, r.hfa, places=6)

    def test_unknown_team_falls_back_to_league_average(self):
        games = _synthetic_games()
        r = fit_ratings(games, ["A", "B", "C"])
        margin = r.projected_margin("ZZZ", "YYY")
        # Two unknown teams: only HFA separates them.
        self.assertAlmostEqual(margin, r.hfa, places=6)


class TestBacktestIntegrity(unittest.TestCase):
    def test_no_leakage_small_window(self):
        """Walk-forward on synthetic data: predictions for a week must
        not change if a later week's games are appended."""
        games = load_games()
        recent = [g for g in games if g["season"] in ("2024", "2025")]
        base = walk_forward(recent, range(2025, 2026))
        # Append a fabricated later season and re-run 2025 only.
        later = list(recent)
        for g in recent:
            if g["season"] == "2025" and g["week"] == "18":
                g2 = dict(g)
                g2["season"] = "2026"
                g2["gameday"] = "2026-09-10"
                later.append(g2)
        rerun = walk_forward(later, range(2025, 2026))
        self.assertEqual(len(base), len(rerun))
        for a, b in zip(base, rerun):
            self.assertEqual(a["game_id"], b["game_id"])
            self.assertAlmostEqual(a["model_margin"], b["model_margin"])

    def test_real_data_loads(self):
        games = load_games()
        self.assertGreater(len(games), 5000)
        self.assertTrue(all(g["spread_line"] and g["total_line"]
                            for g in games))

    def test_holdout_sigma_sane_range(self):
        """Out-of-sample margin/total sigmas for NFL should be ~10-16 pts."""
        games = load_games()
        train = [g for g in games if g["gameday"] < "2024-09-01"]
        sig_m, sig_t = holdout_sigma(train, ["ARI", "ATL", "BAL", "BUF",
            "CAR", "CHI", "CIN", "CLE", "DAL", "DEN", "DET", "GB", "HOU",
            "IND", "JAX", "KC", "LAC", "LAR", "LV", "MIA", "MIN", "NE",
            "NO", "NYG", "NYJ", "PHI", "PIT", "SEA", "SF", "TB", "TEN",
            "WAS"], "2024-09-01")
        self.assertGreater(sig_m, 10.0)
        self.assertLess(sig_m, 17.0)
        self.assertGreater(sig_t, 10.0)
        self.assertLess(sig_t, 20.0)


if __name__ == "__main__":
    unittest.main()
