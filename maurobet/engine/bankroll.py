from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

StrategyType = Literal["QUARTER_KELLY", "HALF_KELLY", "FLAT_2PCT", "FLAT_5PCT"]


@dataclass(frozen=True)
class StakeRecommendation:
    """Kasa yönetimi stratejisine göre önerilen bahis tutarı."""

    strategy: StrategyType
    recommended_stake: float
    bankroll_pct: float
    coupon_ev: float
    note: str


def kelly_fraction(win_prob: float, decimal_odds: float) -> float:
    """
    Tam Kelly oranını hesaplar: f* = (b*p - q) / b, burada b = oran - 1, q = 1 - p.
    Negatif veya sıfırsa 0.0 döner.
    """
    b = decimal_odds - 1.0
    if b <= 0 or win_prob <= 0:
        return 0.0
    q = 1.0 - win_prob
    f = (b * win_prob - q) / b
    return max(0.0, f)


def recommend_stake(
    bankroll: float,
    combined_odds: float,
    combined_prob: float,
    strategy: StrategyType = "QUARTER_KELLY",
    max_bankroll_pct: float = 0.10,
) -> StakeRecommendation:
    """
    Kuponun birleşik oranı ve olasılığına göre disiplinli bahis tutarı önerir.
    Tek bir kupon için kasa riskini varsayılan olarak en fazla %10 ile sınırlar.
    """
    if bankroll <= 0 or combined_odds <= 1.0:
        return StakeRecommendation(
            strategy=strategy,
            recommended_stake=0.0,
            bankroll_pct=0.0,
            coupon_ev=0.0,
            note="Kasa tutarı veya kupon oranı geçersiz.",
        )

    coupon_ev = (combined_prob * combined_odds) - 1.0

    if strategy == "FLAT_2PCT":
        pct = 0.02
        note = "Sabit birim (%2 kasa): Düşük riskli, istikrarlı kasa yönetimi."
    elif strategy == "FLAT_5PCT":
        pct = 0.05
        note = "Sabit birim (%5 kasa): Orta-yüksek riskli sabit birim stratejisi."
    else:
        full_kelly = kelly_fraction(combined_prob, combined_odds)
        multiplier = 0.25 if strategy == "QUARTER_KELLY" else 0.50
        raw_pct = full_kelly * multiplier
        pct = min(raw_pct, max_bankroll_pct)
        if pct <= 0:
            note = (
                "Kuponun beklenen değeri (EV) negatif. Kelly Kriteri bu kupona yüksek tutar "
                "basmamanı (veya pas geçmeni) öneriyor."
            )
        else:
            label = "Çeyrek Kelly" if strategy == "QUARTER_KELLY" else "Yarım Kelly"
            note = f"{label} pozitif değer (+EV) tespit etti; kasanın %{pct * 100:.1f}'i öneriliyor."

    stake = round(bankroll * pct, 2)
    return StakeRecommendation(
        strategy=strategy,
        recommended_stake=stake,
        bankroll_pct=round(pct * 100, 2),
        coupon_ev=coupon_ev,
        note=note,
    )
