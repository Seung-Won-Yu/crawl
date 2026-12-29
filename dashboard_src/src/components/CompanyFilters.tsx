import { useMemo, type ReactNode } from "react";
import { RotateCcw, Search, SlidersHorizontal, X } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { IconChip } from "@/components/IconChip";
import { Select, SelectContent, SelectItem, SelectTrigger } from "@/components/ui/select";
import {
  type Filters,
  defaultFilters,
  districtNames,
  employeeBandLabels,
  scaleGroups,
  stats,
  statusLabels,
} from "@/lib/companies";
import { cn } from "@/lib/utils";

/** 활성(기본값이 아닌) 필터 컨트롤에 주는 파랑 틴트 */
const activeFilterClass = "border-primary/50 bg-primary/[0.06]";

/* 검색어를 제외한 모든 항목은 여러 값을 담을 수 있고, 고르면 아래에 칩으로 쌓인다. */
type MultiKey = Exclude<keyof Filters, "query">;
type Option = { value: string; label: string };

const plain = (values: string[]): Option[] => values.map((value) => ({ value, label: value }));

const FIELDS: {
  key: MultiKey;
  label: string;
  color: string;
  width: string;
  options: (filters: Filters) => Option[];
}[] = [
  {
    key: "region",
    label: "지역",
    color: "var(--viz-blue)",
    width: "w-[116px]",
    options: () => plain(stats.region.map((row) => row.key)),
  },
  {
    key: "district",
    label: "세부지역",
    color: "var(--viz-aqua)",
    width: "w-[118px]",
    // 고른 지역들의 세부지역을 모두 모은다
    options: (filters) => plain([...new Set(filters.region.flatMap(districtNames))]),
  },
  {
    key: "industry",
    label: "업종",
    color: "var(--viz-violet)",
    width: "w-[116px]",
    options: () => plain(stats.industry.map((row) => row.key)),
  },
  {
    key: "scale",
    label: "기업 규모",
    color: "var(--viz-orange)",
    width: "w-[116px]",
    options: () => plain(scaleGroups),
  },
  {
    key: "status",
    label: "상태",
    color: "var(--viz-magenta)",
    width: "w-[116px]",
    options: () => ["check", "success", "failed"].map((value) => ({ value, label: statusLabels[value] })),
  },
  {
    key: "contact",
    label: "이메일/SNS",
    color: "var(--status-good)",
    width: "w-[110px]",
    options: () => [
      { value: "has", label: "있음" },
      { value: "none", label: "없음" },
    ],
  },
  {
    key: "employees",
    label: "직원수",
    color: "var(--viz-blue)",
    width: "w-[118px]",
    options: () => Object.entries(employeeBandLabels).map(([value, label]) => ({ value, label })),
  },
];

/** 값을 하나씩 "추가"하는 드롭다운.
 *  트리거는 SelectValue 대신 안내 문구 + 선택 개수를 직접 그리므로 고른 값이
 *  트리거에 남지 않는다. 이미 고른 값은 목록에서 빠진다. */
function MultiSelect({
  width,
  placeholder,
  selected,
  options,
  onAdd,
}: {
  width: string;
  placeholder: string;
  selected: string[];
  options: Option[];
  onAdd: (value: string) => void;
}) {
  const remaining = options.filter((option) => !selected.includes(option.value));
  const first = options.find((option) => option.value === selected[0])?.label ?? selected[0];
  return (
    <Select value="" onValueChange={onAdd} disabled={options.length === 0}>
      <SelectTrigger className={cn("h-9", width, selected.length > 0 && activeFilterClass)}>
        <span className="flex min-w-0 items-center gap-1.5">
          <span className={cn("truncate", !first && "text-muted-foreground")}>
            {first ?? placeholder}
          </span>
          {selected.length > 1 && (
            <span className="shrink-0 rounded-full bg-primary/15 px-1.5 text-[10.5px] font-semibold tabular-nums text-primary">
              +{selected.length - 1}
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

function FilterField({ label, children, className }: { label: string; children: ReactNode; className?: string }) {
  return (
    <div className={className}>
      <span className="mb-1 block text-[11px] font-medium text-muted-foreground">{label}</span>
      {children}
    </div>
  );
}

type CompanyFiltersProps = {
  filters: Filters;
  setFilters: (filters: Filters) => void;
};

export function CompanyFilters({ filters, setFilters }: CompanyFiltersProps) {
  const fields = useMemo(
    () => FIELDS.map((field) => ({ ...field, options: field.options(filters) })),
    [filters],
  );
  const chips = fields.flatMap(({ key, label, color, options }) =>
    filters[key].map((value) => ({
      key,
      label,
      color,
      value,
      text: options.find((option) => option.value === value)?.label ?? value,
    })),
  );
  const activeCount = chips.length + (filters.query.trim() ? 1 : 0);

  const addValue = (key: MultiKey, value: string) => {
    if (!value || filters[key].includes(value)) return;
    setFilters({ ...filters, [key]: [...filters[key], value] });
  };

  /** 지역을 지우면 남은 지역에 없는 세부지역도 함께 정리한다 */
  const removeValue = (key: MultiKey, value: string) => {
    const next: Filters = { ...filters, [key]: filters[key].filter((item) => item !== value) };
    if (key === "region") {
      const allowed = new Set(next.region.flatMap(districtNames));
      next.district = filters.district.filter((district) => allowed.has(district));
    }
    setFilters(next);
  };

  return (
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
              onChange={(event) => setFilters({ ...filters, query: event.target.value })}
              placeholder="회사명 · 대표자명 · 법인등록번호"
              className={cn("h-9 pl-8", filters.query && activeFilterClass)}
              autoComplete="off"
              type="search"
            />
          </div>
        </FilterField>

        {/* 각 항목은 "추가" 컨트롤 — 고르면 아래 칩으로 쌓이고 여러 개를 함께 적용한다.
            value를 비워 두어 선택 후에도 항상 안내 문구가 남는다. */}
        {fields.map(({ key, label, width, options }) => (
          <FilterField key={key} label={label}>
            <MultiSelect
              width={width}
              placeholder={key === "district" && filters.region.length === 0 ? "지역 먼저" : "전체"}
              selected={filters[key]}
              options={options}
              onAdd={(value) => addValue(key, value)}
            />
          </FilterField>
        ))}
      </div>

      {/* 적용된 조건 — 항목마다 칩으로 쌓이고, 같은 항목 안에서는 OR로 묶인다 */}
      {chips.length > 0 && (
        <div className="border-t px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="mr-1 text-[13px] font-medium text-muted-foreground">
              적용된 조건
            </span>
            {chips.map((chip) => (
              <span
                key={`${chip.key}:${chip.value}`}
                className="inline-flex items-center gap-2 rounded-full border py-1.5 pl-3 pr-1.5 text-[13.5px]"
                style={{
                  borderColor: `color-mix(in srgb, ${chip.color} 38%, transparent)`,
                  backgroundColor: `color-mix(in srgb, ${chip.color} 10%, transparent)`,
                }}
              >
                <span className="text-[12px] font-medium" style={{ color: chip.color }}>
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
            ))}
            {chips.length > 1 && (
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
  );
}
