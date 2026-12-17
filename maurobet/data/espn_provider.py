from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from maurobet.data.provider import MatchDataProvider
from maurobet.engine.poisson import calculate_expected_goals, poisson_match_probabilities
from maurobet.models import FormResult, H2HMatch, MarketOdds, Match, RecentMatch, TeamStats

LEAGUES: list[tuple[str, str, float]] = [
    ("tur.1", "Süper Lig", 2.75),
    ("eng.1", "Premier League", 2.95),
    ("esp.1", "La Liga", 2.65),
    ("ita.1", "Serie A", 2.65),
    ("ger.1", "Bundesliga", 3.10),
    ("fra.1", "Ligue 1", 2.75),
    ("ned.1", "Eredivisie", 3.05),
    ("por.1", "Portekiz Ligi", 2.65),
    ("uefa.champions", "Şampiyonlar Ligi", 2.95),
    ("bra.1", "Brezilya Serie A", 2.55),
    ("arg.1", "Arjantin Ligi", 2.35),
    ("usa.1", "MLS", 2.95),
    ("mex.1", "Liga MX", 2.75),
]

BASE_SITE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
BASE_V2 = "https://site.api.espn.com/apis/v2/sports/soccer"


def _map_form_string(raw: str | None) -> list[FormResult]:
    if not raw:
        return ["B", "B", "B", "B", "B"]
    mapping: dict[str, FormResult] = {"W": "G", "D": "B", "L": "M"}
    parsed = [mapping[ch] for ch in raw.upper() if ch in mapping]
    return parsed[-5:] if parsed else ["B", "B", "B", "B", "B"]


def _parse_utc(iso_date: str) -> datetime | None:
    try:
        return datetime.fromisoformat(iso_date.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def _tonight_cutoff_utc() -> datetime:
    """Kullanıcının yerel saatine göre bu gece 02:00 (UTC) bitiş sınırını döndürür."""
    now_local = datetime.now().astimezone()
    cutoff_date = now_local.date() + timedelta(days=1) if now_local.hour >= 2 else now_local.date()
    cutoff_local = datetime(cutoff_date.year, cutoff_date.month, cutoff_date.day, 2, 0, tzinfo=now_local.tzinfo)
    return cutoff_local.astimezone(timezone.utc)


def _format_kickoff(iso_date: str) -> str:
    dt_utc = _parse_utc(iso_date)
    if dt_utc is None:
        return iso_date[:16]
    dt_local = dt_utc.astimezone()
    today_local = datetime.now().date()
    if dt_local.date() == today_local:
        return f"Bugün {dt_local.strftime('%H:%M')}"
    if dt_local.date() == today_local + timedelta(days=1) and dt_local.hour <= 2:
        return f"Bu Gece {dt_local.strftime('%H:%M')}"
    return dt_local.strftime("%d.%m %H:%M")


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return default


def _estimate_xg(goals: int, shots: int, shots_on_target: int) -> float:
    """Şut ve isabetli şut verisinden gerçekçi beklenen gol (xG) tahmini üretir."""
    off_target = max(0, shots - shots_on_target)
    shot_model = (shots_on_target * 0.29) + (off_target * 0.05)
    # Gerçek golle hafif harmanla
    blended = (0.75 * shot_model) + (0.25 * goals)
    return round(max(0.15, blended), 2)


def _derive_market_odds(home: TeamStats, away: TeamStats, league_avg: float) -> MarketOdds:
    """Büro oranı gelmeyen maçlarda gerçek takım istatistiklerinden piyasa marjlı oran üretir."""
    temp_match = Match(
        id="tmp",
        league="",
        kickoff="",
        home=home,
        away=away,
        odds=MarketOdds(2.0, 3.2, 3.5, 1.85, 1.95, 1.80, 2.00),
        league_avg_goals=league_avg,
    )
    xg_h, xg_a = calculate_expected_goals(temp_match)
    probs = poisson_match_probabilities(xg_h, xg_a)
    margin = 0.94  # %6 standart bahis bürosu marjı

    def _to_odd(p: float) -> float:
        return max(1.12, round((1.0 / max(0.03, p)) * margin, 2))

    return MarketOdds(
        home_win=_to_odd(float(probs["prob_home_win"])),
        draw=_to_odd(float(probs["prob_draw"])),
        away_win=_to_odd(float(probs["prob_away_win"])),
        over_25=_to_odd(float(probs["prob_over_25"])),
        under_25=_to_odd(float(probs["prob_under_25"])),
        btts_yes=_to_odd(float(probs["prob_btts_yes"])),
        btts_no=_to_odd(float(probs["prob_btts_no"])),
    )


class LiveESPNMatchDataProvider(MatchDataProvider):
    """
    Ücretsiz ve API anahtarı gerektirmeyen canlı ESPN Soccer API sağlayıcısı.

    - 6 büyük ligden güncel gerçek fikstür ve puan durumlarını paralel çeker.
    - Seçilen takımların son 5 maçındaki gerçek skor, şut, isabetli şut,
      topla oynama %, korner ve kart istatistiklerini çekip önbelleğe alır.
    """

    def __init__(self, timeout: float = 8.0) -> None:
        self.timeout = timeout
        self._client = httpx.Client(timeout=timeout, headers={"User-Agent": "MauroBet/1.0"})
        self._matches: list[Match] = []
        self._match_meta: dict[str, tuple[str, str, str]] = {}  # match_id -> (league_code, home_tid, away_tid)
        self._team_recent_cache: dict[str, list[RecentMatch]] = {}
        self.last_refreshed: str = ""
        self.refresh()

    def _fetch_league_standings(self, league_code: str) -> dict[str, dict[str, float]]:
        """Lig puan durumundan takım ID -> (sıra, maç başı atılan/yenilen gol) haritası çıkarır."""
        result: dict[str, dict[str, float]] = {}
        try:
            r = self._client.get(f"{BASE_V2}/{league_code}/standings")
            if r.status_code != 200:
                return result
            data = r.json()
            children = data.get("children", [])
            if not children:
                return result
            entries = children[0].get("standings", {}).get("entries", [])
            for entry in entries:
                tid = str(entry.get("team", {}).get("id", ""))
                stats = {s["name"]: _safe_float(s.get("value", s.get("displayValue"))) for s in entry.get("stats", [])}
                gp = max(1.0, stats.get("gamesPlayed", 1.0))
                gf = stats.get("pointsFor", gp * 1.35)
                ga = stats.get("pointsAgainst", gp * 1.35)
                # Küçük örneklem (ör. Şampiyonlar Ligi 3-4 maç) uç sapmalarını yumuşat
                prior_games = 5.0
                prior_goals = 1.35 * prior_games
                result[tid] = {
                    "rank": max(1.0, stats.get("rank", 10.0)),
                    "gf_avg": round((gf + prior_goals) / (gp + prior_games), 2),
                    "ga_avg": round((ga + prior_goals) / (gp + prior_games), 2),
                }
        except Exception:
            pass
        return result

    def _fetch_league_matches(self, league_code: str, league_name: str, league_avg: float) -> list[tuple[Match, str, str, str]]:
        standings = self._fetch_league_standings(league_code)
        found: list[tuple[Match, str, str, str]] = []
        seen_ids: set[str] = set()
        now_utc = datetime.now(timezone.utc)
        cutoff_utc = _tonight_cutoff_utc()

        # Sadece şu andan gece 02:00'ye kadar olan güncel maçları çek (yarına sarkmaz)
        today_local = datetime.now()
        date_queries: list[dict[str, str]] = [
            {},
            {"dates": today_local.strftime("%Y%m%d")},
        ]

        raw_events: list[dict[str, Any]] = []
        for params in date_queries:
            try:
                r = self._client.get(f"{BASE_SITE}/{league_code}/scoreboard", params=params)
                if r.status_code == 200:
                    raw_events.extend(r.json().get("events", []))
            except Exception:
                continue

        for ev in raw_events:
            ev_id = str(ev.get("id", ""))
            if not ev_id or ev_id in seen_ids:
                continue
            comps = ev.get("competitions", [])
            if not comps:
                continue
            comp = comps[0]

            # Bitmiş ('post') veya başlamış ('in') maçları hariç tut — sadece başlamamış ('pre') maçlar
            status_type = comp.get("status", {}).get("type", {})
            if status_type.get("completed") or status_type.get("state") != "pre":
                continue

            iso_date = str(ev.get("date", ""))
            kickoff_utc = _parse_utc(iso_date)
            if kickoff_utc is not None and (kickoff_utc <= now_utc or kickoff_utc > cutoff_utc):
                continue

            competitors = comp.get("competitors", [])
            if len(competitors) < 2:
                continue

            seen_ids.add(ev_id)
            home_c = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
            away_c = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

            home_tid = str(home_c["team"]["id"])
            away_tid = str(away_c["team"]["id"])
            h_st = standings.get(home_tid, {"rank": 10.0, "gf_avg": 1.45, "ga_avg": 1.25})
            a_st = standings.get(away_tid, {"rank": 10.0, "gf_avg": 1.30, "ga_avg": 1.35})

            home_stats = TeamStats(
                name=home_c["team"].get("displayName", "Ev Sahibi"),
                short_name=home_c["team"].get("abbreviation", "EV")[:4],
                league_rank=int(h_st["rank"]),
                form=_map_form_string(home_c.get("form")),
                goals_scored_avg=h_st["gf_avg"],
                goals_conceded_avg=h_st["ga_avg"],
                home_scored_avg=h_st["gf_avg"],
                home_conceded_avg=h_st["ga_avg"],
                away_scored_avg=h_st["gf_avg"],
                away_conceded_avg=h_st["ga_avg"],
            )
            away_stats = TeamStats(
                name=away_c["team"].get("displayName", "Deplasman"),
                short_name=away_c["team"].get("abbreviation", "DEP")[:4],
                league_rank=int(a_st["rank"]),
                form=_map_form_string(away_c.get("form")),
                goals_scored_avg=a_st["gf_avg"],
                goals_conceded_avg=a_st["ga_avg"],
                home_scored_avg=a_st["gf_avg"],
                home_conceded_avg=a_st["ga_avg"],
                away_scored_avg=a_st["gf_avg"],
                away_conceded_avg=a_st["ga_avg"],
            )

            kickoff = _format_kickoff(iso_date)
            odds = _derive_market_odds(home_stats, away_stats, league_avg)

            match_id = f"espn-{league_code}-{ev_id}"
            match = Match(
                id=match_id,
                league=league_name,
                kickoff=kickoff,
                home=home_stats,
                away=away_stats,
                odds=odds,
                h2h=[],
                league_avg_goals=league_avg,
                kickoff_iso=iso_date,
            )
            found.append((match, league_code, home_tid, away_tid))

        return found

    def refresh(self) -> None:
        """Tüm liglerden güncel canlı maçları paralel olarak çeker."""
        all_items: list[tuple[Match, str, str, str]] = []
        with ThreadPoolExecutor(max_workers=len(LEAGUES)) as pool:
            futures = {
                pool.submit(self._fetch_league_matches, code, name, avg): code
                for code, name, avg in LEAGUES
            }
            for fut in as_completed(futures):
                all_items.extend(fut.result())

        # Başlama saatine göre (en yakın maçlar üstte) sırala
        all_items.sort(key=lambda item: (item[0].kickoff_iso or "9999", item[0].league))

        self._matches = [item[0] for item in all_items]
        self._match_meta = {item[0].id: (item[1], item[2], item[3]) for item in all_items}
        self.last_refreshed = datetime.now().strftime("%H:%M")

    def _fetch_single_boxscore(self, league_code: str, event_id: str, team_id: str) -> dict[str, float]:
        """Tek bir tamamlanmış maçın gerçek şut, isabetli şut, top %, korner, kart istatistiklerini çeker."""
        try:
            r = self._client.get(f"{BASE_SITE}/{league_code}/summary", params={"event": event_id})
            if r.status_code != 200:
                return {}
            data = r.json()
            teams = data.get("boxscore", {}).get("teams", [])
            for t in teams:
                if str(t.get("team", {}).get("id", "")) == team_id:
                    return {s["name"]: _safe_float(s.get("displayValue")) for s in t.get("statistics", [])}
        except Exception:
            pass
        return {}

    def _fetch_team_recent_matches(self, league_code: str, team_id: str) -> list[RecentMatch]:
        cache_key = f"{league_code}:{team_id}"
        if cache_key in self._team_recent_cache:
            return self._team_recent_cache[cache_key]

        recent: list[RecentMatch] = []
        try:
            r = self._client.get(f"{BASE_SITE}/{league_code}/teams/{team_id}/schedule")
            if r.status_code != 200:
                return recent
            data = r.json()
            completed = [
                ev
                for ev in data.get("events", [])
                if ev.get("competitions")
                and ev["competitions"][0].get("status", {}).get("type", {}).get("completed")
            ]
            last_five = completed[-5:]

            # 5 maçın boxscore istatistiklerini paralel çek
            boxscores: dict[str, dict[str, float]] = {}
            with ThreadPoolExecutor(max_workers=5) as pool:
                futs = {
                    pool.submit(self._fetch_single_boxscore, league_code, str(ev["id"]), team_id): str(ev["id"])
                    for ev in last_five
                }
                for fut in as_completed(futs):
                    boxscores[futs[fut]] = fut.result()

            for ev in reversed(last_five):
                ev_id = str(ev["id"])
                comp = ev["competitions"][0]
                competitors = comp.get("competitors", [])
                if len(competitors) < 2:
                    continue
                my_c = next((c for c in competitors if str(c["team"]["id"]) == team_id), None)
                opp_c = next((c for c in competitors if str(c["team"]["id"]) != team_id), None)
                if not my_c or not opp_c:
                    continue

                gf = _safe_int(my_c.get("score", {}).get("value") if isinstance(my_c.get("score"), dict) else my_c.get("score"))
                ga = _safe_int(opp_c.get("score", {}).get("value") if isinstance(opp_c.get("score"), dict) else opp_c.get("score"))
                bs = boxscores.get(ev_id, {})

                shots = _safe_int(bs.get("totalShots", 11))
                sot = _safe_int(bs.get("shotsOnTarget", 4))
                poss = _safe_int(bs.get("possessionPct", 50))
                corners = _safe_int(bs.get("wonCorners", 5))
                yc = _safe_int(bs.get("yellowCards", 2))
                rc = _safe_int(bs.get("redCards", 0))

                xg_for = _estimate_xg(gf, shots, sot)
                # Rakip xG'si için yenen gol bazlı makul tahmin
                xg_against = round(max(0.25, ga * 0.85 + 0.35), 2)

                recent.append(
                    RecentMatch(
                        opponent=opp_c["team"].get("shortDisplayName", opp_c["team"].get("displayName", "Rakip")),
                        is_home=my_c.get("homeAway") == "home",
                        goals_for=gf,
                        goals_against=ga,
                        xg_for=xg_for,
                        xg_against=xg_against,
                        shots=shots,
                        shots_on_target=sot,
                        possession=poss,
                        corners=corners,
                        yellow_cards=yc,
                        red_cards=rc,
                    )
                )
        except Exception:
            pass

        self._team_recent_cache[cache_key] = recent
        return recent

    def enrich_match_with_recent_stats(self, match_id: str) -> Match | None:
        """Bir maçtaki her iki takımın gerçek son 5 maç istatistiklerini çekip Match nesnesini günceller."""
        match = self.get_match_by_id(match_id)
        if not match or match_id not in self._match_meta:
            return match
        if match.home.recent_matches and match.away.recent_matches:
            return match

        league_code, home_tid, away_tid = self._match_meta[match_id]
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_home = pool.submit(self._fetch_team_recent_matches, league_code, home_tid)
            f_away = pool.submit(self._fetch_team_recent_matches, league_code, away_tid)
            home_recent = f_home.result()
            away_recent = f_away.result()

        updated_home = TeamStats(
            name=match.home.name,
            short_name=match.home.short_name,
            league_rank=match.home.league_rank,
            form=[r.result for r in home_recent] if home_recent else match.home.form,
            goals_scored_avg=match.home.goals_scored_avg,
            goals_conceded_avg=match.home.goals_conceded_avg,
            home_scored_avg=match.home.home_scored_avg,
            home_conceded_avg=match.home.home_conceded_avg,
            away_scored_avg=match.home.away_scored_avg,
            away_conceded_avg=match.home.away_conceded_avg,
            recent_matches=home_recent,
        )
        updated_away = TeamStats(
            name=match.away.name,
            short_name=match.away.short_name,
            league_rank=match.away.league_rank,
            form=[r.result for r in away_recent] if away_recent else match.away.form,
            goals_scored_avg=match.away.goals_scored_avg,
            goals_conceded_avg=match.away.goals_conceded_avg,
            home_scored_avg=match.away.home_scored_avg,
            home_conceded_avg=match.away.home_conceded_avg,
            away_scored_avg=match.away.away_scored_avg,
            away_conceded_avg=match.away.away_conceded_avg,
            recent_matches=away_recent,
        )

        enriched = Match(
            id=match.id,
            league=match.league,
            kickoff=match.kickoff,
            home=updated_home,
            away=updated_away,
            odds=match.odds,
            h2h=match.h2h,
            league_avg_goals=match.league_avg_goals,
            kickoff_iso=match.kickoff_iso,
        )

        for idx, existing in enumerate(self._matches):
            if existing.id == match_id:
                self._matches[idx] = enriched
                break
        return enriched

    def get_leagues(self) -> list[str]:
        seen: list[str] = []
        for match in self._matches:
            if match.league not in seen:
                seen.append(match.league)
        return seen

    def get_matches(self, league: str | None = None) -> list[Match]:
        if not league or league == "Tümü":
            return list(self._matches)
        return [m for m in self._matches if m.league == league]

    def get_match_by_id(self, match_id: str) -> Match | None:
        for match in self._matches:
            if match.id == match_id:
                return match
        return None
