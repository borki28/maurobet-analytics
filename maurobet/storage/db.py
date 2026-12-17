from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from maurobet.models import CouponLeg, CouponStatus, SavedCoupon

DEFAULT_DB_PATH = Path("maurobet_data.db")


class MauroBetDB:
    """Kasa (bankroll) ayarlarını ve kaydedilen kuponları saklayan SQLite katmanı."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS coupons (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    title TEXT NOT NULL,
                    legs_json TEXT NOT NULL,
                    total_odds REAL NOT NULL,
                    stake REAL NOT NULL,
                    potential_payout REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'BEKLIYOR'
                )
                """
            )
            # Varsayılan başlangıç kasası: 1000 TL
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES ('bankroll', '1000.0')"
            )
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES ('strategy', 'QUARTER_KELLY')"
            )

    def get_bankroll(self) -> float:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'bankroll'").fetchone()
            return float(row["value"]) if row else 1000.0

    def set_bankroll(self, amount: float) -> None:
        safe_amount = max(0.0, round(amount, 2))
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('bankroll', ?)",
                (str(safe_amount),),
            )

    def get_strategy(self) -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'strategy'").fetchone()
            return str(row["value"]) if row else "QUARTER_KELLY"

    def set_strategy(self, strategy: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('strategy', ?)",
                (strategy,),
            )

    def save_coupon(
        self,
        title: str,
        legs: list[CouponLeg],
        total_odds: float,
        stake: float,
    ) -> SavedCoupon:
        created_at = datetime.now().strftime("%d.%m.%Y %H:%M")
        potential_payout = round(stake * total_odds, 2)
        legs_payload = json.dumps(
            [
                {
                    "match_id": leg.match_id,
                    "match_label": leg.match_label,
                    "league": leg.league,
                    "market_key": leg.market_key,
                    "market_label": leg.market_label,
                    "odds": leg.odds,
                    "model_prob": leg.model_prob,
                    "expected_value": leg.expected_value,
                }
                for leg in legs
            ],
            ensure_ascii=False,
        )

        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO coupons (created_at, title, legs_json, total_odds, stake, potential_payout, status)
                VALUES (?, ?, ?, ?, ?, ?, 'BEKLIYOR')
                """,
                (created_at, title, legs_payload, round(total_odds, 2), round(stake, 2), potential_payout),
            )
            coupon_id = cur.lastrowid

        # Kupon oynandığında kasa bakiyesinden bahis tutarını düş
        current_bankroll = self.get_bankroll()
        self.set_bankroll(max(0.0, current_bankroll - stake))

        return SavedCoupon(
            id=coupon_id,
            created_at=created_at,
            title=title,
            legs=legs,
            total_odds=round(total_odds, 2),
            stake=round(stake, 2),
            potential_payout=potential_payout,
            status="BEKLIYOR",
        )

    def list_coupons(self) -> list[SavedCoupon]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM coupons ORDER BY id DESC").fetchall()

        coupons: list[SavedCoupon] = []
        for row in rows:
            raw_legs = json.loads(row["legs_json"])
            legs = [CouponLeg(**item) for item in raw_legs]
            coupons.append(
                SavedCoupon(
                    id=row["id"],
                    created_at=row["created_at"],
                    title=row["title"],
                    legs=legs,
                    total_odds=row["total_odds"],
                    stake=row["stake"],
                    potential_payout=row["potential_payout"],
                    status=row["status"],
                )
            )
        return coupons

    def update_coupon_status(self, coupon_id: int, new_status: CouponStatus) -> None:
        """Kupon durumunu günceller ve KAZANDI/BEKLIYOR geçişlerinde kasa bakiyesini otomatik ayarlar."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT status, potential_payout FROM coupons WHERE id = ?",
                (coupon_id,),
            ).fetchone()
            if not row:
                return

            old_status = row["status"]
            payout = float(row["potential_payout"])
            if old_status == new_status:
                return

            conn.execute(
                "UPDATE coupons SET status = ? WHERE id = ?",
                (new_status, coupon_id),
            )

        bankroll = self.get_bankroll()
        if old_status != "KAZANDI" and new_status == "KAZANDI":
            self.set_bankroll(bankroll + payout)
        elif old_status == "KAZANDI" and new_status != "KAZANDI":
            self.set_bankroll(max(0.0, bankroll - payout))

    def delete_coupon(self, coupon_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM coupons WHERE id = ?", (coupon_id,))

    def get_performance_summary(self) -> dict[str, float | int]:
        """Kaydedilen kuponların genel performans ve ROI özetini döndürür."""
        coupons = self.list_coupons()
        total = len(coupons)
        won = sum(1 for c in coupons if c.status == "KAZANDI")
        lost = sum(1 for c in coupons if c.status == "KAYBETTI")
        pending = sum(1 for c in coupons if c.status == "BEKLIYOR")

        settled_stake = sum(c.stake for c in coupons if c.status in ("KAZANDI", "KAYBETTI"))
        total_return = sum(c.potential_payout for c in coupons if c.status == "KAZANDI")
        net_profit = round(total_return - settled_stake, 2)
        roi_pct = round((net_profit / settled_stake) * 100, 1) if settled_stake > 0 else 0.0

        return {
            "total": total,
            "won": won,
            "lost": lost,
            "pending": pending,
            "net_profit": net_profit,
            "roi_pct": roi_pct,
        }
