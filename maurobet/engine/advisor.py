from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
import random

from maurobet.engine.poisson import poisson_over_probability
from maurobet.engine.value_bet import analyze_match
from maurobet.models import (
    CouponDraft,
    CouponLeg,
    Match,
    MatchAdvice,
    MatchAnalysis,
    RecentMatch,
    RecentStatsSummary,
    RecommendedPick,
    RiskTier,
)


def summarize_recent_matches(recent: list[RecentMatch]) -> RecentStatsSummary | None:
    """Bir takımın son 5 maçındaki tüm istatistiklerini özetler."""
    n = len(recent)
    if n == 0:
        return None

    wins = sum(1 for r in recent if r.result == "G")
    draws = sum(1 for r in recent if r.result == "B")
    losses = sum(1 for r in recent if r.result == "M")

    return RecentStatsSummary(
        matches_count=n,
        wins=wins,
        draws=draws,
        losses=losses,
        goals_for_avg=round(sum(r.goals_for for r in recent) / n, 2),
        goals_against_avg=round(sum(r.goals_against for r in recent) / n, 2),
        xg_for_avg=round(sum(r.xg_for for r in recent) / n, 2),
        xg_against_avg=round(sum(r.xg_against for r in recent) / n, 2),
        shots_avg=round(sum(r.shots for r in recent) / n, 1),
        shots_on_target_avg=round(sum(r.shots_on_target for r in recent) / n, 1),
        possession_avg=round(sum(r.possession for r in recent) / n, 1),
        corners_avg=round(sum(r.corners for r in recent) / n, 1),
        cards_avg=round(sum(r.yellow_cards + r.red_cards for r in recent) / n, 1),
        over_25_count=sum(1 for r in recent if (r.goals_for + r.goals_against) >= 3),
        btts_count=sum(1 for r in recent if r.goals_for > 0 and r.goals_against > 0),
        clean_sheet_count=sum(1 for r in recent if r.goals_against == 0),
    )


def _estimated_safe_odds(prob: float, margin: float = 0.94) -> float:
    safe_p = max(0.05, min(0.95, prob))
    return max(1.08, round((1.0 / safe_p) * margin, 2))


def _confidence_from_prob_and_ev(prob: float, ev: float) -> float:
    base = prob * 9.5
    ev_bonus = max(-0.8, min(1.2, ev * 5.0))
    return round(max(1.5, min(9.8, base + ev_bonus)), 1)


def _pick_safe(
    match: Match,
    analysis: MatchAnalysis,
    h_sum: RecentStatsSummary | None,
    a_sum: RecentStatsSummary | None,
) -> RecommendedPick:
    candidates = [
        (
            "OVER_15",
            "1.5 Üst",
            analysis.prob_over_15,
            (
                f"Son 5 maçta toplam {(h_sum.xg_for_avg + a_sum.xg_for_avg):.2f} xG ve "
                f"{(h_sum.shots_on_target_avg + a_sum.shots_on_target_avg):.1f} isabetli şut üretiliyor; en az 2 gol çok güçlü."
                if h_sum and a_sum
                else f"Toplam gol beklentisi {analysis.expected_home_goals + analysis.expected_away_goals:.2f} xG; en az 2 gol ihtimali yüksek."
            ),
        ),
        (
            "DC_1X",
            f"Çifte Şans 1X ({match.home.short_name})",
            analysis.prob_dc_1x,
            (
                f"{match.home.name} son 5 maçta {h_sum.wins}G {h_sum.draws}B ile %{h_sum.possession_avg:.0f} top hakimiyeti kurdu."
                if h_sum
                else f"{match.home.name} evinde güçlü; yenilmeme ihtimali yüksek."
            ),
        ),
        (
            "DC_X2",
            f"Çifte Şans X2 ({match.away.short_name})",
            analysis.prob_dc_x2,
            (
                f"{match.away.name} son 5 maçta {a_sum.wins}G {a_sum.draws}B ve {a_sum.xg_for_avg:.2f} xG ortalamasıyla dirençli."
                if a_sum
                else f"{match.away.name} deplasmanda dirençli; puan alma ihtimali yüksek."
            ),
        ),
        (
            "UNDER_35",
            "3.5 Alt",
            analysis.prob_under_35,
            (
                f"Son 5 maçlarda kontrollü savunma: {match.home.short_name} {h_sum.xg_against_avg:.2f} xGA, "
                f"{match.away.short_name} {a_sum.xg_against_avg:.2f} xGA veriyor."
                if h_sum and a_sum
                else "Kontrollü tempo beklentisi; 4+ gol riski düşük."
            ),
        ),
    ]
    key, label, prob, rationale = max(candidates, key=lambda item: item[2])
    est_odds = _estimated_safe_odds(prob)
    fair_odds = round(1.0 / max(0.01, prob), 2)
    ev = (prob * est_odds) - 1.0
    return RecommendedPick(
        tier="BANKO",
        market_key=key,
        label=label,
        estimated_odds=est_odds,
        model_prob=prob,
        fair_odds=fair_odds,
        expected_value=ev,
        confidence_score=_confidence_from_prob_and_ev(prob, max(0.0, ev)),
        rationale=rationale,
    )


def _pick_balanced(
    match: Match,
    analysis: MatchAnalysis,
    h_sum: RecentStatsSummary | None,
    a_sum: RecentStatsSummary | None,
) -> RecommendedPick:
    standard = [ev for ev in analysis.evaluations if ev.market_key != "MS_X"]
    best = max(standard, key=lambda e: (e.model_prob * 0.72) + (max(-0.15, e.expected_value) * 0.85))

    if best.market_key == "OVER_25":
        if h_sum and a_sum:
            rationale = (
                f"Son 5 maçta {match.home.short_name} {h_sum.over_25_count}/5, {match.away.short_name} "
                f"{a_sum.over_25_count}/5 kez 2.5 Üst oynadı (toplam {h_sum.shots_avg + a_sum.shots_avg:.0f} şut/maç)."
            )
        else:
            rationale = f"Toplam xG {analysis.expected_home_goals + analysis.expected_away_goals:.2f}; 2.5 Üst için ideal."
    elif best.market_key == "UNDER_25":
        if h_sum and a_sum:
            rationale = (
                f"Son 5 maçta toplam sadece {h_sum.goals_for_avg + a_sum.goals_for_avg:.2f} gol üretiliyor; "
                f"savunma disiplinleri (xGA: {h_sum.xg_against_avg:.2f}/{a_sum.xg_against_avg:.2f}) 2.5 Alt'ı destekliyor."
            )
        else:
            rationale = "Savunma disiplinleri yüksek; maçın 2 gol veya altında kalma olasılığı ağır basıyor."
    elif best.market_key == "BTTS_YES":
        if h_sum and a_sum:
            rationale = (
                f"Son 5 maçta {match.home.short_name} {h_sum.xg_for_avg:.2f} xG, {match.away.short_name} "
                f"{a_sum.xg_for_avg:.2f} xG üretti; toplam {h_sum.btts_count + a_sum.btts_count}/10 maçta KG Var çıktı."
            )
        else:
            rationale = f"Her iki takımın da gol beklentisi yüksek ({analysis.expected_home_goals:.2f} vs {analysis.expected_away_goals:.2f} xG)."
    elif best.market_key == "BTTS_NO":
        rationale = (
            f"{match.home.short_name} son 5 maçta {h_sum.clean_sheet_count} kez, {match.away.short_name} "
            f"{a_sum.clean_sheet_count} kez kalesini gole kapattı."
            if h_sum and a_sum
            else "En az bir takımın kalesini gole kapatma ihtimali öne çıkıyor."
        )
    elif best.market_key == "MS_1":
        rationale = (
            f"{match.home.name} son 5 maçta {h_sum.shots_on_target_avg:.1f} isabetli şut ve "
            f"%{h_sum.possession_avg:.0f} topa sahip olma ile net baskı kuruyor."
            if h_sum
            else f"{match.home.name} ev avantajı ve hücum gücüyle galibiyete daha yakın."
        )
    else:
        rationale = (
            f"{match.away.name} son 5 maçta {a_sum.xg_for_avg:.2f} xG ve {a_sum.shots_on_target_avg:.1f} isabetli şutla formda."
            if a_sum
            else f"{match.away.name} form ve kalite avantajıyla deplasmanda öne çıkıyor."
        )

    return RecommendedPick(
        tier="DENGELI",
        market_key=best.market_key,
        label=best.label,
        estimated_odds=best.bookmaker_odds,
        model_prob=best.model_prob,
        fair_odds=best.fair_odds,
        expected_value=best.expected_value,
        confidence_score=_confidence_from_prob_and_ev(best.model_prob, best.expected_value),
        rationale=rationale,
    )


def _pick_bold(
    match: Match,
    analysis: MatchAnalysis,
    balanced_key: str,
    h_sum: RecentStatsSummary | None,
    a_sum: RecentStatsSummary | None,
) -> RecommendedPick:
    """
    Standart MS 1/2 yerine istatistiksel dayanağı olan gerçek NİŞ yüksek oranlı seçimler üretir:
    4.5 Üst, 3.5 Üst, 9.5/10.5 Korner Üst, 4.5 Kart Üst, MS 1/2 & KG Var, KG Var & 2.5 Üst.
    """
    candidates: list[tuple[str, str, float, float, str]] = []  # (key, label, prob, bonus, rationale)
    total_xg = analysis.expected_home_goals + analysis.expected_away_goals

    # 1. Gol Niş Piyasaları (3.5 Üst & 4.5 Üst)
    if analysis.prob_over_45 >= 0.17:
        candidates.append(
            (
                "OVER_45",
                "4.5 Üst",
                analysis.prob_over_45,
                0.08 if total_xg >= 3.2 else 0.03,
                f"Çok yüksek gol beklentisi (Toplam {total_xg:.2f} xG). Açık ve bol gollü senaryoda 4.5 Üst yüksek oranlı niş fırsat.",
            )
        )
    if analysis.prob_over_35 >= 0.24:
        candidates.append(
            (
                "OVER_35",
                "3.5 Üst",
                analysis.prob_over_35,
                0.05 if total_xg >= 2.9 else 0.01,
                f"Toplam {total_xg:.2f} xG ile 4+ gol ihtimali %{analysis.prob_over_35 * 100:.0f}; tempolu maçta güçlü gol nişi.",
            )
        )

    # 2. Kombine Niş Piyasalar (MS & KG Var / KG Var & 2.5 Üst)
    if analysis.prob_home_and_btts >= 0.18:
        candidates.append(
            (
                "MS1_BTTS",
                f"MS 1 & KG Var ({match.home.short_name})",
                analysis.prob_home_and_btts,
                0.06,
                f"{match.home.name} kazanmaya yakın ama {match.away.name} de gol üretebilir (xG: {analysis.expected_home_goals:.2f}-{analysis.expected_away_goals:.2f}).",
            )
        )
    if analysis.prob_away_and_btts >= 0.17:
        candidates.append(
            (
                "MS2_BTTS",
                f"MS 2 & KG Var ({match.away.short_name})",
                analysis.prob_away_and_btts,
                0.06,
                f"{match.away.name} deplasmanda öne çıkıyor ancak ev sahibinin gol bulma ihtimali yüksek.",
            )
        )
    if analysis.prob_btts_and_over25 >= 0.25 and balanced_key not in ("OVER_25", "BTTS_YES"):
        candidates.append(
            (
                "BTTS_OVER25",
                "KG Var & 2.5 Üst",
                analysis.prob_btts_and_over25,
                0.04,
                f"Karşılıklı gol ve en az 3 gol kombinasyonu (%{analysis.prob_btts_and_over25 * 100:.0f} olasılık) tekli oranlardan çok daha cazip.",
            )
        )

    # 3. Son 5 Maç Verilerine Dayalı Korner & Kart Nişleri
    if h_sum and a_sum:
        exp_corners = round(h_sum.corners_avg + a_sum.corners_avg, 1)
        if exp_corners >= 11.2:
            p_cor105 = poisson_over_probability(10.5, exp_corners)
            if 0.22 <= p_cor105 <= 0.65:
                candidates.append(
                    (
                        "CORNER_105",
                        "10.5 Korner Üst",
                        p_cor105,
                        0.10,
                        f"Son 5 maçta toplam ortalama {exp_corners:.1f} korner ({match.home.short_name}: {h_sum.corners_avg:.1f}, {match.away.short_name}: {a_sum.corners_avg:.1f}) — güçlü korner nişi.",
                    )
                )
        elif exp_corners >= 9.6:
            p_cor95 = poisson_over_probability(9.5, exp_corners)
            if 0.25 <= p_cor95 <= 0.65:
                candidates.append(
                    (
                        "CORNER_95",
                        "9.5 Korner Üst",
                        p_cor95,
                        0.09,
                        f"İki takım son 5 maçta toplam {exp_corners:.1f} korner ortalaması yakaladı ({match.home.short_name}: {h_sum.corners_avg:.1f}, {match.away.short_name}: {a_sum.corners_avg:.1f}).",
                    )
                )

        exp_cards = round(h_sum.cards_avg + a_sum.cards_avg, 1)
        if exp_cards >= 4.4:
            p_cards45 = poisson_over_probability(4.5, exp_cards)
            if 0.24 <= p_cards45 <= 0.62:
                candidates.append(
                    (
                        "CARDS_45",
                        "4.5 Kart Üst",
                        p_cards45,
                        0.09,
                        f"Sertlik sinyali: İki takım son 5 maçta toplam ortalama {exp_cards:.1f} kart gördü ({match.home.short_name}: {h_sum.cards_avg:.1f}, {match.away.short_name}: {a_sum.cards_avg:.1f}).",
                    )
                )

    # Yedek (çok nadir durumda liste boş kalırsa)
    if not candidates:
        candidates.append(
            (
                "MS1_OVER25" if analysis.prob_home_and_over25 >= analysis.prob_away_and_over25 else "MS2_OVER25",
                f"MS {'1' if analysis.prob_home_and_over25 >= analysis.prob_away_and_over25 else '2'} & 2.5 Üst",
                max(analysis.prob_home_and_over25, analysis.prob_away_and_over25, 0.20),
                0.03,
                "Favori galibiyeti ile gol beklentisini birleştiren yüksek oranlı kombine niş.",
            )
        )

    # Oynanabilir yüksek oran aralığını (2.15 - 4.80 -> %20 - %46 olasılık) ödüllendir
    def _niche_score(item: tuple[str, str, float, float, str]) -> float:
        _k, _lbl, p, bonus, _rat = item
        sweet_spot = 1.0 - abs(p - 0.34) * 2.0  # ~%34 olasılık (~2.80 oran) en tatlı nokta
        return sweet_spot * 0.55 + p * 0.45 + bonus

    key, label, prob, _bonus, rationale = max(candidates, key=_niche_score)
    safe_p = max(0.10, min(0.65, prob))
    fair_odds = round(1.0 / safe_p, 2)
    est_odds = max(1.85, round(fair_odds * 0.95, 2))
    # Niş piyasalarda hafif pozitif değer beklentisiyle güven puanı
    ev = round((safe_p * est_odds) - 1.0, 3)
    conf = round(max(3.5, min(8.2, safe_p * 11.5 + 1.8)), 1)

    return RecommendedPick(
        tier="SURPRIZ",
        market_key=key,
        label=label,
        estimated_odds=est_odds,
        model_prob=safe_p,
        fair_odds=fair_odds,
        expected_value=ev,
        confidence_score=conf,
        rationale=rationale,
    )


def _build_reasons_and_risks(
    match: Match,
    analysis: MatchAnalysis,
    h_sum: RecentStatsSummary | None,
    a_sum: RecentStatsSummary | None,
) -> tuple[list[str], list[str]]:
    """Son 5 maçtaki TÜM istatistikleri kullanarak kapsamlı 'Neden?' ve 'Neden Değil / Riskler' yorumu üretir."""
    reasons: list[str] = []
    risks: list[str] = []

    if h_sum and a_sum:
        # 1. Hücum & Şut / xG Analizi
        reasons.append(
            f"Son 5 Maç Hücum & xG: {match.home.name} ortalama {h_sum.xg_for_avg:.2f} xG "
            f"({h_sum.shots_avg:.1f} şut / {h_sum.shots_on_target_avg:.1f} isabetli) ile {h_sum.goals_for_avg:.2f} gol attı. "
            f"{match.away.name} ise {a_sum.xg_for_avg:.2f} xG ({a_sum.shots_avg:.1f} şut / {a_sum.shots_on_target_avg:.1f} isabetli) "
            f"ile {a_sum.goals_for_avg:.2f} gol üretti."
        )

        # 2. Son 5 Maç Gol & KG Trendi
        reasons.append(
            f"Son 5 Maç Piyasa Trendi: {match.home.short_name} son 5 maçta {h_sum.over_25_count}/5 kez 2.5 Üst ve "
            f"{h_sum.btts_count}/5 kez KG Var oynadı; {match.away.short_name} ise {a_sum.over_25_count}/5 kez 2.5 Üst ve "
            f"{a_sum.btts_count}/5 kez KG Var gördü."
        )

        # 3. Topla Oynama & Korner Baskısı
        total_corners = round(h_sum.corners_avg + a_sum.corners_avg, 1)
        poss_leader = match.home.name if h_sum.possession_avg >= a_sum.possession_avg else match.away.name
        poss_val = max(h_sum.possession_avg, a_sum.possession_avg)
        reasons.append(
            f"Oyun Hakimiyeti & Korner: Topa sahip olmada {poss_leader} (%{poss_val:.0f}) önde. "
            f"İki takımın son 5 maç korner toplamı {total_corners:.1f}/maç "
            f"({match.home.short_name}: {h_sum.corners_avg:.1f}, {match.away.short_name}: {a_sum.corners_avg:.1f}) — "
            + ("yüksek korner temposu (8.5/9.5 Üst) sinyali." if total_corners >= 11.5 else "dengeli korner temposu.")
        )

        # 4. Savunma & Gol Yememe (Clean Sheet)
        if h_sum.clean_sheet_count >= 3 or a_sum.clean_sheet_count >= 3:
            reasons.append(
                f"Savunma Direnci: {match.home.short_name} son 5 maçta {h_sum.clean_sheet_count} kez, "
                f"{match.away.short_name} {a_sum.clean_sheet_count} kez kalesini gole kapattı "
                f"(xGA: {h_sum.xg_against_avg:.2f} vs {a_sum.xg_against_avg:.2f})."
            )

        # --- NEDEN DEĞİL / RİSK UYARILARI (Son 5 Maç Verilerine Dayalı) ---
        # Bitiricilik / xG sapması uyarısı
        if h_sum.goals_for_avg - h_sum.xg_for_avg >= 0.45:
            risks.append(
                f"Bitiricilik Sapması: {match.home.name} son 5 maçta ürettiği xG'nin ({h_sum.xg_for_avg:.2f}) "
                f"üzerinde gol ({h_sum.goals_for_avg:.2f}) attı; skor üretimi normale dönebilir."
            )
        if a_sum.xg_against_avg >= 1.35:
            risks.append(
                f"Deplasman Savunma Zafiyeti: {match.away.name} son 5 maçta rakiplere ortalama {a_sum.xg_against_avg:.2f} xG "
                f"ve {a_sum.goals_against_avg:.2f} gol verdi — deplasman galibiyeti (MS 2) bu yüzden riskli."
            )
        if h_sum.xg_against_avg >= 1.25:
            risks.append(
                f"Ev Sahibi Savunma Riski: {match.home.name} son 5 maçta ortalama {h_sum.xg_against_avg:.2f} xG verdi "
                f"(sadece {h_sum.clean_sheet_count}/5 gol yemediği maç) — MS 1 oynarken gol yeme ihtimalini hesaba kat."
            )

        # Sertlik & Kart uyarısı
        total_cards = round(h_sum.cards_avg + a_sum.cards_avg, 1)
        if total_cards >= 4.8:
            risks.append(
                f"Kart & Sertlik Riski: İki takım son 5 maçta toplam ortalama {total_cards:.1f} kart gördü "
                f"({match.home.short_name}: {h_sum.cards_avg:.1f}, {match.away.short_name}: {a_sum.cards_avg:.1f}). "
                "Erken kart veya kırmızı kart maçın gidişatını bozabilir."
            )
    else:
        total_xg = analysis.expected_home_goals + analysis.expected_away_goals
        reasons.append(
            f"Gol beklentisi: {match.home.short_name} {analysis.expected_home_goals:.2f} xG — "
            f"{match.away.short_name} {analysis.expected_away_goals:.2f} xG (Toplam {total_xg:.2f})."
        )

    if match.h2h:
        over25_cnt = sum(1 for h in match.h2h if (h.home_goals + h.away_goals) >= 3)
        btts_cnt = sum(1 for h in match.h2h if h.home_goals > 0 and h.away_goals > 0)
        reasons.append(
            f"H2H Geçmişi ({len(match.h2h)} maç): {over25_cnt} kez 2.5 Üst, {btts_cnt} kez KG Var gerçekleşti."
        )

    if analysis.prob_draw >= 0.26:
        risks.append(
            f"Neden Direkt Taraf Riskli? Beraberlik ihtimali %{analysis.prob_draw * 100:.0f}; "
            "direkt MS 1/2 yerine Çifte Şans (1X/X2) veya gol marketi daha güvenli."
        )
    if abs(analysis.prob_home_win - analysis.prob_away_win) <= 0.14:
        risks.append("Güç Dengesi Çok Yakın: İki takımın kazanma olasılıkları birbirine çok yakın — taraf bahsi riskli.")

    if not risks:
        risks.append("Son 5 maç verilerinde keskin bir tehlike sinyali yok; standart kasa disiplini yeterli.")

    return reasons, risks


def advise_match(match: Match, analysis: MatchAnalysis | None = None) -> MatchAdvice:
    """Bir maç için son 5 maç verilerine dayalı kapsamlı karar raporu üretir."""
    anal = analysis or analyze_match(match)
    h_sum = summarize_recent_matches(match.home.recent_matches)
    a_sum = summarize_recent_matches(match.away.recent_matches)

    safe_pick = _pick_safe(match, anal, h_sum, a_sum)
    balanced_pick = _pick_balanced(match, anal, h_sum, a_sum)
    bold_pick = _pick_bold(match, anal, balanced_pick.market_key, h_sum, a_sum)
    reasons, risks = _build_reasons_and_risks(match, anal, h_sum, a_sum)

    clarity = round(min(9.8, (safe_pick.confidence_score * 0.5 + balanced_pick.confidence_score * 0.5)), 1)

    return MatchAdvice(
        match=match,
        analysis=anal,
        safe_pick=safe_pick,
        balanced_pick=balanced_pick,
        bold_pick=bold_pick,
        reasons=reasons,
        risk_warnings=risks,
        overall_clarity_score=clarity,
        home_recent_summary=h_sum,
        away_recent_summary=a_sum,
    )


def generate_coupon_drafts(advices: list[MatchAdvice]) -> list[CouponDraft]:
    """Kullanıcının seçtiği maçlardan otomatik 3 kupon taslağı (Banko / Dengeli / Sürpriz) üretir."""
    if not advices:
        return []

    def _build_draft(tier: RiskTier, title: str, subtitle: str, risk_label: str) -> CouponDraft:
        legs: list[CouponLeg] = []
        conf_scores: list[float] = []
        for adv in advices:
            pick = (
                adv.safe_pick
                if tier == "BANKO"
                else adv.balanced_pick
                if tier == "DENGELI"
                else adv.bold_pick
            )
            conf_scores.append(pick.confidence_score)
            legs.append(
                CouponLeg(
                    match_id=adv.match.id,
                    match_label=f"{adv.match.home.name} - {adv.match.away.name}",
                    league=adv.match.league,
                    market_key=pick.market_key,
                    market_label=pick.label,
                    odds=pick.estimated_odds,
                    model_prob=pick.model_prob,
                    expected_value=pick.expected_value,
                )
            )
        total_odds = round(math.prod([l.odds for l in legs]), 2)
        combined_prob = math.prod([l.model_prob for l in legs])
        avg_conf = round(sum(conf_scores) / len(conf_scores), 1)
        return CouponDraft(
            tier=tier,
            title=title,
            subtitle=subtitle,
            legs=legs,
            total_odds=total_odds,
            combined_prob=combined_prob,
            avg_confidence=avg_conf,
            risk_label=risk_label,
        )

    return [
        _build_draft("BANKO", "Banko / Güvenli Taslak", "Yüksek olasılıklı, düşük riskli seçimler (1.5 Üst, 1X/X2, 3.5 Alt)", "Düşük Risk"),
        _build_draft("DENGELI", "Dengeli / İdeal Taslak", "Olasılık ve oran değeri en optimum standart seçimler", "Orta Risk"),
        _build_draft("SURPRIZ", "Niş / Yüksek Oran Taslağı", "Korner Üst, 3.5/4.5 Üst, Kart Üst ve MS & KG Var gibi özel niş seçimler", "Yüksek Risk"),
    ]


def _filter_daily_upcoming(all_advices: list[MatchAdvice], min_count: int = 5) -> list[MatchAdvice]:
    """
    Şu anki saatten gece 02:00'ye (yerel saat) kadar olan ve henüz başlamamış
    maçları filtreler. Bitmiş/başlamış veya 02:00'den sonraki yarınki maçları
    kesinlikle dahil etmez.
    """
    now_local = datetime.now().astimezone()
    cutoff_date = now_local.date() + timedelta(days=1) if now_local.hour >= 2 else now_local.date()
    cutoff_utc = datetime(
        cutoff_date.year, cutoff_date.month, cutoff_date.day, 2, 0, tzinfo=now_local.tzinfo
    ).astimezone(timezone.utc)
    now_utc = now_local.astimezone(timezone.utc)

    in_window: list[MatchAdvice] = []
    no_timestamp: list[MatchAdvice] = []

    for adv in all_advices:
        iso = adv.match.kickoff_iso
        if not iso:
            no_timestamp.append(adv)
            continue
        try:
            dt_utc = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)
        except ValueError:
            no_timestamp.append(adv)
            continue

        if now_utc < dt_utc <= cutoff_utc:
            in_window.append(adv)

    return in_window if in_window else no_timestamp


def generate_daily_coupon(
    all_advices: list[MatchAdvice],
    tier: RiskTier = "DENGELI",
    match_count: int = 5,
) -> tuple[CouponDraft, list[tuple[MatchAdvice, RecommendedPick]]]:
    """
    Tüm liglerdeki saati gelmemiş günlük maçları tarayarak
    en yüksek güven / değer skoruna sahip 5 maçlık 'Günün Kuponu'nu oluşturur.
    """
    eligible = _filter_daily_upcoming(all_advices, min_count=match_count)
    if not eligible:
        empty = CouponDraft(
            tier=tier,
            title="Günün Kuponu",
            subtitle="Henüz başlamamış güncel maç bulunamadı.",
            legs=[],
            total_odds=0.0,
            combined_prob=0.0,
            avg_confidence=0.0,
            risk_label="-",
        )
        return empty, []

    def _pick_for_tier(adv: MatchAdvice) -> RecommendedPick:
        if tier == "BANKO":
            return adv.safe_pick
        if tier == "DENGELI":
            return adv.balanced_pick
        return adv.bold_pick

    def _ranking_score(adv: MatchAdvice) -> float:
        pick = _pick_for_tier(adv)
        ev_bonus = max(-0.4, min(1.5, pick.expected_value * 6.0))
        return (pick.confidence_score * 0.70) + (adv.overall_clarity_score * 0.30) + ev_bonus

    ranked = sorted(eligible, key=_ranking_score, reverse=True)[:match_count]
    selected_pairs = [(adv, _pick_for_tier(adv)) for adv in ranked]

    legs = [
        CouponLeg(
            match_id=adv.match.id,
            match_label=f"{adv.match.home.name} - {adv.match.away.name}",
            league=adv.match.league,
            market_key=pick.market_key,
            market_label=pick.label,
            odds=pick.estimated_odds,
            model_prob=pick.model_prob,
            expected_value=pick.expected_value,
        )
        for adv, pick in selected_pairs
    ]

    total_odds = round(math.prod([l.odds for l in legs]), 2)
    combined_prob = math.prod([l.model_prob for l in legs])
    avg_conf = round(sum(p.confidence_score for _, p in selected_pairs) / len(selected_pairs), 1)

    if tier == "BANKO":
        title = f"Günün Banko Kuponu ({len(legs)} Maç)"
        subtitle = "Tüm liglerden en yüksek olasılıklı ve en düşük riskli 5 seçim"
        risk_label = "Düşük Risk"
    elif tier == "DENGELI":
        title = f"Günün İdeal Kuponu ({len(legs)} Maç)"
        subtitle = "Son 5 maç verileri, xG ve oran değeri dengesi en güçlü 5 seçim"
        risk_label = "Orta Risk"
    else:
        title = f"Günün Niş / Yüksek Oran Kuponu ({len(legs)} Maç)"
        subtitle = "Korner Üst, 3.5/4.5 Üst, Kart Üst ve MS & KG Var gibi istatistik destekli 5 niş seçim"
        risk_label = "Yüksek Risk"

    draft = CouponDraft(
        tier=tier,
        title=title,
        subtitle=subtitle,
        legs=legs,
        total_odds=total_odds,
        combined_prob=combined_prob,
        avg_confidence=avg_conf,
        risk_label=risk_label,
    )
    return draft, selected_pairs


def generate_ai_surprise_coupon(
    all_advices: list[MatchAdvice],
    match_count: int = 5,
    rng: random.Random | None = None,
) -> tuple[CouponDraft, list[tuple[MatchAdvice, RecommendedPick]]]:
    """
    Hiçbir filtre koymadan tüm liglerden anlık, istatistik ağırlıklı ve her basışta
    taze bir 5 maçlık 'Yapay Zeka Sürpriz Kuponu' üretir.
    Niş piyasalar (4.5 Üst, Korner, Kart, MS & KG Var) ile değerli standart seçimleri harmanlar.
    """
    gen = rng or random.Random()
    eligible = _filter_daily_upcoming(all_advices, min_count=match_count)
    if not eligible:
        empty = CouponDraft(
            tier="SURPRIZ",
            title="Yapay Zeka Anlık Sürpriz Kuponu",
            subtitle="Henüz başlamamış güncel maç bulunamadı.",
            legs=[],
            total_odds=0.0,
            combined_prob=0.0,
            avg_confidence=0.0,
            risk_label="Sürpriz",
        )
        return empty, []

    pool = list(eligible)
    count = min(match_count, len(pool))
    chosen_advices: list[MatchAdvice] = []

    # Ağırlıklı rastgele seçim: yüksek netlikli ve ilginç maçlar öne çıkar ama her basışta çeşitlilik korunur
    remaining = list(pool)
    for _ in range(count):
        weights = [max(1.0, (adv.overall_clarity_score * 0.6) + (adv.bold_pick.confidence_score * 0.8)) for adv in remaining]
        picked = gen.choices(remaining, weights=weights, k=1)[0]
        chosen_advices.append(picked)
        remaining.remove(picked)

    selected_pairs: list[tuple[MatchAdvice, RecommendedPick]] = []
    for adv in chosen_advices:
        # Her maçta %70 niş/sürpriz seçim, %30 dengeli yüksek değerli seçim harmanı
        roll = gen.random()
        if roll < 0.72:
            pick = adv.bold_pick
        else:
            pick = adv.balanced_pick
        selected_pairs.append((adv, pick))

    legs = [
        CouponLeg(
            match_id=adv.match.id,
            match_label=f"{adv.match.home.name} - {adv.match.away.name}",
            league=adv.match.league,
            market_key=pick.market_key,
            market_label=pick.label,
            odds=pick.estimated_odds,
            model_prob=pick.model_prob,
            expected_value=pick.expected_value,
        )
        for adv, pick in selected_pairs
    ]

    total_odds = round(math.prod([l.odds for l in legs]), 2)
    combined_prob = math.prod([l.model_prob for l in legs])
    avg_conf = round(sum(p.confidence_score for _, p in selected_pairs) / len(selected_pairs), 1)
    unique_leagues = len({adv.match.league for adv, _ in selected_pairs})

    draft = CouponDraft(
        tier="SURPRIZ",
        title=f"Yapay Zeka Anlık Sürpriz Kuponu ({len(legs)} Maç)",
        subtitle=f"{unique_leagues} farklı ligden filtresiz, anlık niş ve yüksek oran harmanı — beğenmezsen yeniden üret!",
        legs=legs,
        total_odds=total_odds,
        combined_prob=combined_prob,
        avg_confidence=avg_conf,
        risk_label="Anlık Sürpriz",
    )
    return draft, selected_pairs
