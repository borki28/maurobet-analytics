from maurobet.data import MockMatchDataProvider
from maurobet.engine import (
    advise_match,
    analyze_match,
    calculate_expected_goals,
    generate_ai_surprise_coupon,
    generate_coupon_drafts,
    generate_daily_coupon,
    poisson_match_probabilities,
    recommend_stake,
)


def test_poisson_probabilities_sum_to_one():
    probs = poisson_match_probabilities(1.65, 1.15)
    total_1x2 = probs["prob_home_win"] + probs["prob_draw"] + probs["prob_away_win"]
    assert abs(total_1x2 - 1.0) < 1e-6
    assert abs((probs["prob_over_25"] + probs["prob_under_25"]) - 1.0) < 1e-6
    assert abs((probs["prob_btts_yes"] + probs["prob_btts_no"]) - 1.0) < 1e-6


def test_analyze_all_mock_matches():
    provider = MockMatchDataProvider()
    matches = provider.get_matches()
    assert len(matches) >= 6

    for match in matches:
        xg_h, xg_a = calculate_expected_goals(match)
        assert xg_h > 0 and xg_a > 0
        analysis = analyze_match(match)
        assert len(analysis.evaluations) == 7
        assert len(analysis.summary_notes) >= 2
        for ev in analysis.evaluations:
            assert ev.fair_odds >= 1.0
            assert 0.0 < ev.model_prob < 1.0


def test_kelly_and_flat_stake_recommendations():
    # Pozitif EV örneği: %55 olasılık, 2.20 oran -> EV = +0.21
    rec_kelly = recommend_stake(bankroll=1000.0, combined_odds=2.20, combined_prob=0.55, strategy="QUARTER_KELLY")
    assert rec_kelly.coupon_ev > 0
    assert 0 < rec_kelly.recommended_stake <= 100.0

    # Negatif EV örneği: Kelly 0 önermeli
    rec_neg = recommend_stake(bankroll=1000.0, combined_odds=1.80, combined_prob=0.40, strategy="QUARTER_KELLY")
    assert rec_neg.coupon_ev < 0
    assert rec_neg.recommended_stake == 0.0

    # Sabit %2 birim
    rec_flat = recommend_stake(bankroll=1000.0, combined_odds=2.50, combined_prob=0.45, strategy="FLAT_2PCT")
    assert rec_flat.recommended_stake == 20.0


def test_advisor_and_coupon_drafts():
    provider = MockMatchDataProvider()
    matches = provider.get_matches()[:3]
    advices = [advise_match(m) for m in matches]

    for adv in advices:
        assert 1.0 <= adv.overall_clarity_score <= 10.0
        assert adv.safe_pick.model_prob >= 0.50
        assert len(adv.reasons) >= 2
        assert len(adv.risk_warnings) >= 1
        assert adv.home_recent_summary is not None
        assert adv.away_recent_summary is not None
        assert adv.home_recent_summary.matches_count == 5
        assert adv.away_recent_summary.matches_count == 5
        joined_reasons = " ".join(adv.reasons)
        assert "xG" in joined_reasons and "şut" in joined_reasons and "korner" in joined_reasons.lower()

    drafts = generate_coupon_drafts(advices)
    assert len(drafts) == 3
    tiers = [d.tier for d in drafts]
    assert tiers == ["BANKO", "DENGELI", "SURPRIZ"]
    for d in drafts:
        assert len(d.legs) == 3
        assert d.total_odds > 1.0


def test_daily_5_match_coupon():
    provider = MockMatchDataProvider()
    all_advices = [advise_match(m) for m in provider.get_matches()]
    for tier in ("BANKO", "DENGELI", "SURPRIZ"):
        draft, pairs = generate_daily_coupon(all_advices, tier=tier, match_count=5)  # type: ignore[arg-type]
        assert len(draft.legs) == 5
        assert len(pairs) == 5
        assert draft.total_odds > 1.0
        assert len({leg.match_id for leg in draft.legs}) == 5

    ai_draft, ai_pairs = generate_ai_surprise_coupon(all_advices, match_count=5)
    assert len(ai_draft.legs) == 5
    assert len(ai_pairs) == 5
    assert ai_draft.total_odds > 1.0
    assert len({leg.match_id for leg in ai_draft.legs}) == 5


