<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg?v=2">
  <img src="assets/banner-light.svg?v=2" width="100%" alt="Dots forming a bus at a stop with waiting people">
</picture>

**버스 정류장 대기 인원·혼잡도를 공개 데이터로 역추정하는 파이썬 라이브러리**

<p>
  <img src="https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/License-Apache--2.0-blue?style=for-the-badge" alt="Apache-2.0">
  <img src="https://img.shields.io/badge/Data-Seoul_Open_Data-2f81f7?style=for-the-badge" alt="Seoul Open Data">
  <img src="https://img.shields.io/badge/Method-Little's_Law-6C3483?style=for-the-badge" alt="Little's Law">
</p>

</div>

## 1. 핵심 아이디어

공개 데이터에는 정류장에 남은 인원이 없다. 있는 것은 실제로 탄 사람(승차)과 배차간격뿐이다.
Stopcast는 이 두 값에 Little's Law를 적용해 대기 인원을 추정한다. 추정치는 끝까지 추정으로 표기한다.

```
W(s,t) = Σ_r  B_r(s,t) × (headway_r / 2) × (1 + cv_r²) / 60
```

- `B_r(s,t)` — 노선 `r`의 정류장 `s`, 시간 `t` 승차 인원 (OA-12913)
- `headway_r` — 배차간격, `cv_r` — 최소·최대 배차에서 구한 배차 변동 계수
- 실시간 도착정보는 쓰지 않는다. 지금 이 순간이 아니라 그 시간대의 평균 대기 인원을 준다
- 요일·날씨·기온 보정계수를 곱하면 그날 조건에 맞춘 값도 낼 수 있다

원본은 2026 오픈소스 개발자대회(제20회) 출품작 [Multi-Bus/station-cast](https://github.com/Multi-Bus/station-cast)이며,
이 레포는 그 추정 코어만 남겨 다른 사람이 가져다 쓰기 쉽게 발전시키는 개인 포크다.
앱 서버·지도 UI·실시간 도착 연동은 제거했다. 카카오 API 키 같은 것도 필요 없다.

## 2. 데이터셋: 준비 없이 바로 쓰기

매월 GitHub Actions가 공공데이터를 받아 서울 전체 산출물을 릴리스로 배포한다.
로더가 받아서 캐시하므로 데이터 준비 없이 바로 추정값을 쓸 수 있다.

```bash
pip install stopcast
```

```python
from stopcast import load_dataset

tables = load_dataset()            # 최신 데이터 릴리스 (data-YYYY-MM)
wait = tables["corridor_wait"]     # 정류장·시간대별 대기 인원 W
stops = tables["corridor_stops"]   # 정류장 이름·좌표
```

| 테이블 | 내용 |
|---|---|
| `corridor_wait` | 정류장·시간대별 대기 인원 W (서울 전체) |
| `corridor_stops` | 정류장 이름·ARS번호·좌표 |
| `corridor_route_hourly` | 정류장·노선·시간대별 승차 |
| `corridor_route_schedule` | 정류장·노선별 배차간격 |
| `weekday_weather_factor` | 요일·날씨·기온 보정계수 |
| `grade_thresholds` | 혼잡도 등급 경계값 |

## 3. 추정기 직접 쓰기

자기 데이터로 계산하려면 코어 API를 쓰면 된다.

```python
from stopcast import estimate_wait, grade_wait

wait = estimate_wait(route_hourly, route_schedule)   # 정류장·시간대별 W(s,t)
grade = grade_wait(wait.iloc[0]["W"], thresholds=(2.0, 5.0))  # 여유/보통/혼잡
```

데이터를 직접 모으려면 `pip install "stopcast[data]"` 후
`python scripts/download_raw.py` → `python scripts/build_processed.py` 순서로 돌리면 된다.
원본 확보 절차와 출처는 [`data/README.md`](data/README.md) 참고.

```mermaid
flowchart LR
    A[서울 열린데이터광장<br/>승하차·배차·정류소] --> D[download_raw.py]
    B[한국천문연구원<br/>특일 정보] --> D
    C[기상청 ASOS<br/>일자료] --> D
    D --> E[build_processed.py]
    E --> F[GitHub Release<br/>data-YYYY-MM]
    F --> G[load_dataset]
```

## 4. 검증

서울 종로·명동·을지로 회랑 21개 정류장 기준이다.

| 지표 | 값 |
|---|---|
| 물리 제약(비음수, 용량) 위반율 | 0.0% |
| 보정계수의 일별 승차 재현 MAPE | 12.1% (무보정 25.3%) |

근거는 [ARCHITECTURE.md](ARCHITECTURE.md)와 `src/stopcast/validate/`에 있다.
한계도 분명하다. 카드 승차만 집계되고, 배차간격은 등록값이라 실제 운행 간격과 다를 수 있으며,
추정치는 시간대 평균이지 실시간 대기 인원이 아니다.

## 5. 구조

```
stopcast/
├─ src/stopcast/
│  ├─ estimator/   대기 인원 추정, 혼잡도 등급
│  ├─ features/    요일·날씨·기온 보정계수
│  ├─ ingest/      공공데이터 수집·전처리 (승하차, 배차, 날씨, 공휴일)
│  ├─ validate/    물리 제약, 승차 재현 검증
│  └─ dataset.py   미리 계산한 데이터셋 로더
├─ scripts/        원본 다운로드, 데이터 빌드
├─ assets/         배너 생성 스크립트와 SVG
└─ data/           데이터 준비 안내 (원본·산출물은 레포에 없음)
```

## 6. 출처와 라이선스

데이터는 서울특별시·기상청·한국천문연구원의 공공데이터(공공누리 제1유형, 출처표시)를 사용한다.
코드는 Apache-2.0이다. 원본 프로젝트는 Multi-Bus 팀의 station-cast다.
