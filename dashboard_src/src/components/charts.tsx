import { useEffect, useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";
import { formatNumber, formatShare } from "@/lib/companies";

/** Grow-in transition for bar fills (skipped under prefers-reduced-motion). */
function useMounted() {
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    const frame = requestAnimationFrame(() => setMounted(true));
    return () => cancelAnimationFrame(frame);
  }, []);
  return mounted;
}

export type BarDatum = {
  key: string;
  label: string;
  count: number;
  onClick?: () => void;
  muted?: boolean;
};

type BarListProps = {
  data: BarDatum[];
  total: number;
  labelWidth?: number;
  /** 시리즈 색 (카드마다 고정 hue 하나) — 기본은 blue 슬롯 */
  color?: string;
};

/**
 * Horizontal bar list — single series, one fixed hue per card.
 * Bars ≤24px thick, 4px rounded data-end, square at the baseline;
 * values direct-labeled in a right-aligned column (tabular figures).
 */
export function BarList({ data, total, labelWidth = 104, color = "var(--viz-blue)" }: BarListProps) {
  const mounted = useMounted();
  const max = Math.max(1, ...data.map((row) => row.count));

  return (
    <div className="flex flex-col">
      {data.map((row, index) => {
        const pct = (row.count / max) * 100;
        const width = mounted ? `${Math.max(row.count > 0 ? 0.75 : 0, pct)}%` : "0%";
        const clickable = Boolean(row.onClick);
        const Row = (clickable ? "button" : "div") as "button";
        return (
          <Row
            key={row.key}
            type={clickable ? "button" : undefined}
            onClick={row.onClick}
            className={cn(
              "group flex w-full items-center gap-3 rounded-md px-2 py-[5px] text-left",
              clickable &&
                "cursor-pointer transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-card",
            )}
          >
            <span
              className="min-w-[64px] shrink truncate text-[13px] leading-tight text-foreground"
              style={{ width: labelWidth }}
              title={row.label}
            >
              {row.label}
            </span>
            <span className="relative flex h-[18px] min-w-0 flex-1 items-center border-l border-[var(--viz-axis)]">
              <span
                className={cn(
                  "h-full rounded-r-[4px] transition-[width] motion-reduce:transition-none",
                  clickable && "group-hover:brightness-110",
                )}
                style={{
                  width,
                  backgroundColor: row.muted ? "var(--viz-muted-bar)" : color,
                  transitionDuration: "450ms",
                  transitionTimingFunction: "var(--ease-out-strong)",
                  transitionDelay: `${Math.min(index * 28, 224)}ms`,
                }}
                aria-hidden="true"
              />
            </span>
            <span className="flex w-[118px] shrink-0 items-baseline justify-end gap-1.5 whitespace-nowrap">
              <b className="text-[13px] font-semibold tabular-nums text-foreground">
                {formatNumber(row.count)}
              </b>
              <span className="w-[38px] text-right text-[11px] tabular-nums text-muted-foreground">
                {formatShare(row.count, total)}
              </span>
              {clickable ? (
                <ChevronRight
                  className="h-3.5 w-3.5 shrink-0 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
                  aria-hidden="true"
                />
              ) : (
                <span className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              )}
            </span>
          </Row>
        );
      })}
    </div>
  );
}

export type MeterDatum = {
  key: string;
  label: string;
  icon?: ReactNode;
  count: number;
  /** 항목 고유 hue — 색은 항목(entity)을 따라가며 순서가 바뀌어도 유지 */
  color?: string;
  track?: string;
};

/** Meter list — per-entity hue on a lighter step of the same ramp, % direct-labeled. */
export function MeterList({ data, total }: { data: MeterDatum[]; total: number }) {
  const mounted = useMounted();
  return (
    <div className="flex flex-col gap-[13px]">
      {data.map((row, index) => {
        const pct = total > 0 ? (row.count / total) * 100 : 0;
        return (
          <div key={row.key} className="flex items-center gap-3 px-2">
            <span className="flex w-[104px] min-w-[64px] shrink items-center gap-1.5 truncate text-[13px] text-foreground">
              {row.icon}
              {row.label}
            </span>
            <span
              className="relative h-[8px] min-w-0 flex-1 overflow-hidden rounded-full"
              style={{ backgroundColor: row.track ?? "var(--viz-blue-track)" }}
            >
              <span
                className="absolute inset-y-0 left-0 rounded-full transition-[width] motion-reduce:transition-none"
                style={{
                  width: mounted ? `${pct}%` : "0%",
                  backgroundColor: row.color ?? "var(--viz-blue)",
                  transitionDuration: "450ms",
                  transitionTimingFunction: "var(--ease-out-strong)",
                  transitionDelay: `${index * 40}ms`,
                }}
              />
            </span>
            <span className="flex w-[118px] shrink-0 items-baseline justify-end gap-1.5 whitespace-nowrap">
              <b className="text-[13px] font-semibold tabular-nums text-foreground">
                {formatNumber(row.count)}
              </b>
              <span className="w-[38px] text-right text-[11px] tabular-nums text-muted-foreground">
                {pct.toFixed(1)}%
              </span>
            </span>
          </div>
        );
      })}
    </div>
  );
}

export type SegmentDatum = {
  key: string;
  label: string;
  count: number;
  color: string;
  icon?: ReactNode;
  onClick?: () => void;
};

/**
 * Single stacked horizontal bar (part-to-whole) with 2px surface gaps
 * between segments, plus a legend list carrying icon + label + value.
 */
export function StackedBar({ data, total }: { data: SegmentDatum[]; total: number }) {
  const visible = data.filter((row) => row.count > 0);
  return (
    <div className="px-2">
      <div className="flex h-[14px] w-full gap-[2px] overflow-hidden rounded-[4px]">
        {visible.map((row) => (
          <span
            key={row.key}
            className="h-full"
            style={{
              width: `${(row.count / Math.max(1, total)) * 100}%`,
              backgroundColor: row.color,
              minWidth: 3,
            }}
            title={`${row.label} ${formatNumber(row.count)}`}
          />
        ))}
      </div>
      <div className="mt-3.5 flex flex-col">
        {data.map((row) => {
          const clickable = Boolean(row.onClick);
          const Row = (clickable ? "button" : "div") as "button";
          return (
            <Row
              key={row.key}
              type={clickable ? "button" : undefined}
              onClick={row.onClick}
              className={cn(
                "group flex w-full items-center gap-2 rounded-md px-1.5 py-[5px] text-left",
                clickable &&
                  "cursor-pointer transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-card",
              )}
            >
              <span
                className="h-[10px] w-[10px] shrink-0 rounded-[2px]"
                style={{ backgroundColor: row.color }}
                aria-hidden="true"
              />
              <span className="flex items-center gap-1 text-[13px] text-foreground">
                {row.icon}
                {row.label}
              </span>
              <span className="ml-auto flex items-baseline gap-1.5 whitespace-nowrap">
                <b className="text-[13px] font-semibold tabular-nums text-foreground">
                  {formatNumber(row.count)}
                </b>
                <span className="w-[38px] text-right text-[11px] tabular-nums text-muted-foreground">
                  {formatShare(row.count, total)}
                </span>
                {clickable ? (
                  <ChevronRight
                    className="h-3.5 w-3.5 shrink-0 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
                    aria-hidden="true"
                  />
                ) : (
                  <span className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                )}
              </span>
            </Row>
          );
        })}
      </div>
    </div>
  );
}
