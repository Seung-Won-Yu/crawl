import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  ExternalLink,
  FileSearch,
  RotateCcw,
  Search,
  SlidersHorizontal,
  TableProperties,
  X,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { cn } from "@/lib/utils";
import { DeltaChip } from "@/components/financial";
import {
  type Company,
  type Filters,
  UNKNOWN,
  compact,
  defaultFilters,
  districtAgg,
  districtValue,
  employeeBands,
  fetchCompanyPage,
  formatKoreanMoney,
  formatNumber,
  industryAgg,
  knownSubregions,
  regionAgg,
  scaleGroup,
  scaleGroups,
  statusLabels,
  supportsSubregionFilter,
  toFiniteNumber,
  yoyChange,
} from "@/lib/companies";

const salesOf = (row: Company) => toFiniteNumber(row.financials?.sales);

/* ---------------- 기업 아바타 (이름 첫 글자 + 이름 기반 고정 hue) ---------------- */

const AVATAR_HUES = [
  "var(--viz-blue)",
  "var(--viz-aqua)",
  "var(--viz-violet)",
  "var(--viz-orange)",
  "var(--viz-magenta)",
];

const LEGAL_PREFIX_RE =
  /^\s*(?:[(（][주유사재명합][)）]|주식회사|유한회사|유한책임회사|합자회사|합명회사|사단법인|재단법인|농업회사법인|어업회사법인)\s*/u;

function avatarChar(name: string): string {
  const cleaned = name.replace(LEGAL_PREFIX_RE, "").trim();
  return cleaned.match(/[0-9A-Za-z가-힣]/u)?.[0]?.toUpperCase() ?? name.trim().charAt(0) ?? "?";
}

function avatarHue(name: string): string {
  let hash = 0;
  for (const char of name) hash = (hash * 31 + (char.codePointAt(0) ?? 0)) >>> 0;
  return AVATAR_HUES[hash % AVATAR_HUES.length];
}

function CompanyAvatar({ name }: { name: string }) {
  const hue = avatarHue(name);
  return (
    <span
      className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-[15px] font-bold"
      style={{
        backgroundColor: `color-mix(in srgb, ${hue} 13%, transparent)`,
        color: hue,
      }}
      aria-hidden="true"
    >
      {avatarChar(name)}
    </span>
  );
}

/* 금액 + YoY 칩 + 보조 라벨을 한 셀에 (매출액/영업이익 공용) */
function MoneyCell({
  value,
  previous,
  sub,
}: {
  value: number | null;
  previous: number | null;
  sub?: string;
}) {
  if (value == null) return <span className="text-muted-foreground">-</span>;
  const yoy = yoyChange(value, previous);
  return (
    <>
      <span
        className="block text-[13.5px] font-semibold leading-tight tabular-nums"
        style={value < 0 ? { color: "var(--status-critical)" } : undefined}
      >
        {formatKoreanMoney(value, false)}
      </span>
      <span className="mt-0.5 flex items-center justify-end gap-1">
        {yoy != null && <DeltaChip value={yoy} />}
        {sub && <span className="text-[10.5px] tabular-nums text-muted-foreground">{sub}</span>}
      </span>
    </>
  );
}

/** 활성(기본값이 아닌) 필터 컨트롤에 주는 파랑 틴트 */
const activeFilterClass = "border-primary/50 bg-primary/[0.06]";

/* ── 다중 선택 필터 정의 ──
   query를 제외한 모든 항목은 여러 값을 담을 수 있고, 선택하면 아래에 칩으로 쌓인다. */
type MultiKey = Exclude<keyof Filters, "query">;

const MULTI_FILTERS: { key: MultiKey; label: string; color: string }[] = [
  { key: "region", label: "지역", color: "var(--viz-blue)" },
  { key: "district", label: "세부지역", color: "var(--viz-aqua)" },
  { key: "industry", label: "업종", color: "var(--viz-violet)" },
  { key: "scale", label: "기업 규모", color: "var(--viz-orange)" },
  { key: "status", label: "상태", color: "var(--viz-magenta)" },
  { key: "contact", label: "이메일/SNS", color: "var(--status-good)" },
  { key: "employees", label: "직원수", color: "var(--viz-blue)" },
];

const CONTACT_LABEL: Record<string, string> = { has: "있음", none: "없음" };

/** 칩에 표시할 사람이 읽는 값 (내부 키 → 라벨) */
function chipText(key: MultiKey, value: string): string {
  if (key === "status") return statusLabels[value] ?? value;
  if (key === "contact") return CONTACT_LABEL[value] ?? value;
  if (key === "employees") {
    if (value === "unknown") return "미확인";
    return employeeBands.find((band) => band.key === value)?.label ?? value;
  }
  return value;
}


/** 값을 하나씩 "추가"하는 드롭다운.
 *  트리거는 SelectValue 대신 안내 문구 + 선택 개수를 직접 그리므로 고른 값이
 *  트리거에 남지 않는다. 이미 고른 값은 목록에서 빠진다. */
function MultiSelect({
  width,
  placeholder,
  selected,
  options,
  onAdd,
  disabled = false,
}: {
  width: string;
  placeholder: string;
  selected: string[];
  options: { value: string; label: string }[];
  onAdd: (value: string) => void;
  disabled?: boolean;
}) {
  const remaining = options.filter((option) => !selected.includes(option.value));
  return (
    <Select value="" onValueChange={onAdd} disabled={disabled || options.length === 0}>
      <SelectTrigger className={cn("h-9", width, selected.length > 0 && activeFilterClass)}>
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="truncate text-muted-foreground">{placeholder}</span>
          {selected.length > 0 && (
            <span className="shrink-0 rounded-full bg-primary/15 px-1.5 text-[10.5px] font-semibold tabular-nums text-primary">
              {selected.length}
            </span>
          )}
        </span>
      </SelectTrigger>
      <SelectContent>
        {remaining.length === 0 ? (
          <div className="px-2 py-1.5 text-[12.5px] text-muted-foreground">모두 선택했습니다</div>
        ) : (
          remaining.map((option) => (
            <SelectItem key={option.value} value={option.value}>
              {option.label}
            </SelectItem>
          ))
        )}
      </SelectContent>
    </Select>
  );
}

function IconChip({ color, children }: { color: string; children: ReactNode }) {
  return (
    <span
      className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg"
      style={{ backgroundColor: `color-mix(in srgb, ${color} 14%, transparent)`, color }}
      aria-hidden="true"
    >
      {children}
    </span>
  );
}

/** 기업 규모 배지 — 규모 차트(오렌지)와 같은 hue, 미확인은 무채색 */
function ScaleBadge({ value }: { value: string }) {
  const known = value !== UNKNOWN;
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2 py-px text-xs font-medium",
        !known && "border-transparent bg-muted text-muted-foreground",
      )}
      style={
        known
          ? {
              borderColor: "color-mix(in srgb, var(--viz-orange) 35%, transparent)",
              backgroundColor: "color-mix(in srgb, var(--viz-orange) 10%, transparent)",
            }
          : undefined
      }
    >
      {value}
    </span>
  );
}

type CompanyListProps = {
  filters: Filters;
  setFilters: (filters: Filters) => void;
  onSelect: (company: Company) => void;
  selectedId?: string;
};

function FilterField({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <div className={className}>
      <span className="mb-1 block text-[11px] font-medium text-muted-foreground">{label}</span>
      {children}
    </div>
  );
}

export function CompanyList({ filters, setFilters, onSelect, selectedId }: CompanyListProps) {
  const [sort, setSort] = useState("name");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(15);

  const [pageRows, setPageRows] = useState<Company[]>([]);
  const [totalRows, setTotalRows] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);

  useEffect(() => {
    setPage(1);
  }, [filters]);

  const totalPages = Math.max(1, Math.ceil(totalRows / pageSize));
  const safePage = Math.min(page, totalPages);

  // 목록은 서버에서 필터·정렬·페이지네이션까지 마친 한 페이지만 받는다.
  // 검색어는 타자마다 요청하지 않도록 잠깐 묶고, 앞선 요청은 취소한다.
  useEffect(() => {
    const controller = new AbortController();
    const delay = filters.query.trim() ? 250 : 0;
    setLoading(true);
    const timer = window.setTimeout(() => {
      fetchCompanyPage(filters, sort, safePage, pageSize, controller.signal)
        .then((result) => {
          setPageRows(result.companies);
          setTotalRows(result.total);
          setLoadError(false);
          setLoading(false);
        })
        .catch((error: unknown) => {
          if (controller.signal.aborted) return;
          console.error("Failed to load companies", error);
          setPageRows([]);
          setLoadError(true);
          setLoading(false);
        });
    }, delay);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [filters, sort, safePage, pageSize]);

  const start = (safePage - 1) * pageSize;
  const end = totalRows ? Math.min(start + pageRows.length, totalRows) : 0;

  // 선택한 지역들의 세부지역을 모두 모아 보여준다 (중복 제거·정렬)
  const districtOptions = useMemo(() => {
    const out = new Set<string>();
    for (const region of filters.region) {
      if (!supportsSubregionFilter(region)) continue;
      const present = new Set(districtAgg(region).map((row) => row.key));
      for (const district of knownSubregions(region)) {
        if (present.has(district)) out.add(district);
      }
    }
    return [...out];
  }, [filters.region]);

  const patch = (partial: Partial<Filters>) => setFilters({ ...filters, ...partial });

  /** 항목에 값을 추가한다 (이미 있으면 무시) */
  const addValue = (key: MultiKey, value: string) => {
    if (!value || filters[key].includes(value)) return;
    const next: Partial<Filters> = { [key]: [...filters[key], value] };
    setFilters({ ...filters, ...next });
  };

  /** 항목에서 값을 제거. 지역을 지우면 남은 지역에 없는 세부지역도 함께 정리한다 */
  const removeValue = (key: MultiKey, value: string) => {
    const nextValues = filters[key].filter((item) => item !== value);
    const next: Filters = { ...filters, [key]: nextValues };
    if (key === "region") {
      const allowed = new Set<string>();
      for (const region of nextValues) {
        if (!supportsSubregionFilter(region)) continue;
        for (const district of knownSubregions(region)) allowed.add(district);
      }
      next.district = filters.district.filter((district) => allowed.has(district));
    }
    setFilters(next);
  };

  const activeChips = useMemo(
    () =>
      MULTI_FILTERS.flatMap(({ key, label }) =>
        filters[key].map((value) => ({ key, label, value, text: chipText(key, value) })),
      ),
    [filters],
  );

  const activeCount = activeChips.length + (filters.query.trim() ? 1 : 0);

  return (
    <div className="flex flex-col gap-4">
      <section
        className="relative overflow-hidden rounded-lg border bg-card shadow-sm"
        aria-label="기업 조회 필터"
        style={{
          borderColor: "color-mix(in srgb, var(--viz-blue) 30%, hsl(var(--border)))",
          background:
            "linear-gradient(180deg, color-mix(in srgb, var(--viz-blue) 9%, hsl(var(--card))) 0%, hsl(var(--card)) 60%)",
        }}
      >
        <span
          className="absolute inset-x-0 top-0 h-[3px]"
          style={{ backgroundColor: "var(--viz-blue)" }}
          aria-hidden="true"
        />
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 pt-3.5">
          <div className="flex items-center gap-2.5">
            <IconChip color="var(--viz-blue)">
              <SlidersHorizontal className="h-4 w-4" />
            </IconChip>
            <span className="text-sm font-semibold">조회 필터</span>
            {activeCount > 0 && (
              <span className="rounded-full bg-primary/10 px-2 py-0.5 text-[11px] font-medium tabular-nums text-primary">
                {activeCount}개 적용
              </span>
            )}
          </div>
          <Button
            variant="ghost"
            size="sm"
            className="h-8 text-muted-foreground"
            onClick={() => setFilters(defaultFilters)}
          >
            <RotateCcw className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
            초기화
          </Button>
        </div>
        <div className="flex flex-wrap items-end gap-x-3 gap-y-3 px-4 pb-4 pt-3 xl:flex-nowrap">
        <FilterField label="통합 검색" className="min-w-[210px] flex-1">
          <div className="relative">
            <Search
              className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
              aria-hidden="true"
            />
            <Input
              value={filters.query}
              onChange={(event) => patch({ query: event.target.value })}
              placeholder="회사명 · 대표자명 · 법인등록번호"
              className={cn("h-9 pl-8", filters.query && activeFilterClass)}
              autoComplete="off"
              type="search"
            />
          </div>
        </FilterField>

        {/* 각 항목은 "추가" 컨트롤 — 고르면 아래 칩으로 쌓이고 여러 개를 함께 적용한다.
            value를 비워 두어 선택 후에도 항상 안내 문구가 남는다. */}
        <FilterField label="지역">
          <MultiSelect
            width="w-[116px]"
            placeholder="전체"
            selected={filters.region}
            options={regionAgg.map((row) => ({ value: row.key, label: row.key }))}
            onAdd={(value) => addValue("region", value)}
          />
        </FilterField>

        <FilterField label="세부지역">
          <MultiSelect
            width="w-[118px]"
            placeholder={filters.region.length === 0 ? "지역 먼저" : "전체"}
            selected={filters.district}
            options={districtOptions.map((district) => ({ value: district, label: district }))}
            onAdd={(value) => addValue("district", value)}
            disabled={districtOptions.length === 0}
          />
        </FilterField>

        <FilterField label="업종">
          <MultiSelect
            width="w-[116px]"
            placeholder="전체"
            selected={filters.industry}
            options={industryAgg.map((row) => ({ value: row.key, label: row.key }))}
            onAdd={(value) => addValue("industry", value)}
          />
        </FilterField>

        <FilterField label="기업 규모">
          <MultiSelect
            width="w-[116px]"
            placeholder="전체"
            selected={filters.scale}
            options={scaleGroups.map((group) => ({ value: group, label: group }))}
            onAdd={(value) => addValue("scale", value)}
          />
        </FilterField>

        <FilterField label="상태">
          <MultiSelect
            width="w-[116px]"
            placeholder="전체"
            selected={filters.status}
            options={[
              { value: "check", label: "확인 필요" },
              { value: "success", label: "성공" },
              { value: "failed", label: "실패" },
            ]}
            onAdd={(value) => addValue("status", value)}
          />
        </FilterField>

        <FilterField label="이메일/SNS">
          <MultiSelect
            width="w-[110px]"
            placeholder="전체"
            selected={filters.contact}
            options={[
              { value: "has", label: "있음" },
              { value: "none", label: "없음" },
            ]}
            onAdd={(value) => addValue("contact", value)}
          />
        </FilterField>

        <FilterField label="직원수">
          <MultiSelect
            width="w-[118px]"
            placeholder="전체"
            selected={filters.employees}
            options={[
              ...employeeBands.map((band) => ({ value: band.key, label: band.label })),
              { value: "unknown", label: "미확인" },
            ]}
            onAdd={(value) => addValue("employees", value)}
          />
        </FilterField>

        </div>

        {/* 적용된 조건 — 항목마다 칩으로 쌓이고, 같은 항목 안에서는 OR로 묶인다 */}
        {activeChips.length > 0 && (
          <div className="border-t px-4 py-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="mr-1 text-[13px] font-medium text-muted-foreground">
                적용된 조건
              </span>
              {activeChips.map((chip) => {
                const color = MULTI_FILTERS.find((item) => item.key === chip.key)!.color;
                return (
                  <span
                    key={`${chip.key}:${chip.value}`}
                    className="inline-flex items-center gap-2 rounded-full border py-1.5 pl-3 pr-1.5 text-[13.5px]"
                    style={{
                      borderColor: `color-mix(in srgb, ${color} 38%, transparent)`,
                      backgroundColor: `color-mix(in srgb, ${color} 10%, transparent)`,
                    }}
                  >
                    <span className="text-[12px] font-medium" style={{ color }}>
                      {chip.label}
                    </span>
                    <span className="font-medium">{chip.text}</span>
                    <button
                      type="button"
                      onClick={() => removeValue(chip.key, chip.value)}
                      className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-foreground/10 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      aria-label={`${chip.label} ${chip.text} 조건 제거`}
                    >
                      <X className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </span>
                );
              })}
              {activeChips.length > 1 && (
                <button
                  type="button"
                  onClick={() => setFilters({ ...defaultFilters, query: filters.query })}
                  className="ml-1 rounded-full px-2.5 py-1.5 text-[13px] font-medium text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  조건 전체 해제
                </button>
              )}
            </div>
          </div>
        )}
      </section>

      <section
        className="relative overflow-hidden rounded-lg border bg-card shadow-sm"
        aria-label="기업 목록"
        style={{
          borderColor: "color-mix(in srgb, var(--viz-aqua) 30%, hsl(var(--border)))",
        }}
      >
        <span
          className="absolute inset-x-0 top-0 h-[3px]"
          style={{ backgroundColor: "var(--viz-aqua)" }}
          aria-hidden="true"
        />
        <div
          className="flex flex-wrap items-center justify-between gap-3 border-b px-4 py-3"
          style={{
            background:
              "linear-gradient(180deg, color-mix(in srgb, var(--viz-aqua) 8%, hsl(var(--card))), hsl(var(--card)))",
          }}
        >
          <div className="flex items-center gap-2.5">
            <IconChip color="var(--viz-aqua)">
              <TableProperties className="h-4 w-4" />
            </IconChip>
            <p className="text-sm text-muted-foreground">
              <b className="font-semibold tabular-nums text-primary">{formatNumber(totalRows)}</b>
              개 기업
              {totalRows > 0 && (
                <span className="ml-1.5 tabular-nums">
                  / {formatNumber(start + 1)}–{formatNumber(end)} 표시
                </span>
              )}
              {loading && <span className="ml-2 text-xs opacity-70">불러오는 중…</span>}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Select value={sort} onValueChange={setSort}>
              <SelectTrigger className="h-8 w-[150px] text-xs" aria-label="정렬">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="name">회사명순</SelectItem>
                <SelectItem value="region">지역순</SelectItem>
                <SelectItem value="sales">매출액순</SelectItem>
                <SelectItem value="updated">업데이트 최신순</SelectItem>
              </SelectContent>
            </Select>
            <Select
              value={String(pageSize)}
              onValueChange={(value) => {
                setPageSize(Number(value));
                setPage(1);
              }}
            >
              <SelectTrigger className="h-8 w-[90px] text-xs" aria-label="페이지 크기">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="15">15개</SelectItem>
                <SelectItem value="25">25개</SelectItem>
                <SelectItem value="50">50개</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>

        {pageRows.length === 0 ? (
          <div className="anim-rise flex flex-col items-center gap-3 px-6 py-16 text-center">
            <span
              className="flex h-12 w-12 items-center justify-center rounded-2xl"
              style={{ backgroundColor: "color-mix(in srgb, var(--viz-blue) 12%, transparent)" }}
            >
              <FileSearch className="h-6 w-6" style={{ color: "var(--viz-blue)" }} aria-hidden="true" />
            </span>
            <div>
              <p className="text-sm font-medium">
                {loadError
                  ? "목록을 불러오지 못했습니다"
                  : loading
                    ? "불러오는 중입니다"
                    : "조건에 맞는 기업이 없습니다"}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                {loadError
                  ? "잠시 후 다시 시도하거나 데이터 서버 상태를 확인해 주세요."
                  : "검색어나 필터를 조정해 보세요."}
              </p>
            </div>
            {!loading && !loadError && (
              <Button variant="outline" size="sm" onClick={() => setFilters(defaultFilters)}>
                필터 초기화
              </Button>
            )}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <Table>
              <TableHeader className="bg-muted/60">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="min-w-[250px]">기업명</TableHead>
                  <TableHead className="min-w-[110px]">업종</TableHead>
                  <TableHead className="min-w-[110px]">지역</TableHead>
                  <TableHead className="min-w-[118px] text-right">매출액 · YoY</TableHead>
                  <TableHead className="min-w-[118px] text-right">영업이익 · YoY</TableHead>
                  <TableHead className="min-w-[86px]">규모</TableHead>
                  <TableHead className="min-w-[82px] text-right">직원수</TableHead>
                  <TableHead className="w-[82px]">홈페이지</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {pageRows.map((row) => {
                  const district = districtValue(row);
                  const selected = row.id === selectedId;
                  return (
                    <TableRow
                      key={row.id}
                      onClick={() => onSelect(row)}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          onSelect(row);
                        }
                      }}
                      tabIndex={0}
                      aria-selected={selected}
                      className="cursor-pointer even:bg-muted/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring data-[state=selected]:bg-primary/[0.08] data-[state=selected]:shadow-[inset_3px_0_0_hsl(var(--primary))]"
                      data-state={selected ? "selected" : undefined}
                    >
                      <TableCell className="py-2.5">
                        <span className="flex items-center gap-2.5">
                          <CompanyAvatar name={compact(row.company_name, "?")} />
                          <span className="min-w-0">
                            <span className="flex items-center gap-1.5">
                              <span className="max-w-[230px] truncate text-[13.5px] font-semibold leading-snug">
                                {compact(row.company_name)}
                              </span>
                              {row.status === "check" && (
                                <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-[color-mix(in_srgb,var(--status-warning)_35%,transparent)] bg-[color-mix(in_srgb,var(--status-warning)_12%,transparent)] px-1.5 py-px text-[11px] font-medium">
                                  <AlertTriangle
                                    className="h-3 w-3"
                                    style={{ color: "var(--status-warning)" }}
                                    aria-hidden="true"
                                  />
                                  확인 필요
                                </span>
                              )}
                            </span>
                            <span className="mt-0.5 block max-w-[240px] truncate text-[11.5px] leading-snug text-muted-foreground">
                              {[compact(row.owner, ""), compact(row.industry, "")]
                                .filter(Boolean)
                                .join(" · ") || "-"}
                            </span>
                          </span>
                        </span>
                      </TableCell>
                      <TableCell className="py-2.5 text-[13px]">
                        {compact(row.industry_group)}
                      </TableCell>
                      <TableCell className="py-2.5 text-[13px]">
                        {compact(row.sido)}
                        {district && (
                          <span className="ml-1 text-xs text-muted-foreground">{district}</span>
                        )}
                      </TableCell>
                      <TableCell className="py-2.5 text-right">
                        <MoneyCell
                          value={salesOf(row)}
                          previous={toFiniteNumber(row.financials?.prev_sales)}
                          sub={
                            row.financials?.business_year
                              ? `FY ${row.financials.business_year}`
                              : undefined
                          }
                        />
                      </TableCell>
                      <TableCell className="py-2.5 text-right">
                        <MoneyCell
                          value={toFiniteNumber(row.financials?.operating_profit)}
                          previous={toFiniteNumber(row.financials?.prev_operating_profit)}
                          sub={(() => {
                            const margin = toFiniteNumber(row.financials?.operating_profit_margin);
                            return margin != null ? `이익률 ${margin.toFixed(1)}%` : undefined;
                          })()}
                        />
                      </TableCell>
                      <TableCell className="py-2.5">
                        <ScaleBadge value={scaleGroup(row.scale?.company_type) || UNKNOWN} />
                      </TableCell>
                      <TableCell className="py-2.5 text-right text-[13px] tabular-nums">
                        {compact(row.scale?.employee_count)}
                      </TableCell>
                      <TableCell className="py-2.5">
                        {row.homepage ? (
                          <a
                            href={row.homepage}
                            target="_blank"
                            rel="noopener noreferrer"
                            onClick={(event) => event.stopPropagation()}
                            className="inline-flex items-center gap-1 rounded-md bg-primary/10 px-2 py-1 text-xs font-medium text-primary transition-colors hover:bg-primary/20"
                          >
                            열기
                            <ExternalLink className="h-3 w-3" aria-hidden="true" />
                          </a>
                        ) : (
                          <span className="text-muted-foreground">-</span>
                        )}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
        )}

        <div className="flex items-center justify-between gap-3 border-t px-4 py-3">
          <div className="flex items-center gap-1">
            <Button
              variant="outline"
              size="icon"
              className="h-8 w-8"
              disabled={safePage <= 1}
              onClick={() => setPage(1)}
              aria-label="첫 페이지"
            >
              <ChevronsLeft className="h-4 w-4" aria-hidden="true" />
            </Button>
            <Button
              variant="outline"
              size="sm"
              className="h-8"
              disabled={safePage <= 1}
              onClick={() => setPage(safePage - 1)}
            >
              <ChevronLeft className="mr-1 h-4 w-4" aria-hidden="true" />
              이전
            </Button>
          </div>
          <span className="rounded-md bg-primary/[0.08] px-2.5 py-1 text-xs font-medium tabular-nums text-foreground">
            {formatNumber(safePage)} / {formatNumber(totalPages)} 페이지
          </span>
          <div className="flex items-center gap-1">
            <Button
              variant="outline"
              size="sm"
              className="h-8"
              disabled={safePage >= totalPages}
              onClick={() => setPage(safePage + 1)}
            >
              다음
              <ChevronRight className="ml-1 h-4 w-4" aria-hidden="true" />
            </Button>
            <Button
              variant="outline"
              size="icon"
              className="h-8 w-8"
              disabled={safePage >= totalPages}
              onClick={() => setPage(totalPages)}
              aria-label="마지막 페이지"
            >
              <ChevronsRight className="h-4 w-4" aria-hidden="true" />
            </Button>
          </div>
        </div>
      </section>
    </div>
  );
}
