import time

from .database import GameDatabase

EPIC_FREE_GAMES_URL = (
    "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions"
    "?locale=en-US&country=VN&allowCountries=VN"
)
_CACHE_TTL_SECONDS = 6 * 3600


def parse_epic_free_games_payload(data: dict) -> list[dict]:
    """Parse Epic Store freeGamesPromotions JSON into active 100%-free games."""
    elements = (
        data.get("data", {})
        .get("Catalog", {})
        .get("searchStore", {})
        .get("elements", [])
    )
    if not isinstance(elements, list):
        return []
    out: list[dict] = []
    for el in elements:
        if not isinstance(el, dict):
            continue
        promos = el.get("promotions") or {}
        if not isinstance(promos, dict):
            continue
        offers_groups = promos.get("promotionalOffers") or []
        is_free_now = False
        end_date = ""
        for grp in offers_groups if isinstance(offers_groups, list) else []:
            for offer in (grp.get("promotionalOffers") if isinstance(grp, dict) else []) or []:
                disc = (offer.get("discountSetting") or {}).get("discountPercentage")
                if disc == 0:
                    is_free_now = True
                    end_date = str(offer.get("endDate") or "")
                    break
            if is_free_now:
                break
        if not is_free_now:
            continue
        title = str(el.get("title") or "").strip()
        if not title:
            continue
        slug = str(el.get("productSlug") or el.get("urlSlug") or "").strip()
        if not slug:
            mappings = el.get("catalogNs", {}).get("mappings") or []
            if isinstance(mappings, list) and mappings and isinstance(mappings[0], dict):
                slug = str(mappings[0].get("pageSlug") or "").strip()
        url = f"https://store.epicgames.com/en-US/p/{slug}" if slug else "https://store.epicgames.com/en-US/free-games"
        out.append({"title": title, "url": url, "end_date": end_date})
    return out


def fetch_epic_free_games(
    db: GameDatabase, force: bool = False, timeout: float = 6.0
) -> list[dict]:
    """Return cached or freshly fetched Epic Games free giveaways (lazy requests import)."""
    if not bool(db.get_setting("free_games_radar_enabled", True)):
        return []
    cached = db.get_setting("epic_free_cache", {})
    if not force and isinstance(cached, dict):
        ts = float(cached.get("fetched_at") or 0.0)
        items = cached.get("items")
        if isinstance(items, list) and (time.time() - ts) < _CACHE_TTL_SECONDS:
            return items
    try:
        import requests

        r = requests.get(EPIC_FREE_GAMES_URL, timeout=timeout)
        if r.status_code != 200:
            return list(cached.get("items") or []) if isinstance(cached, dict) else []
        items = parse_epic_free_games_payload(r.json())
        db.set_setting("epic_free_cache", {"fetched_at": time.time(), "items": items})
        return items
    except Exception:
        return list(cached.get("items") or []) if isinstance(cached, dict) else []
