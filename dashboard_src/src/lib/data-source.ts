/** 데이터를 어디서 읽을지 정한다.
 *  - api    : FastAPI 서버 (기본)
 *  - static : 미리 내보낸 파일 (npm run build:static, python -m dashboard.static_export)
 *  - demo   : 저장소에 든 지어낸 표본 (npm run demo)
 *
 *  static·demo는 서버가 없어 기업 전체를 받아 브라우저에서 거른다. 거르는 기준값
 *  (district, scale.group, employee_band)은 서버가 계산해 둔 것을 그대로 쓴다. */
import type { Company, CompanyPage, Filters, FinancialHistoryEntry } from "./companies";
import type { PipelineStatus } from "./pipeline";

export const isDemo = import.meta.env.MODE === "demo";
export const isStatic =
  isDemo || import.meta.env.MODE === "static" || import.meta.env.VITE_DATA_MODE === "static";

const apiBaseUrl = String(import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

/** 하위 경로에 배포될 수 있어 BASE_URL을 붙인다 */
export const publicUrl = (path: string) => `${import.meta.env.BASE_URL.replace(/\/$/, "")}/${path}`;

/** 서버가 알려 준 이유(detail)를 그대로 보여준다 */
export async function requestApi<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl}/api/${path}`, {
      ...init,
      headers: { Accept: "application/json", ...init?.headers },
    });
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new Error("서버에 연결할 수 없습니다. dashboard_api가 켜져 있는지 확인하세요.");
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(
      typeof body?.detail === "string" ? body.detail : `요청에 실패했습니다 (${response.status})`,
    );
  }
  return (await response.json()) as T;
}

/* ---------------- 파일에서 읽기 (static·demo) ---------------- */

type FileName = "stats" | "companies" | "financial-history" | "pipeline-status";

const fileCache = new Map<FileName, Promise<unknown>>();

function loadFile(name: FileName): Promise<unknown> {
  if (import.meta.env.MODE === "demo") {
    return import(`../../demo-data/${name}.json`).then((module) => module.default);
  }
  return fetch(publicUrl(`static-data/${name}.json`)).then((response) => {
    if (!response.ok) throw new Error(`${name}.json을 읽지 못했습니다 (${response.status})`);
    return response.json();
  });
}

export function readFile<T>(name: FileName): Promise<T> {
  let request = fileCache.get(name);
  if (!request) {
    request = loadFile(name);
    request.catch(() => fileCache.delete(name));
    fileCache.set(name, request);
  }
  return request as Promise<T>;
}

const includes = (text: string | undefined, query: string) =>
  String(text ?? "").toLowerCase().includes(query);

function matches(row: Company, filters: Filters): boolean {
  const anyOf = (selected: string[], value?: string) =>
    selected.length === 0 || selected.includes(value || "미확인");
  const query = filters.query.replace(/\s+/g, " ").trim().toLowerCase();
  const digits = query.replace(/\D/g, "");
  return (
    (!query ||
      includes(`${row.company_name} ${row.owner}`, query) ||
      (digits.length >= 4 && row.id.includes(digits))) &&
    anyOf(filters.region, row.sido) &&
    anyOf(filters.district, row.district) &&
    anyOf(filters.industry, row.industry_group) &&
    anyOf(filters.scale, row.scale?.group) &&
    anyOf(filters.status, row.status) &&
    anyOf(filters.contact, row.flags?.has_email || row.flags?.has_sns ? "has" : "none") &&
    anyOf(filters.employees, row.scale?.employee_band)
  );
}

const byText = new Intl.Collator("ko-KR").compare;

/** companies.json은 이미 이름순이므로 정렬 값이 같으면 이름순이 유지된다 */
const SORTERS: Record<string, (a: Company, b: Company) => number> = {
  name: () => 0,
  region: (a, b) => byText(a.sido || "미확인", b.sido || "미확인"),
  updated: (a, b) => String(b.update_time ?? "").localeCompare(String(a.update_time ?? "")),
  sales: (a, b) =>
    Number(b.financials?.sales || -Infinity) - Number(a.financials?.sales || -Infinity) || 0,
};

export async function staticCompanyPage(
  filters: Filters,
  sort: string,
  page: number,
  pageSize: number,
): Promise<CompanyPage> {
  const rows = (await readFile<Company[]>("companies"))
    .filter((row) => matches(row, filters))
    .sort(SORTERS[sort] ?? SORTERS.name);
  return { total: rows.length, companies: rows.slice((page - 1) * pageSize, page * pageSize) };
}

export const staticFinancialHistory = async (crno: string) =>
  (await readFile<Record<string, FinancialHistoryEntry[]>>("financial-history"))[crno] ?? [];

export const staticPipelineStatus = () => readFile<PipelineStatus>("pipeline-status");
