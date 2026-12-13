<div align="center">

# Stopcast

**버스 정류장 대기 인원·혼잡도를 공개 데이터로 역추정하는 파이썬 라이브러리.**

![Python](https://img.shields.io/badge/Python-3.11-3776AB)
![License](https://img.shields.io/badge/License-Apache--2.0-blue)

</div>

공개 데이터에는 정류장에 남은 인원이 없다. 있는 것은 실제로 탄 사람(승차)과 배차간격뿐이다.
Stopcast는 이 두 값에 Little's Law를 적용해 대기 인원을 추정한다. 추정치는 끝까지 추정으로 표기한다.

원본은 2026 오픈소스 개발자대회(제20회) 출품작 [Multi-Bus/station-cast](https://github.com/Multi-Bus/station-cast)이며,
이 레포는 그 추정 코어만 남겨 다른 사람이 가져다 쓰기 쉽게 발전시키는 개인 포크다.
앱 서버·지도 UI·실시간 도착 연동은 제거했다. 카카오 API 키 같은 것도 필요 없다.

## 설치

```bash
pip install stopcast          # 코어 추정기만 (numpy, pandas)
pip install "stopcast[data]"  # 공공데이터 수집·전처리 파이프라인 포함
```

## 사용법

```python
from stopcast import estimate_wait, grade_wait

# route_hourly: 정류장·노선·시간대별 승차 인원
# route_schedule: 정류장·노선별 배차간격
wait = estimate_wait(route_hourly, route_schedule)   # 정류장·시간대별 대기 인원 W(s,t)
grade = grade_wait(wait.iloc[0]["W"], thresholds=(2.0, 5.0))  # 여유/보통/혼잡
```

추정식:

```
W(s,t) = Σ_r  B_r(s,t) × (headway_r / 2) × (1 + cv_r²) / 60
```

- `B_r(s,t)`는 노선 `r`의 정류장 `s`, 시간 `t` 승차 인원이다.
- `headway_r`은 배차간격, `cv_r`은 배차 변동 계수다.
- 요일·날씨·기온 보정계수를 곱해 그날 조건에 맞춘 값도 낼 수 있다(`features/demand_factors.py`).

데이터 준비 없이 바로 쓰려면 미리 계산한 데이터셋을 받으면 된다. 매월 GitHub Actions가
공공데이터를 받아 산출물을 릴리스로 배포하고, 로더가 캐시해준다.

```python
from stopcast import load_dataset

tables = load_dataset()            # 최신 데이터 릴리스
wait = tables["corridor_wait"]     # 정류장·시간대별 대기 인원 W
```

데이터를 직접 모으기 어렵다면 `stopcast[data]`의 ingest 모듈이 서울 열린데이터광장
OA-12913(승하차), 노선 배차 정보, 날씨 데이터를 내려받아 위 입력 형태로 만들어준다.
준비 절차는 [`data/README.md`](data/README.md) 참고.

## 검증

서울 종로·명동·을지로 회랑 21개 정류장 기준이다.

- 물리 제약(비음수, 용량) 위반율 0.0%
- 보정계수가 일별 승차를 재현하는 MAPE 12.1% (무보정 25.3%)

근거는 [ARCHITECTURE.md](ARCHITECTURE.md)와 `src/stopcast/validate/`에 있다.

## 구조

```
stopcast/
├─ src/stopcast/
│  ├─ estimator/   대기 인원 추정, 혼잡도 등급
│  ├─ features/    요일·날씨·기온 보정계수
│  ├─ ingest/      공공데이터 수집·전처리 (승하차, 배차, 날씨, 공휴일)
│  └─ validate/    물리 제약, 승차 재현 검증
├─ scripts/        데이터 빌드 스크립트
├─ data/           데이터 준비 안내 (원본·산출물은 레포에 없음)
└─ tests/
```

## 개발

```bash
git clone https://github.com/subniin/stopcast.git
cd stopcast
pip install -c constraints.txt -e ".[data,dev]"
pytest
```

## 라이선스

Apache-2.0. [LICENSE](LICENSE)와 [NOTICE](NOTICE) 참고.
