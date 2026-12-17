from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


FormResult = Literal["G", "B", "M"]  # Galibiyet, Beraberlik, Mağlubiyet
CouponStatus = Literal["BEKLIYOR", "KAZANDI", "KAYBETTI"]
RiskTier = Literal["BANKO", "DENGELI", "SURPRIZ"]


@dataclass(frozen=True)
class RecentMatch:
    """Bir takımın son 5 maçından tek bir maçın detaylı istatistikleri."""

    opponent: str
    is_home: bool
    goals_for: int
    goals_against: int
    xg_for: float
    xg_against: float
    shots: int
    shots_on_target: int
    possession: int  # %0 - %100
    corners: int
    yellow_cards: int
    red_cards: int = 0

    @property
    def result(self) -> FormResult:
        if self.goals_for > self.goals_against:
            return "G"
        if self.goals_for == self.goals_against:
            return "B"
        return "M"


@dataclass(frozen=True)
class RecentStatsSummary:
    """Bir takımın son 5 maçındaki tüm istatistiklerinin özet ortalamaları."""

    matches_count: int
    wins: int
    draws: int
    losses: int
    goals_for_avg: float
    goals_against_avg: float
    xg_for_avg: float
    xg_against_avg: float
    shots_avg: float
    shots_on_target_avg: float
    possession_avg: float
    corners_avg: float
    cards_avg: float
    over_25_count: int
    btts_count: int
    clean_sheet_count: int


@dataclass(frozen=True)
class TeamStats:
    """Bir takımın form ve gol istatistikleri."""

    name: str
    short_name: str
    league_rank: int
    form: list[FormResult]
    goals_scored_avg: float
    goals_conceded_avg: float
    home_scored_avg: float
    home_conceded_avg: float
    away_scored_avg: float
    away_conceded_avg: float
    recent_matches: list[RecentMatch] = field(default_factory=list)


@dataclass(frozen=True)
class H2HMatch:
    """İki takım arasındaki geçmiş karşılaşma."""

    date: str
    home_team: str
    away_team: str
    home_goals: int
    away_goals: int


@dataclass(frozen=True)
class MarketOdds:
    """Bir maç için temel bahis piyasası oranları."""

    home_win: float  # MS 1
    draw: float  # MS X
    away_win: float  # MS 2
    over_25: float  # 2.5 Üst
    under_25: float  # 2.5 Alt
    btts_yes: float  # KG Var
    btts_no: float  # KG Yok


@dataclass(frozen=True)
class Match:
    """Fikstürdeki tek bir futbol maçı."""

    id: str
    league: str
    kickoff: str
    home: TeamStats
    away: TeamStats
    odds: MarketOdds
    h2h: list[H2HMatch] = field(default_factory=list)
    league_avg_goals: float = 2.65
    kickoff_iso: str = ""  # ISO 8601 UTC başlama saati (ör. 2026-11-21T20:00Z)


@dataclass(frozen=True)
class MarketEvaluation:
    """Tek bir bahis seçimi için istatistiksel değerlendirme ve Value Bet sonucu."""

    market_key: str
    label: str
    bookmaker_odds: float
    model_prob: float
    fair_odds: float
    expected_value: float
    is_value: bool


@dataclass(frozen=True)
class RecommendedPick:
    """Asistanın bir maç için önerdiği belirli bir bahis tercihi."""

    tier: RiskTier
    market_key: str
    label: str
    estimated_odds: float  # Büro oranı veya güvenli marketler için piyasa marjlı tahmini oran
    model_prob: float
    fair_odds: float
    expected_value: float
    confidence_score: float  # 1.0 - 10.0 arası güven puanı
    rationale: str  # Kısa gerekçe


@dataclass(frozen=True)
class MatchAnalysis:
    """Bir maçın Poisson, Value Bet ve Asistan Karar çıktısı."""

    match_id: str
    expected_home_goals: float
    expected_away_goals: float
    prob_home_win: float
    prob_draw: float
    prob_away_win: float
    prob_over_15: float
    prob_over_25: float
    prob_under_25: float
    prob_under_35: float
    prob_btts_yes: float
    prob_btts_no: float
    prob_dc_1x: float
    prob_dc_x2: float
    most_likely_score: tuple[int, int]
    most_likely_score_prob: float
    evaluations: list[MarketEvaluation]
    best_value_pick: MarketEvaluation | None
    summary_notes: list[str]
    prob_over_35: float = 0.0
    prob_over_45: float = 0.0
    prob_home_and_btts: float = 0.0
    prob_away_and_btts: float = 0.0
    prob_home_and_over25: float = 0.0
    prob_away_and_over25: float = 0.0
    prob_btts_and_over25: float = 0.0


@dataclass(frozen=True)
class MatchAdvice:
    """Asistanın tek bir maç için ürettiği kapsamlı karar raporu."""

    match: Match
    analysis: MatchAnalysis
    safe_pick: RecommendedPick
    balanced_pick: RecommendedPick
    bold_pick: RecommendedPick
    reasons: list[str]
    risk_warnings: list[str]
    overall_clarity_score: float  # Maçın tahmin edilebilirlik skoru (1-10)
    home_recent_summary: RecentStatsSummary | None = None
    away_recent_summary: RecentStatsSummary | None = None


@dataclass(frozen=True)
class CouponDraft:
    """Seçilen maçlardan otomatik üretilen kupon strateji taslağı."""

    tier: RiskTier
    title: str
    subtitle: str
    legs: list[CouponLeg]
    total_odds: float
    combined_prob: float
    avg_confidence: float
    risk_label: str


@dataclass(frozen=True)
class CouponLeg:
    """Kupona eklenen tek bir maç seçimi."""

    match_id: str
    match_label: str
    league: str
    market_key: str
    market_label: str
    odds: float
    model_prob: float
    expected_value: float


@dataclass
class SavedCoupon:
    """Veritabanında saklanan kupon kaydı."""

    id: int | None
    created_at: str
    title: str
    legs: list[CouponLeg]
    total_odds: float
    stake: float
    potential_payout: float
    status: CouponStatus = "BEKLIYOR"
