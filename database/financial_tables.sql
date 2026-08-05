CREATE TABLE IF NOT EXISTS public.financial_statements_raw (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    statement_type TEXT,
    bas_dt TEXT,
    crno TEXT,
    biz_year TEXT,
    fncl_dcd TEXT,
    fncl_dcd_nm TEXT,
    acit_id TEXT,
    acit_nm TEXT,
    enp_sale_amt TEXT,
    enp_bzop_pft TEXT,
    icls_pal_clc_amt TEXT,
    enp_crtm_npf TEXT,
    enp_tast_amt TEXT,
    enp_tdbt_amt TEXT,
    enp_tcpt_amt TEXT,
    enp_cptl_amt TEXT,
    fncl_debt_rto TEXT,
    thqr_acit_amt TEXT,
    crtm_acit_amt TEXT,
    lsqt_acit_amt TEXT,
    pvtr_acit_amt TEXT,
    bpvtr_acit_amt TEXT,
    cur_cd TEXT
);

CREATE INDEX IF NOT EXISTS idx_financial_statements_raw_crno
    ON public.financial_statements_raw (crno);

CREATE INDEX IF NOT EXISTS idx_financial_statements_raw_type_date
    ON public.financial_statements_raw (statement_type, bas_dt);

-- 기업·연도별 요약재무 정제본.
-- 선택 규칙(유일한 정의처 — latest/API에서 재구현 금지):
--   statement_type='summary'만 사용, (crno, biz_year)당 1건.
--   fncl_dcd 우선순위 110(연결) → 120(개별) → 999(기타),
--   동일 코드 여러 건이면 bas_dt 최신, 마지막 동률은 id DESC.
--   핵심 수치(매출·영업이익·순이익·총자산)가 전부 NULL인 연도는 제외.
CREATE TABLE IF NOT EXISTS public.company_financial_summary_yearly (
    crno TEXT NOT NULL,
    biz_year INTEGER NOT NULL,
    bas_dt TEXT,
    fncl_dcd TEXT,
    fncl_dcd_nm TEXT,
    enp_sale_amt NUMERIC,
    enp_bzop_pft NUMERIC,
    enp_crtm_npf NUMERIC,
    enp_tast_amt NUMERIC,
    enp_tdbt_amt NUMERIC,
    enp_tcpt_amt NUMERIC,
    operating_profit_margin NUMERIC,
    fncl_debt_rto NUMERIC,
    PRIMARY KEY (crno, biz_year)
);

CREATE TABLE IF NOT EXISTS public.company_financial_summary_latest (
    crno TEXT PRIMARY KEY,
    bas_dt TEXT,
    biz_year INTEGER,
    fncl_dcd TEXT,
    fncl_dcd_nm TEXT,
    enp_sale_amt NUMERIC,
    enp_bzop_pft NUMERIC,
    enp_crtm_npf NUMERIC,
    enp_tast_amt NUMERIC,
    enp_tdbt_amt NUMERIC,
    enp_tcpt_amt NUMERIC,
    operating_profit_margin NUMERIC,
    fncl_debt_rto NUMERIC
);

COMMENT ON TABLE public.financial_statements_raw IS
    '금융위원회 기업 재무정보 API 전체 원본';
COMMENT ON TABLE public.company_financial_summary_yearly IS
    '기업·연도별 요약재무 정제본 (연도별 조회 API 소스, load_financial_postgres.py가 재생성)';
COMMENT ON TABLE public.company_financial_summary_latest IS
    '기업별 최신 연도 요약재무 (yearly에서 파생 — 별도 선택 규칙 없음)';
