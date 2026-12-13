"""Tests for /stops, /congestion, /timeline, /corridor (S2, issue #13).

Uses a small in-memory CorridorData fixture via dependency_overrides instead
of real parquet files, since data/processed/ is not committed (see
api/data.py's docstring).
"""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from stopcast.api.data import CorridorData, get_corridor_data
from stopcast.api.main import app

STOP_A = 100000385
STOP_B = 100000386


@pytest.fixture(autouse=True)
def _no_forecast_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KMA_FORECAST_API_KEY", raising=False)


@pytest.fixture
def corridor_data() -> CorridorData:
    stops = pd.DataFrame(
        {
            "표준버스정류장ID": [STOP_A, STOP_B],
            "정류장명": ["명동성당", "종로1가"],
            "ARS번호": ["01010", "01011"],
            "X좌표": [126.987, 126.981],
            "Y좌표": [37.563, 37.570],
            "정류소 타입": ["중앙차로", "중앙차로"],
        }
    )
    wait = pd.DataFrame(
        {
            "표준버스정류장ID": [STOP_A, STOP_A, STOP_B],
            "정류장명": ["명동성당", "명동성당", "종로1가"],
            "시간대": [8, 9, 8],
            "W": [12.5, 30.0, 4.0],
        }
    )
    # Seoul-wide cutoffs, not per stop: the fixture's W values (4.0 / 12.5 /
    # 30.0) land one in each band -- 여유 / 보통 / 혼잡.
    grade_thresholds = pd.DataFrame({"p70": [10.0], "p90": [20.0]})
    weather = pd.DataFrame(
        {
            # 20260101 목요일이지만 신정(공휴일), 20260102 금(평일)
            "사용일자": [20260101, 20260102],
            "평균기온": [-2.5, -1.0],
            # 최고기온으로 기온구분(저온/보통/고온)을 가른다 -- 둘 다 13.9 이하라
            # 저온. /stops/{id}/context가 이 컬럼에서 라벨을 직접 유도한다.
            "최고기온": [1.0, 2.5],
            "강수량": [0.0, 3.2],
            "습도": [55.0, 70.0],
            "신적설": [0.0, 1.5],
            # 20260102는 기상청 ASOS 평균풍속 결측(NaN) 재현용 (issue #137).
            "평균풍속": [2.1, float("nan")],
        }
    )
    holiday = pd.DataFrame({"사용일자": [20260101], "공휴일명": ["신정"]})
    # 20260101은 주말+공휴일·맑음·저온, 20260102는 평일·강수·저온으로 분류된다.
    # 실데이터의 weekday_weather_factor는 모든 정류장이 12그룹을 전부 채우고
    # 있으므로(21개 정류장 x 11개 비기준선 그룹, NaN 0건) 픽스처도 그렇게 둔다.
    # 보정계수_승차_*는 기준선(평일·맑음·보통) 대비 비율로 /context의 설명
    # 문구용, 보정계수_승차_정규화_*는 정류장 이력 전체 평균이 1이 되게 다시
    # 스케일한 값으로 /congestion이 W에 곱하는 쪽이다.
    weekday_weather_factor = pd.DataFrame(
        {
            "표준버스정류장ID": [STOP_A, STOP_B],
            "보정계수_승차_주말+공휴일_맑음_저온": [0.85, 0.70],
            "보정계수_승차_평일_강수_저온": [1.10, 1.2],
            "보정계수_승차_정규화_주말+공휴일_맑음_저온": [0.8, 0.5],
            "보정계수_승차_정규화_평일_강수_저온": [1.2, 1.5],
        }
    )
    return CorridorData(
        stops=stops,
        wait=wait,
        grade_thresholds=grade_thresholds,
        weather=weather,
        holiday=holiday,
        weekday_weather_factor=weekday_weather_factor,
    )


@pytest.fixture
def client(corridor_data: CorridorData) -> TestClient:
    app.dependency_overrides[get_corridor_data] = lambda: corridor_data
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_health_check(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_list_stops(client: TestClient) -> None:
    response = client.get("/api/stops")

    assert response.status_code == 200
    body = response.json()
    assert len(body["stops"]) == 2
    assert body["stops"][0] == {
        "stop_id": STOP_A,
        "name": "명동성당",
        "ars_number": "01010",
        "lat": 37.563,
        "lon": 126.987,
        "stop_type": "중앙차로",
    }


def test_congestion_returns_estimate_and_grade_for_given_hour(client: TestClient) -> None:
    # No date given -> today, which the weather fixture doesn't cover and the
    # forecast can't fill in (no API key), so W stays uncorrected.
    response = client.get(f"/api/stops/{STOP_A}/congestion", params={"hour": 9})

    assert response.status_code == 200
    assert response.json() == {
        "stop_id": STOP_A,
        "name": "명동성당",
        "hour": 9,
        "estimated_wait": 30.0,
        "grade": "혼잡",
        "grade_basis": "seoul_percentile",
        "weather_applied": False,
    }


def test_congestion_scales_estimate_by_the_dates_correction_factor(client: TestClient) -> None:
    # 20260101 is 신정 -> 주말+공휴일, 강수량 0 -> 맑음, 최고기온 1.0 -> 저온.
    # STOP_A's normalized factor for that group is 0.8, so W drops 30.0 -> 24.0.
    response = client.get(
        f"/api/stops/{STOP_A}/congestion", params={"hour": 9, "date": 20260101}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["estimated_wait"] == 24.0
    assert body["weather_applied"] is True
    assert body["grade"] == "혼잡"


def test_congestion_grades_the_corrected_estimate_not_the_raw_one(client: TestClient) -> None:
    # 20260102 is a 평일 with 강수 and 저온; STOP_B's normalized factor is 1.5,
    # lifting W from 4.0 to 6.0. Both land in 여유 (p70=10.0), so the point
    # here is that the graded number is the corrected one.
    response = client.get(
        f"/api/stops/{STOP_B}/congestion", params={"hour": 8, "date": 20260102}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["estimated_wait"] == 6.0
    assert body["weather_applied"] is True


def test_congestion_falls_back_when_the_stops_factor_is_undefined(
    client: TestClient, corridor_data: CorridorData
) -> None:
    # A stop with no baseline-day boarding carries NaN factors. Multiplying W
    # by one used to return estimated_wait=null graded 혼잡 with
    # weather_applied=true -- it must fall back to the uncorrected estimate.
    factors = corridor_data.weekday_weather_factor
    factors.loc[
        factors["표준버스정류장ID"] == STOP_A, "보정계수_승차_정규화_주말+공휴일_맑음_저온"
    ] = float("nan")

    response = client.get(
        f"/api/stops/{STOP_A}/congestion", params={"hour": 9, "date": 20260101}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["estimated_wait"] == 30.0
    assert body["weather_applied"] is False


def test_context_returns_404_not_500_when_the_stops_factor_is_undefined(
    client: TestClient, corridor_data: CorridorData
) -> None:
    factors = corridor_data.weekday_weather_factor
    factors.loc[
        factors["표준버스정류장ID"] == STOP_A, "보정계수_승차_주말+공휴일_맑음_저온"
    ] = float("nan")

    response = client.get(f"/api/stops/{STOP_A}/context", params={"date": 20260101})

    assert response.status_code == 404


def test_congestion_still_answers_when_the_stop_has_no_factor_for_the_group(
    client: TestClient,
) -> None:
    # The fixture covers 주말+공휴일_맑음_저온 and 평일_강수_저온 only. A date in
    # neither group has no correction to apply -- the estimate must still come
    # back, flagged, rather than 404ing over a missing factor.
    weather_only_date = 20260103  # Saturday, absent from the weather fixture
    response = client.get(
        f"/api/stops/{STOP_A}/congestion", params={"hour": 9, "date": weather_only_date}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["estimated_wait"] == 30.0
    assert body["weather_applied"] is False


def test_congestion_returns_raw_estimate_without_clamping(client: TestClient) -> None:
    # wait_population's W is always >= 0 by construction (sum of
    # non-negative boarding times non-negative wait), so the API no longer
    # needs to clamp it -- it's a plain pass-through.
    response = client.get(f"/api/stops/{STOP_B}/congestion", params={"hour": 8})

    assert response.status_code == 200
    body = response.json()
    assert body["estimated_wait"] == 4.0
    assert body["grade"] == "여유"


def test_congestion_defaults_to_current_hour_when_omitted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("stopcast.api.deps.current_hour", lambda: 9)
    response = client.get(f"/api/stops/{STOP_A}/congestion")

    assert response.status_code == 200
    body = response.json()
    assert body["hour"] == 9
    assert body["estimated_wait"] == 30.0


def test_congestion_unknown_stop_returns_404(client: TestClient) -> None:
    response = client.get("/api/stops/999999999/congestion", params={"hour": 9})

    assert response.status_code == 404


def test_congestion_unknown_hour_returns_404(client: TestClient) -> None:
    response = client.get(f"/api/stops/{STOP_A}/congestion", params={"hour": 3})

    assert response.status_code == 404


def test_congestion_rejects_hour_out_of_range(client: TestClient) -> None:
    response = client.get(f"/api/stops/{STOP_A}/congestion", params={"hour": 24})

    assert response.status_code == 422


def test_timeline_returns_full_curve_sorted_by_hour_with_grade(client: TestClient) -> None:
    response = client.get(f"/api/stops/{STOP_A}/timeline")

    assert response.status_code == 200
    body = response.json()
    assert body["stop_id"] == STOP_A
    assert body["timeline"] == [
        {"hour": 8, "estimated_wait": 12.5, "grade": "보통"},
        {"hour": 9, "estimated_wait": 30.0, "grade": "혼잡"},
    ]


def test_timeline_returns_raw_estimate_without_clamping(client: TestClient) -> None:
    response = client.get(f"/api/stops/{STOP_B}/timeline")

    assert response.status_code == 200
    body = response.json()
    assert body["timeline"] == [{"hour": 8, "estimated_wait": 4.0, "grade": "여유"}]


def test_timeline_unknown_stop_returns_404(client: TestClient) -> None:
    response = client.get("/api/stops/999999999/timeline")

    assert response.status_code == 404


def test_corridor_returns_every_stop_at_given_hour(client: TestClient) -> None:
    response = client.get("/api/corridor", params={"hour": 8})

    assert response.status_code == 200
    body = response.json()
    assert body["hour"] == 8
    assert body["stops"] == [
        {"stop_id": STOP_A, "name": "명동성당", "estimated_wait": 12.5, "grade": "보통"},
        {"stop_id": STOP_B, "name": "종로1가", "estimated_wait": 4.0, "grade": "여유"},
    ]


def test_corridor_defaults_to_current_hour_when_omitted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("stopcast.api.deps.current_hour", lambda: 8)
    response = client.get("/api/corridor")

    assert response.status_code == 200
    body = response.json()
    assert body["hour"] == 8
    assert body["stops"] == [
        {"stop_id": STOP_A, "name": "명동성당", "estimated_wait": 12.5, "grade": "보통"},
        {"stop_id": STOP_B, "name": "종로1가", "estimated_wait": 4.0, "grade": "여유"},
    ]


def test_corridor_empty_at_hour_with_no_data(client: TestClient) -> None:
    response = client.get("/api/corridor", params={"hour": 15})

    assert response.status_code == 200
    assert response.json() == {"hour": 15, "stops": []}


def test_context_returns_weather_and_holiday_note(client: TestClient) -> None:
    # 20260101 is a Thursday but flagged as 신정 in the holiday fixture, so
    # holiday takes priority over weekday in day_type, and STOP_A's
    # 보정계수_승차=0.85 becomes "15% lower than usual".
    response = client.get(f"/api/stops/{STOP_A}/context", params={"date": 20260101})

    assert response.status_code == 200
    assert response.json() == {
        "stop_id": STOP_A,
        "name": "명동성당",
        "date": 20260101,
        "day_type": "공휴일",
        "temperature": -2.5,
        "precipitation": 0.0,
        "humidity": 55.0,
        "snowfall": 0.0,
        "wind_speed": 2.1,
        "precipitation_type": "맑음",
        "is_forecast": False,
        "congestion_note": "공휴일이라 평소보다 혼잡도가 약 15% 낮을 것으로 예상됩니다.",
    }


def test_context_weekday_returns_baseline_note(client: TestClient) -> None:
    # 20260102 is a plain Friday (not weekend, not holiday) -- day_type is
    # 평일, so the note is a flat baseline regardless of STOP_B's factor.
    response = client.get(f"/api/stops/{STOP_B}/context", params={"date": 20260102})

    assert response.status_code == 200
    body = response.json()
    assert body["day_type"] == "평일"
    assert body["congestion_note"] == "평일이라 평소와 비슷한 혼잡도가 예상됩니다."


def test_context_defaults_to_current_date_when_omitted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("stopcast.api.deps.current_date", lambda: 20260102)
    response = client.get(f"/api/stops/{STOP_B}/context")

    assert response.status_code == 200
    body = response.json()
    assert body["date"] == 20260102
    assert body["day_type"] == "평일"


def test_context_unknown_stop_returns_404(client: TestClient) -> None:
    response = client.get("/api/stops/999999999/context", params={"date": 20260101})

    assert response.status_code == 404


def test_context_unknown_date_returns_404(client: TestClient) -> None:
    response = client.get(f"/api/stops/{STOP_A}/context", params={"date": 20260201})

    assert response.status_code == 404


def test_context_resolves_date_absent_from_the_stops_boarding_history(
    client: TestClient,
) -> None:
    # STOP_B has no boarding record on 20260101, so the old lookup through
    # corridor_features_daily found no (stop, date) row and returned 404.
    # Labels come from the date now, so this resolves: 신정 -> 주말+공휴일,
    # 강수량 0 -> 맑음, 최고기온 1.0 -> 저온, and STOP_B's factor for that
    # group (0.70) is applied -- "30% lower than usual".
    #
    # Deliberate contract change. The one such combination in real data
    # (stop 101000042 on 2026-01-14) falls in the Seoul city-bus strike
    # (data/README.md §10): the buses did not run, so there is no boarding
    # row. The correction factor is a per-stop x group average, not a
    # per-date value, so it is still a well-defined answer on a day that
    # stop happened to record nothing.
    response = client.get(f"/api/stops/{STOP_B}/context", params={"date": 20260101})

    assert response.status_code == 200
    body = response.json()
    assert body["day_type"] == "공휴일"
    assert body["congestion_note"] == "공휴일이라 평소보다 혼잡도가 약 30% 낮을 것으로 예상됩니다."


@pytest.mark.parametrize("bad_date", [0, -5, 1, 20261332, 20260230])
def test_context_rejects_invalid_date(client: TestClient, bad_date: int) -> None:
    # 0/-5/1 aren't parseable as YYYYMMDD at all; 20261332 has month 13;
    # 20260230 is Feb 30, which doesn't exist. All used to reach
    # classify_day_type()'s pd.to_datetime() and crash as an unhandled 500.
    response = client.get(f"/api/stops/{STOP_A}/context", params={"date": bad_date})

    assert response.status_code == 422


def test_context_wind_speed_null_when_asos_reading_missing(client: TestClient) -> None:
    # STOP_B/20260102's 평균풍속 fixture value is NaN (ASOS instrument gap) --
    # the response should expose null rather than crash or fabricate a value
    # (issue #137).
    response = client.get(f"/api/stops/{STOP_B}/context", params={"date": 20260102})

    assert response.status_code == 200
    assert response.json()["wind_speed"] is None


def test_context_falls_back_to_forecast_for_date_outside_weather_range(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 20260815 is a Saturday not in the holiday fixture -> day_type=주말,
    # weekday_group=주말+공휴일. Forecast is 맑음(is_precipitating=False)/저온
    # (high_temp=8.0 <= 13.9), matching STOP_A's fixture column
    # 보정계수_승차_주말+공휴일_맑음_저온=0.85.
    from stopcast.ingest.weather_forecast import DailyForecast

    monkeypatch.setattr("stopcast.api.routers.congestion.fetch_forecast_items", lambda: [])
    monkeypatch.setattr(
        "stopcast.api.routers.congestion.build_daily_forecast",
        lambda items, target_date: DailyForecast(
            date=target_date,
            temperature=10.0,
            high_temp=8.0,
            humidity=50.0,
            wind_speed=3.0,
            precipitation_type="맑음",
            is_precipitating=False,
        ),
    )

    response = client.get(f"/api/stops/{STOP_A}/context", params={"date": 20260815})

    assert response.status_code == 200
    assert response.json() == {
        "stop_id": STOP_A,
        "name": "명동성당",
        "date": 20260815,
        "day_type": "주말",
        "temperature": 10.0,
        "precipitation": 0.0,
        "humidity": 50.0,
        "snowfall": 0.0,
        "wind_speed": 3.0,
        "precipitation_type": "맑음",
        "is_forecast": True,
        "congestion_note": "주말이라 평소보다 혼잡도가 약 15% 낮을 것으로 예상됩니다.",
    }


def test_context_returns_404_when_forecast_also_unavailable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stopcast.ingest.weather_forecast import ForecastUnavailable

    def _raise() -> list[dict]:
        raise ForecastUnavailable("KMA_FORECAST_API_KEY is not set")

    monkeypatch.setattr("stopcast.api.routers.congestion.fetch_forecast_items", _raise)

    response = client.get(f"/api/stops/{STOP_A}/context", params={"date": 20260815})

    assert response.status_code == 404


def test_arrivals_returns_routes_for_stop(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "stopcast.api.routers.arrivals.fetch_arrivals",
        lambda ars_id: [
            {
                "busRouteAbrv": "101",
                "busRouteId": "100100006",
                "adirection": "서소문",
                "arrmsg1": "3분후[1번째 전]",
                "arrmsg2": "11분후[5번째 전]",
                "congestion1": "3",
                "congestion2": "3",
            }
        ],
    )

    response = client.get(f"/api/stops/{STOP_A}/arrivals")

    assert response.status_code == 200
    assert response.json() == {
        "stop_id": STOP_A,
        "name": "명동성당",
        "available": True,
        "message": None,
        "arrivals": [
            {
                "route_name": "101",
                "route_id": "100100006",
                "direction": "서소문",
                "arrival_message_1": "3분후[1번째 전]",
                "arrival_message_2": "11분후[5번째 전]",
                "congestion_1": "3",
                "congestion_2": "3",
            }
        ],
    }


def test_arrivals_uses_stop_ars_number_not_stop_id(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured = {}

    def _fake_fetch(ars_id: str) -> list[dict]:
        captured["ars_id"] = ars_id
        return []

    monkeypatch.setattr("stopcast.api.routers.arrivals.fetch_arrivals", _fake_fetch)

    client.get(f"/api/stops/{STOP_A}/arrivals")

    assert captured["ars_id"] == "01010"  # STOP_A's ARS번호, not its 표준버스정류장ID


def test_arrivals_available_false_when_topis_unavailable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from stopcast.ingest.realtime_arrival import ArrivalInfoUnavailable

    def _raise(ars_id: str) -> list[dict]:
        raise ArrivalInfoUnavailable("timed out")

    monkeypatch.setattr("stopcast.api.routers.arrivals.fetch_arrivals", _raise)

    response = client.get(f"/api/stops/{STOP_A}/arrivals")

    # A TOPIS outage must not surface as a 500 -- issue #48's graceful
    # degradation requirement.
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is False
    assert body["arrivals"] == []
    assert body["message"] == "일시적으로 도착정보를 가져올 수 없습니다."


def test_arrivals_unknown_stop_returns_404(client: TestClient) -> None:
    response = client.get("/api/stops/999999999/arrivals")

    assert response.status_code == 404
