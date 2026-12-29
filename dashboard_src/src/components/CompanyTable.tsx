import { AlertTriangle, ExternalLink } from "lucide-react";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { DeltaChip } from "@/components/financial";
import type { Company } from "@/lib/companies";
import { compact, formatKoreanMoney, toFiniteNumber, UNKNOWN, yoyChange } from "@/lib/format";
import { cn } from "@/lib/utils";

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

function CompanyRow({
  row,
  selected,
  onSelect,
}: {
  row: Company;
  selected: boolean;
  onSelect: (company: Company) => void;
}) {
  const financials = row.financials;
  const margin = toFiniteNumber(financials?.operating_profit_margin);
  return (
    <TableRow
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
      <TableCell className="py-2.5 text-[13px]">{compact(row.industry_group)}</TableCell>
      <TableCell className="py-2.5 text-[13px]">
        {compact(row.sido)}
        {row.district && (
          <span className="ml-1 text-xs text-muted-foreground">{row.district}</span>
        )}
      </TableCell>
      <TableCell className="py-2.5 text-right">
        <MoneyCell
          value={toFiniteNumber(financials?.sales)}
          previous={toFiniteNumber(financials?.prev_sales)}
          sub={financials?.business_year ? `FY ${financials.business_year}` : undefined}
        />
      </TableCell>
      <TableCell className="py-2.5 text-right">
        <MoneyCell
          value={toFiniteNumber(financials?.operating_profit)}
          previous={toFiniteNumber(financials?.prev_operating_profit)}
          sub={margin != null ? `이익률 ${margin.toFixed(1)}%` : undefined}
        />
      </TableCell>
      <TableCell className="py-2.5">
        <ScaleBadge value={row.scale?.group || UNKNOWN} />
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
}

export function CompanyTable({
  rows,
  selectedId,
  onSelect,
}: {
  rows: Company[];
  selectedId?: string;
  onSelect: (company: Company) => void;
}) {
  return (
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
          {rows.map((row) => (
            <CompanyRow key={row.id} row={row} selected={row.id === selectedId} onSelect={onSelect} />
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
