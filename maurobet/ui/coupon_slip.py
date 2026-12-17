from __future__ import annotations

import math
from typing import Callable

import flet as ft

from maurobet.engine.bankroll import StrategyType, recommend_stake
from maurobet.models import CouponLeg
from maurobet.ui.theme import (
    ACCENT_AMBER,
    ACCENT_GREEN,
    ACCENT_GREEN_BG,
    ACCENT_RED,
    BORDER,
    SURFACE,
    SURFACE_ALT,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
)


def build_coupon_slip_panel(
    legs: list[CouponLeg],
    bankroll: float,
    strategy: StrategyType,
    stake_text: str,
    title_text: str,
    on_remove_leg: Callable[[str], None],
    on_clear_coupon: Callable[[], None],
    on_strategy_change: Callable[[StrategyType], None],
    on_stake_change: Callable[[str], None],
    on_title_change: Callable[[str], None],
    on_apply_recommended: Callable[[float], None],
    on_save_coupon: Callable[[], None],
) -> ft.Container:
    """Sağ taraftaki canlı Kupon Sepeti ve Kasa (Bankroll) Yönetimi paneli."""

    total_odds = math.prod([leg.odds for leg in legs]) if legs else 0.0
    combined_prob = math.prod([leg.model_prob for leg in legs]) if legs else 0.0

    rec = recommend_stake(
        bankroll=bankroll,
        combined_odds=total_odds,
        combined_prob=combined_prob,
        strategy=strategy,
    )

    try:
        current_stake = max(0.0, float(stake_text.replace(",", ".")))
    except ValueError:
        current_stake = 0.0

    potential_payout = round(current_stake * total_odds, 2) if legs else 0.0

    # Kupon satırları
    leg_controls: list[ft.Control] = []
    if not legs:
        leg_controls.append(
            ft.Container(
                padding=ft.Padding.all(20),
                alignment=ft.Alignment.CENTER,
                content=ft.Column(
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Icon(ft.Icons.RECEIPT_LONG_OUTLINED, size=36, color=TEXT_SECONDARY),
                        ft.Text("Kuponun şu an boş", size=14, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                        ft.Text(
                            "Soldaki maçlardan herhangi bir orana tıklayarak kuponunu oluşturmaya başla.",
                            size=12,
                            color=TEXT_SECONDARY,
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ],
                ),
            )
        )
    else:
        for leg in legs:
            ev_pct = leg.expected_value * 100
            ev_color = ACCENT_GREEN if ev_pct >= 3 else TEXT_SECONDARY
            leg_controls.append(
                ft.Container(
                    padding=ft.Padding.all(10),
                    bgcolor=SURFACE_ALT,
                    border=ft.Border.all(1, BORDER),
                    border_radius=ft.BorderRadius.all(8),
                    content=ft.Column(
                        spacing=4,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(
                                        leg.match_label,
                                        size=12,
                                        weight=ft.FontWeight.BOLD,
                                        color=TEXT_PRIMARY,
                                        expand=True,
                                    ),
                                    ft.IconButton(
                                        icon=ft.Icons.CLOSE,
                                        icon_size=16,
                                        icon_color=TEXT_SECONDARY,
                                        on_click=lambda _e, mid=leg.match_id: on_remove_leg(mid),
                                    ),
                                ],
                            ),
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(f"{leg.market_label}", size=12, color=ACCENT_GREEN, weight=ft.FontWeight.BOLD),
                                    ft.Row(
                                        spacing=8,
                                        controls=[
                                            ft.Text(f"EV {ev_pct:+.1f}%", size=11, color=ev_color),
                                            ft.Text(
                                                f"{leg.odds:.2f}",
                                                size=13,
                                                weight=ft.FontWeight.BOLD,
                                                color=TEXT_PRIMARY,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                        ],
                    ),
                )
            )

    # Strateji seçici
    strategy_dropdown = ft.Dropdown(
        label="Kasa Yönetimi Stratejisi",
        value=strategy,
        border_color=BORDER,
        bgcolor=SURFACE_ALT,
        color=TEXT_PRIMARY,
        text_size=12,
        options=[
            ft.dropdown.Option("QUARTER_KELLY", "Çeyrek Kelly (Dengeli +EV)"),
            ft.dropdown.Option("HALF_KELLY", "Yarım Kelly (Agresif +EV)"),
            ft.dropdown.Option("FLAT_2PCT", "Sabit Birim (%2 Kasa)"),
            ft.dropdown.Option("FLAT_5PCT", "Sabit Birim (%5 Kasa)"),
        ],
        on_select=lambda e: on_strategy_change(e.control.value),
    )

    ev_color = ACCENT_GREEN if rec.coupon_ev > 0 else ACCENT_RED

    summary_box = ft.Container(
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
                        ft.Text("Toplam Oran", size=12, color=TEXT_SECONDARY),
                        ft.Text(
                            f"{total_odds:.2f}" if legs else "-",
                            size=15,
                            weight=ft.FontWeight.BOLD,
                            color=ACCENT_AMBER,
                        ),
                    ],
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text("Model Olasılığı", size=12, color=TEXT_SECONDARY),
                        ft.Text(
                            f"%{combined_prob * 100:.1f}" if legs else "-",
                            size=13,
                            weight=ft.FontWeight.BOLD,
                            color=TEXT_PRIMARY,
                        ),
                    ],
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text("Kupon Beklenen Değer (EV)", size=12, color=TEXT_SECONDARY),
                        ft.Text(
                            f"{rec.coupon_ev * 100:+.1f}%" if legs else "-",
                            size=13,
                            weight=ft.FontWeight.BOLD,
                            color=ev_color if legs else TEXT_SECONDARY,
                        ),
                    ],
                ),
                ft.Divider(height=1, color=BORDER),
                strategy_dropdown,
                ft.Container(
                    padding=ft.Padding.all(8),
                    bgcolor=ACCENT_GREEN_BG if rec.recommended_stake > 0 else SURFACE,
                    border=ft.Border.all(1, ACCENT_GREEN if rec.recommended_stake > 0 else BORDER),
                    border_radius=ft.BorderRadius.all(8),
                    content=ft.Column(
                        spacing=4,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text("Önerilen Tutar:", size=12, color=TEXT_PRIMARY),
                                    ft.Text(
                                        f"{rec.recommended_stake:.2f} TL (%{rec.bankroll_pct:.1f})",
                                        size=12,
                                        weight=ft.FontWeight.BOLD,
                                        color=ACCENT_GREEN if rec.recommended_stake > 0 else TEXT_SECONDARY,
                                    ),
                                ],
                            ),
                            ft.Text(rec.note, size=11, color=TEXT_SECONDARY),
                            ft.TextButton(
                                content="Önerilen Tutarı Uygula",
                                disabled=rec.recommended_stake <= 0 or not legs,
                                on_click=lambda _e: on_apply_recommended(rec.recommended_stake),
                            ),
                        ],
                    ),
                ),
                ft.TextField(
                    label="Kupon Başlığı",
                    value=title_text,
                    hint_text="Örn: Cumartesi Banko Kuponu",
                    border_color=BORDER,
                    bgcolor=SURFACE,
                    color=TEXT_PRIMARY,
                    text_size=13,
                    on_change=lambda e: on_title_change(e.control.value),
                ),
                ft.TextField(
                    label="Bahis Tutarı (TL)",
                    value=stake_text,
                    border_color=BORDER,
                    bgcolor=SURFACE,
                    color=TEXT_PRIMARY,
                    text_size=13,
                    keyboard_type=ft.KeyboardType.NUMBER,
                    on_change=lambda e: on_stake_change(e.control.value),
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text("Tahmini Kazanç", size=13, weight=ft.FontWeight.BOLD, color=TEXT_PRIMARY),
                        ft.Text(
                            f"{potential_payout:.2f} TL",
                            size=16,
                            weight=ft.FontWeight.BOLD,
                            color=ACCENT_GREEN,
                        ),
                    ],
                ),
                ft.Button(
                    content="Kuponu Kaydet",
                    icon=ft.Icons.SAVE_ALT,
                    bgcolor=ACCENT_GREEN,
                    color="#022C22",
                    disabled=not legs or current_stake <= 0,
                    on_click=lambda _e: on_save_coupon(),
                    width=320,
                ),
            ],
        ),
    )

    return ft.Container(
        width=360,
        padding=ft.Padding.all(14),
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
                        ft.Row(
                            spacing=6,
                            controls=[
                                ft.Icon(ft.Icons.CONFIRMATION_NUMBER_OUTLINED, color=ACCENT_GREEN, size=20),
                                ft.Text(
                                    f"Kupon Sepeti ({len(legs)})",
                                    size=16,
                                    weight=ft.FontWeight.BOLD,
                                    color=TEXT_PRIMARY,
                                ),
                            ],
                        ),
                        ft.TextButton(
                            content="Temizle",
                            disabled=not legs,
                            on_click=lambda _e: on_clear_coupon(),
                        ),
                    ],
                ),
                ft.Container(
                    expand=True,
                    content=ft.Column(scroll=ft.ScrollMode.AUTO, spacing=8, controls=leg_controls),
                ),
                summary_box,
            ],
        ),
    )
