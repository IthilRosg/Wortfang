"""Update from GitHub Releases (public repo, no account or key needed).

Flow: `check()` asks GitHub for the latest published release and returns it if it is newer than the
running version; `download()` fetches the release zip and refuses it unless its SHA-256 matches the
digest GitHub published for that asset. Nothing is installed here: replacing the program is done by
the packaged launcher (stage 4), which unpacks the verified zip while the app is closed.

Privacy: the only data sent is an anonymous GET (GitHub sees the IP address and the User-Agent
"Wortfang/<version>"). Nothing is downloaded without the caller's explicit decision.
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlparse

from . import __version__

REPO = "IthilRosg/Wortfang"
ASSET_RE = re.compile(r"^Wortfang-.*win64\.zip$", re.IGNORECASE)
ALLOWED_HOSTS = ("github.com", "api.github.com", "objects.githubusercontent.com",
                 "release-assets.githubusercontent.com")
CHECK_EVERY = timedelta(days=1)       # unauthenticated API allows 60 requests/hour; once a day is plenty

_VERSION = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[.\-]?(dev|a|b|rc)\.?(\d+)?)?$", re.IGNORECASE)
_PRE_RANK = {"dev": 0, "a": 1, "b": 2, "rc": 3}


class UpdateError(Exception):
    pass


def parse_version(text: str) -> tuple:
    """'v0.3.1' -> sortable tuple; pre-releases ('0.2.0.dev0', '1.0rc1') sort before the release."""
    m = _VERSION.match(text.strip())
    if not m:
        raise ValueError(f"unrecognised version: {text!r}")
    major, minor, patch = (int(g or 0) for g in m.group(1, 2, 3))
    if m.group(4):
        return (major, minor, patch, _PRE_RANK[m.group(4).lower()], int(m.group(5) or 0))
    return (major, minor, patch, 99, 0)


@dataclass(frozen=True)
class Release:
    version: str
    tag: str
    page_url: str
    asset_name: str
    asset_url: str
    sha256: str
    notes: str = ""


def _http_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": f"Wortfang/{__version__}",
                                               "Accept": "application/vnd.github+json"})
    with _guarded(req, 10) as resp:
        return json.load(resp)


def _http_open(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": f"Wortfang/{__version__}"})
    return _guarded(req, 30)


def _guarded(req: urllib.request.Request, timeout: float):
    from .models import guarded_open
    return guarded_open(req, ALLOWED_HOSTS, timeout, UpdateError)


def _check_url(url: str) -> str:
    parts = urlparse(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
        raise UpdateError(f"refusing to fetch from {url}")
    return url


def should_check(last_checked: str | None, now: datetime | None = None) -> bool:
    """Throttle: has a day passed since the last check (ISO timestamp, as stored in settings)?"""
    if not last_checked:
        return True
    now = now or datetime.now().astimezone()
    try:
        return now - datetime.fromisoformat(last_checked) >= CHECK_EVERY
    except ValueError:
        return True


def _sha_from(asset: dict, assets: list[dict], get_text: Callable[[str], str]) -> str:
    digest = asset.get("digest") or ""
    if digest.startswith("sha256:"):
        return digest[7:].lower()
    for other in assets:      # fallback: a sidecar "<asset>.sha256" file
        if other.get("name") == asset["name"] + ".sha256":
            return get_text(_check_url(other["browser_download_url"])).split()[0].lower()
    raise UpdateError("release has no SHA-256 for its archive")


def check(current: str = __version__, *, repo: str = REPO,
          get_json: Callable[[str], dict] = _http_json,
          get_text: Callable[[str], str] | None = None) -> Release | None:
    """The latest published release if it is newer than `current`, else None.

    GitHub's `releases/latest` never returns drafts or pre-releases. Raises UpdateError on a
    malformed release; network errors propagate as OSError so the caller can stay silent offline.
    """
    get_text = get_text or (lambda u: _http_open(u).read().decode())
    data = get_json(f"https://api.github.com/repos/{repo}/releases/latest")
    tag = data.get("tag_name", "")
    try:
        parse_version(tag)
    except ValueError:
        # "latest" can be a data release such as `models-1`: look for the newest real program release instead
        listing = get_json(f"https://api.github.com/repos/{repo}/releases?per_page=30")
        data = None
        for item in listing if isinstance(listing, list) else []:
            if item.get("draft") or item.get("prerelease"):
                continue
            try:
                parse_version(item.get("tag_name", ""))
            except ValueError:
                continue
            data = item
            break
        if data is None:
            return None
        tag = data["tag_name"]
    newer = parse_version(tag) > parse_version(current)
    if not newer:
        return None
    assets = data.get("assets", [])
    asset = next((a for a in assets if ASSET_RE.match(a.get("name", ""))), None)
    if asset is None:
        raise UpdateError(f"release {tag} has no Windows archive")
    page = f"https://github.com/{repo}/releases/tag/{quote(tag)}"      # built here, not taken from the response
    return Release(tag.lstrip("v"), tag, page, asset["name"],
                   _check_url(asset["browser_download_url"]), _sha_from(asset, assets, get_text),
                   data.get("body") or "")


def download(release: Release, dest_dir: str | Path, *, opener: Callable = _http_open,
             progress: Callable[[int], None] | None = None) -> Path:
    """Fetch the release archive into `dest_dir`; the file only gets its final name once verified."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    final = dest_dir / Path(release.asset_name).name
    part = final.with_suffix(final.suffix + ".part")
    digest, size = hashlib.sha256(), 0
    try:
        with opener(_check_url(release.asset_url)) as src, open(part, "wb") as out:
            while chunk := src.read(1 << 20):
                out.write(chunk)
                digest.update(chunk)
                size += len(chunk)
                if progress:
                    progress(size)
        if digest.hexdigest() != release.sha256.lower():
            raise UpdateError("downloaded file does not match the published SHA-256; discarded")
        part.replace(final)
        return final
    finally:
        part.unlink(missing_ok=True)
