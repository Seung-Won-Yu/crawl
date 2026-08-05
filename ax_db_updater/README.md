# ax_db_updater
ax 컨설트를 위한 한국 사업자 모음 db 업데이트 코드

## 빠른 사용 방법

### 1) 사전 준비
- Python 3.10+ 환경에서 의존성 설치
- 프로젝트 루트(`ax_DB_uploader`)에 `.env` 파일 생성

```bash
pip install -r requirements.txt
```

필수 환경변수:
- `POSTGRES_PASSWORD` (또는 `DB_PASSWORD`)
- `API_SERVICE_KEY` (금융위원회 기업기본정보·국세청 사업자 상태조회 공통 API 키)

선택 환경변수의 기본값은 `DB_NAME=ax_consult`, `DB_USER=db_uploader`,
`DB_HOST=127.0.0.1`, `DB_PORT=5432`입니다.

예시:

```env
POSTGRES_PASSWORD=your_password
API_SERVICE_KEY=your_public_data_api_key
```

### 2) 전체 파이프라인 한 번에 실행 (권장)

전처리 기준 구현은 `rebuild_database_streaming.py`다 (아래 "대용량 전체 재구축").
`main_pipeline.py`/`preprocess_pipeline.py`의 pandas 전처리 경로는 deprecated이며
SQL 경로와 규칙이 달라 유지보수하지 않는다.

```bash
python main_pipeline.py
```

실행 순서:
1. 원천 raw JSON 생성
2. DB raw 동기화 및 delta 반영
3. `preprocessed` 테이블이 비어 있으면 전처리/업로더 실행

### 3) 필요 시 개별 실행

원천 raw JSON만 생성:

```bash
python raws_json_maker.py --output-json _pipeline_tmp/company_raws_0724.json
```

raw 동기화만 실행:

```bash
python raw_sync_pipeline.py --incoming-json _pipeline_tmp/company_raws_0724.json
```

전처리 파이프라인만 실행:

```bash
python preprocess_pipeline.py --incoming-json _pipeline_tmp/company_raws_0724.json
```

### 4) 자주 쓰는 옵션
- `main_pipeline.py --skip-raw-replace`: raw 교체 단계 건너뛰기
- `main_pipeline.py --raw-json <경로>`: raw JSON 출력 경로 지정
- `main_pipeline.py --preprocess-json <경로>`: 전처리 JSON 출력 경로 지정

## 대용량 전체 재구축

금융위원회 API 전체 데이터는 약 128만 건이므로, 전체 JSON을 메모리에 올리는
기존 파이프라인 대신 아래 스트리밍 파이프라인을 사용합니다.

```powershell
& 'C:\Users\tpwls\AppData\Local\Programs\Python\Python311\python.exe' `
  'ax_db_updater\rebuild_database_streaming.py'
```

처리 순서는 `raws -> preprocessed -> profit_status -> company_status`입니다.

- `preprocessed`는 crno 그룹별로 필드 단위 최신 non-null 병합(coalesce)을 수행하고,
  같은 bzno를 공유하는 crno는 삭제 대신 `bzno_shared`로 표시합니다.
- 재구축 시 기존 `company_status`를 (crno, bzno) 기준으로 이월해 이미 확인된
  상태(특히 폐업 확정분)를 다시 조회하지 않습니다.
- `--stages refresh --refresh-days 30`: 재구축 없이 오래된 계속사업자/휴업자
  상태만 재확인하는 증분 갱신 모드입니다.
- 재구축이 끝나면 전처리 품질 리포트(버려진 행/파싱 실패/norm 리젝트)가 출력됩니다.

- 금융위원회 API는 페이지 단위로 `_raws_rebuild` 임시 테이블에 저장됩니다.
- 페이지 저장과 체크포인트 기록이 하나의 트랜잭션으로 처리됩니다.
- 중간에 종료되어도 같은 명령을 다시 실행하면 완료되지 않은 페이지부터 재개합니다.
- 모든 페이지가 확인된 뒤에만 기존 `raws`를 새 데이터로 교체합니다.
- `preprocessed`는 PostgreSQL에서 중복 제거하므로 전체 데이터를 pandas 메모리에 올리지 않습니다.
- 국세청 API는 100개 단위로 조회하고 결과를 즉시 `company_status`에 저장합니다.
- 사업자번호가 없는 기업은 서로 중복 처리하지 않고 각각 보존하며 상태를 `NoBizNo`로 기록합니다.

원본 수집만 2페이지로 시험하려면 다음 명령을 사용합니다. 시험 중에는 기존
`raws`가 교체되지 않습니다.

```powershell
& 'C:\Users\tpwls\AppData\Local\Programs\Python\Python311\python.exe' `
  'ax_db_updater\rebuild_database_streaming.py' `
  --stages raw --restart-raw --max-raw-pages 2
```

특정 단계만 재개할 수도 있습니다.

```powershell
& 'C:\Users\tpwls\AppData\Local\Programs\Python\Python311\python.exe' `
  'ax_db_updater\rebuild_database_streaming.py' --stages status
```

`preprocessed` 재생성은 하위의 `companies`, `contacts`를 비웁니다. 두 테이블에
데이터가 있으면 기본적으로 중단하며, 정말 초기화할 때만
`--allow-reset-crawler-data`를 명시해야 합니다.
