from __future__ import annotations

import math

from maurobet.models import FormResult, Match

MAX_GOALS = 8


def poisson_pmf(k: int, lam: float) -> float:
    """Poisson olasılık kütle fonksiyonu P(X = k)."""
    if lam <= 0:
        return 1.0 if k == 0 else 0.0
    return (math.exp(-lam) * (lam**k)) / math.factorial(k)


def poisson_over_probability(threshold: float, lam: float) -> float:
    """Poisson dağılımında X > threshold (ör. 9.5 korner üstü -> X >= 10) olasılığını hesaplar."""
    if lam <= 0:
        return 0.0
    cutoff = math.floor(threshold)
    cdf = sum(poisson_pmf(k, lam) for k in range(cutoff + 1))
    return max(0.0, min(1.0, 1.0 - cdf))


def _form_score(form: list[FormResult]) -> float:
    """Son maç formunu 0.0 - 1.0 arasında normalize edilmiş puana çevirir."""
    if not form:
        return 0.5
    points = sum(3 if r == "G" else 1 if r == "B" else 0 for r in form)
    return points / (3 * len(form))


def calculate_expected_goals(match: Match) -> tuple[float, float]:
    """
    Ev sahibi ve deplasman takımı için beklenen gol (lambda_home, lambda_away) hesaplar.
    """
    half_league_avg = max(match.league_avg_goals / 2.0, 0.8)

    home_attack = (0.65 * match.home.home_scored_avg + 0.35 * match.home.goals_scored_avg) / half_league_avg
    home_defense = (0.65 * match.home.home_conceded_avg + 0.35 * match.home.goals_conceded_avg) / half_league_avg

    away_attack = (0.65 * match.away.away_scored_avg + 0.35 * match.away.goals_scored_avg) / half_league_avg
    away_defense = (0.65 * match.away.away_conceded_avg + 0.35 * match.away.goals_conceded_avg) / half_league_avg

    home_form_factor = 0.92 + 0.16 * _form_score(match.home.form)
    away_form_factor = 0.92 + 0.16 * _form_score(match.away.form)

    lambda_home = home_attack * away_defense * half_league_avg * 1.06 * home_form_factor
    lambda_away = away_attack * home_defense * half_league_avg * 0.94 * away_form_factor

    lambda_home = max(0.25, min(lambda_home, 4.2))
    lambda_away = max(0.20, min(lambda_away, 3.8))
    return round(lambda_home, 2), round(lambda_away, 2)


def poisson_match_probabilities(lambda_home: float, lambda_away: float) -> dict[str, float | tuple[int, int]]:
    """
    Skor matrisinden MS (1/X/2), Çifte Şans (1X/X2), 1.5 Üst, 2.5 Üst/Alt,
    3.5 Alt ve KG Var/Yok olasılıklarını hesaplar.
    """
    home_probs = [poisson_pmf(i, lambda_home) for i in range(MAX_GOALS + 1)]
    away_probs = [poisson_pmf(j, lambda_away) for j in range(MAX_GOALS + 1)]

    prob_home_win = 0.0
    prob_draw = 0.0
    prob_away_win = 0.0
    prob_over_15 = 0.0
    prob_over_25 = 0.0
    prob_over_35 = 0.0
    prob_over_45 = 0.0
    prob_under_35 = 0.0
    prob_btts_yes = 0.0
    prob_home_and_btts = 0.0
    prob_away_and_btts = 0.0
    prob_home_and_over25 = 0.0
    prob_away_and_over25 = 0.0
    prob_btts_and_over25 = 0.0

    best_score = (0, 0)
    best_score_prob = -1.0
    total_mass = 0.0

    for h in range(MAX_GOALS + 1):
        for a in range(MAX_GOALS + 1):
            p = home_probs[h] * away_probs[a]
            total_mass += p
            if p > best_score_prob:
                best_score_prob = p
                best_score = (h, a)
            if h > a:
                prob_home_win += p
                if a >= 1:
                    prob_home_and_btts += p
                if (h + a) >= 3:
                    prob_home_and_over25 += p
            elif h == a:
                prob_draw += p
            else:
                prob_away_win += p
                if h >= 1:
                    prob_away_and_btts += p
                if (h + a) >= 3:
                    prob_away_and_over25 += p

            total_goals = h + a
            if total_goals >= 2:
                prob_over_15 += p
            if total_goals >= 3:
                prob_over_25 += p
            if total_goals >= 4:
                prob_over_35 += p
            if total_goals >= 5:
                prob_over_45 += p
            if total_goals <= 3:
                prob_under_35 += p
            if h >= 1 and a >= 1:
                prob_btts_yes += p
                if total_goals >= 3:
                    prob_btts_and_over25 += p

    if total_mass > 0:
        prob_home_win /= total_mass
        prob_draw /= total_mass
        prob_away_win /= total_mass
        prob_over_15 /= total_mass
        prob_over_25 /= total_mass
        prob_over_35 /= total_mass
        prob_over_45 /= total_mass
        prob_under_35 /= total_mass
        prob_btts_yes /= total_mass
        prob_home_and_btts /= total_mass
        prob_away_and_btts /= total_mass
        prob_home_and_over25 /= total_mass
        prob_away_and_over25 /= total_mass
        prob_btts_and_over25 /= total_mass
        best_score_prob /= total_mass

    return {
        "prob_home_win": prob_home_win,
        "prob_draw": prob_draw,
        "prob_away_win": prob_away_win,
        "prob_over_15": prob_over_15,
        "prob_over_25": prob_over_25,
        "prob_over_35": prob_over_35,
        "prob_over_45": prob_over_45,
        "prob_under_25": max(0.0, 1.0 - prob_over_25),
        "prob_under_35": prob_under_35,
        "prob_btts_yes": prob_btts_yes,
        "prob_btts_no": max(0.0, 1.0 - prob_btts_yes),
        "prob_dc_1x": min(1.0, prob_home_win + prob_draw),
        "prob_dc_x2": min(1.0, prob_draw + prob_away_win),
        "prob_home_and_btts": prob_home_and_btts,
        "prob_away_and_btts": prob_away_and_btts,
        "prob_home_and_over25": prob_home_and_over25,
        "prob_away_and_over25": prob_away_and_over25,
        "prob_btts_and_over25": prob_btts_and_over25,
        "most_likely_score": best_score,
        "most_likely_score_prob": best_score_prob,
    }
