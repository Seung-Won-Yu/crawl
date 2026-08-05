BEGIN;

CREATE TABLE IF NOT EXISTS raws (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    "crno" TEXT,
    "corpNm" TEXT,
    "corpEnsnNm" TEXT,
    "enpPbanCmpyNm" TEXT,
    "enpRprFnm" TEXT,
    "corpRegMrktDcd" TEXT,
    "corpRegMrktDcdNm" TEXT,
    "corpDcd" TEXT,
    "corpDcdNm" TEXT,
    "bzno" TEXT,
    "enpOzpno" TEXT,
    "enpBsadr" TEXT,
    "enpDtadr" TEXT,
    "enpHmpgUrl" TEXT,
    "enpTlno" TEXT,
    "enpFxno" TEXT,
    "sicNm" TEXT,
    "enpEstbDt" TEXT,
    "enpStacMm" TEXT,
    "enpXchgLstgDt" TEXT,
    "enpXchgLstgAbolDt" TEXT,
    "enpKosdaqLstgDt" TEXT,
    "enpKosdaqLstgAbolDt" TEXT,
    "enpKrxLstgDt" TEXT,
    "enpKrxLstgAbolDt" TEXT,
    "smenpYn" TEXT,
    "enpMntrBnkNm" TEXT,
    "enpEmpeCnt" TEXT,
    "empeAvgCnwkTermCtt" TEXT,
    "enpPn1AvgSlryAmt" TEXT,
    "actnAudpnNm" TEXT,
    "audtRptOpnnCtt" TEXT,
    "enpMainBizNm" TEXT,
    "fssCorpUnqNo" TEXT,
    "fssCorpChgDtm" TEXT,
    "fstOpegDt" DATE,
    "lastOpegDt" DATE
);

CREATE TABLE IF NOT EXISTS preprocessed (
    "crno" VARCHAR(13) PRIMARY KEY,
    "corpNm" TEXT,
    "corpEnsnNm" TEXT,
    "enpPbanCmpyNm" TEXT,
    "enpRprFnm" TEXT,
    "corpRegMrktDcd" VARCHAR(20),
    "corpRegMrktDcdNm" TEXT,
    "corpDcd" VARCHAR(20),
    "corpDcdNm" TEXT,
    "bzno" VARCHAR(20),
    "enpOzpno" VARCHAR(10),
    "enpBsadr" TEXT,
    "enpDtadr" TEXT,
    "enpHmpgUrl" TEXT,
    "enpTlno" VARCHAR(50),
    "enpFxno" VARCHAR(50),
    "sicNm" TEXT,
    "enpEstbDt" DATE,
    "enpStacMm" VARCHAR(2),
    "enpXchgLstgDt" DATE,
    "enpXchgLstgAbolDt" DATE,
    "enpKosdaqLstgDt" DATE,
    "enpKosdaqLstgAbolDt" DATE,
    "enpKrxLstgDt" DATE,
    "enpKrxLstgAbolDt" DATE,
    "smenpYn" CHAR(1),
    "enpMntrBnkNm" TEXT,
    "enpEmpeCnt" INTEGER,
    "empeAvgCnwkTermCtt" TEXT,
    "enpPn1AvgSlryAmt" NUMERIC(20, 2),
    "actnAudpnNm" TEXT,
    "audtRptOpnnCtt" TEXT,
    "enpMainBizNm" TEXT,
    "fssCorpUnqNo" VARCHAR(30),
    "fssCorpChgDtm" TIMESTAMP,
    "fstOpegDt" DATE,
    "lastOpegDt" DATE,
    "verified_at" DATE,
    -- 파생 컬럼: rebuild_database_streaming.py가 재구축 시 채운다
    "bzno_shared" BOOLEAN,          -- 같은 bzno를 쓰는 crno가 2개 이상 (조직변경 의심)
    "corpNm_norm" TEXT,             -- 회사형태/공백/특수문자 제거한 매칭 키
    "enpTlno_norm" VARCHAR(20),     -- 숫자만, 마스킹·가짜번호는 NULL
    "enpFxno_norm" VARCHAR(20),
    "enpHmpgUrl_norm" TEXT          -- 쓰레기값('없음', '-', 'n/a' 등)은 NULL
);

CREATE INDEX IF NOT EXISTS preprocessed_bzno_idx ON preprocessed ("bzno");
CREATE INDEX IF NOT EXISTS preprocessed_corpnm_norm_idx ON preprocessed ("corpNm_norm");

CREATE TABLE IF NOT EXISTS profit_status (
    "crno" VARCHAR(13) PRIMARY KEY,
    "is_for_profit" BOOLEAN,
    "verified_at" DATE,
    CONSTRAINT profit_status_crno_preprocessed
        FOREIGN KEY ("crno") REFERENCES preprocessed ("crno")
        ON UPDATE CASCADE ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS company_status (
    "crno" VARCHAR(13) PRIMARY KEY,
    status TEXT,
    checked_at DATE,
    CONSTRAINT status_preprocessed_crno
        FOREIGN KEY ("crno") REFERENCES preprocessed ("crno")
        ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS companies (
    "crno" VARCHAR(13) PRIMARY KEY,
    owner TEXT,
    company_name TEXT,
    industry TEXT,
    company_address TEXT,
    business_description TEXT,
    homepage TEXT,
    company_type TEXT,
    employee_count TEXT,
    revenue TEXT,
    update_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status TEXT,
    CONSTRAINT companies_crno_preprocessed
        FOREIGN KEY ("crno") REFERENCES preprocessed ("crno")
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT companies_status_check
        CHECK (status IS NULL OR status IN ('SUCCESS', 'FAILED', 'CHECK'))
);

CREATE TABLE IF NOT EXISTS contacts (
    contacts_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    "crno" VARCHAR(13) NOT NULL,
    contact_type VARCHAR(30) NOT NULL,
    contact_value TEXT NOT NULL,
    CONSTRAINT contacts_crno_preprocessed
        FOREIGN KEY ("crno") REFERENCES preprocessed ("crno")
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT uq_contacts_crno_type_value
        UNIQUE ("crno", contact_type, contact_value)
);

COMMIT;
