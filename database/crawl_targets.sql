-- 수집 대상 뷰: 영업 중(계속사업자)인 영리 기업. 2026-08 기준 약 37만 개.
-- 같은 사업자번호를 여러 법인이 쓰면(주식회사 -> 유한회사 등) 가장 최근에 바뀐
-- 하나만 넣어 같은 회사를 두 번 수집하지 않는다.
-- crawling/targets.py가 읽고, restore_local_database.py가 만든다.

CREATE OR REPLACE VIEW public.crawl_targets AS
SELECT p.*
FROM public.preprocessed AS p
JOIN public.company_status AS s ON s.crno = p.crno
JOIN public.profit_status AS f ON f.crno = p.crno
WHERE s.status = '계속사업자'
  AND f.is_for_profit
  AND (
    NOT COALESCE(p.bzno_shared, FALSE)
    OR p.crno = (
        SELECT p2.crno
        FROM public.preprocessed AS p2
        JOIN public.company_status AS s2 ON s2.crno = p2.crno
        JOIN public.profit_status AS f2 ON f2.crno = p2.crno
        WHERE p2.bzno = p.bzno
          AND s2.status = '계속사업자'
          AND f2.is_for_profit
        ORDER BY p2."lastOpegDt" DESC NULLS LAST, p2.crno DESC
        LIMIT 1
    )
  );

GRANT SELECT ON public.crawl_targets TO db_crawler;
GRANT SELECT ON public.crawl_targets TO db_uploader;
