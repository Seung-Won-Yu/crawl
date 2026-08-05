import {
  companiesUrl,
  financialHistoryApiUrl,
  financialManifestUrl,
  financialShardUrl,
  isStaticDataMode,
} from "./data-source";

export type Contact = {
  name?: string;
  role?: string;
  type: string;
  value: string;
};

export type UrlEntry = { type?: string; value?: string };

export type Evidence = { field?: string; source?: string; source_url?: string };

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
  /** 직전 연도(비교용) — 목록 YoY 칩 계산에 사용 */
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
  id: string;
  status?: string;
  company_name?: string;
  business_registration_number?: string;
  owner?: string;
  registered_address?: string;
  sido?: string;
  sigungu?: string;
  industry?: string;
  industry_group?: string;
  business_overview?: string;
  homepage?: string;
  representative?: { name?: string; role?: string };
  contacts?: Contact[];
  scale?: { revenue?: string; employee_count?: string; company_type?: string };
  financials?: FinancialSummary | null;
  url_map?: UrlEntry[];
  field_evidence?: Evidence[];
  source_summary?: string[];
  update_time?: string;
  flags?: Record<string, boolean>;
  _search?: string;
};

export type DashboardData = {
  generated_at?: string;
  companies?: Company[];
};

declare global {
  interface Window {
    COMPANY_DASHBOARD_DATA?: DashboardData;
  }
}

export let dashboardData: DashboardData = {};
export let companies: Company[] = [];
export let hasData = false;
// API 호출 자체가 실패했을 때만 true — "0건 정상 응답"(hasData=false)과 구분한다.
// 수집 초기화 직후처럼 DB가 비어 있어도 데이터 수집 화면은 열려야 한다.
export let loadFailed = false;

export function markLoadFailed() {
  loadFailed = true;
}

const collator = new Intl.Collator("ko-KR");
export const byLocale = (a?: string, b?: string) =>
  collator.compare(String(a ?? ""), String(b ?? ""));

const numberFormat = new Intl.NumberFormat("ko-KR");
export const formatNumber = (value: number) => numberFormat.format(value || 0);

export const formatFinancialAmount = (value?: string | null) => {
  const text = String(value ?? "").trim();
  if (!text) return UNKNOWN;
  const match = text.match(/^(-?)(\d+)(?:\.(\d+))?$/);
  if (!match) return text;
  const [, sign, integer, decimal] = match;
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}${grouped}${decimal ? `.${decimal}` : ""}원`;
};

export const toFiniteNumber = (value?: string | number | null): number | null => {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  const text = String(value ?? "").trim();
  if (!text) return null;
  const number = Number(text);
  return Number.isFinite(number) ? number : null;
};

/** 원 단위 금액을 조/억/만 단위로 축약 (예: 128_400_000_000 → "1,284억") */
export const formatKoreanMoney = (value?: number | null, withUnit = true): string => {
  if (value == null || !Number.isFinite(value)) return UNKNOWN;
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);
  const suffix = withUnit ? "원" : "";
  const JO = 1_0000_0000_0000;
  const EOK = 1_0000_0000;
  const MAN = 1_0000;
  if (abs >= JO) {
    const jo = abs / JO;
    return `${sign}${jo >= 100 ? numberFormat.format(Math.round(jo)) : jo.toFixed(1)}조${suffix}`;
  }
  if (abs >= EOK) {
    const eok = abs / EOK;
    return `${sign}${eok >= 100 ? numberFormat.format(Math.round(eok)) : eok.toFixed(1)}억${suffix}`;
  }
  if (abs >= MAN) {
    return `${sign}${numberFormat.format(Math.round(abs / MAN))}만${suffix}`;
  }
  return `${sign}${numberFormat.format(Math.round(abs))}${withUnit ? "원" : ""}`;
};

/** 전년 대비 증감률(%) — 기준값이 0이거나 없으면 null */
export const yoyChange = (current?: number | null, previous?: number | null): number | null => {
  if (current == null || previous == null || previous === 0) return null;
  return ((current - previous) / Math.abs(previous)) * 100;
};

/* ---------------- financial history (lazy fetch, module cache) ---------------- */

const financialHistoryCache = new Map<string, Promise<FinancialHistoryEntry[]>>();

type FinancialManifest = {
  companies?: Record<string, string>;
};

type FinancialShard = {
  entries?: Record<string, FinancialHistoryEntry[]>;
};

let financialManifestRequest: Promise<FinancialManifest> | null = null;
const financialShardCache = new Map<string, Promise<FinancialShard>>();

function fetchStaticFinancialHistory(crno: string): Promise<FinancialHistoryEntry[]> {
  financialManifestRequest ??= fetch(financialManifestUrl(), {
    headers: { Accept: "application/json" },
  }).then((response) => {
    if (!response.ok) throw new Error(`financial manifest ${response.status}`);
    return response.json() as Promise<FinancialManifest>;
  });

  return financialManifestRequest.then((manifest) => {
    const filename = manifest.companies?.[crno];
    if (!filename) return [];
    let shardRequest = financialShardCache.get(filename);
    if (!shardRequest) {
      shardRequest = fetch(financialShardUrl(filename), {
        headers: { Accept: "application/json" },
      }).then((response) => {
        if (!response.ok) throw new Error(`financial shard ${response.status}`);
        return response.json() as Promise<FinancialShard>;
      });
      financialShardCache.set(filename, shardRequest);
    }
    return shardRequest.then((shard) => {
      const entries = shard.entries?.[crno];
      return Array.isArray(entries) ? entries : [];
    });
  });
}

export function fetchFinancialHistory(crno: string): Promise<FinancialHistoryEntry[]> {
  const key = crno.trim();
  if (!key) return Promise.resolve([]);
  const cached = financialHistoryCache.get(key);
  if (cached) return cached;
  const request = (isStaticDataMode
    ? fetchStaticFinancialHistory(key)
    : fetch(financialHistoryApiUrl(key), {
        headers: { Accept: "application/json" },
      })
    .then((response) => {
      if (!response.ok) throw new Error(`financial history ${response.status}`);
      return response.json() as Promise<{ entries?: FinancialHistoryEntry[] }>;
    })
    .then((payload) => (Array.isArray(payload.entries) ? payload.entries : [])))
    .catch(() => {
      financialHistoryCache.delete(key);
      return [] as FinancialHistoryEntry[];
    });
  financialHistoryCache.set(key, request);
  return request;
}

export const formatFinancialRatio = (value?: string | null) => {
  const text = String(value ?? "").trim();
  if (!text) return UNKNOWN;
  const number = Number(text);
  return Number.isFinite(number) ? `${number.toFixed(2)}%` : text;
};

export const formatFinancialDate = (value?: string | null) => {
  const text = String(value ?? "").trim();
  return /^\d{8}$/.test(text)
    ? `${text.slice(0, 4)}.${text.slice(4, 6)}.${text.slice(6, 8)}`
    : compact(text);
};

export const formatShare = (count: number, total: number) =>
  total > 0 ? `${((count / total) * 100).toFixed(1)}%` : "0%";

export const compact = (value?: string | null, fallback = "-") => {
  const text = String(value ?? "").trim();
  return text || fallback;
};

export const statusLabels: Record<string, string> = {
  success: "성공",
  check: "확인 필요",
  failed: "실패",
  unknown: "미확인",
};

export const contactLabels: Record<string, string> = {
  phone_number: "전화",
  fax_number: "팩스",
  email: "이메일",
  sns: "SNS",
};

export const urlLabels: Record<string, string> = {
  product: "제품",
  business_sector: "사업분야",
  certification: "인증",
  facility: "시설",
  customer_support: "고객지원",
  recruitment: "채용",
  news: "뉴스",
  ir: "IR",
  pdf: "PDF",
  example: "기타",
};

export const UNKNOWN = "미확인";
export const scaleGroups = ["중소기업", "중견기업", "대기업", "스타트업", UNKNOWN];

export const subregionsByRegion: Record<string, string[]> = {
  서울특별시: [
    "강남구", "강동구", "강북구", "강서구", "관악구", "광진구", "구로구", "금천구", "노원구",
    "도봉구", "동대문구", "동작구", "마포구", "서대문구", "서초구", "성동구", "성북구",
    "송파구", "양천구", "영등포구", "용산구", "은평구", "종로구", "중구", "중랑구",
  ],
  부산광역시: ["중구", "서구", "동구", "영도구", "부산진구", "동래구", "남구", "북구", "해운대구", "사하구", "금정구", "강서구", "연제구", "수영구", "사상구", "기장군"],
  대구광역시: ["중구", "동구", "서구", "남구", "북구", "수성구", "달서구", "달성군", "군위군"],
  인천광역시: ["중구", "동구", "미추홀구", "연수구", "남동구", "부평구", "계양구", "서구", "강화군", "옹진군"],
  광주광역시: ["광산구", "남구", "동구", "북구", "서구"],
  대전광역시: ["동구", "중구", "서구", "유성구", "대덕구"],
  울산광역시: ["중구", "남구", "동구", "북구", "울주군"],
  세종특별자치시: ["조치원읍", "연기면", "연동면", "부강면", "금남면", "장군면", "연서면", "전의면", "전동면", "소정면", "한솔동", "새롬동", "나성동", "다정동", "도담동", "어진동", "해밀동", "아름동", "종촌동", "고운동", "소담동", "반곡동", "보람동", "대평동"],
  경기도: ["수원시", "성남시", "고양시", "용인시", "부천시", "안산시", "안양시", "남양주시", "화성시", "평택시", "의정부시", "시흥시", "파주시", "김포시", "광명시", "광주시", "군포시", "이천시", "오산시", "하남시", "양주시", "구리시", "안성시", "포천시", "의왕시", "여주시", "동두천시", "과천시", "가평군", "양평군", "연천군"],
  강원특별자치도: ["춘천시", "원주시", "강릉시", "동해시", "태백시", "속초시", "삼척시", "홍천군", "횡성군", "영월군", "평창군", "정선군", "철원군", "화천군", "양구군", "인제군", "고성군", "양양군"],
  강원도: ["춘천시", "원주시", "강릉시", "동해시", "태백시", "속초시", "삼척시", "홍천군", "횡성군", "영월군", "평창군", "정선군", "철원군", "화천군", "양구군", "인제군", "고성군", "양양군"],
  충청북도: ["청주시", "충주시", "제천시", "보은군", "옥천군", "영동군", "증평군", "진천군", "괴산군", "음성군", "단양군"],
  충청남도: ["천안시", "공주시", "보령시", "아산시", "서산시", "논산시", "계룡시", "당진시", "금산군", "부여군", "서천군", "청양군", "홍성군", "예산군", "태안군"],
  전북특별자치도: ["전주시", "군산시", "익산시", "정읍시", "남원시", "김제시", "완주군", "진안군", "무주군", "장수군", "임실군", "순창군", "고창군", "부안군"],
  전라북도: ["전주시", "군산시", "익산시", "정읍시", "남원시", "김제시", "완주군", "진안군", "무주군", "장수군", "임실군", "순창군", "고창군", "부안군"],
  전남광주통합특별시: [],
  전라남도: ["목포시", "여수시", "순천시", "나주시", "광양시", "담양군", "곡성군", "구례군", "고흥군", "보성군", "화순군", "장흥군", "강진군", "해남군", "영암군", "무안군", "함평군", "영광군", "장성군", "완도군", "진도군", "신안군"],
  경상북도: ["포항시", "경주시", "김천시", "안동시", "구미시", "영주시", "영천시", "상주시", "문경시", "경산시", "의성군", "청송군", "영양군", "영덕군", "청도군", "고령군", "성주군", "칠곡군", "예천군", "봉화군", "울진군", "울릉군"],
  경상남도: ["창원시", "진주시", "통영시", "사천시", "김해시", "밀양시", "거제시", "양산시", "의령군", "함안군", "창녕군", "고성군", "남해군", "하동군", "산청군", "함양군", "거창군", "합천군"],
  제주특별자치도: ["제주시", "서귀포시"],
  제주도: ["제주시", "서귀포시"],
};

export function scaleGroup(value?: string | null): string {
  const text = String(value ?? "").trim();
  if (!text || text === "-" || text === UNKNOWN) return "";
  if (text.includes("스타트업")) return "스타트업";
  if (text.includes("대기업")) return "대기업";
  if (text.includes("중견")) return "중견기업";
  if (text.includes("중소") || text.includes("소기업") || text.includes("중기업")) return "중소기업";
  return "";
}

export const regionValue = (row: Company) => String(row.sido ?? "").trim() || UNKNOWN;

export const knownSubregions = (region: string) => subregionsByRegion[region] ?? [];

export const supportsSubregionFilter = (region: string) =>
  Array.isArray(subregionsByRegion[region]) && subregionsByRegion[region].length > 0;

function parseSubregionFromAddress(address: string | undefined, region: string) {
  const text = String(address ?? "").replace(/\s+/g, " ").trim();
  if (!text) return "";
  return knownSubregions(region).find((subregion) => text.includes(subregion)) ?? "";
}

export function districtValue(row: Company): string {
  const region = regionValue(row);
  const raw = String(row.sigungu ?? "").trim();
  if (knownSubregions(region).includes(raw)) return raw;
  return parseSubregionFromAddress(row.registered_address, region) || "";
}

export const isLinkUrl = (value?: string) =>
  /^(https?:|mailto:|tel:)/i.test(String(value ?? ""));

/* ---------------- 직원수 ---------------- */

/** "22,404 명" · "5명" 등 원문 문자열에서 직원수 숫자 추출 */
export function employeeCountOf(row: Company): number | null {
  const match = String(row.scale?.employee_count ?? "").match(/\d[\d,]*/);
  if (!match) return null;
  const count = Number(match[0].replace(/,/g, ""));
  return Number.isFinite(count) ? count : null;
}

export type EmployeeBand = { key: string; label: string; min: number; max: number };

export const employeeBands: EmployeeBand[] = [
  { key: "1-9", label: "1–9명", min: 1, max: 9 },
  { key: "10-49", label: "10–49명", min: 10, max: 49 },
  { key: "50-99", label: "50–99명", min: 50, max: 99 },
  { key: "100-299", label: "100–299명", min: 100, max: 299 },
  { key: "300+", label: "300명 이상", min: 300, max: Number.POSITIVE_INFINITY },
];

/* ---------------- filters ---------------- */

/* 필터는 항목마다 여러 값을 담는다 — 같은 항목 안에서는 OR, 항목 사이는 AND.
   빈 배열이면 그 항목은 제한하지 않는다(= 전체). */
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

/** 선택된 값이 없으면 통과, 있으면 그중 하나와 일치해야 통과 */
const anyOf = (selected: string[], value: string) =>
  selected.length === 0 || selected.includes(value);

/** 통합 검색: 회사명 · 대표자명 · 등록번호(법인등록번호/사업자번호 — 숫자만 비교) */
export function matchesQuery(row: Company, rawQuery: string): boolean {
  const query = rawQuery.trim().toLowerCase();
  if (!query) return true;
  if (String(row.company_name ?? "").toLowerCase().includes(query)) return true;
  if (String(row.owner ?? "").toLowerCase().includes(query)) return true;
  // 하이픈/공백 섞인 번호 입력 허용: 숫자만 추출해 부분 일치 (오탐 방지로 4자리 이상)
  const digits = query.replace(/\D/g, "");
  if (digits.length >= 4) {
    const registrationNumber = String(row.business_registration_number ?? "").replace(/\D/g, "");
    if (registrationNumber.includes(digits)) return true;
  }
  return false;
}

export function matchesFilters(row: Company, filters: Filters): boolean {
  if (!matchesQuery(row, filters.query)) return false;
  if (!anyOf(filters.region, regionValue(row))) return false;
  if (!anyOf(filters.district, districtValue(row))) return false;
  if (!anyOf(filters.industry, row.industry_group || UNKNOWN)) return false;
  if (!anyOf(filters.scale, scaleGroup(row.scale?.company_type) || UNKNOWN)) return false;
  if (!anyOf(filters.status, row.status ?? "")) return false;
  if (filters.contact.length > 0) {
    const has = Boolean(row.flags?.has_email) || Boolean(row.flags?.has_sns);
    if (!anyOf(filters.contact, has ? "has" : "none")) return false;
  }
  if (filters.employees.length > 0) {
    const count = employeeCountOf(row);
    // 선택한 구간 중 하나라도 들어맞으면 통과
    const hit = filters.employees.some((key) => {
      if (key === "unknown") return count == null;
      const band = employeeBands.find((item) => item.key === key);
      return Boolean(band) && count != null && count >= band!.min && count <= band!.max;
    });
    if (!hit) return false;
  }
  return true;
}

/* ---------------- aggregates (static data → computed once) ---------------- */

export type AggRow = { key: string; count: number };

function countBy(fn: (row: Company) => string): AggRow[] {
  const map = new Map<string, number>();
  for (const row of companies) {
    const key = fn(row) || UNKNOWN;
    map.set(key, (map.get(key) ?? 0) + 1);
  }
  return [...map.entries()]
    .map(([key, count]) => ({ key, count }))
    .sort((a, b) => b.count - a.count || byLocale(a.key, b.key));
}

export let totalCompanies = 0;
export let regionAgg: AggRow[] = [];
export let industryAgg: AggRow[] = [];
export let scaleAgg: AggRow[] = [];
export let statusAgg: AggRow[] = [];

/* API 모드에서는 서버가 미리 세어 준 값을 그대로 쓴다. 정적 빌드에서만 아래 계산으로 내려간다. */
let districtsFromServer: Record<string, AggRow[]> | null = null;

const districtAggCache = new Map<string, AggRow[]>();
export function districtAgg(region: string): AggRow[] {
  if (districtsFromServer) return districtsFromServer[region] ?? [];
  const cached = districtAggCache.get(region);
  if (cached) return cached;
  const map = new Map<string, number>();
  for (const row of companies) {
    if (regionValue(row) !== region) continue;
    const key = districtValue(row) || UNKNOWN;
    map.set(key, (map.get(key) ?? 0) + 1);
  }
  const rows = [...map.entries()]
    .map(([key, count]) => ({ key, count }))
    .sort((a, b) => b.count - a.count || byLocale(a.key, b.key));
  districtAggCache.set(region, rows);
  return rows;
}

/* 지역별 업종 분포 — 지도 호버 카드에 사용. districtAgg와 같은 이중화 구조:
   API 모드는 서버 집계(region_industry)를 그대로 쓰고, 정적 모드만 직접 센다. */
let regionIndustriesFromServer: Record<string, AggRow[]> | null = null;

const regionIndustryCache = new Map<string, AggRow[]>();
export function regionIndustryAgg(region: string): AggRow[] {
  if (regionIndustriesFromServer) return regionIndustriesFromServer[region] ?? [];
  const cached = regionIndustryCache.get(region);
  if (cached) return cached;
  const map = new Map<string, number>();
  for (const row of companies) {
    if (regionValue(row) !== region) continue;
    const key = row.industry_group || UNKNOWN;
    map.set(key, (map.get(key) ?? 0) + 1);
  }
  const rows = [...map.entries()]
    .map(([key, count]) => ({ key, count }))
    .sort((a, b) => b.count - a.count || byLocale(a.key, b.key));
  regionIndustryCache.set(region, rows);
  return rows;
}

function calculateFlagCounts() {
  const counts = {
    has_homepage: 0,
    has_phone: 0,
    has_fax: 0,
    has_email: 0,
    has_sns: 0,
    has_email_or_sns: 0,
  };
  for (const row of companies) {
    if (row.flags?.has_homepage) counts.has_homepage += 1;
    if (row.flags?.has_phone) counts.has_phone += 1;
    if (row.flags?.has_fax) counts.has_fax += 1;
    if (row.flags?.has_email) counts.has_email += 1;
    if (row.flags?.has_sns) counts.has_sns += 1;
    if (row.flags?.has_email || row.flags?.has_sns) counts.has_email_or_sns += 1;
  }
  return counts;
}

export let flagCounts = calculateFlagCounts();
export let checkCount = 0;

export function initializeDashboardData(data: DashboardData) {
  dashboardData = data ?? {};
  companies = Array.isArray(dashboardData.companies) ? dashboardData.companies : [];
  hasData = companies.length > 0;
  totalCompanies = companies.length;
  regionAgg = countBy(regionValue);
  industryAgg = countBy((row) => row.industry_group || UNKNOWN);
  scaleAgg = countBy((row) => scaleGroup(row.scale?.company_type) || UNKNOWN);
  statusAgg = countBy((row) => row.status || "unknown");
  districtsFromServer = null;
  districtAggCache.clear();
  regionIndustriesFromServer = null;
  regionIndustryCache.clear();
  flagCounts = calculateFlagCounts();
  checkCount = statusAgg.find((row) => row.key === "check")?.count ?? 0;
  contactableCount = companies.filter(
    (row) => row.flags?.has_phone || row.flags?.has_email || row.flags?.has_sns,
  ).length;
  withFinancialsCount = companies.filter((row) => Boolean(row.financials)).length;
}

/* ---------------- API 모드: 집계는 서버에서, 목록은 페이지 단위로 ---------------- */

export type Stats = {
  generated_at?: string;
  total: number;
  region: AggRow[];
  industry: AggRow[];
  scale: AggRow[];
  status: AggRow[];
  employees: AggRow[];
  districts: Record<string, AggRow[]>;
  /** 지역별 업종 분포 — 구버전 서버 응답에는 없을 수 있다 */
  region_industry?: Record<string, AggRow[]>;
  flags: Record<string, number>;
  contactable: number;
  with_financials: number;
  check_count: number;
};

/** 홈 화면이 쓰는 값 — 예전에는 companies 전체를 돌며 셌다.
    contactableCount는 전화·이메일·SNS 중 하나라도 있는 기업 수. */
export let contactableCount = 0;
export let withFinancialsCount = 0;

export function initializeStats(stats: Stats) {
  dashboardData = { generated_at: stats.generated_at };
  companies = [];
  hasData = stats.total > 0;
  totalCompanies = stats.total;
  regionAgg = stats.region ?? [];
  industryAgg = stats.industry ?? [];
  scaleAgg = stats.scale ?? [];
  statusAgg = stats.status ?? [];
  districtsFromServer = stats.districts ?? {};
  districtAggCache.clear();
  regionIndustriesFromServer = stats.region_industry ?? {};
  regionIndustryCache.clear();
  flagCounts = {
    has_homepage: stats.flags?.has_homepage ?? 0,
    has_phone: stats.flags?.has_phone ?? 0,
    has_fax: stats.flags?.has_fax ?? 0,
    has_email: stats.flags?.has_email ?? 0,
    has_sns: stats.flags?.has_sns ?? 0,
    has_email_or_sns: stats.flags?.has_email_or_sns ?? 0,
  };
  checkCount = stats.check_count ?? 0;
  contactableCount = stats.contactable ?? 0;
  withFinancialsCount = stats.with_financials ?? 0;
}

export type CompanyPage = { total: number; companies: Company[] };

function filterParams(filters: Filters, sort: string, page: number, pageSize: number) {
  const search = new URLSearchParams();
  if (filters.query.trim()) search.set("query", filters.query.trim());
  const lists: [string, string[]][] = [
    ["region", filters.region],
    ["district", filters.district],
    ["industry", filters.industry],
    ["scale", filters.scale],
    ["status", filters.status],
    ["contact", filters.contact],
    ["employees", filters.employees],
  ];
  for (const [key, values] of lists) {
    for (const value of values) search.append(key, value);
  }
  search.set("sort", sort);
  search.set("page", String(page));
  search.set("page_size", String(pageSize));
  return search;
}

function sortRows(rows: Company[], sort: string): Company[] {
  const out = [...rows];
  const byName = (a: Company, b: Company) => byLocale(a.company_name, b.company_name);
  out.sort((a, b) => {
    if (sort === "region") return byLocale(a.sido, b.sido) || byName(a, b);
    if (sort === "updated") return byLocale(b.update_time, a.update_time) || byName(a, b);
    if (sort === "sales") {
      const left = Number(String(a.financials?.sales ?? "").replace(/,/g, ""));
      const right = Number(String(b.financials?.sales ?? "").replace(/,/g, ""));
      const leftOk = Number.isFinite(left);
      const rightOk = Number.isFinite(right);
      if (!leftOk && !rightOk) return byName(a, b);
      if (!leftOk) return 1;
      if (!rightOk) return -1;
      return right - left || byName(a, b);
    }
    return byName(a, b);
  });
  return out;
}

/** 목록 한 페이지. API 모드는 서버 질의, 정적 빌드는 메모리에 있는 전체를 걸러 쓴다. */
export async function fetchCompanyPage(
  filters: Filters,
  sort: string,
  page: number,
  pageSize: number,
  signal?: AbortSignal,
): Promise<CompanyPage> {
  if (isStaticDataMode) {
    const matched = sortRows(companies.filter((row) => matchesFilters(row, filters)), sort);
    const start = (page - 1) * pageSize;
    return { total: matched.length, companies: matched.slice(start, start + pageSize) };
  }
  const response = await fetch(companiesUrl(filterParams(filters, sort, page, pageSize)), {
    headers: { Accept: "application/json" },
    signal,
  });
  if (!response.ok) throw new Error(`companies API returned ${response.status}`);
  const payload = (await response.json()) as CompanyPage;
  return { total: payload.total ?? 0, companies: payload.companies ?? [] };
}
