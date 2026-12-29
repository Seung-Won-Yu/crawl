# Pyxis — Company Intelligence

공공데이터의 전국 법인 목록에 연락처와 재무를 붙여, 지역·업종·규모로 찾아보는 기업 조회 도구.
PostgreSQL(`ax_consult`)을 가운데 두고 **원천 정리 → 연락처 수집 → 대시보드**로 이어진다.

```
금융위 기업 API ──> raws ──> preprocessed ──┬─ profit_status   (영리 여부)
                                            └─ company_status  (국세청 영업 상태)
                                                   │
                                   crawl_targets 뷰 (영업 중인 영리 기업)
                                                   │
                     사람인·비즈노·기업 홈페이지 ──> companies / contacts
                                                   │
금융위 재무 API ──> financial_statements_raw ──> yearly / latest
                                                   │
                        company_facets (필터 캐시) ──> 대시보드 (FastAPI + React)
```

## 1. 받아서 화면만 먼저 보기 (DB·키 없이)

Git과 Node.js 22가 있으면 된다.

```bash
git clone https://github.com/Seung-Won-Yu/crawl.git
cd crawl/dashboard_src
npm ci
npm run demo
```

터미널에 나온 주소를 열면 지어낸 기업 72개로 모든 화면을 볼 수 있다. 실제 기업 정보는 들어 있지 않다.

## 2. 켜기

먼저 깔아 둘 것 (컴퓨터마다 한 번):

- Git — 저장소를 받고 새 버전으로 올릴 때(`git pull`) 쓴다
- Python 3.12 또는 3.11 (3.13부터는 `requirements.txt`의 numpy가 바로 설치되지 않는다)
- Node.js 22 권장 (20.19 이상이면 된다)
- PostgreSQL 16 — 설치할 때 정한 비밀번호를 적어 둔다
- Chrome 또는 Edge — 자바스크립트로 그려지는 홈페이지를 읽을 때 쓴다. 없으면 그 기업의 연락처를 덜 찾는다

그다음은 받은 `crawl` 폴더에서 켤 때마다 파일 하나만 더블클릭한다. 필요한 것을 설치하고, 화면을 만들고, 서버를 켜고, 브라우저를 연다.
두 번째부터는 바뀐 것만 다시 하므로 바로 켜진다.

| | 더블클릭 | 명령으로 |
|---|---|---|
| Windows | `start.bat` | `py -3 start.py` |
| macOS | `start.command` | `python3 start.py` |
| Linux | | `python3 start.py` |

주소는 **http://127.0.0.1:8000**. 끌 때는 그 창에서 Ctrl+C를 누른다. 포트를 바꾸려면 환경변수 `PYXIS_PORT`를 준다.
새 버전을 받은 뒤에는 서버를 껐다가 같은 파일로 다시 켜고, **연결 설정 → DB 준비 → 다시 실행**을 한 번 누른다.

아래에 나오는 `python` 명령은 한 번 켜서 설치가 끝난 뒤, 저장소 폴더에서 `.venv`를 켜고 실행한다. 켜지 않으면
`python`을 찾지 못하거나 패키지가 없다고 나온다.

| | `.venv` 켜기 |
|---|---|
| Windows (명령 프롬프트) | `.venv\Scripts\activate.bat` |
| macOS·Linux | `source .venv/bin/activate` |

## 3. 연결하고 자료 준비하기

대시보드의 **연결 설정**에서 위에서부터 차례로 한다. 명령을 외울 필요가 없다.

1. **DB 연결** — PostgreSQL 비밀번호를 넣고 *저장하고 연결 확인*
2. **공공데이터포털 API 키** — 화면의 링크에서 세 자료의 활용신청을 하고, 일반 인증키를 넣고 *저장하고 키 확인*
3. **자료 준비** — *DB 준비* → *목록 받기* → *재무 받기* → *데이터 수집 열기*. 파란 버튼이 다음에 할 일이다

- 중간에 멈추거나 실패하면 이유가 그 단계에 표시된다. *이어서 하기*를 누르면 끝난 부분은 건너뛴다.
- 기업 목록과 재무는 언제든 다시 받아도 된다. 모아 둔 연락처는 지워지지 않는다.
- 자료 준비와 연락처 수집은 같은 테이블을 쓰므로 한 번에 하나만 돈다.
- 넣은 값은 이 컴퓨터의 `.env`에만 저장되고, 비밀번호와 키는 화면에 다시 보여주지 않는다. 직접 고쳐도 된다(항목 설명은 `.env.example`).
- 이 화면은 `DASHBOARD_ALLOW_REMOTE_PIPELINE`과 상관없이 **서버를 켠 컴퓨터에서만** 열린다.

대시보드를 쓸 때 알아둘 것:

- 목록 위의 **자료 기준일**은 웹 수집, 기업 목록, 재무가 각각 언제 자료인지 보여준다.
- 수집 실행·중지와 로그는 **서버를 켠 컴퓨터에서 127.0.0.1로 접속했을 때만** 열린다. 다른 컴퓨터나 공유 링크에도
  열려면 `.env`에 `DASHBOARD_ALLOW_REMOTE_PIPELINE=1`을 넣는다. 로그인 기능이 없으므로 주소를 아는 사람은 누구나 실행할 수 있게 된다.
  앞에 nginx 같은 중계 서버를 두면 `X-Forwarded-For`를 넘기게 설정한다. 넘기지 않으면 다른 컴퓨터의 요청을 구분하지 못한다.
- 조회 화면에도 로그인이 없다. 외부에 주소를 공유하면 연락처까지 그대로 보인다.

### 쓰던 자료를 다른 컴퓨터로 옮기기

저장소에는 코드만 있다. `.env`(DB 비밀번호 `POSTGRES_PASSWORD`, 공공데이터 키 `API_SERVICE_KEY`)와 DB는 컴퓨터마다 따로다.
키는 새 컴퓨터의 **연결 설정**에서 다시 넣는다. 기업 목록과 재무는 새로 받아도 되지만, 모아 둔 연락처는 DB에만 있으므로 DB를 옮긴다.

1. 쓰던 컴퓨터에서 파일로 뽑는다.
   ```bash
   pg_dump -h 127.0.0.1 -U postgres -Fc -f ax_consult.dump ax_consult
   ```
2. 새 컴퓨터에서 서버를 켜고 **연결 설정**에서 DB 연결을 저장한 뒤 *DB 준비*를 누른다.
3. 파일을 새 컴퓨터로 옮겨 넣는다. **새 컴퓨터의 `ax_consult`에 있던 자료는 이 파일의 자료로 바뀐다.**
   ```bash
   pg_restore -h 127.0.0.1 -U postgres -d ax_consult --clean --if-exists ax_consult.dump
   ```
4. **연결 설정 → DB 준비 → 다시 실행**을 누른다.

Windows에서 `pg_dump`를 찾지 못하면 `"C:\Program Files\PostgreSQL\16\bin\pg_dump.exe"`처럼 전체 경로로 쓴다(`pg_restore`도 같다).
새 컴퓨터의 PostgreSQL은 쓰던 것과 같은 버전이거나 더 새것이어야 한다. 이 파일에는 연락처가 들어 있으므로 저장소나 공개된 곳에 올리지 않는다.

## 4. 연락처 수집

대시보드의 **데이터 수집**에서 실행하거나 명령으로 실행한다.

```bash
python run_pipeline_from_db.py --dry-run --skip-existing    # 대상 수와 설정만 확인
python run_pipeline_from_db.py --skip-existing --limit 100  # 아직 수집하지 않은 기업 100개
```

50개마다 저장하므로 중간에 멈춰도 `--skip-existing`(화면의 *신규분만*)으로 다시 실행하면 이어진다.
중지하면 끝난 기업까지 저장하고 멈춘다(최대 1분). 화면에서 한 번 더 누르면 저장하지 않고 바로 끊는다.
진행 상황과 로그는 `data/pipeline_web_runs/<실행 ID>/`에 남고, 결과 사본은 `CRAWL_BACKUP_DIR`에 쌓인다. 둘 다 git에 올라가지 않는다.

| 화면 표시 | DB 상태 | 뜻 |
|---|---|---|
| 이메일·SNS 확보 | `SUCCESS` | 이메일이나 SNS를 찾았다 |
| 홈페이지만 확인 | `CHECK` | 홈페이지는 있으나 이메일·SNS가 없거나 접속되지 않는다 |
| 찾지 못함 | `FAILED` | 같은 회사로 볼 자료나 홈페이지 주소가 없다 |
| 다음에 다시 시도 | 저장 안 함 | 사람인·비즈노를 읽지 못했다. 기존 값은 그대로 두고 다음 실행에서 다시 한다 |
| 처리 오류 | 저장 안 함 | 그 기업을 처리하다 오류가 났다. 나머지는 계속한다 |

- 회사명·대표자·주소 가운데 **둘 이상 맞을 때만** 같은 회사로 본다. 대표자가 서로 다르면 회사명이 똑같아야 한다.
- 사람인·비즈노를 10개 기업 연속으로 읽지 못하거나, 30개 기업 연속으로 예상과 다른 화면을 받으면 스스로 멈춘다.
- 홈페이지나 출처를 제대로 읽지 못한 기업은 전에 얻은 이메일·SNS를 지우지 않는다. 홈페이지 하나에는 최대 3분을 쓴다.
- 연락처는 `payload/contact_quality.py` 규칙(가린 번호, 가짜 번호, 잘못된 이메일 제외)을 통과한 것만 저장한다.

## 5. 명령으로 하기

연결 설정의 버튼이 하는 일을 터미널에서도 할 수 있다. 예약 실행에 쓸 때 편하다. `.venv`를 켠 뒤 실행한다.

```bash
python -m dashboard.prepare database     # DB 준비
python -m dashboard.prepare companies    # 기업 목록과 영업 상태
python -m dashboard.prepare finance      # 재무
python -m uvicorn dashboard_api:app --port 8000
```

각 단계가 부르는 명령을 따로 실행할 수도 있다.

```bash
python restore_local_database.py --apply                                             # DB·계정·테이블 만들기
python ax_db_updater/rebuild_database_streaming.py                                   # 기업 목록 전체 (약 128만 건)
python ax_db_updater/rebuild_database_streaming.py --stages refresh --refresh-days 30 # 영업 상태만 다시 확인
python ax_db_updater/download_financial_info_csv.py                                  # 재무 받기 (약 270만 행)
python load_financial_postgres.py --apply                                            # 재무를 DB에 넣기
```

단계와 재개 방법은 [ax_db_updater/README.md](ax_db_updater/README.md)에 있다.

| 그 밖의 명령 | 용도 |
|---|---|
| `python -m dashboard.facets --full` | 필터 캐시 전체 다시 계산. **지역·업종 분류 규칙이 바뀐 버전으로 올린 뒤 한 번 실행** |
| `python cleanup_contacts.py` | 저장된 연락처 가운데 규칙에 맞지 않는 값 보기 (`--apply`로 삭제) |
| `python -m crawling.runner --help` | 레인 하나만 직접 실행할 때의 속도·대상 옵션 |
| `python -m dashboard.static_export` | 서버 없이 볼 화면용 파일. **실제 연락처가 들어가므로 공개된 곳에 올리지 않는다** |

## 6. 시험

`.venv`를 켠 뒤 실행한다.

```bash
python -m unittest discover -s tests -t .
cd dashboard_src && npm run build && npm run lint
```

화면을 고치면서 볼 때는 서버를 켜 둔 채 `cd dashboard_src && npm run dev`를 쓴다.

- 임시 PostgreSQL을 따로 띄웠다가 지운다. `ax_consult`에는 접속하지 않는다. `initdb`가 없으면 DB 시험만 건너뛴다.
- 외부 사이트와 공공 API에는 접속하지 않는다. 직접 만든 HTML과 응답을 쓴다.
- 수집 규칙을 일부러 바꿨다면 `UPDATE_GOLDEN=1 python -m unittest tests.test_crawl_golden`으로 기준을 다시 만들고 `git diff`로 달라진 점을 확인한다.
- 화면이 받는 자료 형식을 바꿨다면 `python -m tests.demo_data`로 표본을 다시 만든다.

## 7. 폴더 구조

```
start.py                     설치부터 서버 켜기까지 (start.bat·start.command가 부르는 것)
dashboard_api.py             대시보드 서버 (조회, 연결 설정, 실행·중지)
run_pipeline_from_db.py      수집 전체 실행 (화면의 실행 버튼이 부르는 것)
load_financial_postgres.py   재무 CSV → DB
cleanup_contacts.py          연락처 점검·정리
restore_local_database.py    DB·계정·테이블 만들기

common/          설정과 DB 접속(config.py), 긴 작업의 상태·로그(run_state.py)와 중지(stopping.py),
                 로그의 비밀값 가리기, 파일 바꿔 쓰기, 지역 이름표
crawling/        연락처 수집
  runner.py        대상을 나눠 처리하고 50개씩 저장
  worker.py        기업 1개 처리 (아래 출처를 차례로 확인)
  saramin.py  bizno.py  homepage.py  browser.py    출처별 읽기
  contacts.py  merge.py    글에서 연락처 뽑기, 출처 합치기와 상태 판정
  http_gate.py  targets.py  progress.py    요청 간격, 대상 고르기, 진행 기록
payload/         연락처 규칙(contact_quality.py), DB 저장, 파일 사본
dashboard/       조회(queries.py), 지역·업종 분류(classify.py), 필터 캐시(facets.py),
                 연결 설정(settings.py), 자료 준비 단계(prepare.py), 실행·중지(pipeline_control.py)
ax_db_updater/   기업 목록·영업 상태·재무 받기, 전처리 규칙(preprocess_sql.py)
database/        테이블과 뷰
dashboard_src/   화면 (React)
tests/           시험
```

연락처 정규화 규칙은 두 곳에 있다. 수집한 값은 `payload/contact_quality.py`, 공공데이터 원문은
`ax_db_updater/preprocess_sql.py`가 맡는다. 한쪽을 고치면 다른 쪽도 고친다. 시험이 둘을 대조한다.

## 8. 확인한 곳과 다음에 할 일

| 어디서 | 확인한 것 (2026-12-29) |
|---|---|
| macOS, 새로 받은 폴더 | 1~3절 순서대로 설치·켜기·연결 설정·자료 준비(임시 DB와 가짜 API), 시험 전체, DB 옮기기 |
| GitHub의 Windows (영문, PostgreSQL 17) | 시험 전체와 `start.bat`으로 서버 켜기. 고칠 때마다 자동으로 다시 돈다 |
| 아직 확인하지 못한 것 | 한글 Windows PC, 쓰던 `ax_consult` DB, 실제 공공 API, 실제 사이트 수집 |

1. 쓰던 Windows PC에서 새 버전을 받아 `start.bat`으로 켜고 *DB 준비*를 한 번 누른다. 옛 `.env`는 그대로 쓴다.
2. 수집을 이어 가기 전에 사람인·비즈노의 이용약관과 robots.txt를 보고 범위를 정한다. 코드에는 robots.txt를 확인하는 기능이 없다.
3. 2026-12-28 이전 버전은 대표자가 달라도 주소가 비슷하면 같은 회사로 보기도 했다. 그때 모은 연락처에는 다른 회사 것이
   섞였을 수 있으므로, 2번을 정한 뒤 *신규분만*을 끄고 다시 모은다.
4. 쓰지 않는 파일을 지울지 정한다: `crawling/run_stage2.py`, `dashboard/build_dashboard_data.py`, `ax_db_updater/raws_json_maker.py`,
   `ax_db_updater/modules/`, `dashboard_src/src/components/home/HeroScene.tsx`, `dashboard_src/src/components/ui/`의 일부.
   지우면 `requirements.txt`의 openai·pandas·numpy도 뺄 수 있다(시험용 httpx2는 따로 적는다).
5. 라이선스를 정한다. 지금은 라이선스 파일이 없다.
