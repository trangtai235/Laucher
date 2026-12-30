import hashlib
import os
import re
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Optional

import requests
from PIL import Image

from .icon_extractor import _composite_to_rgb
from .utils import clean_game_title, normalize_search_text

_EDITION_STRIP_RE = re.compile(
    r"\s*(?:[\(\[](?:pbe|beta|alpha|legacy|enhanced|definitive edition|goty|remastered|global|sea|vn|tw|kr|live)[\)\]]|\b(?:legacy|enhanced|definitive edition|game of the year)\b)\s*",
    re.IGNORECASE,
)

ARTWORK_ALIASES = {
    "lien minh huyen thoai": "League of Legends",
    "lmht": "League of Legends",
    "lol": "League of Legends",
    "dau truong chan ly": "Teamfight Tactics",
    "teamfighttactics": "Teamfight Tactics",
    "teamfight tactics": "Teamfight Tactics",
    "dtcl": "Teamfight Tactics",
    "tft": "Teamfight Tactics",
    "cs2": "Counter-Strike 2",
    "csgo": "Counter-Strike 2",
    "gta v": "Grand Theft Auto V",
    "gta 5": "Grand Theft Auto V",
    "genshin": "Genshin Impact",
    "hsr": "Honkai: Star Rail",
    "zzz": "Zenless Zone Zero",
    "hi3": "Honkai Impact 3rd",
    "wuwa": "Wuthering Waves",
    "fo4": "EA Sports FC Online",
    "fc online": "EA Sports FC Online",
    "pubg": "PUBG: BATTLEGROUNDS",
    "valorant": "Valorant",
    "minecraft": "Minecraft",
    "fortnite": "Fortnite",
    "roblox": "Roblox",
    "fivem": "FiveM",
    "rockstar games launcher": "Rockstar Games Launcher",
    "metatft": "MetaTFT",
}

_SKIP_AUTO_FETCH_WORDS = ("setup", "installer", "unins", "updater", "redist", "directx")
_STOP_WORDS = {"the", "of", "and", "a", "an", "for", "in", "on", "to", "edition", "game", "games", "video"}


def should_auto_fetch_title(title: str) -> bool:
    norm = normalize_search_text(title)
    if not norm:
        return False
    if norm == "spacewar":
        return False
    words = norm.split()
    if any(bad in words or bad in norm for bad in _SKIP_AUTO_FETCH_WORDS):
        return False
    if "launcher" in words and norm not in ("heroic games launcher",):
        return False
    return True


def is_relevant_artwork_match(query: str, candidate_name: str) -> bool:
    qn = normalize_search_text(query)
    cn = normalize_search_text(candidate_name)
    if not qn or not cn:
        return False
    if qn in cn or cn in qn:
        return True
    q_tokens = [t for t in qn.split() if len(t) >= 2 and t not in _STOP_WORDS]
    if not q_tokens:
        return False
    c_tokens = set(t for t in cn.split() if len(t) >= 2)
    hits = sum(1 for t in q_tokens if t in c_tokens or any(t in ct for ct in c_tokens))
    return (hits / len(q_tokens)) >= 0.5

EXACT_WIKI_PAGES = {
    "league of legends": "League_of_Legends",
    "teamfight tactics": "Teamfight_Tactics",
    "valorant": "Valorant",
    "genshin impact": "Genshin_Impact",
    "honkai: star rail": "Honkai:_Star_Rail",
    "zenless zone zero": "Zenless_Zone_Zero",
    "honkai impact 3rd": "Honkai_Impact_3rd",
    "wuthering waves": "Wuthering_Waves",
    "minecraft": "Minecraft",
    "fortnite": "Fortnite",
    "roblox": "Roblox",
    "diablo iv": "Diablo_IV",
    "world of warcraft": "World_of_Warcraft",
    "overwatch 2": "Overwatch_2",
    "grand theft auto v": "Grand_Theft_Auto_V",
    "ea sports fc online": "EA_Sports_FC_Online",
    "legends of runeterra": "Legends_of_Runeterra",
}

_NON_STEAM_PRIORITY = {
    "league of legends",
    "teamfight tactics",
    "valorant",
    "genshin impact",
    "honkai: star rail",
    "zenless zone zero",
    "honkai impact 3rd",
    "minecraft",
    "fortnite",
    "roblox",
    "wuthering waves",
    "ea sports fc online",
    "legends of runeterra",
}

_WIKI_BAD_SUBSTRINGS = (
    ".svg",
    "commons-logo",
    "question_book",
    "wiki_letter",
    "symbol_",
    "icon_",
    "flag_of",
    "disambig",
)


def normalize_artwork_query(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    stripped = _EDITION_STRIP_RE.sub(" ", text).strip()
    cleaned = clean_game_title(stripped or text)
    norm = normalize_search_text(cleaned)
    if norm in ARTWORK_ALIASES:
        return ARTWORK_ALIASES[norm]
    norm_stripped = normalize_search_text(stripped)
    if norm_stripped in ARTWORK_ALIASES:
        return ARTWORK_ALIASES[norm_stripped]
    norm_raw = normalize_search_text(text)
    if norm_raw in ARTWORK_ALIASES:
        return ARTWORK_ALIASES[norm_raw]
    return cleaned or stripped or text


def find_local_steam_art(steam_root: Path, appid: str) -> tuple[Optional[str], Optional[str]]:
    """Find local cover (portrait preferred) and hero banner in Steam librarycache."""
    cache_dir = steam_root / "appcache" / "librarycache"
    if not cache_dir.is_dir():
        return None, None

    cover_path: Optional[Path] = None
    hero_path: Optional[Path] = None

    app_sub = cache_dir / str(appid)
    if app_sub.is_dir():
        candidates = [
            p for p in app_sub.rglob("*")
            if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
        ]
        cover_rank = ["library_600x900_2x", "library_600x900", "library_capsule", "header"]
        hero_rank = ["library_hero", "page_bg", "header"]
        for key in cover_rank:
            match = next((p for p in candidates if key in p.name.lower()), None)
            if match:
                cover_path = match
                break
        for key in hero_rank:
            match = next((p for p in candidates if key in p.name.lower()), None)
            if match:
                hero_path = match
                break

    if cover_path is None:
        for name in (
            f"{appid}_library_600x900_2x.jpg",
            f"{appid}_library_600x900.jpg",
            f"{appid}_library_capsule.jpg",
            f"{appid}_header.jpg",
        ):
            p = cache_dir / name
            if p.is_file():
                cover_path = p
                break

    if hero_path is None:
        for name in (
            f"{appid}_library_hero.jpg",
            f"{appid}_library_hero_blur.jpg",
            f"{appid}_header.jpg",
        ):
            p = cache_dir / name
            if p.is_file():
                hero_path = p
                break

    return (str(cover_path) if cover_path else None, str(hero_path) if hero_path else None)


def steam_cdn_urls(appid: str) -> tuple[list[str], list[str]]:
    aid = str(appid).strip()
    cover_urls = [
        f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{aid}/library_600x900_2x.jpg",
        f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{aid}/library_600x900.jpg",
        f"https://cdn.cloudflare.steamstatic.com/steam/apps/{aid}/library_600x900.jpg",
        f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{aid}/header.jpg",
    ]
    hero_urls = [
        f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{aid}/library_hero.jpg",
        f"https://cdn.cloudflare.steamstatic.com/steam/apps/{aid}/library_hero.jpg",
        f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{aid}/header.jpg",
    ]
    return cover_urls, hero_urls


def search_steam_artwork(query: str, timeout: float = 8.0) -> list[dict]:
    query = (query or "").strip()
    if not query:
        return []
    url = "https://store.steampowered.com/api/storesearch/"
    params = {"term": query, "l": "english", "cc": "US"}
    headers = {"User-Agent": "NexusGameLauncher/2.1"}
    resp = requests.get(url, params=params, headers=headers, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    items = data.get("items", [])
    results = []
    for item in items[:10]:
        appid = str(item.get("id", "")).strip()
        if not appid:
            continue
        cover_urls, hero_urls = steam_cdn_urls(appid)
        tiny = item.get("tiny_image") or ""
        if tiny and tiny not in cover_urls:
            cover_urls.append(tiny)
        results.append(
            {
                "appid": appid,
                "name": item.get("name", ""),
                "source": "Steam",
                "tiny_image": tiny,
                "cover_urls": cover_urls,
                "hero_urls": hero_urls,
            }
        )
    return results


def fetch_wikipedia_summary_artwork(title_slug: str, timeout: float = 8.0) -> list[dict]:
    if not title_slug:
        return []
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{title_slug}"
    headers = {"User-Agent": "NexusGameLauncher/2.1 (desktop game launcher)"}
    resp = requests.get(url, headers=headers, timeout=timeout)
    if resp.status_code != 200:
        return []
    data = resp.json()
    title = (data.get("title") or title_slug.replace("_", " ")).strip()
    orig = (data.get("originalimage") or {}).get("source") or ""
    thumb = (data.get("thumbnail") or {}).get("source") or ""
    urls = []
    for u in (orig, thumb):
        if not u:
            continue
        low = u.lower()
        if any(bad in low for bad in _WIKI_BAD_SUBSTRINGS):
            continue
        if u not in urls:
            urls.append(u)
    if not urls:
        return []
    return [
        {
            "appid": f"wiki_sum_{title_slug}",
            "name": title,
            "source": "Wikipedia",
            "tiny_image": thumb or orig,
            "cover_urls": urls,
            "hero_urls": urls,
        }
    ]


def search_wikipedia_artwork(query: str, timeout: float = 8.0) -> list[dict]:
    query = (query or "").strip()
    if not query:
        return []
    url = "https://en.wikipedia.org/w/api.php"
    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": f"{query} video game",
        "gsrlimit": 6,
        "prop": "pageimages",
        "piprop": "original|thumbnail",
        "pithumbsize": 800,
        "format": "json",
    }
    headers = {"User-Agent": "NexusGameLauncher/2.1 (desktop game launcher)"}
    resp = requests.get(url, params=params, headers=headers, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    pages = (data.get("query") or {}).get("pages") or {}
    results = []
    for page in sorted(pages.values(), key=lambda x: x.get("index", 99)):
        title = (page.get("title") or "").strip()
        thumb = (page.get("thumbnail") or {}).get("source") or ""
        orig = (page.get("original") or {}).get("source") or ""
        urls = []
        for u in (thumb, orig):
            if not u:
                continue
            low = u.lower()
            if any(bad in low for bad in _WIKI_BAD_SUBSTRINGS):
                continue
            if u not in urls:
                urls.append(u)
        if not urls:
            continue
        results.append(
            {
                "appid": f"wiki_{page.get('pageid', '')}",
                "name": title,
                "source": "Wikipedia",
                "tiny_image": urls[0],
                "cover_urls": urls,
                "hero_urls": urls,
            }
        )
    return results


def search_itunes_artwork(query: str, timeout: float = 8.0) -> list[dict]:
    query = (query or "").strip()
    if not query:
        return []
    url = "https://itunes.apple.com/search"
    params = {"term": query, "entity": "software", "limit": 5, "country": "US"}
    headers = {"User-Agent": "NexusGameLauncher/2.1"}
    resp = requests.get(url, params=params, headers=headers, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    results = []
    for item in data.get("results", []):
        name = (item.get("trackName") or "").strip()
        art = item.get("artworkUrl512") or item.get("artworkUrl100") or ""
        if not name or not art:
            continue
        big = re.sub(r"\d+x\d+bb\.", "600x600bb.", art)
        urls = [big]
        if art not in urls:
            urls.append(art)
        results.append(
            {
                "appid": f"itunes_{item.get('trackId', '')}",
                "name": name,
                "source": "App Store",
                "tiny_image": art,
                "cover_urls": urls,
                "hero_urls": urls,
            }
        )
    return results


def search_game_artwork(query: str, timeout: float = 8.0) -> list[dict]:
    """Unified multi-source artwork search: Steam + exact Wikipedia + App Store + Wikipedia search."""
    norm_query = normalize_artwork_query(query)
    if not norm_query:
        return []

    results: list[dict] = []
    seen_names: set[str] = set()
    q_low = norm_query.lower()
    is_non_steam = q_low in _NON_STEAM_PRIORITY

    def _append_unique(items: list[dict]) -> None:
        for it in items:
            cname = it.get("name", "").strip()
            if cname and not is_relevant_artwork_match(norm_query, cname):
                continue
            key = f"{it.get('source', '')}:{cname.lower()}"
            if key not in seen_names:
                seen_names.add(key)
                results.append(it)

    if is_non_steam:
        if q_low in EXACT_WIKI_PAGES:
            try:
                _append_unique(fetch_wikipedia_summary_artwork(EXACT_WIKI_PAGES[q_low], timeout=timeout))
            except Exception:
                pass
        try:
            _append_unique(search_itunes_artwork(norm_query, timeout=timeout))
        except Exception:
            pass
        try:
            _append_unique(search_wikipedia_artwork(norm_query, timeout=timeout))
        except Exception:
            pass
        try:
            _append_unique(search_steam_artwork(norm_query, timeout=timeout))
        except Exception:
            pass
    else:
        try:
            _append_unique(search_steam_artwork(norm_query, timeout=timeout))
        except Exception:
            pass
        if len(results) < 3:
            if q_low in EXACT_WIKI_PAGES:
                try:
                    _append_unique(fetch_wikipedia_summary_artwork(EXACT_WIKI_PAGES[q_low], timeout=timeout))
                except Exception:
                    pass
            try:
                _append_unique(search_itunes_artwork(norm_query, timeout=timeout))
            except Exception:
                pass
            try:
                _append_unique(search_wikipedia_artwork(norm_query, timeout=timeout))
            except Exception:
                pass

    return results[:12]


def download_artwork(
    urls: list[str],
    dest_dir: Path,
    prefix: str = "art",
    max_size: tuple[int, int] = (900, 1350),
    timeout: float = 10.0,
) -> Optional[str]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "NexusGameLauncher/2.1"}
    for url in urls:
        if not url:
            continue
        try:
            resp = requests.get(url, headers=headers, timeout=timeout)
            if resp.status_code != 200 or len(resp.content) < 1024:
                continue
            with Image.open(BytesIO(resp.content)) as im:
                w, h = im.size
                if w < 120 or h < 120:
                    continue
                rgb = _composite_to_rgb(im)
                rgb.thumbnail(max_size, Image.Resampling.LANCZOS)
                digest = hashlib.md5(f"{prefix}|{url}".encode("utf-8")).hexdigest()[:12]
                out_path = dest_dir / f"{prefix}_{digest}.jpg"
                fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".jpg", dir=str(dest_dir))
                try:
                    os.close(fd)
                    rgb.save(tmp_name, format="JPEG", quality=92, optimize=True)
                    os.replace(tmp_name, out_path)
                except Exception:
                    if os.path.exists(tmp_name):
                        os.remove(tmp_name)
                    continue
            return str(out_path)
        except Exception:
            continue
    return None
