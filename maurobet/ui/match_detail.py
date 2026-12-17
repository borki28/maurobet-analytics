from __future__ import annotations

from typing import Callable

import flet as ft

from maurobet.models import MarketEvaluation, Match, MatchAnalysis
from maurobet.ui.theme import (
    ACCENT_AMBER,
    ACCENT_BLUE,
    ACCENT_GREEN,
    ACCENT_GREEN_BG,
    ACCENT_RED,
    BORDER,
    SURFACE,
    SURFACE_ALT,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    form_badge,
    value_badge,
)


def _prob_bar(label: str, prob: float, color: str = ACCENT_BLUE) -> ft.Column:
    return ft.Column(
        spacing=4,
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text(label, size=12, color=TEXT_SECONDARY),
                    ft.Text(f"%{prob * 100:.1f}", size=12, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                ],
            ),
            ft.ProgressBar(value=prob, color=color, bgcolor=SURFACE, height=7, border_radius=4),
        ],
    )


def build_match_detail_dialog(
    match: Match,
    analysis: MatchAnalysis,
    selected_market_key: str | None,
    on_toggle_pick: Callable[[Match, MarketEvaluation], None],
    on_close: Callable[[], None],
) -> ft.AlertDialog:
    """Maçın detaylı form, H2H, Poisson ve Value Bet analiz penceresini oluşturur."""

    # Takım Form & Gol Ortalamaları Kartı
    def team_card(is_home: bool) -> ft.Container:
        team = match.home if is_home else match.away
        role_label = "Ev Sahibi" if is_home else "Deplasman"
        venue_scored = team.home_scored_avg if is_home else team.away_scored_avg
        venue_conceded = team.home_conceded_avg if is_home else team.away_conceded_avg

        return ft.Container(
            expand=True,
            padding=ft.Padding.all(12),
            bgcolor=SURFACE_ALT,
            border=ft.Border.all(1, BORDER),
            border_radius=ft.BorderRadius.all(10),
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text(role_label, size=11, color=TEXT_SECONDARY),
                            ft.Text(f"Sıra #{team.league_rank}", size=11, color=ACCENT_AMBER, weight=ft.FontWeight.BOLD),
                        ],
                    ),
                    ft.Text(team.name, size=16, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                    ft.Row(spacing=4, controls=[form_badge(r) for r in team.form]),
                    ft.Divider(height=1, color=BORDER),
                    ft.Text(
                        f"Genel Gol Ort.: {team.goals_scored_avg:.2f} atılan / {team.goals_conceded_avg:.2f} yenilen",
                        size=12,
                        color=TEXT_SECONDARY,
                    ),
                    ft.Text(
                        f"{role_label} Ort.: {venue_scored:.2f} atılan / {venue_conceded:.2f} yenilen",
                        size=12,
                        color=TEXT_PRIMARY,
                    ),
                ],
            ),
        )

    # Beklenen Gol & En Olası Skor Şeridi
    xg_banner = ft.Container(
        padding=ft.Padding.symmetric(horizontal=14, vertical=10),
        bgcolor=SURFACE_ALT,
        border=ft.Border.all(1, BORDER),
        border_radius=ft.BorderRadius.all(10),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_AROUND,
            controls=[
                ft.Column(
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=2,
                    controls=[
                        ft.Text("Beklenen Gol (xG)", size=11, color=TEXT_SECONDARY),
                        ft.Text(
                            f"{analysis.expected_home_goals:.2f}  -  {analysis.expected_away_goals:.2f}",
                            size=18,
                            weight=ft.FontWeight.BOLD,
                            color=ACCENT_GREEN,
                        ),
                    ],
                ),
                ft.Column(
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=2,
                    controls=[
                        ft.Text("En Olası Skor", size=11, color=TEXT_SECONDARY),
                        ft.Text(
                            f"{analysis.most_likely_score[0]} - {analysis.most_likely_score[1]}  "
                            f"(%{analysis.most_likely_score_prob * 100:.1f})",
                            size=16,
                            weight=ft.FontWeight.BOLD,
                            color=TEXT_PRIMARY,
                        ),
                    ],
                ),
                ft.Column(
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=2,
                    controls=[
                        ft.Text("Toplam xG", size=11, color=TEXT_SECONDARY),
                        ft.Text(
                            f"{analysis.expected_home_goals + analysis.expected_away_goals:.2f}",
                            size=16,
                            weight=ft.FontWeight.BOLD,
                            color=ACCENT_AMBER,
                        ),
                    ],
                ),
            ],
        ),
    )

    # Poisson Olasılık Çubukları
    prob_section = ft.Container(
        padding=ft.Padding.all(12),
        bgcolor=SURFACE_ALT,
        border=ft.Border.all(1, BORDER),
        border_radius=ft.BorderRadius.all(10),
        content=ft.Column(
            spacing=8,
            controls=[
                ft.Text("Poisson Model Olasılıkları", size=13, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                ft.Row(
                    spacing=16,
                    controls=[
                        ft.Container(
                            expand=True,
                            content=ft.Column(
                                spacing=8,
                                controls=[
                                    _prob_bar(f"MS 1 ({match.home.short_name})", analysis.prob_home_win, ACCENT_GREEN),
                                    _prob_bar("MS X (Beraberlik)", analysis.prob_draw, ACCENT_AMBER),
                                    _prob_bar(f"MS 2 ({match.away.short_name})", analysis.prob_away_win, ACCENT_BLUE),
                                ],
                            ),
                        ),
                        ft.Container(
                            expand=True,
                            content=ft.Column(
                                spacing=8,
                                controls=[
                                    _prob_bar("2.5 Üst", analysis.prob_over_25, ACCENT_GREEN),
                                    _prob_bar("2.5 Alt", analysis.prob_under_25, TEXT_SECONDARY),
                                    _prob_bar("KG Var", analysis.prob_btts_yes, ACCENT_BLUE),
                                ],
                            ),
                        ),
                    ],
                ),
            ],
        ),
    )

    # Piyasa & Value Bet Satırları
    market_rows: list[ft.Control] = []
    for ev in analysis.evaluations:
        is_selected = selected_market_key == ev.market_key
        ev_pct = ev.expected_value * 100
        ev_color = ACCENT_GREEN if ev.is_value else (ACCENT_RED if ev_pct < -3 else TEXT_SECONDARY)

        def _make_handler(evaluation: MarketEvaluation):
            def _handler(_e):
                on_toggle_pick(match, evaluation)
                on_close()

            return _handler

        market_rows.append(
            ft.Container(
                padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                bgcolor=ACCENT_GREEN_BG if is_selected else SURFACE,
                border=ft.Border.all(1, ACCENT_GREEN if (ev.is_value or is_selected) else BORDER),
                border_radius=ft.BorderRadius.all(8),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Row(
                            spacing=8,
                            controls=[
                                ft.Text(ev.label, width=78, size=13, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                                ft.Text(f"Oran: {ev.bookmaker_odds:.2f}", width=82, size=12, color=TEXT_PRIMARY),
                                ft.Text(f"Adil: {ev.fair_odds:.2f}", width=76, size=12, color=TEXT_SECONDARY),
                                ft.Text(f"Olasılık: %{ev.model_prob * 100:.1f}", width=96, size=12, color=TEXT_SECONDARY),
                            ],
                        ),
                        ft.Row(
                            spacing=8,
                            controls=[
                                value_badge(ev.expected_value)
                                if ev.is_value
                                else ft.Text(f"{ev_pct:+.1f}% EV", size=12, color=ev_color),
                                ft.Button(
                                    content="Kuponda" if is_selected else "Ekle",
                                    bgcolor=ACCENT_GREEN if is_selected else SURFACE_ALT,
                                    color="#022C22" if is_selected else TEXT_PRIMARY,
                                    on_click=_make_handler(ev),
                                ),
                            ],
                        ),
                    ],
                ),
            )
        )

    # H2H Geçmişi
    h2h_controls: list[ft.Control] = [
        ft.Text("Aralarındaki Son Maçlar (H2H)", size=13, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY)
    ]
    if match.h2h:
        for h in match.h2h:
            h2h_controls.append(
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text(h.date, size=12, color=TEXT_SECONDARY),
                        ft.Text(
                            f"{h.home_team}  {h.home_goals} - {h.away_goals}  {h.away_team}",
                            size=12,
                            weight=ft.FontWeight.W_500,
                            color=TEXT_PRIMARY,
                        ),
                    ],
                )
            )
    else:
        h2h_controls.append(ft.Text("Yakın dönem H2H kaydı bulunamadı.", size=12, color=TEXT_SECONDARY))

    # Son 5 Maç Maç-Bazlı İstatistik Tablosu
    def recent_table(team_name: str, recent_list) -> ft.Container:
        rows: list[ft.Control] = [
            ft.Text(f"{team_name} — Son 5 Maç Tüm İstatistikler", size=13, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
            ft.Row(
                controls=[
                    ft.Text("Rakip", width=130, size=11, color=TEXT_SECONDARY, weight=ft.FontWeight.BOLD),
                    ft.Text("Skor", width=65, size=11, color=TEXT_SECONDARY, weight=ft.FontWeight.BOLD),
                    ft.Text("xG / xGA", width=85, size=11, color=TEXT_SECONDARY, weight=ft.FontWeight.BOLD),
                    ft.Text("Şut (İsb.)", width=80, size=11, color=TEXT_SECONDARY, weight=ft.FontWeight.BOLD),
                    ft.Text("Top %", width=55, size=11, color=TEXT_SECONDARY, weight=ft.FontWeight.BOLD),
                    ft.Text("Korner", width=55, size=11, color=TEXT_SECONDARY, weight=ft.FontWeight.BOLD),
                    ft.Text("Kart", width=50, size=11, color=TEXT_SECONDARY, weight=ft.FontWeight.BOLD),
                ],
            ),
            ft.Divider(height=1, color=BORDER),
        ]
        for rm in recent_list:
            loc = "(E)" if rm.is_home else "(D)"
            cards_str = f"{rm.yellow_cards}S" + (f"/{rm.red_cards}K" if rm.red_cards else "")
            rows.append(
                ft.Row(
                    controls=[
                        ft.Text(f"{rm.opponent} {loc}", width=130, size=11, color=TEXT_PRIMARY),
                        ft.Row(
                            width=65,
                            spacing=4,
                            controls=[
                                form_badge(rm.result),
                                ft.Text(f"{rm.goals_for}-{rm.goals_against}", size=11, color=TEXT_PRIMARY),
                            ],
                        ),
                        ft.Text(f"{rm.xg_for:.2f} / {rm.xg_against:.2f}", width=85, size=11, color=ACCENT_AMBER),
                        ft.Text(f"{rm.shots} ({rm.shots_on_target})", width=80, size=11, color=TEXT_PRIMARY),
                        ft.Text(f"%{rm.possession}", width=55, size=11, color=TEXT_SECONDARY),
                        ft.Text(str(rm.corners), width=55, size=11, color=TEXT_PRIMARY),
                        ft.Text(cards_str, width=50, size=11, color=ACCENT_RED if rm.red_cards else TEXT_SECONDARY),
                    ],
                )
            )
        return ft.Container(
            padding=ft.Padding.all(12),
            bgcolor=SURFACE_ALT,
            border=ft.Border.all(1, BORDER),
            border_radius=ft.BorderRadius.all(10),
            content=ft.Column(spacing=6, controls=rows),
        )

    recent_sections: list[ft.Control] = []
    if match.home.recent_matches:
        recent_sections.append(recent_table(match.home.name, match.home.recent_matches))
    if match.away.recent_matches:
        recent_sections.append(recent_table(match.away.name, match.away.recent_matches))

    # Otomatik Analiz Notları
    notes_controls: list[ft.Control] = [
        ft.Text("MauroBet Analiz Özeti", size=13, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY)
    ]
    for note in analysis.summary_notes:
        notes_controls.append(ft.Text(f"• {note}", size=12, color=TEXT_SECONDARY))

    body = ft.Container(
        width=760,
        height=560,
        content=ft.Column(
            scroll=ft.ScrollMode.AUTO,
            spacing=12,
            controls=[
                ft.Row(spacing=12, controls=[team_card(True), team_card(False)]),
                xg_banner,
                *recent_sections,
                prob_section,
                ft.Text("Piyasalar & Value Bet Analizi", size=13, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                ft.Column(spacing=6, controls=market_rows),
                ft.Container(
                    padding=ft.Padding.all(12),
                    bgcolor=SURFACE_ALT,
                    border=ft.Border.all(1, BORDER),
                    border_radius=ft.BorderRadius.all(10),
                    content=ft.Column(spacing=6, controls=h2h_controls),
                ),
                ft.Container(
                    padding=ft.Padding.all(12),
                    bgcolor=SURFACE_ALT,
                    border=ft.Border.all(1, BORDER),
                    border_radius=ft.BorderRadius.all(10),
                    content=ft.Column(spacing=4, controls=notes_controls),
                ),
            ],
        ),
    )

    return ft.AlertDialog(
        modal=True,
        bgcolor=SURFACE,
        title=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=[
                ft.Column(
                    spacing=2,
                    controls=[
                        ft.Text(
                            f"{match.home.name}  vs  {match.away.name}",
                            size=18,
                            weight=ft.FontWeight.BOLD,
                            color=TEXT_PRIMARY,
                        ),
                        ft.Text(f"{match.league} • {match.kickoff}", size=12, color=TEXT_SECONDARY),
                    ],
                ),
                ft.IconButton(icon=ft.Icons.CLOSE, icon_color=TEXT_SECONDARY, on_click=lambda _: on_close()),
            ],
        ),
        content=body,
    )
