from __future__ import annotations

import flet as ft

# Modern koyu spor analitik tema paleti
BG_DARK = "#0B1120"
SURFACE = "#111827"
SURFACE_ALT = "#1E293B"
BORDER = "#334155"
TEXT_PRIMARY = "#F8FAFC"
TEXT_SECONDARY = "#94A3B8"
ACCENT_GREEN = "#10B981"
ACCENT_GREEN_BG = "#064E3B"
ACCENT_BLUE = "#3B82F6"
ACCENT_AMBER = "#F59E0B"
ACCENT_RED = "#EF4444"
ACCENT_RED_BG = "#450A0A"


def form_badge(result: str) -> ft.Container:
    """G / B / M için renkli küçük form rozeti."""
    if result == "G":
        bg, fg = ACCENT_GREEN, "#022C22"
    elif result == "B":
        bg, fg = ACCENT_AMBER, "#451A03"
    else:
        bg, fg = ACCENT_RED, "#FFFFFF"

    return ft.Container(
        content=ft.Text(result, size=11, weight=ft.FontWeight.BOLD, color=fg),
        width=22,
        height=22,
        bgcolor=bg,
        border_radius=ft.BorderRadius.all(6),
        alignment=ft.Alignment.CENTER,
    )


def value_badge(ev: float) -> ft.Container:
    """Pozitif EV yüzdesini gösteren rozet."""
    pct = ev * 100
    return ft.Container(
        content=ft.Text(
            f"+{pct:.1f}% EV",
            size=11,
            weight=ft.FontWeight.BOLD,
            color="#ECFDF5",
        ),
        padding=ft.Padding.symmetric(horizontal=8, vertical=3),
        bgcolor=ACCENT_GREEN_BG,
        border=ft.Border.all(1, ACCENT_GREEN),
        border_radius=ft.BorderRadius.all(12),
    )


def status_badge(status: str) -> ft.Container:
    """Kupon durumu rozeti (BEKLIYOR / KAZANDI / KAYBETTI)."""
    if status == "KAZANDI":
        bg, border_c, fg = ACCENT_GREEN_BG, ACCENT_GREEN, "#A7F3D0"
    elif status == "KAYBETTI":
        bg, border_c, fg = ACCENT_RED_BG, ACCENT_RED, "#FECACA"
    else:
        bg, border_c, fg = "#451A03", ACCENT_AMBER, "#FDE68A"

    return ft.Container(
        content=ft.Text(status, size=11, weight=ft.FontWeight.BOLD, color=fg),
        padding=ft.Padding.symmetric(horizontal=10, vertical=4),
        bgcolor=bg,
        border=ft.Border.all(1, border_c),
        border_radius=ft.BorderRadius.all(12),
    )
