-- 크롤링 대상 선정 뷰: 계속사업자이면서 영리 기업만 노출한다.
-- 실측(2026-08): preprocessed 708,786 -> 약 37.3만 (폐업/휴업/NoBizNo/비영리 제외).
-- 같은 bzno를 공유하는 crno들(조직변경: 주식회사 -> 유한회사 등)은 최신
-- lastOpegDt 기준 대표 1개만 노출해 같은 사업자를 두 번 크롤하지 않는다.
-- 크롤러(run_saramin_parallel_from_db.py, run_pipeline_from_db.py)가 이 뷰를
-- 기본 소스로 사용한다. 전체 대상이 필요하면 --no-status-filter를 사용한다.
--
-- 적용: restore_local_database.py 실행 후 이 파일을 postgres 계정으로 적용한다.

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
