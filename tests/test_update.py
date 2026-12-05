import hashlib
import io
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import wortfang
from wortfang.update import (Release, UpdateError, check, download, parse_version, should_check)

DATA = b"zip-bytes" * 1000
SHA = hashlib.sha256(DATA).hexdigest()


def release_json(tag="v0.3.0", digest=f"sha256:{SHA}", name="Wortfang-0.3.0-win64.zip"):
    asset = {"name": name, "browser_download_url": f"https://github.com/IthilRosg/Wortfang/releases/download/{tag}/{name}"}
    if digest:
        asset["digest"] = digest
    return {"tag_name": tag, "html_url": "https://github.com/IthilRosg/Wortfang/releases/tag/" + tag,
            "body": "notes", "assets": [{"name": "src.txt", "browser_download_url": "https://github.com/x"}, asset]}


def test_version_in_sync_with_pyproject():
    root = Path(__file__).resolve().parent.parent
    assert tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"] == wortfang.__version__


def test_version_order():
    order = ["0.2.0.dev0", "0.2.0rc1", "0.2.0", "v0.2.1", "0.10.0", "1.0"]
    assert [parse_version(v) for v in order] == sorted(parse_version(v) for v in order)
    assert parse_version("1.0") == parse_version("v1.0.0")
    with pytest.raises(ValueError):
        parse_version("latest")


def test_newer_release_found():
    r = check("0.2.0.dev0", get_json=lambda url: release_json())
    assert (r.version, r.asset_name, r.sha256) == ("0.3.0", "Wortfang-0.3.0-win64.zip", SHA)


def test_same_or_older_is_none():
    assert check("0.3.0", get_json=lambda url: release_json()) is None
    assert check("0.4.0", get_json=lambda url: release_json()) is None


def test_sha_from_sidecar_file():
    data = release_json(digest="")
    data["assets"].append({"name": "Wortfang-0.3.0-win64.zip.sha256",
                           "browser_download_url": "https://github.com/IthilRosg/Wortfang/x.sha256"})
    r = check("0.2.0", get_json=lambda u: data, get_text=lambda u: f"{SHA}  Wortfang-0.3.0-win64.zip\n")
    assert r.sha256 == SHA


def test_release_without_hash_or_archive_is_an_error():
    with pytest.raises(UpdateError):
        check("0.2.0", get_json=lambda u: release_json(digest=""))
    with pytest.raises(UpdateError):
        check("0.2.0", get_json=lambda u: release_json(name="notes.txt"))
    assert check("0.2.0", get_json=lambda u: {"tag_name": "nightly", "assets": []}) is None   # no program release at all


def test_data_release_as_latest_does_not_hide_the_program_release():
    """Audit M5: `models-1` published after v0.3.0 becomes GitHub's "latest"; the check must look further back."""
    models = {"tag_name": "models-1", "assets": []}
    listing = [models, {"tag_name": "v0.4.0", "draft": True}, {"tag_name": "v0.3.5", "prerelease": True},
               release_json()]

    def get_json(url):
        return listing if "per_page" in url else models

    r = check("0.2.0", get_json=get_json, get_text=lambda u: "")
    assert r is not None and r.tag == release_json()["tag_name"]
    assert check("0.9.0", get_json=get_json) is None


def test_foreign_host_refused():
    data = release_json()
    data["assets"][1]["browser_download_url"] = "https://evil.example/Wortfang-0.3.0-win64.zip"
    with pytest.raises(UpdateError):
        check("0.2.0", get_json=lambda u: data)


def _release(sha=SHA):
    return Release("0.3.0", "v0.3.0", "", "Wortfang-0.3.0-win64.zip",
                   "https://github.com/IthilRosg/Wortfang/a.zip", sha)


def test_download_verifies_and_renames(tmp_path):
    seen = []
    path = download(_release(), tmp_path, opener=lambda u: io.BytesIO(DATA), progress=seen.append)
    assert path.read_bytes() == DATA and seen[-1] == len(DATA)
    assert not list(tmp_path.glob("*.part"))


def test_download_with_wrong_hash_is_discarded(tmp_path):
    with pytest.raises(UpdateError):
        download(_release("0" * 64), tmp_path, opener=lambda u: io.BytesIO(DATA))
    assert list(tmp_path.iterdir()) == []


def test_check_throttle():
    now = datetime(2026, 12, 5, 12, 0).astimezone()
    assert should_check(None, now) and should_check("garbage", now)
    assert not should_check((now - timedelta(hours=3)).isoformat(), now)
    assert should_check((now - timedelta(days=2)).isoformat(), now)
