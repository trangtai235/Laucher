import json
import subprocess
from pathlib import Path

from ..models import DiscoveredGame

_IGNORE_XBOX_NAMES = (
    "xbox",
    "gaming services",
    "game bar",
    "microsoft store",
    "xbox console companion",
    "xbox identity provider",
    "directx",
)


def scan_xbox() -> list[DiscoveredGame]:
    """Detect installed Xbox / Microsoft Store PC games via MicrosoftGame.config verification."""
    ps_script = (
        "$ErrorActionPreference='SilentlyContinue'; "
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "$pkgs = Get-AppxPackage | Where-Object { "
        "  $_.InstallLocation -and (Test-Path (Join-Path $_.InstallLocation 'MicrosoftGame.config')) "
        "}; "
        "if (-not $pkgs) { exit 0 }; "
        "$apps = Get-StartApps; "
        "$out = @(); "
        "foreach ($p in $pkgs) { "
        "  $fam = $p.PackageFamilyName; "
        "  $match = $apps | Where-Object { $_.AppID -like ($fam + '!*') } | Select-Object -First 1; "
        "  if ($match) { "
        "    $out += [PSCustomObject]@{ "
        "      name = $match.Name; "
        "      appid = $match.AppID; "
        "      family = $fam; "
        "      install_dir = $p.InstallLocation "
        "    } "
        "  } "
        "}; "
        "$out | ConvertTo-Json -Compress -Depth 3"
    )
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=8.0,
            creationflags=creationflags,
        )
        stdout = (proc.stdout or "").strip()
        if not stdout:
            return []
        data = json.loads(stdout)
        if isinstance(data, dict):
            data = [data]
        discovered: list[DiscoveredGame] = []
        seen: set[str] = set()
        for item in data:
            name = (item.get("name") or "").strip()
            appid = (item.get("appid") or "").strip()
            family = (item.get("family") or appid).strip()
            install_dir = (item.get("install_dir") or "").strip()
            if not name or not appid or family in seen:
                continue
            if name.lower() in _IGNORE_XBOX_NAMES:
                continue
            seen.add(family)
            discovered.append(
                DiscoveredGame(
                    title=name,
                    platform="xbox",
                    external_id=family,
                    launch_type="uwp",
                    executable_path=f"shell:AppsFolder\\{appid}",
                    install_dir=install_dir if Path(install_dir).is_dir() else "",
                )
            )
        return discovered
    except Exception:
        return []
