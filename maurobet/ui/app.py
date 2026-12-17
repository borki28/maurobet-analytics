from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import flet as ft

from maurobet.data import LiveESPNMatchDataProvider, MatchDataProvider, MockMatchDataProvider
from maurobet.engine import (
    advise_match,
    analyze_match,
    generate_ai_surprise_coupon,
    generate_coupon_drafts,
    generate_daily_coupon,
    recommend_stake,
)
from maurobet.engine.bankroll import StrategyType
from maurobet.models import (
    CouponDraft,
    MarketOdds,
    Match,
    MatchAdvice,
    RecommendedPick,
    RiskTier,
    TeamStats,
)
from maurobet.storage import MauroBetDB
from maurobet.ui.match_detail import build_match_detail_dialog
from maurobet.ui.theme import (
    ACCENT_AMBER,
    ACCENT_BLUE,
    ACCENT_GREEN,
    ACCENT_GREEN_BG,
    ACCENT_RED,
    ACCENT_RED_BG,
    BG_DARK,
    BORDER,
    SURFACE,
    SURFACE_ALT,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    form_badge,
    status_badge,
)


class MauroBetApp:
    """MauroBet — Futbol Analiz & Kupon Karar Asistanı."""

    def __init__(self, page: ft.Page, provider: MatchDataProvider | None = None, db: MauroBetDB | None = None) -> None:
        self.page = page
        self.db = db or MauroBetDB()
        self.is_live_data: bool = False

        if provider is not None:
            self.provider: MatchDataProvider = provider
            self.is_live_data = isinstance(provider, LiveESPNMatchDataProvider)
        else:
            live = LiveESPNMatchDataProvider()
            if live.get_matches():
                self.provider = live
                self.is_live_data = True
            else:
                self.provider = MockMatchDataProvider()
                self.is_live_data = False

        # Sekme ve filtre durumu
        self.active_tab: str = "assistant"  # assistant | daily | scanner | checker | history
        self.daily_tier: str = "AI_SURPRISE"  # AI_SURPRISE | DENGELI | BANKO | SURPRIZ
        self.ai_surprise_cache: tuple[CouponDraft, list[tuple[MatchAdvice, RecommendedPick]]] | None = None
        self.sidebar_league: str = "Tümü"
        self.scanner_preset: str = "ALL"
        self.scanner_min_clarity: float = 6.0

        # Kasa durumu
        self.bankroll: float = self.db.get_bankroll()
        self.strategy: StrategyType = self.db.get_strategy()  # type: ignore[assignment]

        # Maçlar ve analist raporları
        self.matches: list[Match] = self.provider.get_matches()
        self.advices: dict[str, MatchAdvice] = {m.id: advise_match(m) for m in self.matches}

        # Başlangıçta ilk 3 maçı seç ve gerçek son 5 maç istatistiklerini paralel çek
        self.selected_match_ids: list[str] = [m.id for m in self.matches[:3]]
        self._enrich_matches(self.selected_match_ids)

        # Manuel Seçim Kontrolcüsü (Seçimimi Kontrol Et) durumu
        self.custom_home_name: str = "Galatasaray"
        self.custom_away_name: str = "Beşiktaş"
        self.custom_home_scored: str = "2.2"
        self.custom_home_conceded: str = "0.9"
        self.custom_away_scored: str = "1.7"
        self.custom_away_conceded: str = "1.2"
        self.custom_market: str = "OVER_25"
        self.custom_odds: str = "1.80"
        self.custom_result: tuple[MatchAdvice, str, float] | None = None

        self._configure_page()
        self.render()

    def _configure_page(self) -> None:
        self.page.title = "MauroBet — Kişisel Futbol Analiz & Kupon Asistanı"
        self.page.bgcolor = BG_DARK
        self.page.theme_mode = ft.ThemeMode.DARK
        self.page.padding = ft.Padding.all(14)
        self.page.window.width = 1380
        self.page.window.height = 880
        self.page.window.min_width = 1100
        self.page.window.min_height = 720

    def _notify(self, message: str) -> None:
        snack = ft.SnackBar(
            content=ft.Text(message, color=TEXT_PRIMARY, weight=ft.FontWeight.W_500),
            bgcolor=SURFACE_ALT,
            duration=2400,
        )
        self.page.overlay.append(snack)
        snack.open = True
        self.page.update()

    # --- Canlı Veri Zenginleştirme & Etkileşimler ---

    def _enrich_matches(self, match_ids: list[str]) -> None:
        """Canlı sağlayıcıda seçili maçların gerçek son 5 maç istatistiklerini paralel çeker."""
        if not isinstance(self.provider, LiveESPNMatchDataProvider):
            return
        to_fetch = [
            mid
            for mid in match_ids
            if mid in self.advices and not self.advices[mid].match.home.recent_matches
        ]
        if not to_fetch:
            return
        with ThreadPoolExecutor(max_workers=min(5, len(to_fetch))) as pool:
            enriched_list = list(pool.map(self.provider.enrich_match_with_recent_stats, to_fetch))
        for enriched in enriched_list:
            if enriched is not None:
                self.advices[enriched.id] = advise_match(enriched)
        self.matches = self.provider.get_matches()

    def refresh_live_data(self) -> None:
        if isinstance(self.provider, LiveESPNMatchDataProvider):
            self.provider.refresh()
            self.matches = self.provider.get_matches()
            self.advices = {m.id: advise_match(m) for m in self.matches}
            self.selected_match_ids = [mid for mid in self.selected_match_ids if mid in self.advices]
            if not self.selected_match_ids and self.matches:
                self.selected_match_ids = [m.id for m in self.matches[:3]]
            self._enrich_matches(self.selected_match_ids)
            self.render()
            self._notify(f"Canlı veriler yenilendi ({len(self.matches)} güncel maç).")

    def toggle_match_selection(self, match_id: str) -> None:
        if match_id in self.selected_match_ids:
            self.selected_match_ids.remove(match_id)
        else:
            self.selected_match_ids.append(match_id)
            self._enrich_matches([match_id])
        self.render()

    def clear_selection(self) -> None:
        self.selected_match_ids.clear()
        self.render()

    def save_draft(self, draft: CouponDraft) -> None:
        rec = recommend_stake(
            bankroll=self.bankroll,
            combined_odds=draft.total_odds,
            combined_prob=draft.combined_prob,
            strategy=self.strategy,
        )
        default_stake = rec.recommended_stake if rec.recommended_stake > 0 else round(self.bankroll * 0.02, 2)
        stake_field = ft.TextField(
            label="Bu Taslak İçin Tutar (TL)",
            value=f"{default_stake:.2f}",
            border_color=BORDER,
            bgcolor=SURFACE_ALT,
            color=TEXT_PRIMARY,
            keyboard_type=ft.KeyboardType.NUMBER,
        )
        title_field = ft.TextField(
            label="Kupon Notu / Başlık",
            value=f"{draft.title} ({len(draft.legs)} Maç)",
            border_color=BORDER,
            bgcolor=SURFACE_ALT,
            color=TEXT_PRIMARY,
        )

        def _confirm(_e):
            try:
                stake = float(stake_field.value.replace(",", "."))
                if stake <= 0 or stake > self.bankroll:
                    raise ValueError
            except (ValueError, AttributeError):
                self._notify("Lütfen kasanız dahilinde geçerli bir tutar girin.")
                return
            title = (title_field.value or draft.title).strip()
            self.db.save_coupon(
                title=title,
                legs=draft.legs,
                total_odds=draft.total_odds,
                stake=stake,
            )
            self.bankroll = self.db.get_bankroll()
            self.page.pop_dialog()
            self.render()
            self._notify(f"'{title}' Kupon Notlarım'a kaydedildi!")

        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=SURFACE,
            title=ft.Text("Kupon Taslağını Kaydet", color=TEXT_PRIMARY, weight=ft.FontWeight.BOLD),
            content=ft.Container(
                width=380,
                content=ft.Column(
                    tight=True,
                    spacing=10,
                    controls=[
                        ft.Text(
                            f"Tahmini Toplam Oran: {draft.total_odds:.2f}  •  "
                            f"Ortalama Güven: {draft.avg_confidence:.1f}/10",
                            size=12,
                            color=ACCENT_GREEN,
                        ),
                        title_field,
                        stake_field,
                        ft.Text(rec.note, size=11, color=TEXT_SECONDARY),
                    ],
                ),
            ),
            actions=[
                ft.TextButton(content="İptal", on_click=lambda _e: self.page.pop_dialog()),
                ft.Button(content="Kaydet", bgcolor=ACCENT_GREEN, color="#022C22", on_click=_confirm),
            ],
        )
        self.page.show_dialog(dialog)

    def open_bankroll_dialog(self) -> None:
        amount_field = ft.TextField(
            label="Kasa Tutarı (TL)",
            value=f"{self.bankroll:.2f}",
            border_color=BORDER,
            bgcolor=SURFACE_ALT,
            color=TEXT_PRIMARY,
            keyboard_type=ft.KeyboardType.NUMBER,
        )
        strat_dd = ft.Dropdown(
            label="Öneri Stratejisi",
            value=self.strategy,
            border_color=BORDER,
            bgcolor=SURFACE_ALT,
            color=TEXT_PRIMARY,
            options=[
                ft.dropdown.Option("QUARTER_KELLY", "Çeyrek Kelly (+EV Odaklı)"),
                ft.dropdown.Option("HALF_KELLY", "Yarım Kelly (Agresif)"),
                ft.dropdown.Option("FLAT_2PCT", "Sabit Birim (%2 Kasa)"),
                ft.dropdown.Option("FLAT_5PCT", "Sabit Birim (%5 Kasa)"),
            ],
        )

        def _save(_e):
            try:
                val = float(amount_field.value.replace(",", "."))
                if val < 0:
                    raise ValueError
            except (ValueError, AttributeError):
                self._notify("Geçerli bir sayı girin.")
                return
            self.db.set_bankroll(val)
            self.db.set_strategy(strat_dd.value or "QUARTER_KELLY")
            self.bankroll = self.db.get_bankroll()
            self.strategy = self.db.get_strategy()  # type: ignore[assignment]
            self.page.pop_dialog()
            self.render()
            self._notify(f"Kasa ayarları güncellendi: {self.bankroll:.2f} TL")

        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=SURFACE,
            title=ft.Text("Kasa & Strateji Ayarları", color=TEXT_PRIMARY, weight=ft.FontWeight.BOLD),
            content=ft.Container(
                width=340,
                content=ft.Column(tight=True, spacing=12, controls=[amount_field, strat_dd]),
            ),
            actions=[
                ft.TextButton(content="İptal", on_click=lambda _e: self.page.pop_dialog()),
                ft.Button(content="Kaydet", bgcolor=ACCENT_GREEN, color="#022C22", on_click=_save),
            ],
        )
        self.page.show_dialog(dialog)

    def open_match_detail(self, match: Match) -> None:
        self._enrich_matches([match.id])
        adv = self.advices[match.id]
        dialog = build_match_detail_dialog(
            match=adv.match,
            analysis=adv.analysis,
            selected_market_key=None,
            on_toggle_pick=lambda m, _ev: self.toggle_match_selection(m.id),
            on_close=lambda: self.page.pop_dialog(),
        )
        self.page.show_dialog(dialog)

    # --- Üst Başlık ---

    def _build_header(self) -> ft.Container:
        perf = self.db.get_performance_summary()
        net_profit = float(perf["net_profit"])
        roi = float(perf["roi_pct"])
        profit_color = ACCENT_GREEN if net_profit >= 0 else ACCENT_RED

        def nav_btn(tab_id: str, label: str, icon: ft.IconData) -> ft.Button:
            active = self.active_tab == tab_id
            return ft.Button(
                content=label,
                icon=icon,
                bgcolor=ACCENT_GREEN if active else SURFACE_ALT,
                color="#022C22" if active else TEXT_PRIMARY,
                on_click=lambda _e, t=tab_id: self._switch_tab(t),
            )

        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=16, vertical=12),
            bgcolor=SURFACE,
            border=ft.Border.all(1, BORDER),
            border_radius=ft.BorderRadius.all(12),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Row(
                        spacing=12,
                        controls=[
                            ft.Container(
                                width=38,
                                height=38,
                                bgcolor=ACCENT_GREEN,
                                border_radius=ft.BorderRadius.all(10),
                                alignment=ft.Alignment.CENTER,
                                content=ft.Icon(ft.Icons.PSYCHOLOGY_ALT, color="#022C22", size=24),
                            ),
                            ft.Column(
                                spacing=1,
                                controls=[
                                    ft.Text("MAUROBET ASİSTAN", size=17, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                                    ft.Text("Kişisel Maç Analiz & Kupon Karar Destek Sistemi", size=11, color=TEXT_SECONDARY),
                                ],
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=6,
                        controls=[
                            nav_btn("assistant", "Kupon Asistanı", ft.Icons.AUTO_AWESOME),
                            nav_btn("daily", "Günün Kuponu (5 Maç)", ft.Icons.EMOJI_EVENTS_OUTLINED),
                            nav_btn("scanner", "Kriterle Tara", ft.Icons.FILTER_ALT_OUTLINED),
                            nav_btn("checker", "Seçimimi Kontrol Et", ft.Icons.FACT_CHECK_OUTLINED),
                            nav_btn("history", "Kupon Notlarım", ft.Icons.BOOKMARK_BORDER),
                        ],
                    ),
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Container(
                                padding=ft.Padding.symmetric(horizontal=8, vertical=6),
                                bgcolor=ACCENT_GREEN_BG if self.is_live_data else SURFACE_ALT,
                                border=ft.Border.all(1, ACCENT_GREEN if self.is_live_data else BORDER),
                                border_radius=ft.BorderRadius.all(8),
                                tooltip="Canlı maç verilerini yenile",
                                on_click=lambda _e: self.refresh_live_data(),
                                content=ft.Row(
                                    spacing=4,
                                    controls=[
                                        ft.Icon(
                                            ft.Icons.WIFI if self.is_live_data else ft.Icons.CLOUD_OFF,
                                            color=ACCENT_GREEN if self.is_live_data else TEXT_SECONDARY,
                                            size=15,
                                        ),
                                        ft.Text(
                                            f"Canlı ({len(self.matches)})" if self.is_live_data else "Mock Veri",
                                            size=11,
                                            weight=ft.FontWeight.BOLD,
                                            color=TEXT_PRIMARY,
                                        ),
                                    ],
                                ),
                            ),
                            ft.Container(
                                padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                                bgcolor=SURFACE_ALT,
                                border=ft.Border.all(1, BORDER),
                                border_radius=ft.BorderRadius.all(8),
                                content=ft.Column(
                                    spacing=0,
                                    controls=[
                                        ft.Text("Performans", size=10, color=TEXT_SECONDARY),
                                        ft.Text(
                                            f"{net_profit:+.0f} TL (%{roi:+.1f})",
                                            size=12,
                                            weight=ft.FontWeight.BOLD,
                                            color=profit_color,
                                        ),
                                    ],
                                ),
                            ),
                            ft.Container(
                                padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                                bgcolor=ACCENT_GREEN_BG,
                                border=ft.Border.all(1, ACCENT_GREEN),
                                border_radius=ft.BorderRadius.all(8),
                                on_click=lambda _e: self.open_bankroll_dialog(),
                                content=ft.Row(
                                    spacing=6,
                                    controls=[
                                        ft.Icon(ft.Icons.ACCOUNT_BALANCE_WALLET, color=ACCENT_GREEN, size=18),
                                        ft.Column(
                                            spacing=0,
                                            controls=[
                                                ft.Text("Kasa (Ayarla)", size=10, color="#A7F3D0"),
                                                ft.Text(
                                                    f"{self.bankroll:.0f} TL",
                                                    size=13,
                                                    weight=ft.FontWeight.BOLD,
                                                    color=TEXT_PRIMARY,
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                            ),
                        ],
                    ),
                ],
            ),
        )

    def _switch_tab(self, tab_id: str) -> None:
        self.active_tab = tab_id
        self.render()

    # --- 1. SEKME: KUPON ASİSTANI (Ana Ekran) ---

    def _confidence_pill(self, score: float) -> ft.Container:
        if score >= 7.5:
            bg, border_c, fg = ACCENT_GREEN_BG, ACCENT_GREEN, "#A7F3D0"
        elif score >= 5.5:
            bg, border_c, fg = "#451A03", ACCENT_AMBER, "#FDE68A"
        else:
            bg, border_c, fg = ACCENT_RED_BG, ACCENT_RED, "#FECACA"
        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=8, vertical=2),
            bgcolor=bg,
            border=ft.Border.all(1, border_c),
            border_radius=ft.BorderRadius.all(10),
            content=ft.Text(f"{score:.1f}/10", size=11, weight=ft.FontWeight.BOLD, color=fg),
        )

    def _build_draft_card(self, draft: CouponDraft) -> ft.Container:
        if draft.tier == "BANKO":
            accent, icon = ACCENT_GREEN, ft.Icons.SHIELD_OUTLINED
        elif draft.tier == "DENGELI":
            accent, icon = ACCENT_BLUE, ft.Icons.BALANCE
        else:
            accent, icon = ACCENT_AMBER, ft.Icons.LOCAL_FIRE_DEPARTMENT

        rec = recommend_stake(
            bankroll=self.bankroll,
            combined_odds=draft.total_odds,
            combined_prob=draft.combined_prob,
            strategy=self.strategy,
        )

        leg_rows = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text(
                        f"• {leg.match_label}",
                        size=11,
                        color=TEXT_SECONDARY,
                        expand=True,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        f"{leg.market_label} ({leg.odds:.2f})",
                        size=11,
                        weight=ft.FontWeight.BOLD,
                        color=TEXT_PRIMARY,
                    ),
                ],
            )
            for leg in draft.legs
        ]

        return ft.Container(
            expand=True,
            padding=ft.Padding.all(14),
            bgcolor=SURFACE,
            border=ft.Border.all(1, accent),
            border_radius=ft.BorderRadius.all(12),
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Row(
                                spacing=6,
                                controls=[
                                    ft.Icon(icon, color=accent, size=18),
                                    ft.Text(draft.title, size=14, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                                ],
                            ),
                            self._confidence_pill(draft.avg_confidence),
                        ],
                    ),
                    ft.Text(draft.subtitle, size=11, color=TEXT_SECONDARY),
                    ft.Divider(height=1, color=BORDER),
                    ft.Column(spacing=4, controls=leg_rows),
                    ft.Divider(height=1, color=BORDER),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Column(
                                spacing=1,
                                controls=[
                                    ft.Text("Tahmini Oran", size=10, color=TEXT_SECONDARY),
                                    ft.Text(f"{draft.total_odds:.2f}", size=15, weight=ft.FontWeight.BOLD, color=accent),
                                ],
                            ),
                            ft.Column(
                                spacing=1,
                                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text("Model İhtimali", size=10, color=TEXT_SECONDARY),
                                    ft.Text(
                                        f"%{draft.combined_prob * 100:.1f}",
                                        size=13,
                                        weight=ft.FontWeight.BOLD,
                                        color=TEXT_PRIMARY,
                                    ),
                                ],
                            ),
                            ft.Column(
                                spacing=1,
                                horizontal_alignment=ft.CrossAxisAlignment.END,
                                controls=[
                                    ft.Text("Önerilen Tutar", size=10, color=TEXT_SECONDARY),
                                    ft.Text(
                                        f"{rec.recommended_stake:.0f} TL"
                                        if rec.recommended_stake > 0
                                        else f"{self.bankroll * 0.02:.0f} TL (%2)",
                                        size=12,
                                        weight=ft.FontWeight.BOLD,
                                        color=TEXT_PRIMARY,
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ft.Button(
                        content="Bu Taslağı Kaydet",
                        icon=ft.Icons.BOOKMARK_ADD_OUTLINED,
                        bgcolor=SURFACE_ALT,
                        color=TEXT_PRIMARY,
                        on_click=lambda _e, d=draft: self.save_draft(d),
                    ),
                ],
            ),
        )

    def _build_pick_box(self, title: str, pick: RecommendedPick, accent: str) -> ft.Container:
        ev_pct = pick.expected_value * 100
        ev_text = f"+{ev_pct:.1f}% EV" if ev_pct > 0 else f"Adil: {pick.fair_odds:.2f}"
        return ft.Container(
            expand=True,
            padding=ft.Padding.all(10),
            bgcolor=SURFACE_ALT,
            border=ft.Border.all(1, BORDER),
            border_radius=ft.BorderRadius.all(10),
            content=ft.Column(
                spacing=5,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text(title, size=11, weight=ft.FontWeight.BOLD, color=accent),
                            self._confidence_pill(pick.confidence_score),
                        ],
                    ),
                    ft.Text(pick.label, size=14, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                    ft.Text(
                        f"Olasılık: %{pick.model_prob * 100:.0f}  •  Oran: ~{pick.estimated_odds:.2f}  •  {ev_text}",
                        size=11,
                        color=TEXT_SECONDARY,
                    ),
                    ft.Text(pick.rationale, size=11, color=TEXT_PRIMARY),
                ],
            ),
        )

    def _build_recent_stats_strip(self, adv: MatchAdvice) -> ft.Container:
        """İki takımın son 5 maçındaki tüm istatistik ortalamalarını yan yana özetler."""
        h = adv.home_recent_summary
        a = adv.away_recent_summary
        if not h or not a:
            return ft.Container()

        def stat_cell(label: str, home_val: str, away_val: str) -> ft.Container:
            return ft.Container(
                expand=True,
                padding=ft.Padding.symmetric(horizontal=6, vertical=6),
                bgcolor=BG_DARK,
                border=ft.Border.all(1, BORDER),
                border_radius=ft.BorderRadius.all(6),
                content=ft.Column(
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=2,
                    controls=[
                        ft.Text(label, size=10, color=TEXT_SECONDARY),
                        ft.Text(
                            f"{home_val}  |  {away_val}",
                            size=11,
                            weight=ft.FontWeight.BOLD,
                            color=TEXT_PRIMARY,
                        ),
                    ],
                ),
            )

        return ft.Container(
            padding=ft.Padding.all(8),
            bgcolor=SURFACE_ALT,
            border=ft.Border.all(1, BORDER),
            border_radius=ft.BorderRadius.all(8),
            content=ft.Column(
                spacing=6,
                controls=[
                    ft.Text(
                        f"Son 5 Maç İstatistik Karşılaştırması ({adv.match.home.short_name}  |  {adv.match.away.short_name})",
                        size=11,
                        weight=ft.FontWeight.BOLD,
                        color=ACCENT_BLUE,
                    ),
                    ft.Row(
                        spacing=6,
                        controls=[
                            stat_cell("xG (Üretilen)", f"{h.xg_for_avg:.2f}", f"{a.xg_for_avg:.2f}"),
                            stat_cell("xGA (Verilen)", f"{h.xg_against_avg:.2f}", f"{a.xg_against_avg:.2f}"),
                            stat_cell("Şut (İsb.)", f"{h.shots_avg:.0f} ({h.shots_on_target_avg:.1f})", f"{a.shots_avg:.0f} ({a.shots_on_target_avg:.1f})"),
                            stat_cell("Top %", f"%{h.possession_avg:.0f}", f"%{a.possession_avg:.0f}"),
                            stat_cell("Korner", f"{h.corners_avg:.1f}", f"{a.corners_avg:.1f}"),
                            stat_cell("Kart", f"{h.cards_avg:.1f}", f"{a.cards_avg:.1f}"),
                            stat_cell("2.5 Üst / KG", f"{h.over_25_count}/5 • {h.btts_count}/5", f"{a.over_25_count}/5 • {a.btts_count}/5"),
                        ],
                    ),
                ],
            ),
        )

    def _build_analyst_match_card(self, adv: MatchAdvice) -> ft.Container:
        m = adv.match
        a = adv.analysis
        return ft.Container(
            padding=ft.Padding.all(14),
            bgcolor=SURFACE,
            border=ft.Border.all(1, BORDER),
            border_radius=ft.BorderRadius.all(12),
            content=ft.Column(
                spacing=10,
                controls=[
                    # Üst başlık: Takımlar, Formlar, xG ve Detay butonu
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Column(
                                spacing=4,
                                controls=[
                                    ft.Row(
                                        spacing=8,
                                        controls=[
                                            ft.Text(m.league, size=11, color=ACCENT_BLUE, weight=ft.FontWeight.BOLD),
                                            ft.Text(f"• {m.kickoff}", size=11, color=TEXT_SECONDARY),
                                            ft.Text(
                                                f"• Beklenen Gol: {a.expected_home_goals:.2f} - {a.expected_away_goals:.2f}",
                                                size=11,
                                                color=ACCENT_AMBER,
                                                weight=ft.FontWeight.BOLD,
                                            ),
                                            ft.Text(
                                                f"• Olası Skor: {a.most_likely_score[0]}-{a.most_likely_score[1]}",
                                                size=11,
                                                color=TEXT_SECONDARY,
                                            ),
                                        ],
                                    ),
                                    ft.Text(
                                        f"{m.home.name}  vs  {m.away.name}",
                                        size=16,
                                        weight=ft.FontWeight.BOLD,
                                        color=TEXT_PRIMARY,
                                    ),
                                    ft.Row(
                                        spacing=14,
                                        controls=[
                                            ft.Row(
                                                spacing=3,
                                                controls=[
                                                    ft.Text(f"{m.home.short_name}:", size=11, color=TEXT_SECONDARY),
                                                    *[form_badge(r) for r in m.home.form],
                                                ],
                                            ),
                                            ft.Row(
                                                spacing=3,
                                                controls=[
                                                    ft.Text(f"{m.away.short_name}:", size=11, color=TEXT_SECONDARY),
                                                    *[form_badge(r) for r in m.away.form],
                                                ],
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Row(
                                spacing=6,
                                controls=[
                                    ft.TextButton(
                                        content="Son 5 Maç & Tüm İstatistikler",
                                        icon=ft.Icons.BAR_CHART,
                                        on_click=lambda _e, match=m: self.open_match_detail(match),
                                    ),
                                    ft.IconButton(
                                        icon=ft.Icons.CLOSE,
                                        icon_color=TEXT_SECONDARY,
                                        tooltip="Analiz listesinden çıkar",
                                        on_click=lambda _e, mid=m.id: self.toggle_match_selection(mid),
                                    ),
                                ],
                            ),
                        ],
                    ),
                    # Son 5 Maç İstatistik Karşılaştırması
                    self._build_recent_stats_strip(adv),
                    # 3 Seviye Öneri Kartı
                    ft.Row(
                        spacing=10,
                        controls=[
                            self._build_pick_box("GÜVENLİ / BANKO", adv.safe_pick, ACCENT_GREEN),
                            self._build_pick_box("DENGELİ / İDEAL", adv.balanced_pick, ACCENT_BLUE),
                            self._build_pick_box("NİŞ / YÜKSEK ORAN", adv.bold_pick, ACCENT_AMBER),
                        ],
                    ),
                    # Nedenler ve Neden Değil / Risk Uyarıları
                    ft.Row(
                        spacing=10,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                        controls=[
                            ft.Container(
                                expand=True,
                                padding=ft.Padding.all(10),
                                bgcolor=BG_DARK,
                                border=ft.Border.all(1, BORDER),
                                border_radius=ft.BorderRadius.all(8),
                                content=ft.Column(
                                    spacing=4,
                                    controls=[
                                        ft.Text(
                                            "Neden Bu Seçimler? (Son 5 Maç Analizi)",
                                            size=12,
                                            weight=ft.FontWeight.BOLD,
                                            color=ACCENT_GREEN,
                                        ),
                                        *[ft.Text(f"• {r}", size=11, color=TEXT_SECONDARY) for r in adv.reasons],
                                    ],
                                ),
                            ),
                            ft.Container(
                                expand=True,
                                padding=ft.Padding.all(10),
                                bgcolor=BG_DARK,
                                border=ft.Border.all(1, BORDER),
                                border_radius=ft.BorderRadius.all(8),
                                content=ft.Column(
                                    spacing=4,
                                    controls=[
                                        ft.Text(
                                            "Neden Değil? / Dikkat Edilecek Riskler",
                                            size=12,
                                            weight=ft.FontWeight.BOLD,
                                            color=ACCENT_AMBER,
                                        ),
                                        *[ft.Text(f"• {w}", size=11, color=TEXT_SECONDARY) for w in adv.risk_warnings],
                                    ],
                                ),
                            ),
                        ],
                    ),
                ],
            ),
        )

    def _build_assistant_view(self) -> ft.Row:
        # Sol Panel: Aklımdaki Maçları Seç
        leagues = ["Tümü", *self.provider.get_leagues()]
        league_dd = ft.Dropdown(
            label="Lig Filtresi",
            value=self.sidebar_league,
            border_color=BORDER,
            bgcolor=SURFACE_ALT,
            color=TEXT_PRIMARY,
            text_size=12,
            options=[ft.dropdown.Option(lg, lg) for lg in leagues],
            on_select=lambda e: self._set_sidebar_league(e.control.value),
        )

        visible_matches = self.provider.get_matches(self.sidebar_league)
        match_checklist: list[ft.Control] = []
        for m in visible_matches:
            checked = m.id in self.selected_match_ids
            adv = self.advices[m.id]
            match_checklist.append(
                ft.Container(
                    padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                    bgcolor=ACCENT_GREEN_BG if checked else SURFACE_ALT,
                    border=ft.Border.all(1, ACCENT_GREEN if checked else BORDER),
                    border_radius=ft.BorderRadius.all(8),
                    on_click=lambda _e, mid=m.id: self.toggle_match_selection(mid),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Row(
                                spacing=8,
                                expand=True,
                                controls=[
                                    ft.Icon(
                                        ft.Icons.CHECK_BOX if checked else ft.Icons.CHECK_BOX_OUTLINE_BLANK,
                                        color=ACCENT_GREEN if checked else TEXT_SECONDARY,
                                        size=18,
                                    ),
                                    ft.Column(
                                        spacing=1,
                                        expand=True,
                                        controls=[
                                            ft.Text(
                                                f"{m.home.name} - {m.away.name}",
                                                size=12,
                                                weight=ft.FontWeight.BOLD,
                                                color=TEXT_PRIMARY,
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            ft.Text(
                                                f"{m.league} • {m.kickoff}",
                                                size=10,
                                                color=TEXT_SECONDARY,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            self._confidence_pill(adv.overall_clarity_score),
                        ],
                    ),
                )
            )

        sidebar = ft.Container(
            width=310,
            padding=ft.Padding.all(12),
            bgcolor=SURFACE,
            border=ft.Border.all(1, BORDER),
            border_radius=ft.BorderRadius.all(12),
            content=ft.Column(
                spacing=10,
                expand=True,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text(
                                f"Aklımdaki Maçlar ({len(self.selected_match_ids)})",
                                size=14,
                                weight=ft.FontWeight.BOLD,
                                color=TEXT_PRIMARY,
                            ),
                            ft.TextButton(
                                content="Temizle",
                                disabled=not self.selected_match_ids,
                                on_click=lambda _e: self.clear_selection(),
                            ),
                        ],
                    ),
                    ft.Text(
                        "Kuponuna eklemeyi düşündüğün maçları seç, asistan senin için analiz etsin.",
                        size=11,
                        color=TEXT_SECONDARY,
                    ),
                    league_dd,
                    ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=6, controls=match_checklist),
                ],
            ),
        )

        # Sağ Çalışma Alanı: 3 Otomatik Taslak + Maç Bazlı Analist Kartları
        selected_advices = [self.advices[mid] for mid in self.selected_match_ids if mid in self.advices]
        if not selected_advices:
            right_content: ft.Control = ft.Container(
                expand=True,
                bgcolor=SURFACE,
                border=ft.Border.all(1, BORDER),
                border_radius=ft.BorderRadius.all(12),
                alignment=ft.Alignment.CENTER,
                content=ft.Column(
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=10,
                    controls=[
                        ft.Icon(ft.Icons.AUTO_AWESOME, size=48, color=ACCENT_GREEN),
                        ft.Text("Analiz İçin Maç Seç", size=18, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                        ft.Text(
                            "Soldaki listeden aklındaki maçları işaretle veya 'Kriterle Tara' sekmesinden istatistiklere göre maç bul.",
                            size=13,
                            color=TEXT_SECONDARY,
                        ),
                    ],
                ),
            )
        else:
            drafts = generate_coupon_drafts(selected_advices)
            right_content = ft.Column(
                expand=True,
                scroll=ft.ScrollMode.AUTO,
                spacing=14,
                controls=[
                    ft.Text(
                        f"Seçtiğin {len(selected_advices)} Maç İçin Otomatik Kupon Stratejileri",
                        size=16,
                        weight=ft.FontWeight.BOLD,
                        color=TEXT_PRIMARY,
                    ),
                    ft.Row(spacing=10, controls=[self._build_draft_card(d) for d in drafts]),
                    ft.Divider(height=4, color=BORDER),
                    ft.Text(
                        "Maç Bazlı Analist Raporları (Ne Oynanır & Neden?)",
                        size=16,
                        weight=ft.FontWeight.BOLD,
                        color=TEXT_PRIMARY,
                    ),
                    *[self._build_analyst_match_card(adv) for adv in selected_advices],
                ],
            )

        return ft.Row(
            expand=True,
            spacing=14,
            vertical_alignment=ft.CrossAxisAlignment.STRETCH,
            controls=[sidebar, ft.Container(expand=True, content=right_content)],
        )

    def _set_sidebar_league(self, league: str) -> None:
        self.sidebar_league = league or "Tümü"
        self.render()

    # --- 1.5 SEKME: GÜNÜN KUPONU (5 MAÇ - TÜM LİGLERDEN) ---

    def _set_daily_tier(self, tier: str) -> None:
        self.daily_tier = tier
        if tier == "AI_SURPRISE" and self.ai_surprise_cache is None:
            self._regenerate_ai_surprise(render_after=False)
        self.render()

    def _regenerate_ai_surprise(self, render_after: bool = True) -> None:
        all_advices = list(self.advices.values())
        draft, pairs = generate_ai_surprise_coupon(all_advices, match_count=5)
        daily_ids = [adv.match.id for adv, _ in pairs]
        self._enrich_matches(daily_ids)
        # Zenginleştirilmiş son 5 maç verileriyle aynı 5 maçı güncelle
        refreshed_advices = [self.advices[mid] for mid in daily_ids if mid in self.advices]
        self.ai_surprise_cache = generate_ai_surprise_coupon(refreshed_advices, match_count=len(refreshed_advices))
        self.daily_tier = "AI_SURPRISE"
        if render_after:
            self.render()
            self._notify("Yapay zeka yeni bir 5 maçlık anlık sürpriz kupon üretti!")

    def _load_daily_into_assistant(self, match_ids: list[str]) -> None:
        self.selected_match_ids = list(match_ids)
        self.active_tab = "assistant"
        self.render()
        self._notify("Günün 5 maçı Kupon Asistanı'na aktarıldı!")

    def _build_daily_coupon_view(self) -> ft.Column:
        if self.daily_tier == "AI_SURPRISE":
            if self.ai_surprise_cache is None:
                self._regenerate_ai_surprise(render_after=False)
            assert self.ai_surprise_cache is not None
            draft, pairs = self.ai_surprise_cache
        else:
            all_advices = list(self.advices.values())
            draft, pairs = generate_daily_coupon(all_advices, tier=self.daily_tier, match_count=5)  # type: ignore[arg-type]
            daily_ids = [adv.match.id for adv, _ in pairs]
            self._enrich_matches(daily_ids)
            all_advices = list(self.advices.values())
            draft, pairs = generate_daily_coupon(all_advices, tier=self.daily_tier, match_count=5)  # type: ignore[arg-type]
        rec = recommend_stake(
            bankroll=self.bankroll,
            combined_odds=draft.total_odds,
            combined_prob=draft.combined_prob,
            strategy=self.strategy,
        )

        tier_buttons = ft.Row(
            spacing=8,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Button(
                    content="Anlık Sürpriz Kupon (YZ)",
                    icon=ft.Icons.CASINO_OUTLINED,
                    bgcolor=ACCENT_AMBER if self.daily_tier == "AI_SURPRISE" else SURFACE_ALT,
                    color="#451A03" if self.daily_tier == "AI_SURPRISE" else TEXT_PRIMARY,
                    on_click=lambda _e: self._set_daily_tier("AI_SURPRISE"),
                ),
                ft.Button(
                    content="Yeni Sürpriz Üret",
                    icon=ft.Icons.REFRESH,
                    bgcolor=ACCENT_GREEN,
                    color="#022C22",
                    on_click=lambda _e: self._regenerate_ai_surprise(render_after=True),
                ),
                ft.Button(
                    content="İdeal / Dengeli (5 Maç)",
                    icon=ft.Icons.BALANCE,
                    bgcolor=ACCENT_BLUE if self.daily_tier == "DENGELI" else SURFACE_ALT,
                    color=TEXT_PRIMARY,
                    on_click=lambda _e: self._set_daily_tier("DENGELI"),
                ),
                ft.Button(
                    content="Banko / Güvenli (5 Maç)",
                    icon=ft.Icons.SHIELD_OUTLINED,
                    bgcolor=ACCENT_GREEN if self.daily_tier == "BANKO" else SURFACE_ALT,
                    color="#022C22" if self.daily_tier == "BANKO" else TEXT_PRIMARY,
                    on_click=lambda _e: self._set_daily_tier("BANKO"),
                ),
                ft.Button(
                    content="Niş / Yüksek Oran (5 Maç)",
                    icon=ft.Icons.LOCAL_FIRE_DEPARTMENT,
                    bgcolor=ACCENT_AMBER if self.daily_tier == "SURPRIZ" else SURFACE_ALT,
                    color="#451A03" if self.daily_tier == "SURPRIZ" else TEXT_PRIMARY,
                    on_click=lambda _e: self._set_daily_tier("SURPRIZ"),
                ),
            ],
        )

        accent = ACCENT_GREEN if self.daily_tier == "BANKO" else (ACCENT_BLUE if self.daily_tier == "DENGELI" else ACCENT_AMBER)

        summary_banner = ft.Container(
            padding=ft.Padding.all(16),
            bgcolor=SURFACE,
            border=ft.Border.all(1, accent),
            border_radius=ft.BorderRadius.all(12),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Column(
                        spacing=4,
                        controls=[
                            ft.Row(
                                spacing=8,
                                controls=[
                                    ft.Icon(ft.Icons.EMOJI_EVENTS, color=accent, size=22),
                                    ft.Text(draft.title, size=18, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                                    self._confidence_pill(draft.avg_confidence),
                                ],
                            ),
                            ft.Text(draft.subtitle, size=12, color=TEXT_SECONDARY),
                            ft.Text(
                                f"Toplam Tahmini Oran: {draft.total_odds:.2f}  •  "
                                f"Model İhtimali: %{draft.combined_prob * 100:.1f}  •  "
                                f"Önerilen Kasa Tutarı: "
                                f"{rec.recommended_stake:.0f} TL"
                                if rec.recommended_stake > 0
                                else f"Toplam Tahmini Oran: {draft.total_odds:.2f}  •  "
                                f"Model İhtimali: %{draft.combined_prob * 100:.1f}  •  "
                                f"Önerilen Tutar: {self.bankroll * 0.02:.0f} TL (%2 Kasa)",
                                size=13,
                                weight=ft.FontWeight.BOLD,
                                color=accent,
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Button(
                                content="Asistana Aktar",
                                icon=ft.Icons.AUTO_AWESOME,
                                bgcolor=SURFACE_ALT,
                                color=TEXT_PRIMARY,
                                on_click=lambda _e: self._load_daily_into_assistant([adv.match.id for adv, _ in pairs]),
                            ),
                            ft.Button(
                                content="Günün Kuponunu Kaydet",
                                icon=ft.Icons.BOOKMARK_ADD,
                                bgcolor=ACCENT_GREEN,
                                color="#022C22",
                                on_click=lambda _e: self.save_draft(draft),
                            ),
                        ],
                    ),
                ],
            ),
        )

        match_cards: list[ft.Control] = []
        for idx, (adv, pick) in enumerate(pairs, start=1):
            m = adv.match
            h = adv.home_recent_summary
            a = adv.away_recent_summary
            ev_pct = pick.expected_value * 100
            mini_stats = (
                f"Son 5 Maç → xG: {h.xg_for_avg:.2f} vs {a.xg_for_avg:.2f}  |  "
                f"İsb. Şut: {h.shots_on_target_avg:.1f} vs {a.shots_on_target_avg:.1f}  |  "
                f"2.5Ü: {h.over_25_count}/5 & {a.over_25_count}/5  |  "
                f"Korner: {h.corners_avg + a.corners_avg:.1f}/maç"
                if h and a
                else ""
            )

            match_cards.append(
                ft.Container(
                    padding=ft.Padding.all(14),
                    bgcolor=SURFACE,
                    border=ft.Border.all(1, BORDER),
                    border_radius=ft.BorderRadius.all(10),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Row(
                                spacing=12,
                                expand=True,
                                controls=[
                                    ft.Container(
                                        width=32,
                                        height=32,
                                        bgcolor=SURFACE_ALT,
                                        border=ft.Border.all(1, accent),
                                        border_radius=ft.BorderRadius.all(8),
                                        alignment=ft.Alignment.CENTER,
                                        content=ft.Text(f"#{idx}", size=13, weight=ft.FontWeight.BOLD, color=accent),
                                    ),
                                    ft.Column(
                                        spacing=3,
                                        expand=True,
                                        controls=[
                                            ft.Row(
                                                spacing=8,
                                                controls=[
                                                    ft.Text(f"{m.league} • {m.kickoff}", size=11, color=ACCENT_BLUE, weight=ft.FontWeight.BOLD),
                                                    ft.Text(
                                                        f"Skor Tahmini: {adv.analysis.most_likely_score[0]}-{adv.analysis.most_likely_score[1]}",
                                                        size=11,
                                                        color=TEXT_SECONDARY,
                                                    ),
                                                ],
                                            ),
                                            ft.Text(
                                                f"{m.home.name}  vs  {m.away.name}",
                                                size=15,
                                                weight=ft.FontWeight.BOLD,
                                                color=TEXT_PRIMARY,
                                            ),
                                            ft.Text(mini_stats, size=11, color=TEXT_SECONDARY),
                                            ft.Text(f"Neden seçildi? {pick.rationale}", size=12, color=TEXT_PRIMARY),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Column(
                                horizontal_alignment=ft.CrossAxisAlignment.END,
                                spacing=4,
                                controls=[
                                    self._confidence_pill(pick.confidence_score),
                                    ft.Container(
                                        padding=ft.Padding.symmetric(horizontal=10, vertical=5),
                                        bgcolor=ACCENT_GREEN_BG if self.daily_tier == "BANKO" else SURFACE_ALT,
                                        border=ft.Border.all(1, accent),
                                        border_radius=ft.BorderRadius.all(8),
                                        content=ft.Text(
                                            f"{pick.label}  @ ~{pick.estimated_odds:.2f}",
                                            size=13,
                                            weight=ft.FontWeight.BOLD,
                                            color=TEXT_PRIMARY,
                                        ),
                                    ),
                                    ft.Text(
                                        f"İhtimal: %{pick.model_prob * 100:.0f}  •  EV: {ev_pct:+.1f}%",
                                        size=11,
                                        color=ACCENT_GREEN if ev_pct > 0 else TEXT_SECONDARY,
                                    ),
                                    ft.TextButton(
                                        content="Son 5 Maç Detay",
                                        on_click=lambda _e, match=m: self.open_match_detail(match),
                                    ),
                                ],
                            ),
                        ],
                    ),
                )
            )

        return ft.Column(
            expand=True,
            spacing=12,
            controls=[
                tier_buttons,
                summary_banner,
                ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=10, controls=match_cards),
            ],
        )

    # --- 2. SEKME: KRİTERLE TARA (İstatistik Tarayıcı) ---

    def _set_scanner_preset(self, preset: str) -> None:
        self.scanner_preset = preset
        self.render()

    def _build_scanner_view(self) -> ft.Column:
        presets = [
            ("ALL", "Tüm Maçlar"),
            ("OVER25", "Bol Gollü (2.5 Üst ≥ %55)"),
            ("BTTS", "KG Var Güçlü (≥ %55)"),
            ("SAFE15", "Banko 1.5 Üst (≥ %78)"),
            ("HOME_FAV", "Ev Sahibi Favori (MS 1 ≥ %48)"),
            ("VALUE", "Pozitif Değerli (+EV)"),
        ]

        preset_row = ft.Row(
            spacing=8,
            scroll=ft.ScrollMode.AUTO,
            controls=[
                ft.Button(
                    content=label,
                    bgcolor=ACCENT_BLUE if self.scanner_preset == key else SURFACE_ALT,
                    color=TEXT_PRIMARY,
                    on_click=lambda _e, k=key: self._set_scanner_preset(k),
                )
                for key, label in presets
            ],
        )

        matched: list[MatchAdvice] = []
        for m in self.matches:
            adv = self.advices[m.id]
            a = adv.analysis
            if adv.overall_clarity_score < self.scanner_min_clarity:
                continue
            if self.scanner_preset == "OVER25" and a.prob_over_25 < 0.55:
                continue
            elif self.scanner_preset == "BTTS" and a.prob_btts_yes < 0.55:
                continue
            elif self.scanner_preset == "SAFE15" and a.prob_over_15 < 0.78:
                continue
            elif self.scanner_preset == "HOME_FAV" and a.prob_home_win < 0.48:
                continue
            elif self.scanner_preset == "VALUE" and a.best_value_pick is None:
                continue
            matched.append(adv)

        matched.sort(key=lambda x: x.overall_clarity_score, reverse=True)

        result_cards: list[ft.Control] = []
        if not matched:
            result_cards.append(
                ft.Container(
                    padding=ft.Padding.all(30),
                    alignment=ft.Alignment.CENTER,
                    content=ft.Text("Bu kriterlere uyan maç bulunamadı. Filtreleri biraz gevşetebilirsin.", color=TEXT_SECONDARY),
                )
            )
        else:
            for adv in matched:
                m = adv.match
                a = adv.analysis
                in_list = m.id in self.selected_match_ids
                result_cards.append(
                    ft.Container(
                        padding=ft.Padding.all(14),
                        bgcolor=SURFACE,
                        border=ft.Border.all(1, ACCENT_GREEN if in_list else BORDER),
                        border_radius=ft.BorderRadius.all(10),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[
                                ft.Column(
                                    spacing=4,
                                    expand=True,
                                    controls=[
                                        ft.Row(
                                            spacing=8,
                                            controls=[
                                                ft.Text(f"{m.league} • {m.kickoff}", size=11, color=TEXT_SECONDARY),
                                                self._confidence_pill(adv.overall_clarity_score),
                                            ],
                                        ),
                                        ft.Text(
                                            f"{m.home.name} vs {m.away.name}",
                                            size=15,
                                            weight=ft.FontWeight.BOLD,
                                            color=TEXT_PRIMARY,
                                        ),
                                        ft.Text(
                                            f"xG: {a.expected_home_goals:.2f}-{a.expected_away_goals:.2f}  |  "
                                            f"1.5 Üst: %{a.prob_over_15 * 100:.0f}  |  "
                                            f"2.5 Üst: %{a.prob_over_25 * 100:.0f}  |  "
                                            f"KG Var: %{a.prob_btts_yes * 100:.0f}",
                                            size=12,
                                            color=TEXT_SECONDARY,
                                        ),
                                        ft.Text(
                                            f"Güvenli Öneri: {adv.safe_pick.label}  •  İdeal Öneri: {adv.balanced_pick.label}",
                                            size=12,
                                            color=ACCENT_GREEN,
                                            weight=ft.FontWeight.W_600,
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    spacing=8,
                                    controls=[
                                        ft.TextButton(
                                            content="İstatistikler",
                                            on_click=lambda _e, match=m: self.open_match_detail(match),
                                        ),
                                        ft.Button(
                                            content="Asistanda ✓" if in_list else "Asistana Ekle",
                                            bgcolor=ACCENT_GREEN if in_list else SURFACE_ALT,
                                            color="#022C22" if in_list else TEXT_PRIMARY,
                                            on_click=lambda _e, mid=m.id: self.toggle_match_selection(mid),
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    )
                )

        return ft.Column(
            expand=True,
            spacing=12,
            controls=[
                ft.Text("İstatistik Kriterlerine Göre Maç Tara", size=16, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                preset_row,
                ft.Text(f"{len(matched)} maç bulundu", size=12, color=TEXT_SECONDARY),
                ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=10, controls=result_cards),
            ],
        )

    # --- 3. SEKME: SEÇİMİMİ KONTROL ET (Kendi Maçını Analiz Et) ---

    def _run_custom_check(self) -> None:
        try:
            hs = float(self.custom_home_scored.replace(",", "."))
            hc = float(self.custom_home_conceded.replace(",", "."))
            as_ = float(self.custom_away_scored.replace(",", "."))
            ac = float(self.custom_away_conceded.replace(",", "."))
            user_odds = float(self.custom_odds.replace(",", "."))
            if user_odds <= 1.01 or hs < 0 or hc < 0 or as_ < 0 or ac < 0:
                raise ValueError
        except ValueError:
            self._notify("Lütfen gol ortalamaları ve oran için geçerli sayılar girin.")
            return

        custom_match = Match(
            id="custom-check",
            league="Özel Analiz",
            kickoff="Kullanıcı Girişi",
            home=TeamStats(
                name=self.custom_home_name.strip() or "Ev Sahibi",
                short_name="EV",
                league_rank=5,
                form=["G", "B", "G", "B", "G"],
                goals_scored_avg=hs,
                goals_conceded_avg=hc,
                home_scored_avg=hs,
                home_conceded_avg=hc,
                away_scored_avg=hs,
                away_conceded_avg=hc,
            ),
            away=TeamStats(
                name=self.custom_away_name.strip() or "Deplasman",
                short_name="DEP",
                league_rank=5,
                form=["G", "B", "M", "G", "B"],
                goals_scored_avg=as_,
                goals_conceded_avg=ac,
                home_scored_avg=as_,
                home_conceded_avg=ac,
                away_scored_avg=as_,
                away_conceded_avg=ac,
            ),
            odds=MarketOdds(
                home_win=user_odds if self.custom_market == "MS_1" else 2.20,
                draw=user_odds if self.custom_market == "MS_X" else 3.30,
                away_win=user_odds if self.custom_market == "MS_2" else 3.10,
                over_25=user_odds if self.custom_market == "OVER_25" else 1.85,
                under_25=user_odds if self.custom_market == "UNDER_25" else 1.95,
                btts_yes=user_odds if self.custom_market == "BTTS_YES" else 1.75,
                btts_no=user_odds if self.custom_market == "BTTS_NO" else 2.05,
            ),
        )
        advice = advise_match(custom_match)
        self.custom_result = (advice, self.custom_market, user_odds)
        self.render()

    def _build_checker_view(self) -> ft.Column:
        form_card = ft.Container(
            padding=ft.Padding.all(16),
            bgcolor=SURFACE,
            border=ft.Border.all(1, BORDER),
            border_radius=ft.BorderRadius.all(12),
            content=ft.Column(
                spacing=12,
                controls=[
                    ft.Text(
                        "Aklındaki Maç ve Seçimi Kontrol Et",
                        size=16,
                        weight=ft.FontWeight.BOLD,
                        color=TEXT_PRIMARY,
                    ),
                    ft.Text(
                        "Fikstürde olmayan herhangi bir maçın gol ortalamalarını ve oynayacağın oranı gir; "
                        "asistan seçiminin mantıklı olup olmadığını ve daha güvenli alternatifini hesaplasın.",
                        size=12,
                        color=TEXT_SECONDARY,
                    ),
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.TextField(
                                label="Ev Sahibi Takım",
                                value=self.custom_home_name,
                                expand=True,
                                bgcolor=SURFACE_ALT,
                                border_color=BORDER,
                                on_change=lambda e: setattr(self, "custom_home_name", e.control.value),
                            ),
                            ft.TextField(
                                label="Ev Atılan Gol Ort.",
                                value=self.custom_home_scored,
                                width=160,
                                bgcolor=SURFACE_ALT,
                                border_color=BORDER,
                                on_change=lambda e: setattr(self, "custom_home_scored", e.control.value),
                            ),
                            ft.TextField(
                                label="Ev Yenilen Gol Ort.",
                                value=self.custom_home_conceded,
                                width=160,
                                bgcolor=SURFACE_ALT,
                                border_color=BORDER,
                                on_change=lambda e: setattr(self, "custom_home_conceded", e.control.value),
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.TextField(
                                label="Deplasman Takım",
                                value=self.custom_away_name,
                                expand=True,
                                bgcolor=SURFACE_ALT,
                                border_color=BORDER,
                                on_change=lambda e: setattr(self, "custom_away_name", e.control.value),
                            ),
                            ft.TextField(
                                label="Dep Atılan Gol Ort.",
                                value=self.custom_away_scored,
                                width=160,
                                bgcolor=SURFACE_ALT,
                                border_color=BORDER,
                                on_change=lambda e: setattr(self, "custom_away_scored", e.control.value),
                            ),
                            ft.TextField(
                                label="Dep Yenilen Gol Ort.",
                                value=self.custom_away_conceded,
                                width=160,
                                bgcolor=SURFACE_ALT,
                                border_color=BORDER,
                                on_change=lambda e: setattr(self, "custom_away_conceded", e.control.value),
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.Dropdown(
                                label="Düşündüğün Seçim",
                                value=self.custom_market,
                                width=240,
                                bgcolor=SURFACE_ALT,
                                border_color=BORDER,
                                options=[
                                    ft.dropdown.Option("MS_1", "MS 1 (Ev Sahibi)"),
                                    ft.dropdown.Option("MS_X", "MS X (Beraberlik)"),
                                    ft.dropdown.Option("MS_2", "MS 2 (Deplasman)"),
                                    ft.dropdown.Option("OVER_25", "2.5 Üst"),
                                    ft.dropdown.Option("UNDER_25", "2.5 Alt"),
                                    ft.dropdown.Option("BTTS_YES", "KG Var"),
                                    ft.dropdown.Option("BTTS_NO", "KG Yok"),
                                ],
                                on_select=lambda e: setattr(self, "custom_market", e.control.value),
                            ),
                            ft.TextField(
                                label="Büro Oranı",
                                value=self.custom_odds,
                                width=150,
                                bgcolor=SURFACE_ALT,
                                border_color=BORDER,
                                on_change=lambda e: setattr(self, "custom_odds", e.control.value),
                            ),
                            ft.Button(
                                content="Analiz Et & Yorumla",
                                icon=ft.Icons.FACT_CHECK,
                                bgcolor=ACCENT_GREEN,
                                color="#022C22",
                                on_click=lambda _e: self._run_custom_check(),
                            ),
                        ],
                    ),
                ],
            ),
        )

        controls: list[ft.Control] = [form_card]
        if self.custom_result:
            adv, market_key, user_odds = self.custom_result
            ev_map = {e.market_key: e for e in adv.analysis.evaluations}
            ev = ev_map[market_key]
            ev_pct = ev.expected_value * 100

            if ev.expected_value >= 0.03:
                verdict_title = "MANTIKLI & DEĞERLİ SEÇİM (+EV)"
                verdict_bg, verdict_border, verdict_color = ACCENT_GREEN_BG, ACCENT_GREEN, "#A7F3D0"
                verdict_desc = (
                    f"Modelin bu seçim için bulduğu olasılık %{ev.model_prob * 100:.1f} (adil oran {ev.fair_odds:.2f}). "
                    f"Girdiğin {user_odds:.2f} oran istatistiksel olarak pozitif değer (+{ev_pct:.1f}% EV) taşıyor."
                )
            elif ev.expected_value >= -0.05:
                verdict_title = "MAKUL / DENGELİ SEÇİM"
                verdict_bg, verdict_border, verdict_color = "#451A03", ACCENT_AMBER, "#FDE68A"
                verdict_desc = (
                    f"Model olasılığı %{ev.model_prob * 100:.1f} (adil oran {ev.fair_odds:.2f}). "
                    f"Oran piyasa dengesine yakın ({ev_pct:+.1f}% EV); kuponda makul tutarla değerlendirilebilir."
                )
            else:
                verdict_title = "RİSKLİ / DÜŞÜK DEĞERLİ SEÇİM"
                verdict_bg, verdict_border, verdict_color = ACCENT_RED_BG, ACCENT_RED, "#FECACA"
                verdict_desc = (
                    f"Model bu seçime %{ev.model_prob * 100:.1f} ihtimal veriyor (adil oran {ev.fair_odds:.2f}). "
                    f"{user_odds:.2f} oran riskine göre düşük kalıyor ({ev_pct:+.1f}% EV). Aşağıdaki alternatiflere bakabilirsin."
                )

            controls.append(
                ft.Container(
                    padding=ft.Padding.all(16),
                    bgcolor=verdict_bg,
                    border=ft.Border.all(1, verdict_border),
                    border_radius=ft.BorderRadius.all(12),
                    content=ft.Column(
                        spacing=6,
                        controls=[
                            ft.Text(verdict_title, size=16, weight=ft.FontWeight.BOLD, color=verdict_color),
                            ft.Text(verdict_desc, size=13, color=TEXT_PRIMARY),
                            ft.Text(
                                f"Beklenen Gol (xG): {adv.analysis.expected_home_goals:.2f} - {adv.analysis.expected_away_goals:.2f}  •  "
                                f"En Olası Skor: {adv.analysis.most_likely_score[0]}-{adv.analysis.most_likely_score[1]}",
                                size=12,
                                color=TEXT_SECONDARY,
                            ),
                        ],
                    ),
                )
            )
            controls.append(
                ft.Row(
                    spacing=10,
                    controls=[
                        self._build_pick_box("DAHA GÜVENLİ ALTERNATİF", adv.safe_pick, ACCENT_GREEN),
                        self._build_pick_box("ASİSTANIN İDEAL ÖNERİSİ", adv.balanced_pick, ACCENT_BLUE),
                        self._build_pick_box("YÜKSEK ORAN ALTERNATİFİ", adv.bold_pick, ACCENT_AMBER),
                    ],
                )
            )

        return ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=12, controls=controls)

    # --- 4. SEKME: KUPON NOTLARIM ---

    def _build_history_view(self) -> ft.Column:
        perf = self.db.get_performance_summary()
        coupons = self.db.list_coupons()

        def kpi_card(title: str, value: str, color: str = TEXT_PRIMARY) -> ft.Container:
            return ft.Container(
                expand=True,
                padding=ft.Padding.all(14),
                bgcolor=SURFACE,
                border=ft.Border.all(1, BORDER),
                border_radius=ft.BorderRadius.all(10),
                content=ft.Column(
                    spacing=4,
                    controls=[
                        ft.Text(title, size=11, color=TEXT_SECONDARY),
                        ft.Text(value, size=18, weight=ft.FontWeight.BOLD, color=color),
                    ],
                ),
            )

        kpi_row = ft.Row(
            spacing=10,
            controls=[
                kpi_card("Kaydedilen Taslak", str(perf["total"])),
                kpi_card("Kazanan / Kaybeden", f"{perf['won']} / {perf['lost']}", ACCENT_GREEN),
                kpi_card("Bekleyen", str(perf["pending"]), ACCENT_AMBER),
                kpi_card(
                    "Net Kar / ROI",
                    f"{perf['net_profit']:+.0f} TL (%{perf['roi_pct']:+.1f})",
                    ACCENT_GREEN if float(perf["net_profit"]) >= 0 else ACCENT_RED,
                ),
            ],
        )

        def _set_status(cid: int, st: str):
            self.db.update_coupon_status(cid, st)  # type: ignore[arg-type]
            self.bankroll = self.db.get_bankroll()
            self.render()
            self._notify(f"Taslak durumu '{st}' olarak güncellendi.")

        def _delete(cid: int):
            self.db.delete_coupon(cid)
            self.render()
            self._notify("Kupon notu silindi.")

        cards: list[ft.Control] = []
        if not coupons:
            cards.append(
                ft.Container(
                    padding=ft.Padding.all(30),
                    alignment=ft.Alignment.CENTER,
                    content=ft.Text(
                        "Henüz kaydettiğin bir kupon taslağı yok. Kupon Asistanı'ndaki taslaklardan beğendiklerini kaydedebilirsin.",
                        color=TEXT_SECONDARY,
                    ),
                )
            )
        else:
            for c in coupons:
                legs_col = [
                    ft.Text(f"• {leg.match_label} — {leg.market_label} (~{leg.odds:.2f})", size=12, color=TEXT_SECONDARY)
                    for leg in c.legs
                ]
                cards.append(
                    ft.Container(
                        padding=ft.Padding.all(14),
                        bgcolor=SURFACE,
                        border=ft.Border.all(1, BORDER),
                        border_radius=ft.BorderRadius.all(10),
                        content=ft.Column(
                            spacing=8,
                            controls=[
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Row(
                                            spacing=10,
                                            controls=[
                                                ft.Text(c.title, size=15, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                                                status_badge(c.status),
                                            ],
                                        ),
                                        ft.Text(c.created_at, size=11, color=TEXT_SECONDARY),
                                    ],
                                ),
                                ft.Column(spacing=3, controls=legs_col),
                                ft.Divider(height=1, color=BORDER),
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Text(
                                            f"Tahmini Oran: {c.total_odds:.2f}  •  Planlanan Tutar: {c.stake:.0f} TL  •  "
                                            f"Olası Dönüş: {c.potential_payout:.0f} TL",
                                            size=12,
                                            weight=ft.FontWeight.W_600,
                                            color=TEXT_PRIMARY,
                                        ),
                                        ft.Row(
                                            spacing=6,
                                            controls=[
                                                ft.Button(
                                                    content="Tuttu",
                                                    bgcolor=ACCENT_GREEN_BG,
                                                    color="#A7F3D0",
                                                    on_click=lambda _e, cid=c.id: _set_status(cid, "KAZANDI"),
                                                ),
                                                ft.Button(
                                                    content="Yattı",
                                                    bgcolor=ACCENT_RED_BG,
                                                    color="#FECACA",
                                                    on_click=lambda _e, cid=c.id: _set_status(cid, "KAYBETTI"),
                                                ),
                                                ft.IconButton(
                                                    icon=ft.Icons.DELETE_OUTLINE,
                                                    icon_color=TEXT_SECONDARY,
                                                    on_click=lambda _e, cid=c.id: _delete(cid),
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    )
                )

        return ft.Column(
            expand=True,
            spacing=12,
            controls=[
                kpi_row,
                ft.Column(expand=True, scroll=ft.ScrollMode.AUTO, spacing=10, controls=cards),
            ],
        )

    def render(self) -> None:
        if self.active_tab == "assistant":
            body: ft.Control = self._build_assistant_view()
        elif self.active_tab == "daily":
            body = self._build_daily_coupon_view()
        elif self.active_tab == "scanner":
            body = self._build_scanner_view()
        elif self.active_tab == "checker":
            body = self._build_checker_view()
        else:
            body = self._build_history_view()

        self.page.controls.clear()
        self.page.add(
            ft.Column(
                expand=True,
                spacing=12,
                controls=[
                    self._build_header(),
                    ft.Container(expand=True, content=body),
                ],
            )
        )
        self.page.update()


def run_app(web: bool = False, host: str = "0.0.0.0", port: int = 8550) -> None:
    def _main(page: ft.Page) -> None:
        MauroBetApp(page)

    if web:
        ft.run(_main, host=host, port=port, view=ft.AppView.WEB_BROWSER)
    else:
        ft.run(_main)
