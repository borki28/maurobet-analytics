from pathlib import Path

from maurobet.models import CouponLeg
from maurobet.storage import MauroBetDB


def test_bankroll_and_coupon_lifecycle(tmp_path: Path):
    db = MauroBetDB(tmp_path / "test.db")
    assert db.get_bankroll() == 1000.0

    db.set_bankroll(2000.0)
    assert db.get_bankroll() == 2000.0

    legs = [
        CouponLeg(
            match_id="sl-gs-fb",
            match_label="Galatasaray - Fenerbahçe",
            league="Süper Lig",
            market_key="OVER_25",
            market_label="2.5 Üst",
            odds=1.78,
            model_prob=0.60,
            expected_value=0.068,
        ),
        CouponLeg(
            match_id="pl-ars-liv",
            match_label="Arsenal - Liverpool",
            league="Premier League",
            market_key="BTTS_YES",
            market_label="KG Var",
            odds=1.64,
            model_prob=0.62,
            expected_value=0.0168,
        ),
    ]

    saved = db.save_coupon(title="Akşam Kuponu", legs=legs, total_odds=1.78 * 1.64, stake=100.0)
    assert saved.id is not None
    assert db.get_bankroll() == 1900.0

    coupons = db.list_coupons()
    assert len(coupons) == 1
    assert coupons[0].status == "BEKLIYOR"

    # Kupon kazandı olarak işaretlenince kazanç kasaya eklenir
    db.update_coupon_status(saved.id, "KAZANDI")
    assert db.get_bankroll() == round(1900.0 + saved.potential_payout, 2)

    summary = db.get_performance_summary()
    assert summary["won"] == 1
    assert summary["net_profit"] > 0
    assert summary["roi_pct"] > 0
