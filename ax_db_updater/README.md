# ax_db_updater — 원천 데이터 갱신

금융위원회·국세청 공공 API에서 기업 목록, 영업 상태, 재무를 받아 DB에 넣는다.
대시보드의 **연결 설정 → 자료 준비**가 아래 명령을 순서대로 실행한다. 여기는 직접 실행할 때의 설명이다.
저장소 폴더에서 `.venv`를 켠 뒤 실행한다 ([루트 README](../README.md#2-켜기)).
설정은 저장소 루트의 `.env`를 쓴다 (`POSTGRES_PASSWORD`, `API_SERVICE_KEY`).

## 기업 목록과 영업 상태

```bash
python ax_db_updater/rebuild_database_streaming.py
```

`raws → preprocessed → profit_status → company_status` 순서로 진행한다. `--stages`로 일부만 실행할 수 있다.

| 단계 | 하는 일 |
|---|---|
| `raw` | 기업 API를 받아 `raws`에 저장. 모든 쪽을 받은 뒤에만 기존 자료와 바꾼다 |
| `preprocess` | 같은 법인의 여러 행을 항목마다 가장 최근 값으로 합치고 전화·주소를 정규화한다 |
| `profit` | 회사명·유형으로 영리 여부를 판정한다 |
| `status` | 아직 확인하지 않은 사업자의 영업 상태를 국세청에서 확인한다 |
| `refresh` | 오래된 영업 상태만 다시 확인한다 (`--refresh-days 30`). 폐업은 다시 묻지 않는다 |

- 중간에 끊기면 같은 명령으로 이어진다. 처음부터 다시 받으려면 `--restart-raw`.
- 두 쪽만 시험 삼아 받기: `--stages raw --restart-raw --max-raw-pages 2` (기존 `raws`는 바뀌지 않는다)
- 끊긴 뒤 전체 건수가 바뀌었으면 앞뒤 쪽이 어긋나므로 스스로 처음부터 다시 받는다.
- `preprocess`는 새 목록을 기존 목록에 덮어쓴다. 수집해 둔 `companies`·`contacts`와 영업 상태는 그대로 두고,
  사업자번호가 바뀐 기업만 영업 상태를 다시 확인한다. 새 목록에서 사라진 기업은 연락처가 없을 때만 지운다.
- 같은 사업자번호를 여러 법인이 쓰면 지우지 않고 `bzno_shared`로 표시한다. 수집 대상에는 그중 하나만 들어간다.
- 사업자번호가 없는 기업은 상태를 `NoBizNo`로 남긴다.

전처리와 영리 판정 규칙은 `preprocess_sql.py`에 있다.

## 재무

```bash
python ax_db_updater/download_financial_info_csv.py   # data/exports/financial_info/ 에 CSV로 저장
python load_financial_postgres.py                      # CSV 검사만
python load_financial_postgres.py --apply              # DB에 넣고 연도별·최신 요약을 다시 만든다
```

같은 해 자료가 여럿이면 연결(110), 별도(120), 기타(999) 순으로 고르고, 같은 종류면 기준일이 최근인 것을 쓴다.
