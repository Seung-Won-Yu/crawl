# Pyxis — Company Intelligence

전국 법인(금융위 공공데이터) 기반 기업 정보·연락처·재무 조회 플랫폼.
PostgreSQL(`ax_consult`)을 중심으로 **전처리 → 크롤링 → 대시보드**가 연결된다.

```
금융위 API ──> raws ──> preprocessed ──┬─ profit_status   (영리 판정)
                                       └─ company_status  (국세청 계속사업자)
                                              │
                              crawl_targets 뷰 (계속사업자·영리만, 37.5만)
                                              │
                        사람인·비즈노 크롤링 ──> companies / contacts
                                              │
금융위 재무 API ──> financial_statements_raw ──> yearly / latest
                                              │
                                    대시보드 (FastAPI :8000 + React)
```

---

## 1. 요구사항

- **Python 3.11** (Windows 예: `C:\Users\<사용자>\AppData\Local\Programs\Python\Python311\python.exe`)
- **PostgreSQL** — DB `ax_consult` (127.0.0.1:5432)
- **Node.js** — 프런트 빌드에 필요

```bash
pip install -r requirements.txt
```

프런트 빌드 (최초 1회 필수 — `dist`는 저장소에 포함되지 않는다):

```bash
cd dashboard_src && npm ci && npm run build
```

`.env` 생성 (`.env.example`을 복사해 값을 채운다 — `.env`는 git에 올라가지 않는다):

```bash
cp .env.example .env
```

| 키 | 용도 |
|---|---|
| `POSTGRES_PASSWORD` | DB 접속 (postgres/db_uploader/db_crawler 공용 비밀번호) |
| `API_SERVICE_KEY` | 금융위 기업·재무 API + 국세청 상태조회 공용 키 |
| `CRAWL_PROXIES` | 크롤링 레인 (예: `direct,http://user:pass@host:port`) |

---

## 2. 대시보드 서버 실행 (가장 자주 쓰는 명령)

```bash
python -m uvicorn dashboard_api:app --host 127.0.0.1 --port 8000
```

→ 브라우저에서 **http://127.0.0.1:8000**

- 홈 / 대시보드 / 기업 조회 / **데이터 수집**(크롤링 실행 버튼) 전부 이 서버 하나로 동작
- `--reload` 없이 실행하므로 **백엔드(.py) 수정 시 재시작 필요**
- 프런트는 `dashboard_src/dist`를 서빙하므로 위 빌드가 선행되어야 함

### 프런트를 수정했을 때만

```powershell
cd dashboard_src
npm ci               # 최초 1회 (이미 설치되어 있으면 생략)
npm run build        # dist/ 재생성 → 서버 재시작 없이 브라우저 새로고침(Ctrl+F5)
```

스타일 수정 위치: `src/styles/` — `theme.css`(색·토큰), `base.css`(리셋·스크롤),
`components.css`(브랜드 밴드·흐름 캔버스), `animations.css`(모션).
`src/index.css`는 순서만 정의하는 진입점이므로 직접 수정하지 않는다.

---

## 3. 데이터 수집 (크롤링)

**방법 A — 대시보드에서 (권장)**: `데이터 수집` 탭 → dry-run 해제 → *이미 수집된 기업 제외(신규분만)* 체크 유지 → 실행.
"신규분만"이 곧 재개 메커니즘이다: 50개 그룹마다 DB에 저장되므로 중단 후 다시 실행하면 미수집분부터 이어간다.

**방법 B — CLI**:

```powershell
python run_pipeline_from_db.py --skip-existing
```

- 수집 대상은 `public.crawl_targets` 뷰(계속사업자+영리)가 기본. 전체가 필요하면 `python -m crawling.runner --no-status-filter`
- 산출 로그: `data/pipeline_web_runs/<run_id>/pipeline.log`, 상태: 같은 폴더 `state.json`
- 연락처는 `payload/contact_quality.py` 게이트(마스킹·가짜번호·불량 이메일 차단)를 통과한 것만 적재됨

---

## 4. 원천 데이터 갱신

### 4-1. 기업정보 + 전처리 전체 파이프라인

```powershell
python ax_db_updater\rebuild_database_streaming.py                # raw→preprocess→profit→status 전체
python ax_db_updater\rebuild_database_streaming.py --stages raw   # 금융위 원본만 재수집
```

- 중단돼도 같은 명령으로 재개 (페이지 체크포인트)
- `preprocessed` 재구축은 companies/contacts를 초기화하므로 데이터가 있으면 기본 중단 — 의도적일 때만 `--allow-reset-crawler-data`
- 전처리는 crno 그룹별 **필드 단위 최신 non-null 병합(coalesce)** + 정규화 컬럼(`*_norm`) 생성.
  규칙은 `ax_db_updater/rebuild_database_streaming.py`의 `PREPROCESS_SELECT`·`PROFIT_SQL`이 유일한 정의처다
  (연락처 정규화는 `payload/contact_quality.py`와 쌍을 이룬다)

### 4-2. 사업자 상태만 증분 재확인 (주기 실행 권장)

```powershell
python ax_db_updater\rebuild_database_streaming.py --stages refresh --refresh-days 30
```

폐업 확정분은 재조회하지 않는다. 상태가 바뀌면 `crawl_targets` 뷰에 자동 반영.

### 4-3. 재무정보

```powershell
python ax_db_updater\download_financial_info_csv.py               # 금융위 재무 3종 → CSV (~270만 행)
python load_financial_postgres.py --apply                         # raw 적재 + yearly/latest 재생성
```

---

## 5. 유틸리티

| 명령 | 용도 |
|---|---|
| `python -m dashboard.facets --full` | 대시보드 필터 캐시(company_facets) 전체 재계산 |
| `python cleanup_contacts.py` (`--apply`) | contacts 오염값 점검/삭제 (기본 dry-run) |
| `python restore_local_database.py --apply` | 빈 DB에 스키마·권한 생성 (이후 `database/crawl_targets.sql`을 postgres 계정으로 적용) |
| `python -m crawling.runner --no-status-filter` | 상태 필터 없이 preprocessed 전체 크롤 (특수한 경우만) |

---

## 6. 폴더 구조

**규칙: 루트에는 직접 실행하는 진입점 5개만, 엔진은 패키지 안에.**

```
pyxis/
├─ dashboard_api.py            # ① 대시보드 서버 (:8000) — API + 정적 서빙 + 수집 실행
├─ run_pipeline_from_db.py     # ② 수집 오케스트레이터 (대시보드 버튼이 실행)
├─ load_financial_postgres.py  # ③ 재무 CSV → raw/yearly/latest 적재
├─ cleanup_contacts.py         # ④ 연락처 품질 점검/정리
├─ restore_local_database.py   # ⑤ DB 스키마·권한 생성 (복구용)
│
├─ crawling/                   # 크롤링 엔진
│  ├─ runner.py                #   대상 조회 + 그룹 루프 + DB 적재 (python -m crawling.runner)
│  ├─ worker.py                #   기업 1개 처리: 사람인 매칭 + 비즈노 + 홈페이지 크롤
│  ├─ saramin_resolver.py / bizno_resolver.py   # 출처별 파서
│  ├─ crawler.py / extractor.py / run_stage2.py # 홈페이지 랜딩 크롤·연락처 추출
│  └─ build_llm_payload.py     #   출처 병합 → DB payload
│
├─ payload/                    # COMPANIES/CONTACTS 행 계층
│  ├─ postgres_payload.py      #   행 생성 (crno·status 검증 포함)
│  ├─ contact_quality.py       #   연락처 검증 게이트 (SQL norm 규칙과 쌍)
│  └─ loader.py                #   PostgreSQL upsert 적재
│
├─ dashboard/                  # 대시보드 파생 데이터
│  ├─ build_dashboard_data.py  #   지역/업종 판정 규칙 (유일한 정의처)
│  └─ facets.py                #   필터 캐시 동기화 (python -m dashboard.facets)
│
├─ ax_db_updater/              # 원천 데이터 갱신
│  ├─ rebuild_database_streaming.py   # raws·preprocessed·profit·status (+refresh)
│  ├─ raws_json_maker.py              # 금융위 기업정보 API (https 필수)
│  ├─ download_financial_info_csv.py  # 금융위 재무 API
│  └─ modules/                        # DB 설정·국세청 상태조회
│
├─ database/                   # 스키마 SQL + crawl_targets 뷰 정의
└─ dashboard_src/              # React 프런트 (npm run build → dist)
   └─ src/
      ├─ styles/               #   theme(색 토큰) · base(리셋) · components · animations
      ├─ components/           #   화면 (ui/ = shadcn, home/ = 메인 화면)
      └─ lib/                  #   데이터 소스·집계 상태
```

## 7. 이 폴더에 없는 것 (원본 `crawling_project`에만 있음)

- 실행 산출물: `data/pipeline_runs`, `data/pipeline_web_runs`, `outputs`, `backups`
- 재생성 가능물: `.venv`, `node_modules`, 재무 CSV(`data/exports`), 레거시 정적 대시보드(`dashboard/index.html`, `data.js`)
- 현행 미사용 코드: 잡코리아/인크루트/Perplexity 조회기와 CSV 폴백 체인,
  CSV 전용 구식 파이프라인(`run_pipeline.py`, `run_llm_finalize.py`),
  pandas 전처리 경로(`ax_db_updater/preprocess_pipeline.py` 계열), `ax_db_updater/legacy/`,
  일회성 보수 도구(`backfill_companies_from_preprocessed.py`), 설계 문서(`docs/`), CSV 입력(`data/input`)
- GitHub Pages 정적 배포 (2026-08-04 사용 중단 결정): `export_dashboard_static.py`,
  `.github/` 워크플로, `static-data` 스냅샷
- 구 파일명 대응: `run_saramin_parallel_from_db.py`→`crawling/runner.py`,
  `run_saramin_parallel_test.py`+`run_saramin_only_pipeline.py`+`run.py`+`preprocessed_company_fallback.py`→`crawling/worker.py`,
  `convert_saramin_run_to_postgres_payload.py`→`payload/postgres_payload.py`,
  `load_postgres_payload.py`→`payload/loader.py`, `dashboard_facets.py`→`dashboard/facets.py`
- git 이력(`.git`) — 필요하면 이 폴더에서 `git init`으로 새로 시작
