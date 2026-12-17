from __future__ import annotations

from maurobet.engine.poisson import calculate_expected_goals, poisson_match_probabilities
from maurobet.models import MarketEvaluation, Match, MatchAnalysis

DEFAULT_VALUE_THRESHOLD = 0.03


def evaluate_market(
    market_key: str,
    label: str,
    bookmaker_odds: float,
    model_prob: float,
    value_threshold: float = DEFAULT_VALUE_THRESHOLD,
) -> MarketEvaluation:
    """Tek bir piyasa için adil oran ve Expected Value (EV) hesaplar."""
    safe_prob = max(0.001, min(0.999, model_prob))
    fair_odds = round(1.0 / safe_prob, 2)
    expected_value = (safe_prob * bookmaker_odds) - 1.0
    return MarketEvaluation(
        market_key=market_key,
        label=label,
        bookmaker_odds=bookmaker_odds,
        model_prob=safe_prob,
        fair_odds=fair_odds,
        expected_value=expected_value,
        is_value=expected_value >= value_threshold,
    )


def _build_summary_notes(
    match: Match,
    xg_home: float,
    xg_away: float,
    best_value: MarketEvaluation | None,
) -> list[str]:
    notes: list[str] = []
    total_xg = xg_home + xg_away
    if total_xg >= 2.9:
        notes.append(
            f"Yüksek gol beklentisi (Toplam xG: {total_xg:.2f}). İki takımın hücum temposu gol piyasalarını destekliyor."
        )
    elif total_xg <= 2.15:
        notes.append(
            f"Düşük gol beklentisi (Toplam xG: {total_xg:.2f}). Kontrollü ve az gollü maç profili öne çıkıyor."
        )
    else:
        notes.append(f"Orta tempolu gol beklentisi (Ev xG: {xg_home:.2f} / Dep xG: {xg_away:.2f}).")

    home_wins = match.home.form.count("G")
    away_wins = match.away.form.count("G")
    if home_wins >= 4:
        notes.append(f"{match.home.name} son {len(match.home.form)} maçta {home_wins} galibiyetle yüksek formda.")
    if away_wins >= 4:
        notes.append(f"{match.away.name} son {len(match.away.form)} maçta {away_wins} galibiyetle formda geliyor.")

    if match.h2h:
        h2h_over25 = sum(1 for m in match.h2h if (m.home_goals + m.away_goals) >= 3)
        h2h_btts = sum(1 for m in match.h2h if m.home_goals > 0 and m.away_goals > 0)
        if h2h_over25 >= max(2, len(match.h2h) - 1):
            notes.append(f"H2H verisi: Son {len(match.h2h)} karşılaşmanın {h2h_over25} tanesi 2.5 Üst bitti.")
        elif h2h_btts >= max(2, len(match.h2h) - 1):
            notes.append(f"H2H verisi: Son {len(match.h2h)} maçın {h2h_btts} tanesinde karşılıklı gol oldu.")

    if best_value is not None:
        notes.append(
            f"En değerli oran: {best_value.label} @ {best_value.bookmaker_odds:.2f} "
            f"(Adil oran: {best_value.fair_odds:.2f}, EV: +{best_value.expected_value * 100:.1f}%)."
        )
    else:
        notes.append("Oranlar model olasılıklarına oldukça yakın; keskin +EV sapması yok.")

    return notes


def analyze_match(match: Match, value_threshold: float = DEFAULT_VALUE_THRESHOLD) -> MatchAnalysis:
    """Bir maç için tam Poisson ve Value Bet analizini döndürür."""
    xg_home, xg_away = calculate_expected_goals(match)
    probs = poisson_match_probabilities(xg_home, xg_away)

    evaluations = [
        evaluate_market("MS_1", "MS 1", match.odds.home_win, float(probs["prob_home_win"]), value_threshold),
        evaluate_market("MS_X", "MS X", match.odds.draw, float(probs["prob_draw"]), value_threshold),
        evaluate_market("MS_2", "MS 2", match.odds.away_win, float(probs["prob_away_win"]), value_threshold),
        evaluate_market("OVER_25", "2.5 Üst", match.odds.over_25, float(probs["prob_over_25"]), value_threshold),
        evaluate_market("UNDER_25", "2.5 Alt", match.odds.under_25, float(probs["prob_under_25"]), value_threshold),
        evaluate_market("BTTS_YES", "KG Var", match.odds.btts_yes, float(probs["prob_btts_yes"]), value_threshold),
        evaluate_market("BTTS_NO", "KG Yok", match.odds.btts_no, float(probs["prob_btts_no"]), value_threshold),
    ]

    value_picks = [ev for ev in evaluations if ev.is_value]
    best_value = max(value_picks, key=lambda e: e.expected_value) if value_picks else None

    most_likely_score = probs["most_likely_score"]
    assert isinstance(most_likely_score, tuple)

    summary_notes = _build_summary_notes(match, xg_home, xg_away, best_value)

    return MatchAnalysis(
        match_id=match.id,
        expected_home_goals=xg_home,
        expected_away_goals=xg_away,
        prob_home_win=float(probs["prob_home_win"]),
        prob_draw=float(probs["prob_draw"]),
        prob_away_win=float(probs["prob_away_win"]),
        prob_over_15=float(probs["prob_over_15"]),
        prob_over_25=float(probs["prob_over_25"]),
        prob_under_25=float(probs["prob_under_25"]),
        prob_under_35=float(probs["prob_under_35"]),
        prob_btts_yes=float(probs["prob_btts_yes"]),
        prob_btts_no=float(probs["prob_btts_no"]),
        prob_dc_1x=float(probs["prob_dc_1x"]),
        prob_dc_x2=float(probs["prob_dc_x2"]),
        most_likely_score=most_likely_score,
        most_likely_score_prob=float(probs["most_likely_score_prob"]),
        evaluations=evaluations,
        best_value_pick=best_value,
        summary_notes=summary_notes,
        prob_over_35=float(probs["prob_over_35"]),
        prob_over_45=float(probs["prob_over_45"]),
        prob_home_and_btts=float(probs["prob_home_and_btts"]),
        prob_away_and_btts=float(probs["prob_away_and_btts"]),
        prob_home_and_over25=float(probs["prob_home_and_over25"]),
        prob_away_and_over25=float(probs["prob_away_and_over25"]),
        prob_btts_and_over25=float(probs["prob_btts_and_over25"]),
    )
