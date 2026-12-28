/** 기업 목록·집계의 형식과 불러오기. 서버의 dashboard/queries.py와 짝이다. */
import {
  isStatic,
  readFile,
  requestApi,
  staticCompanyPage,
  staticFinancialHistory,
} from "./data-source";
import { UNKNOWN } from "./format";

export type Contact = { type: string; value: string };

export type FinancialSummary = {
  base_date?: string;
  business_year?: number;
  statement_code?: string;
  statement_type?: string;
  sales?: string;
  operating_profit?: string;
  net_income?: string;
  total_assets?: string;
  total_debt?: string;
  total_equity?: string;
  operating_profit_margin?: string;
  debt_ratio?: string;
  /** 직전 연도 값. 목록의 전년 대비 표시에 쓴다 */
  prev_sales?: string;
  prev_operating_profit?: string;
};

export type FinancialHistoryEntry = {
  year: number;
  base_date?: string;
  statement_code?: string;
  statement_type?: string;
  sales?: number | null;
  operating_profit?: number | null;
  net_income?: number | null;
  total_assets?: number | null;
  total_debt?: number | null;
  total_equity?: number | null;
  operating_profit_margin?: number | null;
  debt_ratio?: number | null;
};

export type Company = {
  /** 법인등록번호 */
  id: string;
  status?: string;
  company_name?: string;
  owner?: string;
  registered_address?: string;
  sido?: string;
  /** 필터에 쓰는 시군구. 목록에 없는 이름이면 빈 문자열 */
  district?: string;
  industry?: string;
  industry_group?: string;
  business_overview?: string;
  homepage?: string;
  contacts?: Contact[];
  scale?: {
    revenue?: string;
    employee_count?: string;
    employee_band?: string;
    company_type?: string;
    group?: string;
  };
  financials?: FinancialSummary | null;
  update_time?: string;
  flags?: Record<string, boolean>;
};

/* ---------------- 이름표 ---------------- */

export const statusLabels: Record<string, string> = {
  success: "성공",
  check: "확인 필요",
  failed: "실패",
  unknown: UNKNOWN,
};

export const contactLabels: Record<string, string> = {
  phone_number: "전화",
  fax_number: "팩스",
  email: "이메일",
  sns: "SNS",
};

export const scaleGroups = ["중소기업", "중견기업", "대기업", "스타트업", UNKNOWN];

export const employeeBandLabels: Record<string, string> = {
  "1-9": "1–9명",
  "10-49": "10–49명",
  "50-99": "50–99명",
  "100-299": "100–299명",
  "300+": "300명 이상",
  unknown: UNKNOWN,
};

/* ---------------- 필터 ---------------- */

/** 같은 항목 안에서는 OR, 항목 사이는 AND. 빈 배열이면 그 항목은 제한하지 않는다. */
export type Filters = {
  query: string;
  region: string[];
  district: string[];
  industry: string[];
  scale: string[];
  status: string[];
  contact: string[];
  employees: string[];
};

export const defaultFilters: Filters = {
  query: "",
  region: [],
  district: [],
  industry: [],
  scale: [],
  status: [],
  contact: [],
  employees: [],
};

/* ---------------- 집계 ---------------- */

export type AggRow = { key: string; count: number };

export type Stats = {
  /** 자료마다 기준 시점이 다르다: 수집 시각 / 기업 목록 정리일 / 가장 최근 재무 기준일 */
  data_dates: { crawled: string; registry: string; financial: string };
  total: number;
  region: AggRow[];
  industry: AggRow[];
  scale: AggRow[];
  status: AggRow[];
  employees: AggRow[];
  districts: Record<string, AggRow[]>;
  region_industry: Record<string, AggRow[]>;
  flags: Record<
    "has_homepage" | "has_phone" | "has_fax" | "has_email" | "has_sns" | "has_email_or_sns",
    number
  >;
  /** 전화·이메일·SNS 중 하나라도 있는 기업 수 */
  contactable: number;
  with_financials: number;
  check_count: number;
};

/** 앱을 그리기 전에 main.tsx가 한 번 채운다. 불러오지 못했으면 loadError에 이유가 남는다. */
export let stats: Stats = {
  data_dates: { crawled: "", registry: "", financial: "" },
  total: 0,
  region: [],
  industry: [],
  scale: [],
  status: [],
  employees: [],
  districts: {},
  region_industry: {},
  flags: {
    has_homepage: 0,
    has_phone: 0,
    has_fax: 0,
    has_email: 0,
    has_sns: 0,
    has_email_or_sns: 0,
  },
  contactable: 0,
  with_financials: 0,
  check_count: 0,
};
export let loadError = "";

export async function loadStats(): Promise<void> {
  try {
    stats = await (isStatic ? readFile<Stats>("stats") : requestApi<Stats>("stats"));
  } catch (error) {
    console.error("Failed to load stats", error);
    loadError = error instanceof Error ? error.message : String(error);
  }
}

export const districtAgg = (region: string): AggRow[] => stats.districts[region] ?? [];

/** 그 지역에서 고를 수 있는 시군구 이름 (가나다순) */
export const districtNames = (region: string): string[] =>
  districtAgg(region)
    .map((row) => row.key)
    .filter((name) => name !== UNKNOWN)
    .sort(new Intl.Collator("ko-KR").compare);

export const regionIndustryAgg = (region: string): AggRow[] => stats.region_industry[region] ?? [];

/* ---------------- 목록·상세 ---------------- */

export type CompanyPage = { total: number; companies: Company[] };

export function fetchCompanyPage(
  filters: Filters,
  sort: string,
  page: number,
  pageSize: number,
  signal?: AbortSignal,
): Promise<CompanyPage> {
  if (isStatic) return staticCompanyPage(filters, sort, page, pageSize);
  const search = new URLSearchParams({ sort, page: String(page), page_size: String(pageSize) });
  for (const [key, value] of Object.entries(filters)) {
    if (Array.isArray(value)) for (const item of value) search.append(key, item);
    else if (value.trim()) search.set(key, value.trim());
  }
  return requestApi<CompanyPage>(`companies?${search}`, { signal });
}

const historyCache = new Map<string, Promise<FinancialHistoryEntry[]>>();

/** 연도별 재무. 실패하면 빈 목록을 돌려주고 다음에 다시 시도한다. */
export function fetchFinancialHistory(crno: string): Promise<FinancialHistoryEntry[]> {
  let request = historyCache.get(crno);
  if (!request) {
    request = (
      isStatic
        ? staticFinancialHistory(crno)
        : requestApi<{ entries: FinancialHistoryEntry[] }>(
            `companies/${encodeURIComponent(crno)}/financial-history`,
          ).then((payload) => payload.entries)
    ).catch(() => {
      historyCache.delete(crno);
      return [];
    });
    historyCache.set(crno, request);
  }
  return request;
}
