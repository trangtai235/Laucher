import os
from pathlib import Path
from typing import Optional

from .models import Game, GameLauncherApp
from .utils import clean_game_title, normalize_search_text, resolve_lnk_batch

KNOWN_COMPANION_APPS: tuple[dict, ...] = (
    {
        "name": "MetaTFT",
        "match_tokens": ("metatft", "meta tft"),
        "game_keywords": ("tft", "dau truong chan ly", "teamfight"),
    },
    {
        "name": "Blitz",
        "match_tokens": ("blitz",),
        "game_keywords": ("tft", "dau truong chan ly", "teamfight", "lien minh", "league", "valorant"),
    },
    {
        "name": "Porofessor",
        "match_tokens": ("porofessor",),
        "game_keywords": ("lien minh", "league", "tft", "dau truong chan ly"),
    },
    {
        "name": "U.GG",
        "match_tokens": ("u.gg", "u gg", "ugg"),
        "game_keywords": ("lien minh", "league", "valorant", "tft", "dau truong chan ly"),
    },
    {
        "name": "Mobalytics",
        "match_tokens": ("mobalytics",),
        "game_keywords": ("tft", "dau truong chan ly", "lien minh", "league", "valorant"),
    },
    {
        "name": "TFTactics",
        "match_tokens": ("tftactics",),
        "game_keywords": ("tft", "dau truong chan ly", "teamfight"),
    },
    {
        "name": "Overwolf",
        "match_tokens": ("overwolf",),
        "game_keywords": ("tft", "dau truong chan ly", "lien minh", "league", "valorant"),
    },
    {
        "name": "Discord",
        "match_tokens": ("discord",),
        "game_keywords": (),  # universally useful
    },
    {
        "name": "Medal",
        "match_tokens": ("medal",),
        "game_keywords": ("valorant", "gta", "five", "lien minh", "league"),
    },
)


def is_overwolf_subapp_args(args: str) -> bool:
    return "-launchapp" in (args or "").lower()


def companion_dedup_key(item: dict) -> tuple[str, str]:
    return (
        str(item.get("path") or "").strip().lower(),
        str(item.get("args") or "").strip().lower(),
    )


def resolve_companion_file(path_str: str) -> Optional[dict]:
    """Resolve a user-picked .exe or .lnk companion app into a launchable dict.

    Properly extracts Overwolf `-launchapp ...` arguments from `.lnk` shortcuts
    (e.g., MetaTFT on Windows).
    """
    raw = (path_str or "").strip()
    if not raw:
        return None
    p = Path(raw)
    if not p.is_file():
        return None
    suf = p.suffix.lower()
    if suf == ".lnk":
        info_map = resolve_lnk_batch([p])
        info = info_map.get(str(p)) or {}
        target = str(info.get("target") or "").strip()
        args = str(info.get("arguments") or "").strip()
        if target and Path(target).is_file():
            return {
                "name": clean_game_title(p.stem) or Path(target).stem,
                "path": target,
                "args": args,
                "auto_close": False,
            }
        # Fallback: keep .lnk itself (launched via os.startfile)
        return {
            "name": clean_game_title(p.stem) or p.stem,
            "path": str(p),
            "args": "",
            "auto_close": False,
        }
    return {
        "name": clean_game_title(p.stem) or p.stem,
        "path": str(p),
        "args": "",
        "auto_close": False,
    }


def _match_known_name(stem_or_name: str) -> Optional[dict]:
    norm = normalize_search_text(stem_or_name)
    for spec in KNOWN_COMPANION_APPS:
        for tok in spec["match_tokens"]:
            if tok in norm:
                return spec
    return None


def discover_installed_companions(
    existing_launchers: Optional[list[GameLauncherApp]] = None,
    extra_dirs: Optional[list[Path]] = None,
) -> list[dict]:
    """Quickly scan Desktop/Start Menu shortcuts and known launchers for companion apps."""
    scan_dirs: list[Path] = []
    if extra_dirs is not None:
        scan_dirs.extend(extra_dirs)
    else:
        home = Path.home()
        for cand in (
            home / "Desktop",
            Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop",
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ):
            if str(cand) and cand.is_dir():
                scan_dirs.append(cand)

    lnk_candidates: list[tuple[Path, dict]] = []
    exe_candidates: list[tuple[Path, dict]] = []
    for root in scan_dirs:
        if not root.is_dir():
            continue
        try:
            for item in root.rglob("*"):
                if not item.is_file():
                    continue
                suf = item.suffix.lower()
                if suf not in (".lnk", ".exe"):
                    continue
                spec = _match_known_name(item.stem)
                if spec is None:
                    continue
                if suf == ".lnk":
                    lnk_candidates.append((item, spec))
                else:
                    exe_candidates.append((item, spec))
        except (OSError, PermissionError):
            continue

    lnk_map = resolve_lnk_batch([p for p, _ in lnk_candidates]) if lnk_candidates else {}
    found: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def _add(name: str, path: str, args: str, game_keywords: tuple[str, ...]) -> None:
        entry = {
            "name": name,
            "path": path,
            "args": args,
            "auto_close": False,
            "game_keywords": list(game_keywords),
        }
        key = companion_dedup_key(entry)
        if not key[0] or key in seen:
            return
        seen.add(key)
        found.append(entry)

    for lnk_path, spec in lnk_candidates:
        info = lnk_map.get(str(lnk_path)) or {}
        target = str(info.get("target") or "").strip()
        args = str(info.get("arguments") or "").strip()
        display_name = spec["name"] if spec["name"].lower() in lnk_path.stem.lower() else clean_game_title(lnk_path.stem)
        if target and Path(target).is_file():
            _add(display_name, target, args, spec["game_keywords"])
        else:
            _add(display_name, str(lnk_path), "", spec["game_keywords"])

    for exe_path, spec in exe_candidates:
        _add(spec["name"], str(exe_path), "", spec["game_keywords"])

    for lapp in existing_launchers or []:
        spec = _match_known_name(lapp.name)
        if spec is None or not lapp.executable_path:
            continue
        _add(lapp.name, lapp.executable_path, lapp.launch_args or "", spec["game_keywords"])

    found.sort(key=lambda d: d["name"].lower())
    return found


def suggest_companions_for_game(game: Game, discovered: list[dict]) -> list[dict]:
    """Return installed companions relevant to this specific game (e.g. MetaTFT for TFT)."""
    title_norm = normalize_search_text(f"{game.title} {game.external_id}")
    attached = {companion_dedup_key(c) for c in (game.companion_apps or []) if isinstance(c, dict)}
    suggested: list[dict] = []
    for item in discovered:
        if companion_dedup_key(item) in attached:
            continue
        kws = item.get("game_keywords") or []
        if kws and any(kw in title_norm for kw in kws):
            suggested.append(item)
    return suggested
