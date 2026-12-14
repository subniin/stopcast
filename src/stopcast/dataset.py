"""Prebuilt congestion dataset loader.

Monthly GitHub Actions builds publish the processed parquet tables as a
release asset (``stopcast-data-YYYY-MM.tar.gz``) so users can get estimates
without downloading the raw public data or running the pipeline:

    from stopcast import load_dataset

    tables = load_dataset()              # latest release, cached locally
    wait = tables["corridor_wait"]       # stop x hour waiting population W
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tarfile
import tempfile
import urllib.request
from pathlib import Path

import pandas as pd

REPO = "subniin/stopcast"
CACHE_DIR = Path(os.environ.get("STOPCAST_CACHE", Path.home() / ".cache" / "stopcast"))


def _asset_stamp(asset: dict) -> str:
    """Version stamp for a release asset.

    A data-build rerun can replace the asset under the same tag, so the tag
    alone cannot key the cache: users who already downloaded the old asset
    would keep the stale tables forever. The asset digest (falling back to
    its update time and size) changes whenever the asset is replaced.
    """
    raw = asset.get("digest") or f"{asset.get('updated_at', '')}-{asset.get('size', '')}"
    return re.sub(r"[^A-Za-z0-9_.-]", "-", raw)


def _release_asset(tag: str | None) -> tuple[str, str, str]:
    """Return (tag, asset download URL, asset stamp) for a data release.

    ``tag=None`` picks the newest ``data-*`` release; an explicit tag pins
    that release but still resolves the current asset, so a replaced asset
    under the same tag is picked up.
    """
    url = f"https://api.github.com/repos/{REPO}/releases?per_page=20"
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        releases = json.load(resp)
    if tag is not None and all(r["tag_name"] != tag for r in releases):
        # A pinned tag may be older than the newest 20 releases.
        url = f"https://api.github.com/repos/{REPO}/releases/tags/{tag}"
        req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            releases = [json.load(resp)]
    for release in releases:
        if not release["tag_name"].startswith("data-"):
            continue
        if tag is not None and release["tag_name"] != tag:
            continue
        for asset in release["assets"]:
            if asset["name"].endswith(".tar.gz"):
                return release["tag_name"], asset["browser_download_url"], _asset_stamp(asset)
    raise RuntimeError(f"no data release found in {REPO}" + (f" for tag {tag}" if tag else ""))


def _cached_tables(dest: Path) -> dict[str, pd.DataFrame] | None:
    if not dest.is_dir():
        return None
    paths = sorted(dest.rglob("*.parquet"))
    if not paths:
        return None
    return {path.stem: pd.read_parquet(path) for path in paths}


def _newest_cached(tag: str | None) -> dict[str, pd.DataFrame] | None:
    """Most recently downloaded cached tables, for offline fallback."""
    roots = [CACHE_DIR / tag] if tag else sorted(CACHE_DIR.glob("data-*"), reverse=True)
    candidates = [d for root in roots if root.is_dir() for d in root.iterdir() if d.is_dir()]
    for dest in sorted(candidates, key=lambda d: d.stat().st_mtime, reverse=True):
        tables = _cached_tables(dest)
        if tables is not None:
            return tables
    return None


def load_dataset(tag: str | None = None) -> dict[str, pd.DataFrame]:
    """Download (once per asset version) and load the prebuilt tables.

    ``tag`` pins a release such as ``"data-2026-12"``; by default the newest
    data release is used. Files are cached under
    ``~/.cache/stopcast/<tag>/<asset-stamp>/`` (override the root with the
    ``STOPCAST_CACHE`` environment variable), so replacing the asset under
    the same tag — e.g. a data-build rerun — is picked up on the next call
    instead of serving the stale download. If GitHub is unreachable, the
    newest cached download is used when one exists.
    """
    try:
        tag, asset_url, stamp = _release_asset(tag)
    except Exception:
        cached = _newest_cached(tag)
        if cached is not None:
            return cached
        raise
    dest = CACHE_DIR / tag / stamp
    tables = _cached_tables(dest)
    if tables is not None:
        return tables
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Download and extract beside the destination, then rename into place,
    # so an interrupted download never leaves a half-populated cache entry
    # that later calls would mistake for a complete one.
    staging = Path(tempfile.mkdtemp(prefix=".staging-", dir=dest.parent))
    try:
        archive = staging / "data.tar.gz"
        urllib.request.urlretrieve(asset_url, archive)
        with tarfile.open(archive) as tar:
            tar.extractall(staging, filter="data")
        archive.unlink()
        if dest.exists():
            shutil.rmtree(dest)
        staging.rename(dest)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    tables = _cached_tables(dest)
    if tables is None:
        raise RuntimeError(f"downloaded data release {tag} contains no parquet tables")
    return tables
