"""Rebuild every A-track data/processed/ parquet from data/raw/ in one run (issue #20).

Downloading the raw files stays manual -- 기상청 needs a login and 특일정보
needs an API key (see data/README.md §1~§7). This script covers everything
after that, so a teammate with a populated data/raw/ can regenerate the whole
A-track pipeline with one command:

    python scripts/build_processed.py

Inputs are resolved by pattern rather than fixed paths: the 기상청 file's name
carries its download timestamp and the OA-12912/OA-12913 monthly CSVs each
live in their own subdirectory, so the per-module ``__main__`` blocks
(weather.py's ``data/raw/weather.csv``, oa12912.py's ``data/raw``) point at
paths the real layout doesn't use. Every resolved input is printed so a run
says exactly which files produced its output.

Also builds corridor_wait.parquet (estimator/wait_population.py) -- the W(s,t)
the API actually serves -- once corridor_route_hourly/corridor_route_schedule
exist, so this one command reproduces everything the live API needs, not just
ingest+features.

STOPCAST_SCOPE controls how many stops oa12913/oa12912/route_schedule
build for: ``demo`` (default) is the 21-stop Jongno-Myeongdong-Euljiro
corridor; ``seoul`` is every stop (no filter).
"""

import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

from stopcast.estimator.congestion import run as run_grade_thresholds
from stopcast.estimator.wait_population import run as run_wait_population
from stopcast.features.demand_factors import run as run_demand_factors
from stopcast.ingest.holiday import run as run_holiday
from stopcast.ingest.oa12912 import run as run_oa12912
from stopcast.ingest.oa12913 import DEMO_STOP_IDS, HOURLY_BOARDING_DIRNAME
from stopcast.ingest.oa12913 import run as run_oa12913
from stopcast.ingest.route_schedule import run as run_route_schedule
from stopcast.ingest.weather import run as run_weather

RAW_DIR = Path("data/raw")
PROCESSED_DIR = Path("data/processed")
BOARDING_MONTH_DIR = RAW_DIR / "BUS_STATION_BOARDING_MONTH"
HOURLY_BOARDING_DIR = RAW_DIR / HOURLY_BOARDING_DIRNAME

WEATHER_GLOB = "OBS_ASOS_DD_*.csv"
HOLIDAY_GLOB = "SPCDE_HOLIDAY_*.csv"
BOARDING_MONTH_GLOB = "BUS_STATION_BOARDING_MONTH_*.csv"
HOURLY_BOARDING_GLOB = "*버스노선별_정류장별_시간대별_승하차*.csv"
STOP_COORD_GLOB = "*버스정류소*위치정보*.csv"
ROUTE_SCHEDULE_GLOB = "*버스노선기본정보*.xlsx"

REQUIRED_INPUTS: list[tuple[Path, str, str]] = [
    (
        HOURLY_BOARDING_DIR,
        HOURLY_BOARDING_GLOB,
        "데이터셋① OA-12913 시간대별 승하차, 최근 12개월 (data/README.md §1)",
    ),
    (RAW_DIR, STOP_COORD_GLOB, "데이터셋② 버스정류소 위치정보 (data/README.md §2)"),
    (BOARDING_MONTH_DIR, BOARDING_MONTH_GLOB, "데이터셋③ OA-12912 일별 승하차 (data/README.md §3)"),
    (RAW_DIR, WEATHER_GLOB, "데이터셋④ 기상청 ASOS 일자료 (data/README.md §4)"),
    (RAW_DIR, HOLIDAY_GLOB, "데이터셋⑤ 특일 정보 (data/README.md §5)"),
    (RAW_DIR, ROUTE_SCHEDULE_GLOB, "데이터셋⑦ 서울시 버스운행노선 정보 (data/README.md §7)"),
]


def missing_inputs() -> list[str]:
    """Describe every required raw input that data/raw/ doesn't have yet.

    Reports all of them at once rather than dying on the first: someone
    setting up from scratch should see the whole download list in one go.
    """
    return [
        f"{description}: {directory}/{pattern}"
        for directory, pattern, description in REQUIRED_INPUTS
        if not sorted(directory.glob(pattern))
    ]


def newest_match(directory: Path, pattern: str) -> Path:
    """Pick the most recently downloaded file matching ``pattern``, by mtime.

    Re-downloading leaves the superseded file sitting next to the new one,
    so something has to break the tie. Filename order can't: 기상청 names
    files OBS_ASOS_DD_<yyyymmddhhmmss>.csv (sorts chronologically) but the
    특일정보 dump is named by the year range it covers, so the 3-year
    SPCDE_HOLIDAY_2023_2026.csv sorts *before* the 1-year
    SPCDE_HOLIDAY_2025_2026.csv it replaced -- picking by name would feed
    the pipeline the stale, narrower file. Modification time is the one
    signal that means the same thing for every source.
    """
    return max(directory.glob(pattern), key=lambda path: path.stat().st_mtime)


def main() -> int:
    scope = os.environ.get("STOPCAST_SCOPE", "demo")
    if scope not in ("demo", "seoul"):
        print(
            f"STOPCAST_SCOPE는 demo 또는 seoul이어야 합니다 (받은 값: {scope!r})",
            file=sys.stderr,
        )
        return 1
    stop_ids = DEMO_STOP_IDS if scope == "demo" else None

    missing = missing_inputs()
    if missing:
        print("data/raw/에 필요한 원본 파일이 없습니다:", file=sys.stderr)
        for line in missing:
            print(f"  - {line}", file=sys.stderr)
        print(
            "\n원본 파일 확보 방법은 data/README.md의 각 데이터셋 절을 참고하세요.", file=sys.stderr
        )
        return 1

    weather_csv = newest_match(RAW_DIR, WEATHER_GLOB)
    holiday_csv = newest_match(RAW_DIR, HOLIDAY_GLOB)
    month_count = len(sorted(BOARDING_MONTH_DIR.glob(BOARDING_MONTH_GLOB)))
    hourly_month_count = len(sorted(HOURLY_BOARDING_DIR.glob(HOURLY_BOARDING_GLOB)))

    print(f"스코프: STOPCAST_SCOPE={scope}")
    print(f"입력: {weather_csv}")
    print(f"입력: {holiday_csv}")
    print(f"입력: {BOARDING_MONTH_DIR}/ (월별 CSV {month_count}개)")
    print(f"입력: {HOURLY_BOARDING_DIR}/ (월별 CSV {hourly_month_count}개)")
    print(f"출력: {PROCESSED_DIR}/\n")

    # oa12913/oa12912/route_schedule/weather/holiday read only data/raw, so
    # their order is free among themselves; demand_factors runs last because
    # it reads corridor_daily/weather_daily/holiday_daily back out of
    # data/processed. Two steps read data/processed back and so are pinned:
    # wait_population needs corridor_route_hourly and corridor_route_schedule,
    # and grade_thresholds needs wait_population's corridor_wait (its
    # percentiles are taken over that whole W distribution).
    steps: list[tuple[str, Callable[[], None]]] = [
        (
            "corridor_route_hourly, corridor_stops",
            lambda: run_oa12913(RAW_DIR, PROCESSED_DIR, stop_ids=stop_ids),
        ),
        (
            "corridor_daily",
            lambda: run_oa12912(BOARDING_MONTH_DIR, PROCESSED_DIR, stop_ids=stop_ids),
        ),
        (
            "corridor_route_schedule",
            lambda: run_route_schedule(RAW_DIR, PROCESSED_DIR, stop_ids=stop_ids),
        ),
        (
            "corridor_wait",
            lambda: run_wait_population(
                PROCESSED_DIR / "corridor_route_hourly.parquet",
                PROCESSED_DIR / "corridor_route_schedule.parquet",
                PROCESSED_DIR / "corridor_wait.parquet",
            ),
        ),
        ("weather_daily", lambda: run_weather(weather_csv, PROCESSED_DIR)),
        ("holiday_daily, holiday_daily_all", lambda: run_holiday(holiday_csv, PROCESSED_DIR)),
        (
            "grade_thresholds",
            lambda: run_grade_thresholds(
                PROCESSED_DIR / "corridor_wait.parquet",
                PROCESSED_DIR / "grade_thresholds.parquet",
            ),
        ),
        (
            "corridor_features_daily, weekday_weather_factor",
            lambda: run_demand_factors(PROCESSED_DIR),
        ),
    ]

    started = time.perf_counter()
    for index, (label, step) in enumerate(steps, start=1):
        step_started = time.perf_counter()
        print(f"[{index}/{len(steps)}] {label} ...", flush=True)
        step()
        print(f"      완료 ({time.perf_counter() - step_started:.1f}초)")

    print(f"\n전체 완료 ({time.perf_counter() - started:.1f}초) -> {PROCESSED_DIR}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
