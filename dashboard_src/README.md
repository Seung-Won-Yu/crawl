# dashboard_src — 대시보드 화면

React + TypeScript + Tailwind + shadcn/ui. 빌드 결과(`dist/`)를 루트의 `dashboard_api.py`가 제공한다.

| 명령 | 용도 |
|---|---|
| `npm run demo` | 저장소에 든 지어낸 표본으로 보기 (서버·DB 필요 없음) |
| `npm run dev` | 고치면서 보기. `/api`는 `http://127.0.0.1:8000`으로 넘긴다 (`PYXIS_API_URL`로 변경) |
| `npm run build` | 타입검사 후 `dist/` 만들기 |
| `npm run lint` | 코드 검사 |
| `npm run build:static` | 서버 없이 열 화면을 `dist-static/`에 만들기 |

`build:static`은 먼저 루트에서 `python -m dashboard.static_export`로 자료를 뽑아야 한다. 기업 5만 개까지만 되고,
실제 연락처가 들어가므로 공개된 곳에 올리지 않는다. 하위 경로에 둘 때는 `VITE_BASE_PATH`를 준다.

## 구조

```
src/lib/
  data-source.ts   자료를 어디서 읽을지 (api / static / demo)
  companies.ts     기업·집계 형식과 불러오기, 필터 이름표
  pipeline.ts      수집 상태 형식과 실행·중지
  format.ts        숫자·금액·날짜 표시
src/components/
  Overview · CompanyDetail · financial                  현황, 상세, 재무 그래프
  CompanyList · CompanyFilters · CompanyTable           목록, 조회 필터, 표
  PipelinePage · PipelineProgress                       수집 실행, 진행률과 실패 이유
  SettingsPage · RunCard                                연결 설정, 수집과 설정이 함께 쓰는 카드
  charts · IconChip · AppHeader · home/ · ui/           공용 그래프와 아이콘, 머리글, 첫 화면, shadcn 부품
src/styles/        theme(색) · base · components · animations. index.css는 순서만 정한다
demo-data/         표본 자료. 손으로 고치지 말고 루트에서 python -m tests.demo_data로 다시 만든다
```

지역·업종·규모 분류와 집계는 서버(`dashboard/classify.py`, `queries.py`)가 한다. 화면은 받은 값을 그대로 쓴다.

## 색

- 남색 `#0F172A`, 흰색, 강조 파랑 `#3B82F6`. 그래프 색은 `styles/theme.css`의 `--viz-*`에 밝은 화면·어두운 화면용으로 따로 정해 둔다.
- 전년 대비 증감은 국내 금융 관례대로 상승 빨강(`--delta-up`), 하락 파랑(`--delta-down`)이다.
