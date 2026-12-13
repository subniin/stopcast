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
import tarfile
import urllib.request
from pathlib import Path

import pandas as pd

REPO = "subniin/stopcast"
CACHE_DIR = Path(os.environ.get("STOPCAST_CACHE", Path.home() / ".cache" / "stopcast"))


def _latest_release_asset() -> tuple[str, str]:
    """Return (tag, asset download URL) of the newest data release."""
    url = f"https://api.github.com/repos/{REPO}/releases?per_page=20"
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        releases = json.load(resp)
    for release in releases:
        if not release["tag_name"].startswith("data-"):
            continue
        for asset in release["assets"]:
            if asset["name"].endswith(".tar.gz"):
                return release["tag_name"], asset["browser_download_url"]
    raise RuntimeError(f"no data release found in {REPO}")


def load_dataset(tag: str | None = None) -> dict[str, pd.DataFrame]:
    """Download (once) and load the prebuilt tables for a data release.

    ``tag`` pins a release such as ``"data-2026-12"``; by default the newest
    data release is used. Files are cached under ``~/.cache/stopcast/<tag>/``
    (override with the ``STOPCAST_CACHE`` environment variable).
    """
    if tag is None:
        tag, asset_url = _latest_release_asset()
    else:
        asset_url = (
            f"https://github.com/{REPO}/releases/download/{tag}/stopcast-{tag}.tar.gz"
        )
    dest = CACHE_DIR / tag
    if not dest.exists():
        dest.mkdir(parents=True, exist_ok=True)
        archive = dest / "data.tar.gz"
        urllib.request.urlretrieve(asset_url, archive)
        with tarfile.open(archive) as tar:
            tar.extractall(dest, filter="data")
        archive.unlink()
    return {
        path.stem: pd.read_parquet(path) for path in sorted(dest.rglob("*.parquet"))
    }
