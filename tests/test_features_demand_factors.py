"""Tests for the weekday/holiday/weather calendar feature builder."""

from collections.abc import Callable

import pandas as pd
import pytest

from stopcast.features.demand_factors import (
    BoardingFactorUnavailable,
    _temp_type,
    boarding_factor_for_labels,
    build_features_daily,
    build_weekday_weather_factor,
    classify_temperature,
    factor_column_name,
    normalized_boarding_factor_for_labels,
)


def _corridor_daily() -> pd.DataFrame:
    # 20260601 = Monday (평일), 20260606 = Saturday (주말),
    # 20260101 = Thursday but a holiday (1월1일) -> 주말+공휴일
    return pd.DataFrame(
        {
            "표준버스정류장ID": [100000389, 100000389, 100000389],
            "정류장명": ["종로2가", "종로2가", "종로2가"],
            "사용일자": [20260601, 20260606, 20260101],
            "승차": [1000, 400, 300],
            "하차": [800, 350, 250],
        }
    )


def _weather_daily() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "사용일자": [20260601, 20260606, 20260101],
            "평균기온": [20.0, 22.0, -2.0],
            "최고기온": [24.0, 26.0, 2.0],
            "강수량": [0.0, 5.0, 0.0],
            "신적설": [0.0, 0.0, 0.0],
        }
    )


def _holiday_daily() -> pd.DataFrame:
    return pd.DataFrame({"사용일자": [20260101], "공휴일명": ["1월1일"]})


def test_build_features_daily_labels_weekday_weekend_and_holiday() -> None:
    result = build_features_daily(_corridor_daily(), _weather_daily(), _holiday_daily())

    labels = dict(zip(result["사용일자"], result["요일구분"], strict=True))
    assert labels[20260601] == "평일"  # Monday, not a holiday
    assert labels[20260606] == "주말+공휴일"  # Saturday
    assert labels[20260101] == "주말+공휴일"  # Thursday, but a holiday

    assert "평균기온" in result.columns
    assert "강수량" in result.columns


def test_temp_type_uses_fixed_boundaries() -> None:
    temps = pd.Series([-8.2, 13.9, 14.0, 25.9, 26.0, 38.0])
    labels = _temp_type(temps)

    assert list(labels) == ["저온", "저온", "보통", "보통", "고온", "고온"]


def test_classify_temperature_matches_temp_type_at_the_same_boundaries() -> None:
    assert classify_temperature(13.9) == "저온"
    assert classify_temperature(14.0) == "보통"
    assert classify_temperature(25.9) == "보통"
    assert classify_temperature(26.0) == "고온"


def _corridor_daily_weather_temp_mix() -> pd.DataFrame:
    # One day per (요일구분 x 날씨구분 x 기온구분) combination -- 12 rows.
    # 평일 dates are weekdays; 주말+공휴일 dates are Sat/Sun. No holiday
    # dates are used so 요일구분 comes purely from day-of-week.
    return pd.DataFrame(
        {
            "표준버스정류장ID": [100000389] * 12,
            "정류장명": ["종로2가"] * 12,
            "사용일자": [
                20260601,  # 평일 맑음 저온 (Mon)
                20260602,  # 평일 강수 저온 (Tue)
                20260606,  # 주말+공휴일 맑음 저온 (Sat)
                20260607,  # 주말+공휴일 강수 저온 (Sun)
                20260603,  # 평일 맑음 보통 (Wed) -- baseline
                20260604,  # 평일 강수 보통 (Thu)
                20260613,  # 주말+공휴일 맑음 보통 (Sat)
                20260614,  # 주말+공휴일 강수 보통 (Sun)
                20260605,  # 평일 맑음 고온 (Fri)
                20260608,  # 평일 강수 고온 (Mon)
                20260620,  # 주말+공휴일 맑음 고온 (Sat)
                20260621,  # 주말+공휴일 강수 고온 (Sun)
            ],
            "승차": [900, 850, 400, 150, 1000, 950, 420, 180, 1100, 1050, 450, 200],
            "하차": [700, 650, 300, 100, 800, 750, 320, 140, 900, 850, 350, 160],
        }
    )


def _weather_daily_weather_temp_mix() -> pd.DataFrame:
    dates = [
        20260601,
        20260602,
        20260606,
        20260607,
        20260603,
        20260604,
        20260613,
        20260614,
        20260605,
        20260608,
        20260620,
        20260621,
    ]
    # 최고기온, straddling the fixed 13.9/25.9 boundaries for each intended group.
    temps = [5.0, 6.0, 7.0, 8.0, 18.0, 17.0, 19.0, 20.0, 30.0, 29.0, 31.0, 32.0]
    precip = [0.0, 5.0, 0.0, 10.0, 0.0, 3.0, 0.0, 6.0, 0.0, 2.0, 0.0, 4.0]
    return pd.DataFrame(
        {
            "사용일자": dates,
            "평균기온": temps,
            "최고기온": temps,
            "강수량": precip,
            "신적설": [0.0] * 12,
        }
    )


def test_build_weekday_weather_factor_computes_twelve_group_ratios() -> None:
    features = build_features_daily(
        _corridor_daily_weather_temp_mix(), _weather_daily_weather_temp_mix(), _holiday_daily()
    )
    factor = build_weekday_weather_factor(features)

    row = factor[factor["표준버스정류장ID"] == 100000389].iloc[0]
    assert row["평균승차_평일_맑음_보통"] == 1000  # baseline
    assert row["평균승차_주말+공휴일_강수_저온"] == 150
    assert row["평균승차_평일_강수_고온"] == 1050

    assert row["보정계수_승차_주말+공휴일_강수_저온"] == 0.15
    assert row["보정계수_승차_평일_강수_고온"] == 1.05

    # 0.15 falls well below the 0.5 outlier threshold
    assert bool(row["극단치주의"]) is True


@pytest.mark.parametrize("value", ["승차", "하차"])
def test_normalized_factors_average_one_over_the_stops_own_history(value: str) -> None:
    features = build_features_daily(
        _corridor_daily_weather_temp_mix(), _weather_daily_weather_temp_mix(), _holiday_daily()
    )
    factor = build_weekday_weather_factor(features)
    row = factor[factor["표준버스정류장ID"] == 100000389].iloc[0]

    groups = [
        (day, weather, temp)
        for day in ("평일", "주말+공휴일")
        for weather in ("맑음", "강수")
        for temp in ["저온", "보통", "고온"]
    ]
    weighted = sum(
        row[factor_column_name("표본수", *group)]
        * row[factor_column_name(f"보정계수_{value}_정규화", *group)]
        for group in groups
    )
    total_days = sum(row[factor_column_name("표본수", *group)] for group in groups)

    # This is the property the whole normalization exists for: applied across
    # the stop's real distribution of days, the correction leaves the overall
    # level of W alone and only redistributes it between conditions.
    assert weighted / total_days == pytest.approx(1.0, abs=0.01)


def test_normalized_factors_keep_the_ratios_between_groups() -> None:
    features = build_features_daily(
        _corridor_daily_weather_temp_mix(), _weather_daily_weather_temp_mix(), _holiday_daily()
    )
    factor = build_weekday_weather_factor(features)
    row = factor[factor["표준버스정류장ID"] == 100000389].iloc[0]

    raw_ratio = (
        row["보정계수_승차_평일_강수_고온"] / row["보정계수_승차_주말+공휴일_강수_저온"]
    )
    normalized_ratio = (
        row["보정계수_승차_정규화_평일_강수_고온"]
        / row["보정계수_승차_정규화_주말+공휴일_강수_저온"]
    )

    assert normalized_ratio == pytest.approx(raw_ratio)


def test_normalized_factor_covers_the_baseline_group_too() -> None:
    # 보정계수_승차 has no baseline column (it is 1.0 by definition), but the
    # normalized table must carry one: rescaling moves the baseline off 1.0.
    features = build_features_daily(
        _corridor_daily_weather_temp_mix(), _weather_daily_weather_temp_mix(), _holiday_daily()
    )
    factor = build_weekday_weather_factor(features)

    assert "보정계수_승차_평일_맑음_보통" not in factor.columns
    assert "보정계수_승차_정규화_평일_맑음_보통" in factor.columns

    result = normalized_boarding_factor_for_labels(factor, 100000389, "평일", "맑음", "보통")
    assert result != 1.0


def test_stop_with_no_baseline_boarding_gets_undefined_factors_not_inf() -> None:
    # 서울 스코프에는 평일·맑음·보통 날 승차가 0인 정류장(가상 정류장 등)이 있다.
    # x/0 used to write inf into 보정계수_*, and normalizing by an inf sum then
    # zeroed or NaN'd the stop's factors -- /congestion multiplied W by that.
    empty_stop = 102000301
    baseline_date = 20260603
    other = _corridor_daily_weather_temp_mix().assign(
        표준버스정류장ID=empty_stop, 정류장명="한강대교(가상)"
    )
    other.loc[other["사용일자"] == baseline_date, ["승차", "하차"]] = 0
    daily = pd.concat([_corridor_daily_weather_temp_mix(), other], ignore_index=True)

    factor = build_weekday_weather_factor(
        build_features_daily(daily, _weather_daily_weather_temp_mix(), _holiday_daily())
    )
    row = factor[factor["표준버스정류장ID"] == empty_stop]
    factor_cols = [c for c in factor.columns if c.startswith("보정계수_")]

    assert row[factor_cols].isna().all(axis=None)
    assert not factor[factor_cols].isin([float("inf"), float("-inf")]).any(axis=None)
    # The stop with real baseline boarding is untouched by its neighbour.
    healthy = factor[factor["표준버스정류장ID"] == 100000389]
    assert healthy[factor_cols].notna().all(axis=None)


@pytest.mark.parametrize("undefined", [float("nan"), float("inf")])
@pytest.mark.parametrize(
    "lookup", [boarding_factor_for_labels, normalized_boarding_factor_for_labels]
)
def test_lookup_rejects_an_undefined_factor(
    undefined: float, lookup: Callable[[pd.DataFrame, int, str, str, str], float]
) -> None:
    # inf is still worth rejecting: a parquet built before the fix carries it.
    table = pd.DataFrame(
        {
            "표준버스정류장ID": [100000389],
            "보정계수_승차_주말+공휴일_강수_저온": [undefined],
            "보정계수_승차_정규화_주말+공휴일_강수_저온": [undefined],
        }
    )
    with pytest.raises(BoardingFactorUnavailable, match="undefined"):
        lookup(table, 100000389, "주말+공휴일", "강수", "저온")


def test_normalized_boarding_factor_raises_for_unknown_stop() -> None:
    with pytest.raises(BoardingFactorUnavailable):
        normalized_boarding_factor_for_labels(
            _weekday_weather_factor(), 999999999, "평일", "강수", "저온"
        )


def _weekday_weather_factor() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "표준버스정류장ID": [100000389],
            "보정계수_승차_평일_강수_저온": [1.2],
        }
    )


def test_boarding_factor_for_labels_raises_for_unknown_stop() -> None:
    with pytest.raises(BoardingFactorUnavailable):
        boarding_factor_for_labels(_weekday_weather_factor(), 999999999, "평일", "강수", "저온")


def test_boarding_factor_for_labels_raises_for_missing_group_column() -> None:
    # Stop exists, but this stop has no 보정계수_승차_주말+공휴일_강수_고온 column --
    # mirrors a 요일x날씨x기온 combination weekday_weather_factor never covered
    # for that stop (issue #137).
    with pytest.raises(BoardingFactorUnavailable):
        boarding_factor_for_labels(
            _weekday_weather_factor(), 100000389, "주말+공휴일", "강수", "고온"
        )
