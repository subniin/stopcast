"""Download raw public data into data/raw/ for the monthly data build.

Sources (see data/README.md for details and licences -- all 공공누리 제1유형,
attribution required):

- OA-12913 / OA-12912 / OA-15067 / route schedule: Seoul open-data file
  downloads, no auth key. The portal serves files from
  datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do with infId + seq +
  infSeq parameters; seq values are read from each dataset page's
  downloadFile('N') calls. STOPCAST_RAW_URLS (JSON filename -> URL) can
  override any file with a direct URL.
- Holiday (특일 정보): data.go.kr open API, needs HOLIDAY_API_KEY.
- Weather (ASOS 일자료): the portal download needs a login, so the
  data.go.kr ASOS API is used instead; needs KMA_API_KEY.

Run by .github/workflows/data-build.yml; also runnable locally.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

RAW_DIR = Path("data/raw")


def urlopen_retry(url: str, timeout: int = 60, attempts: int = 4):
    """data.go.kr occasionally times out from GitHub runners; retry."""
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return urllib.request.urlopen(url, timeout=timeout)
        except (urllib.error.URLError, TimeoutError) as exc:
            if isinstance(exc, urllib.error.HTTPError):
                raise
            last = exc
            print(f"retry {attempt + 1}/{attempts}: {exc}", file=sys.stderr)
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"download failed after {attempts} attempts: {last}")


def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"download {url} -> {dest}")
    urllib.request.urlretrieve(url, dest)


SEOUL_DOWNLOAD_URL = (
    "https://datafile.seoul.go.kr/bigfile/iot/inf/nio_download.do?useCache=false"
)
USER_AGENT = "Mozilla/5.0 (compatible; stopcast-data-build)"


def seoul_file_seqs(inf_id: str) -> tuple[list[int], int]:
    """Read (seq list, infSeq) from a Seoul dataset page's download calls."""
    url = f"https://data.seoul.go.kr/dataList/{inf_id}/S/1/datasetView.do"
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Referer": "https://data.seoul.go.kr/"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    seqs = [int(n) for n in re.findall(r"downloadFile\('(\d+)'\)", html)]
    match = re.search(r'name="infSeq"[^>]*value="(\d+)"', html)
    return seqs, int(match.group(1)) if match else 1


def download_seoul_file(inf_id: str, seq: int, inf_seq: int, dest: Path) -> None:
    """POST the portal download form; fail loudly if it returns an HTML error."""
    body = urllib.parse.urlencode(
        {"infId": inf_id, "seqNo": "", "seq": seq, "infSeq": inf_seq}
    ).encode()
    req = urllib.request.Request(
        SEOUL_DOWNLOAD_URL,
        data=body,
        headers={"User-Agent": USER_AGENT, "Referer": "https://data.seoul.go.kr/"},
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read()
    if data[:5].lower() == b"<html":
        raise RuntimeError(
            f"{inf_id} seq={seq} infSeq={inf_seq}: portal returned an HTML "
            f"error page instead of a file ({data[:120]!r})"
        )
    dest.write_bytes(data)
    print(f"{inf_id} seq={seq} -> {dest} ({len(data)} bytes)")


# Verified 2026-12-13: OA-12913 seq increments monthly (2026-11 -> 116) and
# infSeq=3. The dataset page itself may refuse scripted fetches, so seq is
# computed from this anchor and infSeq is probed; page parsing is a fallback.
OA12913_ANCHOR = ((2026, 11), 116)


def oa12913_seq(year: int, month: int) -> int:
    (anchor_year, anchor_month), anchor_seq = OA12913_ANCHOR
    return anchor_seq + (year - anchor_year) * 12 + (month - anchor_month)


def download_seoul_file_probing(inf_id: str, seq: int, dest: Path) -> None:
    """Try infSeq 1..4 until the portal returns a real file, not HTML."""
    errors = []
    for inf_seq in (3, 1, 2, 4):
        try:
            download_seoul_file(inf_id, seq, inf_seq, dest)
            return
        except RuntimeError as exc:
            errors.append(str(exc))
    raise RuntimeError("; ".join(errors))


def download_oa12913(months: int = 12) -> None:
    """Download the most recent ``months`` of hourly boarding files."""
    today = date.today()
    year, month = today.year, today.month - 1  # prior month, updated on the 5th
    if month == 0:
        year, month = year - 1, 12
    for _ in range(months):
        seq = oa12913_seq(year, month)
        dest = (
            RAW_DIR
            / "버스노선별_정류장별_시간대별_승하차_인원_정보"
            / f"{year}년_버스노선별_정류장별_시간대별_승하차_인원_정보({month:02d}월).csv"
        )
        if not dest.exists():
            download_seoul_file_probing("OA-12913", seq, dest)
        month -= 1
        if month == 0:
            year, month = year - 1, 12


# Anchors verified 2026-12-13 by actually downloading each file:
#   OA-12912 2026-11 -> seq 164, infSeq 3 (monthly, ~144MB per month)
#   OA-15067 2026-11-02 snapshot -> seq 60, infSeq 1 (xlsx)
#   OA-15066 2026-11-02 snapshot -> seq 75, infSeq 1 (xlsx, headways)
OA12912_ANCHOR = ((2026, 11), 164)
SNAPSHOT_ANCHORS = {"OA-15067": ((2026, 11), 60), "OA-15066": ((2026, 11), 75)}


def _months_ago(year: int, month: int, back: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) - back
    return total // 12, total % 12 + 1


def download_oa12912(months: int = 36) -> None:
    """Daily boarding files; existing files are kept (cache-friendly)."""
    today = date.today()
    year, month = _months_ago(today.year, today.month, 1)
    for back in range(months):
        y, m = _months_ago(year, month, back)
        dest = (
            RAW_DIR
            / "BUS_STATION_BOARDING_MONTH"
            / f"BUS_STATION_BOARDING_MONTH_{y}{m:02d}.csv"
        )
        if not dest.exists():
            seq = OA12912_ANCHOR[1] + (y - 2026) * 12 + (m - 11)
            download_seoul_file_probing("OA-12912", seq, dest)


def download_latest_snapshot(inf_id: str, dest: Path) -> None:
    """Snapshot datasets add roughly one dated file per month; probe nearby
    seq values from newest to oldest and take the first real file."""
    today = date.today()
    (anchor_year, anchor_month), anchor_seq = SNAPSHOT_ANCHORS[inf_id]
    expected = anchor_seq + (today.year - anchor_year) * 12 + (today.month - anchor_month)
    errors = []
    for seq in range(expected + 2, expected - 3, -1):
        try:
            download_seoul_file_probing(inf_id, seq, dest)
            return
        except RuntimeError as exc:
            errors.append(str(exc))
    raise RuntimeError("; ".join(errors))


def download_stop_coords() -> None:
    """OA-15067 ships xlsx; the pipeline reads a cp949 CSV, so convert."""
    import pandas as pd

    xlsx = RAW_DIR / "서울시버스정류소위치정보.xlsx"
    download_latest_snapshot("OA-15067", xlsx)
    frame = pd.read_excel(xlsx).rename(
        columns={"NODE_ID": "정류소번호", "정류소타입": "정류소 타입"}
    )
    # NODE_ID arrives as text; the pipeline merges it against the integer
    # 표준버스정류장ID from OA-12913.
    frame["정류소번호"] = pd.to_numeric(frame["정류소번호"], errors="coerce")
    frame.to_csv(
        RAW_DIR / "서울시버스정류소위치정보.csv", index=False, encoding="cp949"
    )
    print(f"stop coords: {len(frame)} rows")


def download_route_schedule() -> None:
    download_latest_snapshot(
        "OA-15066", RAW_DIR / "서울시버스노선기본정보.xlsx"
    )


def download_weather(years: int = 3) -> list[str]:
    """KMA ASOS daily weather via the data.go.kr API (station 108, Seoul).

    The KMA portal file download needs a login, so this uses the open API
    instead and writes the same cp949 CSV shape ingest/weather.py reads.
    Needs KMA_API_KEY (기상청 지상(종관, ASOS) 일자료 조회서비스). Field
    mapping follows that API's documented response names; verify on the
    first real run.
    """
    key = urllib.parse.unquote(os.environ.get("KMA_API_KEY", ""))
    if not key:
        return [
            "KMA_API_KEY가 없어 기상청 ASOS 일자료를 받지 못했습니다. "
            "공공데이터포털에서 '기상청_지상(종관, ASOS) 일자료 조회서비스'를 "
            "신청해 키를 Secrets에 넣거나, data.kma.go.kr에서 받은 "
            "OBS_ASOS_DD_*.csv를 data/raw/에 직접 넣어주세요."
        ]
    today = date.today()
    start = date(today.year - years, today.month, 1)
    field_map = {
        "tm": "일시",
        "avgTa": "평균기온(°C)",
        "maxTa": "최고기온(°C)",
        "minTa": "최저기온(°C)",
        "sumRn": "일강수량(mm)",
        "avgRhm": "평균 상대습도(%)",
        "ddMefs": "일 최심신적설(cm)",
        "avgWs": "평균 풍속(m/s)",
        "maxWs": "최대 풍속(m/s)",
    }
    rows: list[dict[str, str]] = []
    page = 1
    while True:
        params = urllib.parse.urlencode(
            {
                "serviceKey": key,
                "pageNo": page,
                "numOfRows": 999,
                "dataType": "JSON",
                "dataCd": "ASOS",
                "dateCd": "DAY",
                "startDt": start.strftime("%Y%m%d"),
                "endDt": today.strftime("%Y%m%d"),
                "stnIds": 108,
            }
        )
        url = (
            "https://apis.data.go.kr/1360000/AsosDalyInfoService/"
            f"getWthrDataList?{params}"
        )
        with urlopen_retry(url) as resp:
            payload = json.load(resp)
        items = (
            payload.get("response", {})
            .get("body", {})
            .get("items", {})
            .get("item", [])
        )
        if not items:
            break
        rows.extend(
            {korean: item.get(api, "") for api, korean in field_map.items()}
            for item in items
        )
        if len(items) < 999:
            break
        page += 1
    dest = RAW_DIR / f"OBS_ASOS_DD_{today.strftime('%Y%m%d')}.csv"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", newline="", encoding="cp949") as f:
        writer = csv.DictWriter(f, fieldnames=list(field_map.values()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"weather: {len(rows)} rows -> {dest}")
    return []


def download_configured_files() -> list[str]:
    """Fetch Seoul file datasets from STOPCAST_RAW_URLS (filename -> URL)."""
    raw = os.environ.get("STOPCAST_RAW_URLS", "")
    if not raw:
        return []  # optional override; Seoul datasets download automatically
    for filename, url in json.loads(raw).items():
        download(url, RAW_DIR / filename)
    return []


def download_holidays(years: range) -> None:
    # Accept both the encoded and decoded key forms from data.go.kr:
    # urlencode would double-encode an already-encoded key (% -> %25),
    # which the API rejects with 403.
    key = urllib.parse.unquote(os.environ.get("HOLIDAY_API_KEY", ""))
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
        try:
            with urlopen_retry(url) as resp:
                root = ET.fromstring(resp.read())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:500]
            raise SystemExit(
                f"특일 정보 API HTTP {exc.code}: {body}"
            ) from exc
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
    download_oa12913()
    download_oa12912()
    download_stop_coords()
    download_route_schedule()
    problems = download_configured_files()
    today = date.today()
    download_holidays(range(today.year - 3, today.year + 1))
    problems += download_weather()
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
