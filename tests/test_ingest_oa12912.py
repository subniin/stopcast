"""Tests for the OA-12912 daily corridor builder."""

import pandas as pd

from stopcast.ingest.oa12912 import build_corridor_daily


def _daily_df(usage_date: int) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "사용일자": [usage_date, usage_date, usage_date, usage_date],
            "노선번호": ["150", "201", "N15", "999"],
            "표준버스정류장ID": [100000389, 100000389, 100000389, 999999999],
            "역명": [
                "종로2가(00063)",
                "종로2가(00090)",
                "종로2가(00099)",
                "다른정류장(00001)",
            ],
            "승차총승객수": [100, 50, 20, 30],
            "하차총승객수": [80, 40, 15, 20],
        }
    )


def test_build_corridor_daily_sums_across_routes_including_night_buses() -> None:
    combined = pd.concat([_daily_df(20260601), _daily_df(20260701)], ignore_index=True)

    result = build_corridor_daily(combined, stop_ids=(100000389,))

    assert list(result["표준버스정류장ID"].unique()) == [100000389]
    assert set(result["정류장명"]) == {"종로2가"}
    assert len(result) == 2  # one row per (stop, date)

    june_row = result[result["사용일자"] == 20260601].iloc[0]
    assert june_row["승차"] == 170  # 100 + 50 + 20, N15 now included
    assert june_row["하차"] == 135  # 80 + 40 + 15

    july_row = result[result["사용일자"] == 20260701].iloc[0]
    assert july_row["승차"] == 170
    assert july_row["하차"] == 135


def test_build_corridor_daily_keeps_one_series_when_stop_name_changes() -> None:
    old_name_day = pd.DataFrame(
        {
            "사용일자": [20250701],
            "노선번호": ["150"],
            "표준버스정류장ID": [101000042],
            "역명": ["해운센터.롯데영플라자(00001)"],
            "승차총승객수": [100],
            "하차총승객수": [80],
        }
    )
    new_name_day = pd.DataFrame(
        {
            "사용일자": [20260601],
            "노선번호": ["150"],
            "표준버스정류장ID": [101000042],
            "역명": ["소공동.롯데영플라자(00001)"],
            "승차총승객수": [200],
            "하차총승객수": [150],
        }
    )
    combined = pd.concat([old_name_day, new_name_day], ignore_index=True)

    result = build_corridor_daily(combined, stop_ids=(101000042,))

    assert len(result) == 2  # two dates, one stop
    # the rename must not fragment the stop's identity: every row carries
    # a single representative (most recent) name
    assert set(result["정류장명"]) == {"소공동.롯데영플라자"}


def test_build_corridor_daily_ignores_tilde_placeholder_stop_id() -> None:
    # A single '~' row (virtual/depot-stop placeholder) makes pandas infer
    # 표준버스정류장ID as string dtype for the whole file (seen in the real
    # 202312/202401 monthly CSVs); this must not break the int-based filter.
    df = pd.DataFrame(
        {
            "사용일자": [20260601, 20260601],
            "노선번호": ["150", "150"],
            "표준버스정류장ID": ["100000389", "~"],
            "역명": ["종로2가(00063)", "가상정류장(00001)"],
            "승차총승객수": [100, 999],
            "하차총승객수": [80, 999],
        }
    )

    result = build_corridor_daily(df, stop_ids=(100000389,))

    assert len(result) == 1
    assert result.iloc[0]["표준버스정류장ID"] == 100000389
    assert result.iloc[0]["승차"] == 100
    assert result["표준버스정류장ID"].dtype == "int64"
