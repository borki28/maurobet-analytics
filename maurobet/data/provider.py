from __future__ import annotations

from abc import ABC, abstractmethod

from maurobet.models import Match


class MatchDataProvider(ABC):
    """
    Veri kaynağı soyut arayüzü.

    Faz 1'de MockMatchDataProvider kullanılır.
    Faz 4'te gerçek futbol/oran API'leri (API-Football, The Odds API vb.)
    bu sınıftan türetilerek arayüz ve analiz motoruna dokunmadan bağlanır.
    """

    @abstractmethod
    def get_leagues(self) -> list[str]:
        """Mevcut liglerin listesini döndürür."""

    @abstractmethod
    def get_matches(self, league: str | None = None) -> list[Match]:
        """Tüm maçları veya seçili ligin maçlarını döndürür."""

    @abstractmethod
    def get_match_by_id(self, match_id: str) -> Match | None:
        """ID ile tek bir maçı döndürür."""
