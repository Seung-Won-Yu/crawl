-- 대시보드 목록·집계용 캐시. companies/contacts/재무 요약에서 계산한 값만 담는다.
-- 원본이 아니므로 지워도 `python -m dashboard.facets --full`로 다시 채울 수 있다.
CREATE TABLE IF NOT EXISTS public.company_facets (
    crno VARCHAR(13) PRIMARY KEY,
    sort_name TEXT NOT NULL DEFAULT '',
    region TEXT NOT NULL DEFAULT '미확인',
    district TEXT NOT NULL DEFAULT '',
    industry_group TEXT NOT NULL DEFAULT '미확인',
    scale_group TEXT NOT NULL DEFAULT '',
    employee_band TEXT NOT NULL DEFAULT 'unknown',
    employee_count INTEGER,
    status TEXT NOT NULL DEFAULT 'unknown',
    has_homepage BOOLEAN NOT NULL DEFAULT FALSE,
    has_phone BOOLEAN NOT NULL DEFAULT FALSE,
    has_fax BOOLEAN NOT NULL DEFAULT FALSE,
    has_email BOOLEAN NOT NULL DEFAULT FALSE,
    has_sns BOOLEAN NOT NULL DEFAULT FALSE,
    has_financials BOOLEAN NOT NULL DEFAULT FALSE,
    search_text TEXT NOT NULL DEFAULT '',
    reg_digits TEXT NOT NULL DEFAULT '',
    source_update_at TIMESTAMPTZ,
    sales NUMERIC
);

CREATE INDEX IF NOT EXISTS company_facets_name_idx
    ON public.company_facets (sort_name, crno);
CREATE INDEX IF NOT EXISTS company_facets_region_idx
    ON public.company_facets (region, district, sort_name, crno);
CREATE INDEX IF NOT EXISTS company_facets_industry_idx
    ON public.company_facets (industry_group, sort_name, crno);
CREATE INDEX IF NOT EXISTS company_facets_updated_idx
    ON public.company_facets (source_update_at DESC NULLS LAST, sort_name, crno);
CREATE INDEX IF NOT EXISTS company_facets_sales_idx
    ON public.company_facets (sales DESC NULLS LAST, sort_name, crno);

-- 회사명 부분 검색용. pg_trgm이 없는 설치에서는 인덱스 없이 검색한다.
DO $$
BEGIN
    CREATE EXTENSION IF NOT EXISTS pg_trgm;
    CREATE INDEX IF NOT EXISTS company_facets_search_idx
        ON public.company_facets USING gin (search_text gin_trgm_ops);
EXCEPTION WHEN OTHERS THEN
    RAISE NOTICE 'pg_trgm을 쓸 수 없어 검색 인덱스를 만들지 않았습니다: %', SQLERRM;
END $$;

GRANT SELECT, INSERT, UPDATE, DELETE ON public.company_facets TO db_crawler;
GRANT ALL ON public.company_facets TO db_uploader;
