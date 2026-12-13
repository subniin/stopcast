"""Download raw public data into data/raw/ for the monthly data build.

Sources (see data/README.md for details and licences -- all 공공누리 제1유형,
attribution required):

- OA-12913 / OA-12912 / OA-15067 / route schedule: Seoul open-data file
  downloads, no auth key. The portal's download endpoint is not a stable
  public API, so URLs are configurable: set STOPCAST_RAW_URLS to a JSON
  object mapping a target filename to a direct download URL. Without it,
  this script reports exactly which files are missing instead of guessing.
- Holiday (특일 정보): data.go.kr open API, needs HOLIDAY_API_KEY.
- Weather (ASOS 일자료): the portal download needs a login, so the
  data.go.kr ASOS API is used instead; needs KMA_API_KEY.

Run by .github/workflows/data-build.yml; also runnable locally.
"""

from __future__ import annotations

import csv
import json
import os
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

RAW_DIR = Path("data/raw")


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"download {url} -> {dest}")
    urllib.request.urlretrieve(url, dest)


def download_configured_files() -> list[str]:
    """Fetch Seoul file datasets from STOPCAST_RAW_URLS (filename -> URL)."""
    raw = os.environ.get("STOPCAST_RAW_URLS", "")
    if not raw:
        return [
            "STOPCAST_RAW_URLS가 비어 있어 서울 파일데이터를 받지 못했습니다. "
            "data/README.md §1·§2·§3·§7의 파일을 직접 받아 data/raw/에 넣거나, "
            "직접 다운로드 URL을 STOPCAST_RAW_URLS(JSON)로 지정하세요."
        ]
    for filename, url in json.loads(raw).items():
        download(url, RAW_DIR / filename)
    return []


def download_holidays(years: range) -> None:
    key = os.environ.get("HOLIDAY_API_KEY")
    if not key:
        raise SystemExit("HOLIDAY_API_KEY 환경변수가 필요합니다 (data.go.kr 특일 정보).")
    rows: list[dict[str, str]] = []
    for year in years:
        params = urllib.parse.urlencode(
            {"ServiceKey": key, "solYear": year, "pageNo": 1, "numOfRows": 100}
        )
        url = (
            "https://apis.data.go.kr/B090041/openapi/service/"
            f"SpcdeInfoService/getRestDeInfo?{params}"
        )
        with urllib.request.urlopen(url, timeout=30) as resp:
            root = ET.fromstring(resp.read())
        for item in root.iter("item"):
            rows.append({child.tag: child.text or "" for child in item})
    dest = RAW_DIR / f"SPCDE_HOLIDAY_{years.start}_{years.stop - 1}.csv"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(
            f, fieldnames=["dateKind", "dateName", "isHoliday", "locdate", "seq"]
        )
        writer.writeheader()
        writer.writerows(rows)
    print(f"holidays: {len(rows)} rows -> {dest}")


def main() -> int:
    problems = download_configured_files()
    today = date.today()
    download_holidays(range(today.year - 3, today.year + 1))
    # Weather (ASOS) is intentionally not fetched here yet: the portal file
    # needs a login. Until the data.go.kr ASOS API path is wired up, the
    # monthly build reuses the last weather file committed by hand, or the
    # workflow fails at build_processed.py's missing-input check with a
    # clear message. See data/README.md §4.
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
