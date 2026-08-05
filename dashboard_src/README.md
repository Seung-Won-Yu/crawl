# dashboard_src — 대시보드 프런트엔드 소스

`dashboard/index.html`(번들 결과물)의 원본 React + TypeScript + Tailwind + shadcn/ui 프로젝트입니다.

## 실행 절차

```bash
npm install
npm run build
cd ..
.venv\Scripts\python.exe dashboard_api.py
```

FastAPI가 `dist/index.html`과 정적 자산을 제공하며, 프런트엔드는
`/api/dashboard-data`에서 PostgreSQL의 `COMPANIES`, `CONTACTS` 데이터를 불러옵니다.

## GitHub Pages 정적 배포

운영·로컬에서는 기존 API 모드를 유지하고, GitHub Pages 빌드에서만 PostgreSQL
스냅샷 JSON을 읽는다. `대시보드`, `기업 조회`, 기업 상세와 연도별 재무 차트가
제공된다. `데이터 수집` 메뉴는 정적 배포에서도 노출하되 실행 API가 없으므로
읽기 전용으로 동작한다(`PipelinePage readOnly` — 안내 배너 표시, 상태 폴링과
실행·중지 버튼 비활성).

프로젝트 루트에서 DB 스냅샷을 생성한다.

```powershell
& '.\.venv\Scripts\python.exe' export_dashboard_static.py
```

생성 구조:

```text
dashboard_src/public/static-data/
  dashboard-data.json
  financial-manifest.json
  financial-0001.json
  financial-0002.json
  ...
```

- `dashboard-data.json`: 기업 목록, 연락처, 최신 재무정보
- `financial-manifest.json`: 법인등록번호와 재무 묶음 파일의 연결 정보
- `financial-*.json`: 기업 상세를 열 때만 내려받는 연도별 재무정보

로컬 정적 모드 확인:

```powershell
cd dashboard_src
$env:VITE_DATA_MODE='static'
$env:VITE_BASE_PATH='/'
npm run build
npm run preview
```

`.github/workflows/deploy-dashboard-pages.yml`은 `main` 브랜치에 push될 때 정적
스냅샷 존재 여부를 확인하고 GitHub Pages에 배포한다. 저장소의 **Settings > Pages**에서
Source를 **GitHub Actions**로 선택해야 한다. DB 갱신 후에는 스냅샷 생성 명령을 다시
실행하고 변경된 `static-data`를 push한다.

정적 JSON에는 기업 주소와 연락처가 포함된다. 공개 Pages로 배포하기 전에 공개 범위와
개인정보 처리 기준을 확인해야 한다.

## 주의

- Windows 경로 길이 제한 때문에 경로가 긴 폴더에서는 Parcel 빌드가 실패할 수 있습니다.
  실패하면 짧은 경로(예: `C:\Temp\axdash`)에 복사해서 빌드하세요.
- 기존 `dashboard/data.js`는 API 방식에서 사용하지 않습니다.

## 데이터 수집 파이프라인 (상단 메뉴 "데이터 수집")

- 상단 메뉴는 홈(`#home`) / 대시보드(`#dashboard`) / 기업 조회(`#list`) / 데이터 수집(`#collect`) 4개.
- 실행 버튼은 `POST /api/pipeline/run` → `run_pipeline_from_db.py`를 분리 프로세스로 기동.
  체인: `preprocessed` 테이블 내보내기(70.8만 행) → `run_saramin_only_pipeline.py`
  → `load_postgres_payload.py --apply` (companies/contacts 적재 → 대시보드가 이 두 테이블을 조회).
- 상태·로그는 `GET /api/pipeline/status`(4초 폴링), 중지는 `POST /api/pipeline/stop`.
  실행 산출물: `data/pipeline_web_runs/<run_id>/{state.json, pipeline.log, input_companies.csv, crawl/}`.
- 동시 실행은 409로 차단. dry-run 모드는 DB 내보내기와 명령 구성까지만 검증.

## 구조

- `src/lib/companies.ts` — 데이터 타입, 필터/집계 로직, 금액 축약 포맷터, 재무 이력 fetch 캐시
- `src/components/PipelinePage.tsx` — 데이터 수집 실행/모니터링 화면
- `src/components/charts.tsx` — 바 리스트 · 미터 · 스택 바 차트 프리미티브
- `src/components/financial.tsx` — 기업 상세 재무 시각화(KPI 타일 · 매출/이익 추이 · 게이지 · 자산 구성 · 연도별 테이블)
- `src/components/Overview.tsx` — 개요(시각화) 뷰: KPI 타일 + 분포 차트, 클릭 시 목록으로 드릴다운
- `src/components/CompanyList.tsx` — 기업 목록 뷰: 필터 바 + 테이블(매출액 컬럼·정렬) + 페이지네이션
- `src/components/CompanyDetail.tsx` — 기업 상세 슬라이드 패널
- `src/components/home/` — 메인 화면(HomePage · HeroVisual · HeroScene)
- `src/components/AppHeader.tsx` — 전역 헤더(브랜드 · 메뉴 · 통합 검색 · 테마)
- `src/App.tsx` — 셸(헤더, 뷰 라우팅, 다크 모드)

## 재무 이력 API

기업 상세의 추이 차트는 `GET /api/companies/{crno}/financial-history`를 지연 호출한다.
소스는 정제 테이블 `company_financial_summary_yearly`(기업·연도별 1건)이며,
연도별 선택 규칙(110→120→999, bas_dt 최신, id DESC)은 `load_financial_postgres.py`의
yearly 재생성 단계에만 존재한다. `company_financial_summary_latest`는 yearly에서
기업별 최신 연도를 파생한 것이라 목록 매출액 컬럼과 상세 KPI가 항상 일치한다.
서버 캐시는 TTL 300초(`DASHBOARD_HISTORY_CACHE_TTL`). 엔드포인트가 없거나 이력이
비어 있으면 최신 결산 1개년 시각화로 자동 강등된다.

10만+ 기업 대응(서버 사이드 페이지네이션) 계획: `docs/dashboard_scale_plan.md`

## 컬러 시스템 (Navy #0F172A + White #FFFFFF + Electric Blue #3B82F6)

- 구조색: 헤더/상세 헤더 = 플랫 네이비 `#0F172A`, 서피스 = 화이트(배경 slate-50),
  주조 액센트 = electric blue `#3B82F6` (다크 모드 카드가 정확히 `#0F172A`)
- 시리즈 팔레트는 dataviz 검증 스크립트 통과 세트:
  라이트 `#3B82F6 #0D9488 #8B5CF6 #E8702A #D65DB1` (surface #fff),
  다크 `#4D8DFF #1FA38E #8F7FF0 #D96E30 #D45BA8` (surface #0F172A)
- YoY 증감 칩은 한국 금융 관례(상승 빨강 `--delta-up`, 하락 파랑 `--delta-down`)

## 외부 공유 (Cloudflare Tunnel)

```powershell
& 'C:\Program Files (x86)\cloudflared\cloudflared.exe' tunnel --url http://localhost:8000
```

출력되는 `https://<임의이름>.trycloudflare.com` 주소를 공유한다. 터널을 끄면 주소가
사라지고 다시 켜면 새 주소가 발급된다(고정 주소는 Cloudflare 계정 + 도메인 필요).

파이프라인 실행/중지 API는 기본적으로 로컬 접속만 허용한다(프록시 헤더 감지).
`.env`의 `DASHBOARD_ALLOW_REMOTE_PIPELINE=1`을 지우면 외부 실행이 다시 차단된다.
공유 URL에는 인증이 없으므로 링크를 아는 사람은 누구나 조회·실행이 가능하다.

## 메인 화면 (홈)

- 진입 시 기본 화면이자 `#home`. 상단 메뉴는 홈 / 대시보드(`#dashboard`) / 기업 조회(`#list`)
  / 데이터 수집(`#collect`) 4개이며, 로고 클릭도 홈으로 연결된다.
- `src/components/home/HomePage.tsx` — 히어로 + 데이터 현황(네이비 밴드) + 주요 기능 4개
  + 수집 출처 + 마감 CTA/푸터. 모든 수치(기업 수, 연락 가능, 재무 보유, 홈페이지)는
  현재 데이터 스냅샷에서 계산하며 CTA는 실제 화면으로 이동한다.
- `src/components/home/HeroVisual.tsx` — 능력 감지 후 3D 청크를 동적 import.
  WebGL 미지원 · `deviceMemory <= 2` · 감속 모션 · 청크 로드 실패 시 정적 SVG 네트워크로
  대체하고, 히어로가 화면을 벗어나면 캔버스를 내려 GPU 사용을 멈춘다.
- `src/components/home/HeroScene.tsx` — React Three Fiber 장면(별도 청크 ~910kB).
  **"정보의 바다 속 나침반자리"** — 촘촘한 별밭(3중 시차) 사이에 Pyxis 성좌
  (실제 좌표를 +35.5° 회전·중심 정렬)가 섞여 있고, 로드 후 약 3.5초 동안 성좌로
  다가가며(줌인) 별이 밝아지고 → 성좌선이 그려지고(β–α–γ, dashOffset 애니메이션) →
  α Pyxidis 둘레 나침반 링·8방위 눈금이 점등된다. 이후 완만한 표류 + 포인터 패럴랙스.
  텍스처는 런타임 캔버스 생성(외부 애셋 없음), 후처리 없이 가산합성으로 발광 표현.
  `pointer-events: none`이라 업무 조작을 막지 않는다. 정적 폴백(SVG)도 같은 좌표로
  성좌선 그리기(.pyx-draw) + 나침반 점등(.pyx-fade) 연출을 재현한다(감속 모션 시 정지).
- WebGL 컨텍스트 유실(`webglcontextlost`) 시 1.2초 복구를 기다린 뒤 정적 성좌로 내려간다.
- 히어로 영역은 라이트/다크 공용으로 심우주 네이비 패널이며, 아래 섹션들은 화이트를 유지한다.
- 단일 파일 번들(`dashboard/index.html`)은 동적 청크를 인라인할 수 없어 항상 정적 SVG로
  동작한다(의도된 폴백).

### 정적 빌드 시 주의

`VITE_BASE_PATH`는 **PowerShell에서** 설정한다. Git Bash에서 `VITE_BASE_PATH=/`를 주면
MSYS 경로 변환으로 `/Program Files/Git/`가 주입되어 화면이 렌더링되지 않는다.
