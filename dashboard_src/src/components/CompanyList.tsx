import { useEffect, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  FileSearch,
  TableProperties,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { CompanyFilters } from "@/components/CompanyFilters";
import { CompanyTable } from "@/components/CompanyTable";
import { IconChip } from "@/components/IconChip";
import { type Company, type Filters, defaultFilters, fetchCompanyPage } from "@/lib/companies";
import { formatNumber } from "@/lib/format";

type CompanyListProps = {
  filters: Filters;
  setFilters: (filters: Filters) => void;
  onSelect: (company: Company) => void;
  selectedId?: string;
};

export function CompanyList({ filters, setFilters, onSelect, selectedId }: CompanyListProps) {
  const [sort, setSort] = useState("name");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(15);

  const [pageRows, setPageRows] = useState<Company[]>([]);
  const [totalRows, setTotalRows] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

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
          setLoadError("");
          setLoading(false);
        })
        .catch((error: unknown) => {
          if (controller.signal.aborted) return;
          console.error("Failed to load companies", error);
          setPageRows([]);
          setLoadError(error instanceof Error ? error.message : String(error));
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

  return (
    <div className="flex flex-col gap-4">
      <CompanyFilters filters={filters} setFilters={setFilters} />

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
                  ? loadError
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
          <CompanyTable rows={pageRows} selectedId={selectedId} onSelect={onSelect} />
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
