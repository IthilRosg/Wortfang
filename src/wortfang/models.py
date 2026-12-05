"""The translation model (about 240 MB) is not part of the installer: it is fetched once, here.

What makes this safe to rely on: every file has a fixed size and SHA-256 in `data/models_manifest.json`
(shipped with the program), a file only gets its final name after its hash matches, an interrupted
download resumes where it stopped (`.part` files + HTTP Range), and the user can cancel at any time
or pick a folder that already holds the files (offline machines).
"""
from __future__ import annotations

import hashlib
import http.client
import json
import logging
import shutil
import threading
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from . import __version__, paths

log = logging.getLogger(__name__)
ALLOWED_HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
CHUNK = 1 << 20
RETRIES = 4

Progress = Callable[[int, int, str], None]        # (bytes done overall, bytes total, current file name)


class ModelError(Exception):
    pass


class Cancelled(ModelError):
    pass


@dataclass(frozen=True)
class Asset:
    name: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Manifest:
    base_url: str
    files: tuple[Asset, ...]

    @property
    def total(self) -> int:
        return sum(a.size for a in self.files)


def load_manifest(path: Path | None = None) -> Manifest:
    data = json.loads((path or paths.BUNDLED / "models_manifest.json").read_text(encoding="utf-8"))
    return Manifest(data["base_url"], tuple(Asset(f["name"], int(f["size"]), f["sha256"].lower()) for f in data["files"]))


def _target(dest: Path | None) -> Path:
    return Path(dest) if dest else paths.model_dir()


def missing(manifest: Manifest | None = None, dest: Path | None = None) -> list[Asset]:
    """Files that are absent or the wrong size. A cheap check for start-up; hashes are verified on arrival."""
    manifest, folder = manifest or load_manifest(), _target(dest)
    out = []
    for a in manifest.files:
        f = folder / a.name
        if not f.is_file() or f.stat().st_size != a.size:
            out.append(a)
    return out


def installed(manifest: Manifest | None = None, dest: Path | None = None) -> bool:
    return not missing(manifest, dest)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


class _SameHosts(urllib.request.HTTPRedirectHandler):
    """Every redirect hop is checked like the first URL: https and an allowed host only."""

    def __init__(self, allowed: tuple[str, ...], error: type[Exception] = ModelError):
        self.allowed, self.error = allowed, error

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlparse(newurl)
        if parts.scheme != "https" or parts.hostname not in self.allowed:
            raise self.error(f"refusing to follow a redirect to {parts.scheme}://{parts.hostname}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def guarded_open(req: urllib.request.Request, allowed: tuple[str, ...], timeout: float,
                 error: type[Exception] = ModelError):
    return urllib.request.build_opener(_SameHosts(allowed, error)).open(req, timeout=timeout)


def _open(url: str, start: int = 0):
    parts = urlparse(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
        raise ModelError(f"refusing to fetch from {url}")
    headers = {"User-Agent": f"Wortfang/{__version__}"}
    if start:
        headers["Range"] = f"bytes={start}-"
    return guarded_open(urllib.request.Request(url, headers=headers), ALLOWED_HOSTS, 30)


class _TooLong(ModelError):
    pass


def _resumes_at(resp, have: int) -> bool:
    """A partial response that really continues at byte `have` (status 206 and a matching Content-Range)."""
    if getattr(resp, "status", 200) != 206:
        return False
    headers = getattr(resp, "headers", None)
    rng = headers.get("Content-Range") if headers is not None else None
    return rng is None or rng.startswith(f"bytes {have}-")


def _fetch_one(asset: Asset, url: str, folder: Path, opener, report: Callable[[int], None],
               cancel: threading.Event) -> None:
    final, part = folder / asset.name, folder / (asset.name + ".part")
    if final.is_file() and final.stat().st_size == asset.size and sha256_of(final) == asset.sha256:
        report(asset.size)
        return
    have = part.stat().st_size if part.exists() else 0
    if have > asset.size:
        part.unlink()
        have = 0
    if have < asset.size:
        with open(part, "ab" if have else "wb") as out:
            with opener(url, have) as resp:
                if have and not _resumes_at(resp, have):                 # server ignored Range: start over
                    out.seek(0)
                    out.truncate()
                    have = 0
                    if getattr(resp, "status", 200) == 206:              # a partial body from another offset is useless
                        raise ConnectionError(f"{asset.name}: the server resumed at a wrong offset")
                done = have
                report(done)
                while chunk := resp.read(CHUNK):
                    if cancel.is_set():
                        raise Cancelled("cancelled")
                    if done + len(chunk) > asset.size:                   # longer than published: never write it
                        raise _TooLong(f"{asset.name}: the server sent more data than the published size")
                    out.write(chunk)
                    done += len(chunk)
                    report(done)
    if part.stat().st_size < asset.size:                                 # the stream ended early: keep the prefix, retry
        raise ConnectionError(f"{asset.name}: the connection closed after {part.stat().st_size} of {asset.size} bytes")
    if part.stat().st_size != asset.size or sha256_of(part) != asset.sha256:
        part.unlink(missing_ok=True)
        raise ModelError(f"{asset.name}: the downloaded file does not match its published checksum and was discarded")
    part.replace(final)


def download(progress: Progress | None = None, cancel: threading.Event | None = None, *,
             manifest: Manifest | None = None, dest: Path | None = None, opener=_open,
             retry_wait: float = 2.0) -> None:
    """Fetch every missing file. Raises Cancelled, ModelError (bad hash, refused host) or OSError (offline).

    Network failures are retried a few times, resuming the partial file each time.
    """
    manifest, folder, cancel = manifest or load_manifest(), _target(dest), cancel or threading.Event()
    folder.mkdir(parents=True, exist_ok=True)
    total, base = manifest.total, 0
    for asset in manifest.files:
        url = manifest.base_url + asset.name
        for attempt in range(1, RETRIES + 1):
            try:
                _fetch_one(asset, url, folder, opener,
                           lambda n, b=base, a=asset: progress and progress(b + n, total, a.name), cancel)
                break
            except _TooLong:
                (folder / (asset.name + ".part")).unlink(missing_ok=True)
                raise
            except ModelError:
                raise
            except (OSError, http.client.HTTPException) as e:
                log.info("download of %s interrupted (attempt %d): %s", asset.name, attempt, e)
                if attempt == RETRIES:
                    raise
                if cancel.wait(retry_wait * attempt):
                    raise Cancelled("cancelled") from None
        base += asset.size
    log.info("translation model installed")


def import_folder(source: Path, progress: Progress | None = None, *, manifest: Manifest | None = None,
                  dest: Path | None = None) -> None:
    """Take the model files from a folder the user already has (offline install); hashes are checked."""
    manifest, folder, source = manifest or load_manifest(), _target(dest), Path(source)
    for a in manifest.files:
        if not (source / a.name).is_file():
            raise ModelError(f"В папке нет файла {a.name}")
    folder.mkdir(parents=True, exist_ok=True)
    total, base = manifest.total, 0
    for a in manifest.files:
        src, part = source / a.name, folder / (a.name + ".part")
        shutil.copyfile(src, part)                      # verify the copy that gets installed, not the original
        if part.stat().st_size != a.size or sha256_of(part) != a.sha256:
            part.unlink(missing_ok=True)
            raise ModelError(f"Файл {a.name} повреждён или другой версии (контрольная сумма не совпала)")
        part.replace(folder / a.name)
        base += a.size
        if progress:
            progress(base, total, a.name)
