"""Pregame forecasts: outcome distributions, vig-free market probs, EV.

A projected margin/total plus a residual sigma gives a Normal outcome
distribution. Win probability is P(margin > 0) (ties are measure-zero
under a continuous Normal, so no push handling is needed for the
probability itself; pushes are handled in settlement, not here).

Market probabilities come from moneylines with the vig removed by
proportional normalisation (the standard "vig-free" / Shin-lite-free
baseline). EV is shown only against that vig-free price, and every
number is labelled hypothetical / paper -- this module never places
or recommends a wager.
"""

from __future__ import annotations

import math

SQRT2 = math.sqrt(2.0)


def norm_cdf(x: float) -> float:
    """Standard normal CDF (stdlib erf)."""
    return 0.5 * (1.0 + math.erf(x / SQRT2))


def american_to_implied(odds: float) -> float:
    """American odds -> raw implied probability (includes vig)."""
    if odds > 0:
        return 100.0 / (odds + 100.0)
    return -odds / (-odds + 100.0)


def american_to_decimal(odds: float) -> float:
    """American odds -> decimal payout per $1 staked (incl. stake)."""
    if odds > 0:
        return 1.0 + odds / 100.0
    return 1.0 + 100.0 / -odds


def remove_vig(home_odds: float, away_odds: float) -> tuple[float, float]:
    """Return vig-free (home, away) win probabilities.

    Proportional normalisation: divide each raw implied probability by
    their sum. The overround (sum - 1) is reported by the caller when
    needed; it is NOT silently kept in the probabilities.
    """
    ph = american_to_implied(home_odds)
    pa = american_to_implied(away_odds)
    total = ph + pa
    if total <= 0:
        raise ValueError("invalid moneylines")
    return ph / total, pa / total


def overround(home_odds: float, away_odds: float) -> float:
    """Bookmaker margin: sum of raw implied probs minus 1."""
    return (american_to_implied(home_odds)
            + american_to_implied(away_odds) - 1.0)


def win_prob_from_margin(projected_margin: float, sigma: float) -> float:
    """P(home team wins) given projected margin and residual sigma."""
    if sigma <= 0:
        return 1.0 if projected_margin > 0 else 0.0
    return norm_cdf(projected_margin / sigma)


def over_prob_from_total(projected_total: float, line: float,
                         sigma: float) -> float:
    """P(total points > line) given projected total and residual sigma."""
    if sigma <= 0:
        return 1.0 if projected_total > line else 0.0
    return 1.0 - norm_cdf((line - projected_total) / sigma)


def cover_prob_from_margin(projected_margin: float, line: float,
                           sigma: float) -> float:
    """P(home team covers ``line``).

    ``line`` is the expected home margin as published (nflverse
    ``spread_line``: positive means the home team is expected to win by
    that much). The home team covers when its actual margin exceeds
    the line.
    """
    if sigma <= 0:
        return 1.0 if projected_margin > line else 0.0
    return 1.0 - norm_cdf((line - projected_margin) / sigma)


def expected_value(prob: float, american_odds: float) -> float:
    """Expected profit per $1 staked at the given odds (can be negative)."""
    dec = american_to_decimal(american_odds)
    return prob * dec - 1.0


def kelly_fraction(prob: float, american_odds: float) -> float:
    """Kelly fraction of bankroll (0 if no edge). Informational only."""
    dec = american_to_decimal(american_odds)
    b = dec - 1.0
    if b <= 0:
        return 0.0
    q = 1.0 - prob
    f = (b * prob - q) / b
    return max(0.0, f)
