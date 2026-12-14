"""load_dataset cache behaviour: a replaced asset must not serve stale tables."""

from __future__ import annotations

import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

from stopcast import dataset


def _archive_bytes(rows: int) -> bytes:
    buf = io.BytesIO()
    # Dummy parquet payload: the row count as text. read_parquet is stubbed
    # in _load(), so the cache logic is tested without a parquet engine.
    payload = str(rows).encode()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("corridor_wait.parquet")
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
    return buf.getvalue()


class LoadDatasetCacheTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(dataset, "CACHE_DIR", Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.digest = "sha256:aaa"
        self.rows = 1
        self.downloads = 0

    def _urlopen(self, req, timeout=None):
        payload = [
            {
                "tag_name": "data-2026-12",
                "assets": [
                    {
                        "name": "stopcast-data-2026-12.tar.gz",
                        "browser_download_url": "https://example.invalid/data.tar.gz",
                        "digest": self.digest,
                        "updated_at": "2026-12-13T00:00:00Z",
                        "size": 123,
                    }
                ],
            }
        ]
        return io.BytesIO(json.dumps(payload).encode())

    def _urlretrieve(self, url, filename):
        self.downloads += 1
        Path(filename).write_bytes(_archive_bytes(self.rows))

    @staticmethod
    def _read_parquet(path):
        return pd.DataFrame({"x": range(int(Path(path).read_text()))})

    def _load(self):
        with (
            mock.patch.object(dataset.urllib.request, "urlopen", self._urlopen),
            mock.patch.object(dataset.urllib.request, "urlretrieve", self._urlretrieve),
            mock.patch.object(dataset.pd, "read_parquet", self._read_parquet),
        ):
            return dataset.load_dataset()

    def test_replaced_asset_under_same_tag_is_redownloaded(self) -> None:
        self.assertEqual(len(self._load()["corridor_wait"]), 1)
        self.assertEqual(self.downloads, 1)
        # Same tag, asset replaced by a data-build rerun: new digest, more rows.
        self.digest = "sha256:bbb"
        self.rows = 3
        self.assertEqual(len(self._load()["corridor_wait"]), 3)
        self.assertEqual(self.downloads, 2)
        # Unchanged asset: served from cache, no third download.
        self.assertEqual(len(self._load()["corridor_wait"]), 3)
        self.assertEqual(self.downloads, 2)

    def test_offline_falls_back_to_newest_cache(self) -> None:
        self._load()
        with (
            mock.patch.object(
                dataset.urllib.request, "urlopen", side_effect=OSError("offline")
            ),
            mock.patch.object(dataset.pd, "read_parquet", self._read_parquet),
        ):
            tables = dataset.load_dataset()
        self.assertEqual(len(tables["corridor_wait"]), 1)

    def test_failed_download_leaves_no_cache_entry(self) -> None:
        def boom(url, filename):
            raise OSError("connection reset")

        with (
            mock.patch.object(dataset.urllib.request, "urlopen", self._urlopen),
            mock.patch.object(dataset.urllib.request, "urlretrieve", boom),
            self.assertRaises(OSError),
        ):
            dataset.load_dataset()
        # Retry after the failure succeeds instead of reading a partial cache.
        self.assertEqual(len(self._load()["corridor_wait"]), 1)


if __name__ == "__main__":
    unittest.main()
