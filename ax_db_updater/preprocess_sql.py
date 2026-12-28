"""raws → preprocessed → profit_status를 만드는 SQL.

같은 법인등록번호(crno)의 원천 행이 여러 개면 "행 하나"를 통째로 고르지 않고 필드마다
최신 non-null 값을 골라 합친다. 최신 행에 빠진 값을 과거 행에서 되살리기 위해서다
(실측: 전화 3.9만, bzno 2.4만, sicNm 2.4만, 대표자 2.4만 등).
같은 사업자번호(bzno)를 쓰는 행은 버리지 않고 bzno_shared로 표시만 한다.

전화번호 규칙의 상수는 payload/contact_quality.py에서 가져온다. 규칙을 바꿀 때는 그 파일만
고치고 tests/test_preprocess_sql.py로 두 쪽의 판정이 같은지 확인한다.
"""

from __future__ import annotations

from payload import contact_quality

_MERGE_ORDER = '"lastOpegDt" DESC NULLS LAST, "fstOpegDt" DESC NULLS LAST, id DESC'

_RE_D8 = r"^\d{4}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$"
_RE_ISO_DATE = r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$"
_RE_MONTH = r"^\d{1,2}$"
_RE_INT = r"^\d+$"
_RE_DECIMAL = r"^-?\d+(\.\d+)?$"
_RE_TS14 = r"^\d{4}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])([01]\d|2[0-3])[0-5]\d[0-5]\d$"
_RE_TS_ISO = r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])[ T]([01]\d|2[0-3]):[0-5]\d:[0-5]\d$"
# 실데이터의 fssCorpChgDtm은 YYYY/MM/DD 단일 포맷(28.5만 건)이다 — 기존 CASE에는
# 이 포맷이 빠져 있어 컬럼 전체가 NULL로 떨어졌다.
_RE_DATE_SLASH = r"^\d{4}/(0[1-9]|1[0-2])/(0[1-9]|[12]\d|3[01])$"
_RE_DOMAINISH = r"([a-z0-9가-힣][a-z0-9가-힣\-]*\.)+[a-z]{2,}"

_TEXT_COLUMNS = (
    "corpNm", "corpEnsnNm", "enpPbanCmpyNm", "enpRprFnm", "corpRegMrktDcd",
    "corpRegMrktDcdNm", "corpDcd", "corpDcdNm", "enpOzpno", "enpBsadr",
    "enpDtadr", "enpHmpgUrl", "enpTlno", "enpFxno", "sicNm", "enpMntrBnkNm",
    "empeAvgCnwkTermCtt", "actnAudpnNm", "audtRptOpnnCtt", "enpMainBizNm",
    "fssCorpUnqNo",
)
_LISTING_DATE_COLUMNS = (
    "enpXchgLstgDt", "enpXchgLstgAbolDt", "enpKosdaqLstgDt",
    "enpKosdaqLstgAbolDt", "enpKrxLstgDt", "enpKrxLstgAbolDt",
)
# INSERT 순서 = merged CTE의 값 컬럼 순서 (crno 제외, 뒤에 verified_at/norm이 붙는다)
_VALUE_COLUMNS = (
    "corpNm", "corpEnsnNm", "enpPbanCmpyNm", "enpRprFnm", "corpRegMrktDcd",
    "corpRegMrktDcdNm", "corpDcd", "corpDcdNm", "bzno", "enpOzpno",
    "enpBsadr", "enpDtadr", "enpHmpgUrl", "enpTlno", "enpFxno", "sicNm",
    "enpEstbDt", "enpStacMm", "enpXchgLstgDt", "enpXchgLstgAbolDt",
    "enpKosdaqLstgDt", "enpKosdaqLstgAbolDt", "enpKrxLstgDt",
    "enpKrxLstgAbolDt", "smenpYn", "enpMntrBnkNm", "enpEmpeCnt",
    "empeAvgCnwkTermCtt", "enpPn1AvgSlryAmt", "actnAudpnNm",
    "audtRptOpnnCtt", "enpMainBizNm", "fssCorpUnqNo", "fssCorpChgDtm",
    "fstOpegDt", "lastOpegDt",
)


def _newest(column: str, alias: str | None = None) -> str:
    """그룹 내 최신(non-null) 값 하나를 고르는 집계 표현식."""
    alias = alias or column
    return (
        f'        (array_remove(array_agg("{column}" ORDER BY {_MERGE_ORDER}), '
        f'NULL))[1] AS "{alias}"'
    )


def _phone_norm(source: str) -> str:
    """contact_quality.clean_phone과 같은 판정을 하는 SQL 식 (숫자만 남긴 값, 못 쓰면 NULL)."""
    tails = ", ".join(f"'{tail}'" for tail in contact_quality.FAKE_PHONE_TAILS)
    return f"""(
        SELECT CASE
                 WHEN {source} ~ '{contact_quality.MASKED_PATTERN}' THEN NULL
                 WHEN q.d !~ '{contact_quality.VALID_PHONE_PATTERN}' THEN NULL
                 WHEN replace(right(q.d, 7), right(q.d, 1), '') = '' THEN NULL
                 WHEN right(q.d, 8) IN ({tails}) THEN NULL
                 ELSE q.d
               END
        FROM (
            SELECT CASE WHEN s.n = s.raw OR left(s.n, 1) = '0'
                          OR s.n ~ '{contact_quality.REPRESENTATIVE_NUMBER_PATTERN}' THEN s.n
                        ELSE '0' || s.n END AS d
            FROM (
                SELECT b.raw,
                       CASE WHEN b.raw LIKE '0082%' THEN substr(b.raw, 5)
                            WHEN b.raw LIKE '82%' AND length(b.raw) >= 10 THEN substr(b.raw, 3)
                            ELSE b.raw END AS n
                FROM (SELECT regexp_replace(COALESCE({source}, ''), '\\D', '', 'g') AS raw) AS b
            ) AS s
        ) AS q
    )"""


def _hmpg_norm(source: str) -> str:
    """홈페이지 쓰레기값('-', '없음', 'n/a', 'www.' 등)을 NULL로 걸러낸 정규형."""
    return f"""CASE
        WHEN {source} IS NULL THEN NULL
        WHEN {source} ~ '(없음|없슴|해당|no entry|미정|준비중)' THEN NULL
        WHEN lower(btrim({source})) IN ('-', '.', '..', 'n/a', 'na', '무', 'x', 'xx',
             'www', 'www.', 'http://', 'https://', 'http://www.', 'https://www.') THEN NULL
        WHEN btrim({source}) ~ '^[-._/ ]+$' THEN NULL
        WHEN btrim({source}) !~* '{_RE_DOMAINISH}' THEN NULL
        ELSE lower(regexp_replace(regexp_replace(btrim({source}), '\\s.*$', ''), '/+$', ''))
    END"""


_CORPNM_NORM = (
    "NULLIF(regexp_replace(regexp_replace(lower(translate(COALESCE(m.\"corpNm\", ''), "
    "'（）［］　', '()[] ')), "
    "'\\(주\\)|\\(유\\)|\\(합\\)|주식회사|유한책임회사|유한회사|합자회사|합명회사"
    "|농업회사법인|어업회사법인', '', 'g'), "
    "'[^0-9a-z가-힣]+', '', 'g'), '')"
)


def _build_preprocess_select() -> str:
    cleaned_text = ",\n".join(
        f'        NULLIF(btrim(r."{column}"), \'\') AS "{column}"'
        for column in _TEXT_COLUMNS
    )
    cleaned_listing = ",\n".join(
        f'        CASE WHEN btrim(r."{column}") ~ \'{_RE_D8}\' '
        f'THEN to_date(btrim(r."{column}"), \'YYYYMMDD\') END AS "{column}"'
        for column in _LISTING_DATE_COLUMNS
    )
    merged_columns = ",\n".join(
        [_newest("bzno_clean", "bzno")]
        + [_newest(column) for column in _TEXT_COLUMNS]
        + [_newest(column) for column in ("enpEstbDt", "enpStacMm")]
        + [_newest(column) for column in _LISTING_DATE_COLUMNS]
        + [
            _newest(column)
            for column in (
                "smenpYn", "enpEmpeCnt", "enpPn1AvgSlryAmt", "fssCorpChgDtm",
                "fstOpegDt", "lastOpegDt",
                # norm은 행별 계산값을 병합한다 → "최신 유효값" 의미론.
                # 최신 행이 가짜번호여도 과거 행의 유효 전화가 살아남는다.
                "enpTlno_norm", "enpFxno_norm", "enpHmpgUrl_norm",
            )
        ]
    )
    select_columns = ",\n".join(f'    m."{column}"' for column in _VALUE_COLUMNS)
    return f"""
WITH cleaned AS (
    SELECT
        r.id,
        r."fstOpegDt",
        r."lastOpegDt",
        NULLIF(regexp_replace(COALESCE(r."crno", ''), '\\D', '', 'g'), '') AS crno_clean,
        NULLIF(regexp_replace(COALESCE(r."bzno", ''), '\\D', '', 'g'), '') AS bzno_clean,
{cleaned_text},
        CASE
            WHEN btrim(r."enpEstbDt") ~ '{_RE_D8}'
            THEN to_date(btrim(r."enpEstbDt"), 'YYYYMMDD')
            WHEN btrim(r."enpEstbDt") ~ '{_RE_ISO_DATE}'
            THEN to_date(btrim(r."enpEstbDt"), 'YYYY-MM-DD')
        END AS "enpEstbDt",
        CASE WHEN btrim(r."enpStacMm") ~ '{_RE_MONTH}'
              AND btrim(r."enpStacMm")::integer BETWEEN 1 AND 12
             THEN btrim(r."enpStacMm")::integer::text END AS "enpStacMm",
{cleaned_listing},
        CASE WHEN btrim(r."smenpYn") IN ('Y', 'N') THEN btrim(r."smenpYn") END AS "smenpYn",
        CASE WHEN btrim(r."enpEmpeCnt") ~ '{_RE_INT}'
              AND btrim(r."enpEmpeCnt")::numeric <= 2147483647
             THEN btrim(r."enpEmpeCnt")::integer END AS "enpEmpeCnt",
        CASE WHEN replace(btrim(r."enpPn1AvgSlryAmt"), ',', '') ~ '{_RE_DECIMAL}'
             THEN replace(btrim(r."enpPn1AvgSlryAmt"), ',', '')::numeric(20, 2)
             END AS "enpPn1AvgSlryAmt",
        CASE
            WHEN btrim(r."fssCorpChgDtm") ~ '{_RE_TS14}'
            THEN to_timestamp(btrim(r."fssCorpChgDtm"), 'YYYYMMDDHH24MISS')::timestamp
            WHEN btrim(r."fssCorpChgDtm") ~ '{_RE_TS_ISO}'
            THEN replace(btrim(r."fssCorpChgDtm"), 'T', ' ')::timestamp
            WHEN btrim(r."fssCorpChgDtm") ~ '{_RE_DATE_SLASH}'
            THEN to_timestamp(btrim(r."fssCorpChgDtm"), 'YYYY/MM/DD')::timestamp
        END AS "fssCorpChgDtm",
        {_phone_norm('r."enpTlno"')} AS "enpTlno_norm",
        {_phone_norm('r."enpFxno"')} AS "enpFxno_norm",
        {_hmpg_norm('r."enpHmpgUrl"')} AS "enpHmpgUrl_norm"
    FROM public.raws r
), merged AS (
    SELECT
        crno_clean AS "crno",
{merged_columns}
    FROM cleaned
    WHERE crno_clean IS NOT NULL
      AND length(crno_clean) = 13
      AND crno_clean <> '0000000000000'
    GROUP BY crno_clean
)
SELECT
    m."crno",
{select_columns},
    CURRENT_DATE AS verified_at,
    (m."bzno" IS NOT NULL AND count(*) OVER (PARTITION BY m."bzno") > 1) AS bzno_shared,
    {_CORPNM_NORM} AS "corpNm_norm",
    m."enpTlno_norm",
    m."enpFxno_norm",
    m."enpHmpgUrl_norm"
FROM merged m
"""


PREPROCESS_SELECT = _build_preprocess_select()

PREPROCESS_INSERT_COLUMNS = (
    ("crno",)
    + _VALUE_COLUMNS
    + ("verified_at", "bzno_shared", "corpNm_norm", "enpTlno_norm",
       "enpFxno_norm", "enpHmpgUrl_norm")
)

_INSERT_COLUMNS = ", ".join(f'"{column}"' for column in PREPROCESS_INSERT_COLUMNS)

# 새 목록은 임시 테이블에 만든 뒤 옮긴다. 기존 행을 지우지 않으므로 그 기업에 딸린
# 수집 결과(companies, contacts)와 영업 상태가 그대로 남는다.
NEW_LIST_SQL = f"""
CREATE TEMP TABLE new_list (LIKE public.preprocessed) ON COMMIT DROP;
INSERT INTO new_list ({_INSERT_COLUMNS}){PREPROCESS_SELECT};
CREATE UNIQUE INDEX ON new_list (crno);
ANALYZE new_list;
"""

# 사업자번호가 바뀐 기업은 영업 상태를 다시 확인해야 한다.
FORGET_CHANGED_STATUS_SQL = """
DELETE FROM public.company_status AS s
USING public.preprocessed AS old, new_list AS new
WHERE old.crno = s.crno AND new.crno = s.crno
  AND COALESCE(old.bzno, '') <> COALESCE(new.bzno, '')
"""

UPSERT_LIST_SQL = f"""
INSERT INTO public.preprocessed ({_INSERT_COLUMNS})
SELECT {_INSERT_COLUMNS} FROM new_list
ON CONFLICT (crno) DO UPDATE SET {", ".join(
    f'"{column}" = EXCLUDED."{column}"' for column in PREPROCESS_INSERT_COLUMNS if column != "crno"
)}
"""

# 새 목록에서 사라진 기업. 연락처를 모아 둔 기업은 남긴다.
DELETE_GONE_SQL = """
CREATE TEMP TABLE gone ON COMMIT DROP AS
SELECT p.crno FROM public.preprocessed AS p
WHERE NOT EXISTS (SELECT 1 FROM new_list AS n WHERE n.crno = p.crno)
  AND NOT EXISTS (SELECT 1 FROM public.companies AS c WHERE c.crno = p.crno)
  AND NOT EXISTS (SELECT 1 FROM public.contacts AS t WHERE t.crno = p.crno);
DELETE FROM public.profit_status USING gone WHERE profit_status.crno = gone.crno;
DELETE FROM public.preprocessed USING gone WHERE preprocessed.crno = gone.crno;
"""

# 재구축 시 preprocessed에 없으면 추가하는 파생 컬럼 (스키마 파일과 동일하게 유지)
PREPROCESSED_EXTRA_COLUMNS = (
    ("bzno_shared", "BOOLEAN"),
    ("corpNm_norm", "TEXT"),
    ("enpTlno_norm", "VARCHAR(20)"),
    ("enpFxno_norm", "VARCHAR(20)"),
    ("enpHmpgUrl_norm", "TEXT"),
)


QUALITY_REPORT_QUERIES = (
    (
        "raw rows with unusable crno (dropped)",
        r"""SELECT count(*) FROM public.raws
            WHERE NULLIF(regexp_replace(COALESCE("crno", ''), '\D', '', 'g'), '') IS NULL
               OR length(regexp_replace(COALESCE("crno", ''), '\D', '', 'g')) <> 13
               OR regexp_replace(COALESCE("crno", ''), '\D', '', 'g') = '0000000000000'""",
    ),
    (
        "raw enpEstbDt values left unparsed",
        f"""SELECT count(*) FROM public.raws
            WHERE NULLIF(btrim("enpEstbDt"), '') IS NOT NULL
              AND btrim("enpEstbDt") !~ '{_RE_D8}'
              AND btrim("enpEstbDt") !~ '{_RE_ISO_DATE}'""",
    ),
    (
        "raw fssCorpChgDtm values left unparsed",
        f"""SELECT count(*) FROM public.raws
            WHERE NULLIF(btrim("fssCorpChgDtm"), '') IS NOT NULL
              AND btrim("fssCorpChgDtm") !~ '{_RE_TS14}'
              AND btrim("fssCorpChgDtm") !~ '{_RE_TS_ISO}'
              AND btrim("fssCorpChgDtm") !~ '{_RE_DATE_SLASH}'""",
    ),
    (
        "preprocessed enpTlno present but norm rejected",
        'SELECT count(*) FROM public.preprocessed '
        'WHERE "enpTlno" IS NOT NULL AND "enpTlno_norm" IS NULL',
    ),
    (
        "preprocessed enpHmpgUrl present but norm rejected",
        'SELECT count(*) FROM public.preprocessed '
        'WHERE "enpHmpgUrl" IS NOT NULL AND "enpHmpgUrl_norm" IS NULL',
    ),
    (
        "preprocessed rows sharing one bzno (조직변경 의심)",
        'SELECT count(*) FROM public.preprocessed WHERE bzno_shared',
    ),
)


# 비영리 판정 패턴.
# strong: 회사형태와 무관하게 비영리 확정 (약어 (사)/(재)/(의)/(학) 포함).
# guarded: 공사/공단/연구원류 — 회사형태 표기가 있으면 영리로 남긴다.
NONPROFIT_DCD_VALUES = (
    "지역주택조합", "조합", "사단법인", "비영리사단법인", "비영리재단법인",
    "의료법인", "기타(법인,단체)", "기타",
)
NONPROFIT_SIC_PATTERN = r"(협회|단체|종교|조합|노동|정치|비영리|국제기구|외국기관)"
COMPANY_FORM_PATTERN = (
    r"(주식회사|유한책임회사|유한회사|합자회사|합명회사"
    r"|\(주\)|\(유\)|\(합\)|농업회사법인|어업회사법인)"
)
NONPROFIT_NAME_STRONG_PATTERN = (
    r"(^\s*\((사|재|의|학|복)\)|사단법인|재단법인|학교법인|의료법인|사회복지법인"
    r"|협동조합|노동조합|새마을금고|입주자대표회의|근로복지기금|향우회$|종친회$|동창회$"
    r"|교회$|성당$|사찰$|장학회$|장학재단|복지재단|후원회$"
    r"|초등학교$|중학교$|고등학교$|대학교$|어린이집$|유치원$)"
)
# '공사$'는 넣지 않는다 — 公社(공기업)보다 工事(전기/소방/설비공사 영리업체)가
# 훨씬 많아 오분류가 커진다 (실측 예: 거산소방공사, 삼광기술공사).
NONPROFIT_NAME_GUARDED_PATTERN = (
    r"(공단$|진흥원$|연구원$|위원회$|협의회$|연합회$|총회$|번영회$|봉사회$)"
)

# crno 5~6번째 자리 = 등기 법인종류 코드. 이름 정규식보다 강한 1차 판정자다.
# 실측 검증(2026-08): 21 사단법인, 22 재단법인, 31 학교법인/산학협력단,
# 33 의료법인, 36/40/41 각종 협동조합, 44 금고/관리단/기금, 51 조합,
# 11~15 상법상 회사, 81~86 외국회사 영업소.
NONPROFIT_CRNO_CODES = ("21", "22", "31", "33")
COOP_CRNO_CODES = ("36", "40", "41", "44", "51")
COMPANY_CRNO_CODES = ("11", "12", "13", "14", "15", "81", "82", "84", "86")
# 조합 코드 대역에 섞여 등기된 영리 주체 (영농조합법인, 특수은행 등)는 제외
COOP_EXEMPT_PATTERN = r"(영농조합|영어조합|농업회사법인|어업회사법인|은행)"

_DCD_SQL = "(" + ", ".join(f"'{value}'" for value in NONPROFIT_DCD_VALUES) + ")"


def _code_list(codes: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{code}'" for code in codes) + ")"


PROFIT_SQL = f"""
TRUNCATE TABLE public.profit_status;
INSERT INTO public.profit_status (crno, is_for_profit, verified_at)
SELECT
    crno,
    CASE
        -- 등기상 비영리 법인: 이름과 무관하게 확정
        WHEN substr(crno, 5, 2) IN {_code_list(NONPROFIT_CRNO_CODES)} THEN FALSE
        -- 조합/금고 코드 대역: 회사형태·영농법인·은행 표기가 없으면 비영리
        WHEN substr(crno, 5, 2) IN {_code_list(COOP_CRNO_CODES)}
             AND COALESCE("corpNm", '') !~ '{COMPANY_FORM_PATTERN}'
             AND COALESCE("corpNm", '') !~ '{COOP_EXEMPT_PATTERN}'
             THEN FALSE
        -- 조합 코드로 등기된 영리 주체 (영농·영어조합법인, 특수은행)
        WHEN substr(crno, 5, 2) IN {_code_list(COOP_CRNO_CODES)} THEN TRUE
        -- 등기상 회사(주식/유한/합자/합명/외국): 이름 규칙 오폭을 구제
        -- (예: 농업회사법인(주)가 corpDcdNm='기타'로 제외되던 2,184건)
        WHEN substr(crno, 5, 2) IN {_code_list(COMPANY_CRNO_CODES)} THEN TRUE
        -- 코드가 불명확한 나머지는 기존 이름/업종/구분 규칙으로 판정
        ELSE NOT (
            COALESCE("corpDcdNm", '') IN {_DCD_SQL}
            OR COALESCE("sicNm", '') ~ '{NONPROFIT_SIC_PATTERN}'
            OR COALESCE("corpNm", '') ~ '{NONPROFIT_NAME_STRONG_PATTERN}'
            OR (
                COALESCE("corpNm", '') ~ '{NONPROFIT_NAME_GUARDED_PATTERN}'
                AND COALESCE("corpNm", '') !~ '{COMPANY_FORM_PATTERN}'
            )
            OR (
                COALESCE("corpNm", '') LIKE '%조합%'
                AND COALESCE("corpNm", '') !~ '{COMPANY_FORM_PATTERN}'
            )
        )
    END AS is_for_profit,
    CURRENT_DATE
FROM public.preprocessed
ON CONFLICT (crno) DO UPDATE SET
    is_for_profit = EXCLUDED.is_for_profit,
    verified_at = EXCLUDED.verified_at;
"""
