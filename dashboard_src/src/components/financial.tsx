import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, ChevronDown, Info, Landmark, TrendingUp } from "lucide-react";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import {
  type Company,
  type FinancialHistoryEntry,
  UNKNOWN,
  compact,
  fetchFinancialHistory,
  formatFinancialDate,
  formatKoreanMoney,
  toFiniteNumber,
  yoyChange,
} from "@/lib/companies";

/* ---------------------------------------------------------------------------
 * 재무 정보 시각화 — 기업 상세 패널 전용.
 * 다년도 이력(/api/companies/{crno}/financial-history)이 있으면 추이 차트를,
 * 없으면 최신 결산 1개년 기준의 게이지·구성 바만 그린다.
 * ------------------------------------------------------------------------- */

const fmtPct = (value?: number | null, digits = 1) =>
  value == null || !Number.isFinite(value) ? UNKNOWN : `${value.toFixed(digits)}%`;

/** 요약 재무(문자열 필드)를 이력 엔트리 형태로 정규화 */
function summaryToEntry(company: Company): FinancialHistoryEntry | null {
  const fin = company.financials;
  if (!fin) return null;
  const baseYear =
    fin.business_year ??
    (/^\d{8}$/.test(String(fin.base_date ?? "")) ? Number(String(fin.base_date).slice(0, 4)) : 0);
  return {
    year: baseYear || 0,
    base_date: fin.base_date,
    statement_type: fin.statement_type,
    sales: toFiniteNumber(fin.sales),
    operating_profit: toFiniteNumber(fin.operating_profit),
    net_income: toFiniteNumber(fin.net_income),
    total_assets: toFiniteNumber(fin.total_assets),
    total_debt: toFiniteNumber(fin.total_debt),
    total_equity: toFiniteNumber(fin.total_equity),
    operating_profit_margin: toFiniteNumber(fin.operating_profit_margin),
    debt_ratio: toFiniteNumber(fin.debt_ratio),
  };
}

/* ---------------- YoY delta chip (한국 금융 관례: 상승 빨강 · 하락 파랑) ---------------- */

export function DeltaChip({ value }: { value: number | null }) {
  if (value == null || !Number.isFinite(value)) {
    return (
      <span className="inline-flex items-center rounded-full bg-muted px-1.5 py-px text-[11px] font-medium text-muted-foreground">
        YoY –
      </span>
    );
  }
  const up = value > 0.05;
  const down = value < -0.05;
  const color = up ? "var(--delta-up)" : down ? "var(--delta-down)" : "var(--ink-muted)";
  const arrow = up ? "▲" : down ? "▼" : "―";
  return (
    <span
      className="inline-flex items-center gap-0.5 rounded-full px-1.5 py-px text-[11px] font-semibold tabular-nums"
      style={{ color, backgroundColor: `color-mix(in srgb, ${color} 11%, transparent)` }}
      title="전년 대비 증감률"
    >
      <span aria-hidden="true" className="text-[9px]">{arrow}</span>
      {Math.abs(value) >= 1000 ? Math.round(Math.abs(value)).toLocaleString() : Math.abs(value).toFixed(1)}%
      <span className="sr-only">전년 대비</span>
    </span>
  );
}

/* ---------------- KPI 타일 ---------------- */

type KpiSpec = {
  key: string;
  label: string;
  value: number | null | undefined;
  delta: number | null;
  sub?: string;
};

function KpiTiles({ latest, prev }: { latest: FinancialHistoryEntry; prev?: FinancialHistoryEntry }) {
  const tiles: KpiSpec[] = [
    {
      key: "sales",
      label: "매출액",
      value: latest.sales,
      delta: yoyChange(latest.sales, prev?.sales),
      sub: latest.year ? `FY ${latest.year}` : undefined,
    },
    {
      key: "op",
      label: "영업이익",
      value: latest.operating_profit,
      delta: yoyChange(latest.operating_profit, prev?.operating_profit),
      sub: latest.operating_profit_margin != null ? `이익률 ${fmtPct(latest.operating_profit_margin)}` : undefined,
    },
    {
      key: "ni",
      label: "당기순이익",
      value: latest.net_income,
      delta: yoyChange(latest.net_income, prev?.net_income),
      sub:
        latest.net_income != null && latest.sales
          ? `순이익률 ${fmtPct((latest.net_income / latest.sales) * 100)}`
          : undefined,
    },
  ];
  return (
    <div className="grid grid-cols-3 gap-2">
      {tiles.map((tile) => {
        const negative = tile.value != null && tile.value < 0;
        return (
          <div key={tile.key} className="rounded-lg border bg-card px-3 py-2.5">
            <span className="flex items-center justify-between gap-1 text-[11px] font-medium text-muted-foreground">
              {tile.label}
            </span>
            <b
              className="mt-1 block truncate text-[16px] font-semibold leading-tight tracking-tight tabular-nums"
              style={negative ? { color: "var(--status-critical)" } : undefined}
              title={tile.value != null ? `${tile.value.toLocaleString()}원` : undefined}
            >
              {formatKoreanMoney(tile.value, false)}
            </b>
            <span className="mt-1 flex flex-wrap items-center gap-1">
              <DeltaChip value={tile.delta} />
              {tile.sub && (
                <span className="truncate text-[10.5px] tabular-nums text-muted-foreground">{tile.sub}</span>
              )}
            </span>
          </div>
        );
      })}
    </div>
  );
}

/* ---------------- 추이 차트 (스몰 멀티플: 매출 바 / 이익 라인 — 축 공유 금지 원칙) ---------------- */

const CHART_W = 520;
const PAD_L = 12;
const PAD_R = 12;
/* 패널 제목(y≈12)과 최대 막대의 값 라벨(막대 위 -5px)이 겹치지 않도록
   막대 최고점을 제목 레인 아래(y=34)로 예약 — 라벨 최소 y=29 보장 */
const A_TOP = 34;
const A_BASE = 148;
const B_TOP = 190;
const B_BOTTOM = 268;
const X_LABEL_Y = 288;
const CHART_H = 296;

function roundedTopRect(x: number, y: number, w: number, h: number, r: number) {
  const radius = Math.max(0, Math.min(r, h, w / 2));
  return [
    `M${x},${y + h}`,
    `V${y + radius}`,
    `Q${x},${y} ${x + radius},${y}`,
    `H${x + w - radius}`,
    `Q${x + w},${y} ${x + w},${y + radius}`,
    `V${y + h}`,
    "Z",
  ].join(" ");
}

type TrendTip = {
  index: number;
  left: number;
  alignRight: boolean;
};

function LegendSwatch({ color, label, shape = "square" }: { color: string; label: string; shape?: "square" | "line" }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
      {shape === "square" ? (
        <span className="h-[9px] w-[9px] rounded-[2px]" style={{ backgroundColor: color }} aria-hidden="true" />
      ) : (
        <span className="relative inline-flex h-[9px] w-[14px] items-center" aria-hidden="true">
          <span className="h-[2px] w-full rounded-full" style={{ backgroundColor: color }} />
          <span
            className="absolute left-1/2 h-[7px] w-[7px] -translate-x-1/2 rounded-full border-2 border-card"
            style={{ backgroundColor: color }}
          />
        </span>
      )}
      {label}
    </span>
  );
}

function TrendChart({ entries }: { entries: FinancialHistoryEntry[] }) {
  const data = entries.slice(-8);
  const [tip, setTip] = useState<TrendTip | null>(null);

  const n = data.length;
  const plotW = CHART_W - PAD_L - PAD_R;
  const slot = plotW / n;
  const barW = Math.min(30, slot * 0.52);

  const salesMax = Math.max(1, ...data.map((d) => d.sales ?? 0));
  const salesY = (v: number) => A_BASE - (Math.max(0, v) / salesMax) * (A_BASE - A_TOP);

  const profitValues = data.flatMap((d) =>
    [d.operating_profit, d.net_income].filter((v): v is number => v != null),
  );
  const pMax = Math.max(0, ...profitValues);
  const pMin = Math.min(0, ...profitValues);
  const pSpan = Math.max(1, pMax - pMin);
  const profitY = (v: number) => B_TOP + ((pMax - v) / pSpan) * (B_BOTTOM - B_TOP);
  const zeroY = profitY(0);

  const cx = (i: number) => PAD_L + slot * (i + 0.5);

  const linePath = (pick: (d: FinancialHistoryEntry) => number | null | undefined) => {
    const segments: string[] = [];
    let pen: "M" | "L" = "M";
    data.forEach((d, i) => {
      const v = pick(d);
      if (v == null) {
        pen = "M";
        return;
      }
      segments.push(`${pen}${cx(i).toFixed(1)},${profitY(v).toFixed(1)}`);
      pen = "L";
    });
    return segments.join(" ");
  };

  const opPath = linePath((d) => d.operating_profit);
  const niPath = linePath((d) => d.net_income);

  // 선택적 직접 라벨: 매출 최대 연도 + 마지막 연도
  const maxIndex = data.reduce(
    (best, d, i) => ((d.sales ?? -Infinity) > (data[best].sales ?? -Infinity) ? i : best),
    0,
  );
  const labelSet = new Set([maxIndex, n - 1]);

  const active = tip ? data[tip.index] : null;
  const activePrev = tip && tip.index > 0 ? data[tip.index - 1] : undefined;

  const showTip = (index: number) => {
    const centerRatio = (PAD_L + slot * (index + 0.5)) / CHART_W;
    setTip({ index, left: centerRatio * 100, alignRight: centerRatio > 0.56 });
  };

  return (
    <figure className="relative m-0" aria-label="연도별 매출과 이익 추이 차트">
      <div className="flex flex-wrap items-center gap-x-3.5 gap-y-1 px-1 pb-2">
        <LegendSwatch color="var(--viz-blue)" label="매출액" />
        <LegendSwatch color="var(--viz-violet)" label="영업이익" shape="line" />
        <LegendSwatch color="var(--viz-aqua)" label="당기순이익" shape="line" />
        <span className="ml-auto text-[10.5px] text-muted-foreground">단위 · 원(축약)</span>
      </div>

      <svg
        viewBox={`0 0 ${CHART_W} ${CHART_H}`}
        className="block w-full"
        role="img"
        aria-label={`${data[0]?.year}–${data[n - 1]?.year}년 매출액·영업이익·당기순이익 추이. 세부 수치는 아래 연도별 상세 표 참고`}
        onMouseLeave={() => setTip(null)}
      >
        {/* ── Panel A: 매출액 (막대) ── */}
        <text x={PAD_L} y={12} className="fill-current" fontSize="10.5" fontWeight={600} opacity={0.55}>
          매출액
        </text>
        {[0.5, 1].map((ratio) => (
          <line
            key={ratio}
            x1={PAD_L}
            x2={CHART_W - PAD_R}
            y1={salesY(salesMax * ratio)}
            y2={salesY(salesMax * ratio)}
            stroke="var(--viz-grid)"
            strokeWidth="1"
          />
        ))}
        <line x1={PAD_L} x2={CHART_W - PAD_R} y1={A_BASE} y2={A_BASE} stroke="var(--viz-axis)" strokeWidth="1" />

        {data.map((d, i) => {
          if (d.sales == null) return null;
          const y = salesY(d.sales);
          const h = A_BASE - y;
          const x = cx(i) - barW / 2;
          const dimmed = tip !== null && tip.index !== i;
          return (
            <path
              key={`bar-${d.year}`}
              d={roundedTopRect(x, y, barW, Math.max(h, d.sales > 0 ? 1.5 : 0), 4)}
              fill="var(--viz-blue)"
              opacity={dimmed ? 0.45 : 1}
              style={{ transition: "opacity 140ms ease" }}
            />
          );
        })}
        {data.map((d, i) =>
          d.sales != null && labelSet.has(i) ? (
            <text
              key={`bl-${d.year}`}
              x={cx(i)}
              y={salesY(d.sales) - 5}
              textAnchor="middle"
              fontSize="10.5"
              fontWeight={600}
              className="fill-current tabular-nums"
              opacity={0.78}
            >
              {formatKoreanMoney(d.sales, false)}
            </text>
          ) : null,
        )}

        {/* ── Panel B: 영업이익 · 당기순이익 (라인) ── */}
        <text x={PAD_L} y={B_TOP - 10} className="fill-current" fontSize="10.5" fontWeight={600} opacity={0.55}>
          영업이익 · 당기순이익
        </text>
        <line
          x1={PAD_L}
          x2={CHART_W - PAD_R}
          y1={zeroY}
          y2={zeroY}
          stroke="var(--viz-axis)"
          strokeWidth="1"
        />
        {pMin < 0 && (
          <text
            x={CHART_W - PAD_R}
            y={zeroY - 4}
            textAnchor="end"
            fontSize="9.5"
            className="fill-current"
            opacity={0.5}
          >
            0
          </text>
        )}
        <path d={opPath} fill="none" stroke="var(--viz-violet)" strokeWidth="2" strokeLinejoin="round" />
        <path d={niPath} fill="none" stroke="var(--viz-aqua)" strokeWidth="2" strokeLinejoin="round" />
        {data.map((d, i) => (
          <g key={`dots-${d.year}`}>
            {d.operating_profit != null && (
              <circle
                cx={cx(i)}
                cy={profitY(d.operating_profit)}
                r={tip?.index === i ? 5 : 4}
                fill="var(--viz-violet)"
                stroke="hsl(var(--card))"
                strokeWidth="2"
              />
            )}
            {d.net_income != null && (
              <circle
                cx={cx(i)}
                cy={profitY(d.net_income)}
                r={tip?.index === i ? 5 : 4}
                fill="var(--viz-aqua)"
                stroke="hsl(var(--card))"
                strokeWidth="2"
              />
            )}
          </g>
        ))}

        {/* X축 연도 라벨 */}
        {data.map((d, i) => (
          <text
            key={`year-${d.year}`}
            x={cx(i)}
            y={X_LABEL_Y}
            textAnchor="middle"
            fontSize="11"
            className="fill-current tabular-nums"
            opacity={tip === null || tip.index === i ? 0.75 : 0.45}
            fontWeight={tip?.index === i ? 600 : 400}
          >
            {d.year}
          </text>
        ))}

        {/* Hover/포커스 레이어 */}
        {tip !== null && (
          <line
            x1={cx(tip.index)}
            x2={cx(tip.index)}
            y1={A_TOP - 6}
            y2={B_BOTTOM + 8}
            stroke="var(--viz-axis)"
            strokeWidth="1"
            strokeDasharray="3 3"
            pointerEvents="none"
          />
        )}
        {data.map((d, i) => (
          <rect
            key={`hit-${d.year}`}
            x={PAD_L + slot * i}
            y={0}
            width={slot}
            height={CHART_H - 14}
            fill="transparent"
            aria-hidden="true"
            onMouseEnter={() => showTip(i)}
            className="cursor-crosshair"
          />
        ))}
      </svg>

      {/* 툴팁 */}
      {active && tip && (
        <div
          className="pointer-events-none absolute top-4 z-10 w-[178px] rounded-lg border bg-popover px-3 py-2.5 text-popover-foreground shadow-md"
          style={{
            left: tip.alignRight ? undefined : `min(${tip.left}%, 62%)`,
            right: tip.alignRight ? `${Math.max(2, 100 - tip.left)}%` : undefined,
          }}
        >
          <p className="flex items-baseline justify-between text-[11.5px] font-semibold">
            {active.year}년
            <span className="font-normal text-muted-foreground">{compact(active.statement_type, "")}</span>
          </p>
          <dl className="mt-1.5 space-y-1 text-[11.5px]">
            <div className="flex items-center justify-between gap-2">
              <dt className="flex items-center gap-1.5 text-muted-foreground">
                <span className="h-2 w-2 rounded-[2px]" style={{ backgroundColor: "var(--viz-blue)" }} />
                매출액
              </dt>
              <dd className="flex items-center gap-1 font-medium tabular-nums">
                {formatKoreanMoney(active.sales, false)}
                <DeltaChip value={yoyChange(active.sales, activePrev?.sales)} />
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="flex items-center gap-1.5 text-muted-foreground">
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: "var(--viz-violet)" }} />
                영업이익
              </dt>
              <dd className="font-medium tabular-nums">{formatKoreanMoney(active.operating_profit, false)}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="flex items-center gap-1.5 text-muted-foreground">
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: "var(--viz-aqua)" }} />
                당기순이익
              </dt>
              <dd className="font-medium tabular-nums">{formatKoreanMoney(active.net_income, false)}</dd>
            </div>
            {active.operating_profit_margin != null && (
              <div className="flex items-center justify-between gap-2 border-t pt-1">
                <dt className="text-muted-foreground">영업이익률</dt>
                <dd className="font-medium tabular-nums">{fmtPct(active.operating_profit_margin)}</dd>
              </div>
            )}
          </dl>
        </div>
      )}
    </figure>
  );
}

/* ---------------- 반원 게이지 ---------------- */

function polar(cx: number, cy: number, r: number, deg: number) {
  const rad = ((deg - 180) * Math.PI) / 180;
  return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) };
}

function arcPath(cx: number, cy: number, r: number, fromDeg: number, toDeg: number) {
  const start = polar(cx, cy, r, fromDeg);
  const end = polar(cx, cy, r, toDeg);
  const large = toDeg - fromDeg > 180 ? 1 : 0;
  return `M${start.x.toFixed(2)},${start.y.toFixed(2)} A${r},${r} 0 ${large} 1 ${end.x.toFixed(2)},${end.y.toFixed(2)}`;
}

type GaugeProps = {
  label: string;
  value: number | null;
  min: number;
  max: number;
  /** 값 판정 → 색/판정 라벨 (색맹 대비: 라벨 텍스트 병기) */
  judge: (value: number) => { color: string; tag?: string };
  markZero?: boolean;
};

function Gauge({ label, value, min, max, judge, markZero }: GaugeProps) {
  const has = value != null && Number.isFinite(value);
  const clamped = has ? Math.min(max, Math.max(min, value)) : min;
  const angle = ((clamped - min) / (max - min)) * 180;
  const verdict = has ? judge(value) : { color: "var(--viz-muted-bar)" };
  const zeroAngle = ((0 - min) / (max - min)) * 180;
  const zeroOuter = polar(80, 74, 66, zeroAngle);
  const zeroInner = polar(80, 74, 52, zeroAngle);

  return (
    <div className="flex flex-1 flex-col items-center rounded-lg border bg-card px-3 pb-2.5 pt-3">
      <svg viewBox="0 0 160 86" className="block w-full max-w-[168px]" role="img" aria-label={`${label} ${has ? fmtPct(value) : UNKNOWN}`}>
        <path d={arcPath(80, 74, 59, 0, 180)} fill="none" stroke={`color-mix(in srgb, ${verdict.color} 16%, transparent)`} strokeWidth="13" strokeLinecap="round" />
        {has && angle > 1 && (
          <path
            d={arcPath(80, 74, 59, 0, Math.max(2, angle))}
            fill="none"
            stroke={verdict.color}
            strokeWidth="13"
            strokeLinecap="round"
          />
        )}
        {markZero && min < 0 && (
          <line
            x1={zeroInner.x}
            y1={zeroInner.y}
            x2={zeroOuter.x}
            y2={zeroOuter.y}
            stroke="var(--viz-axis)"
            strokeWidth="1.5"
          />
        )}
        <text x={80} y={70} textAnchor="middle" fontSize="21" fontWeight={650} className="fill-current tabular-nums">
          {has ? fmtPct(value) : UNKNOWN}
        </text>
        <text x={polar(80, 74, 59, 0).x} y={84} textAnchor="middle" fontSize="8.5" className="fill-current" opacity={0.5}>
          {min}%
        </text>
        <text x={polar(80, 74, 59, 180).x} y={84} textAnchor="middle" fontSize="8.5" className="fill-current" opacity={0.5}>
          {max}%
        </text>
      </svg>
      <span className="mt-1 flex items-center gap-1.5 text-[11.5px] font-medium text-muted-foreground">
        {label}
        {has && verdict.tag && (
          <span
            className="rounded-full px-1.5 py-px text-[10.5px] font-semibold"
            style={{
              color: verdict.color,
              backgroundColor: `color-mix(in srgb, ${verdict.color} 12%, transparent)`,
            }}
          >
            {verdict.tag}
          </span>
        )}
      </span>
    </div>
  );
}

/* ---------------- 자산 구성 (부채 + 자본) ---------------- */

function CompositionBar({ latest }: { latest: FinancialHistoryEntry }) {
  const debt = latest.total_debt;
  const equity = latest.total_equity;
  const assets = latest.total_assets ?? (debt != null && equity != null ? debt + equity : null);
  if (debt == null && equity == null && assets == null) return null;

  const impaired = equity != null && equity < 0; // 자본잠식
  const base = Math.max(1, (debt ?? 0) + Math.max(0, equity ?? 0));
  const debtPct = ((debt ?? 0) / base) * 100;
  const equityPct = (Math.max(0, equity ?? 0) / base) * 100;

  return (
    <div className="rounded-lg border bg-card px-3.5 py-3">
      <div className="flex items-baseline justify-between gap-2">
        <span className="flex items-center gap-1.5 text-[11.5px] font-medium text-muted-foreground">
          <Landmark className="h-3.5 w-3.5" style={{ color: "var(--viz-blue)" }} aria-hidden="true" />
          재무 상태 구성
        </span>
        <span className="text-[11.5px] tabular-nums text-muted-foreground">
          총자산 <b className="font-semibold text-foreground">{formatKoreanMoney(assets, false)}</b>
        </span>
      </div>

      <div className="mt-2.5 flex h-[16px] w-full gap-[2px] overflow-hidden rounded-[4px]" role="img"
        aria-label={`총부채 ${formatKoreanMoney(debt)}, 총자본 ${formatKoreanMoney(equity)}`}>
        {debt != null && debt > 0 && (
          <span
            className="flex h-full min-w-[3px] items-center justify-center"
            style={{ width: `${debtPct}%`, backgroundColor: "var(--viz-violet)" }}
          >
            {debtPct > 16 && (
              <span className="text-[9.5px] font-semibold text-white/95 tabular-nums">{debtPct.toFixed(0)}%</span>
            )}
          </span>
        )}
        {equity != null && equity > 0 && (
          <span
            className="flex h-full min-w-[3px] items-center justify-center"
            style={{ width: `${equityPct}%`, backgroundColor: "var(--viz-blue)" }}
          >
            {equityPct > 16 && (
              <span className="text-[9.5px] font-semibold text-white/95 tabular-nums">{equityPct.toFixed(0)}%</span>
            )}
          </span>
        )}
      </div>

      <div className="mt-2.5 grid grid-cols-2 gap-1.5">
        <span className="flex items-center gap-1.5 text-[11.5px]">
          <span className="h-[9px] w-[9px] shrink-0 rounded-[2px]" style={{ backgroundColor: "var(--viz-violet)" }} aria-hidden="true" />
          <span className="text-muted-foreground">총부채</span>
          <b className="ml-auto font-semibold tabular-nums">{formatKoreanMoney(debt, false)}</b>
        </span>
        <span className="flex items-center gap-1.5 text-[11.5px]">
          <span className="h-[9px] w-[9px] shrink-0 rounded-[2px]" style={{ backgroundColor: "var(--viz-blue)" }} aria-hidden="true" />
          <span className="text-muted-foreground">총자본</span>
          <b
            className="ml-auto font-semibold tabular-nums"
            style={impaired ? { color: "var(--status-critical)" } : undefined}
          >
            {formatKoreanMoney(equity, false)}
          </b>
        </span>
      </div>

      {impaired && (
        <p
          className="mt-2 flex items-center gap-1.5 rounded-md px-2 py-1.5 text-[11px] font-medium"
          style={{
            color: "var(--status-critical)",
            backgroundColor: "color-mix(in srgb, var(--status-critical) 9%, transparent)",
          }}
        >
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          총자본이 음수인 자본잠식 상태입니다.
        </p>
      )}
    </div>
  );
}

/* ---------------- 연도별 상세 테이블 (표 형태 대체 뷰) ---------------- */

const TABLE_ROWS: { label: string; pick: (d: FinancialHistoryEntry) => string }[] = [
  { label: "매출액", pick: (d) => formatKoreanMoney(d.sales, false) },
  { label: "영업이익", pick: (d) => formatKoreanMoney(d.operating_profit, false) },
  { label: "당기순이익", pick: (d) => formatKoreanMoney(d.net_income, false) },
  { label: "총자산", pick: (d) => formatKoreanMoney(d.total_assets, false) },
  { label: "총부채", pick: (d) => formatKoreanMoney(d.total_debt, false) },
  { label: "총자본", pick: (d) => formatKoreanMoney(d.total_equity, false) },
  { label: "영업이익률", pick: (d) => fmtPct(d.operating_profit_margin) },
  { label: "부채비율", pick: (d) => fmtPct(d.debt_ratio) },
];

function YearTable({ entries }: { entries: FinancialHistoryEntry[] }) {
  const columns = entries.slice(-8);
  return (
    <div className="overflow-x-auto rounded-lg border">
      <table className="w-full min-w-[420px] border-collapse text-[12px]">
        <thead>
          <tr className="bg-muted/60">
            <th className="sticky left-0 bg-muted px-3 py-2 text-left font-medium text-muted-foreground">
              항목 (단위: 원)
            </th>
            {columns.map((d) => (
              <th key={d.year} className="px-3 py-2 text-right font-semibold tabular-nums">
                {d.year}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {TABLE_ROWS.map((row) => (
            <tr key={row.label} className="border-t even:bg-muted/25">
              <th className="sticky left-0 bg-card px-3 py-1.5 text-left font-medium text-muted-foreground">
                {row.label}
              </th>
              {columns.map((d) => (
                <td key={d.year} className="whitespace-nowrap px-3 py-1.5 text-right tabular-nums">
                  {row.pick(d)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ---------------- 스켈레톤 ---------------- */

function FinancialSkeleton() {
  return (
    <div className="space-y-2" aria-hidden="true">
      <div className="grid grid-cols-3 gap-2">
        {[0, 1, 2].map((i) => (
          <div key={i} className="h-[86px] animate-pulse rounded-lg border bg-muted/50" />
        ))}
      </div>
      <div className="h-[220px] animate-pulse rounded-lg border bg-muted/40" />
      <div className="grid grid-cols-2 gap-2">
        <div className="h-[120px] animate-pulse rounded-lg border bg-muted/40" />
        <div className="h-[120px] animate-pulse rounded-lg border bg-muted/40" />
      </div>
    </div>
  );
}

/* ---------------- 섹션 진입점 ---------------- */

export function FinancialSection({ company }: { company: Company }) {
  const crno = String(company.business_registration_number ?? company.id ?? "").trim();
  const summaryEntry = useMemo(() => summaryToEntry(company), [company]);
  const [history, setHistory] = useState<FinancialHistoryEntry[] | null>(summaryEntry ? null : []);

  useEffect(() => {
    if (!summaryEntry || !crno) {
      setHistory([]);
      return;
    }
    let alive = true;
    setHistory(null);
    fetchFinancialHistory(crno).then((rows) => {
      if (alive) setHistory(rows);
    });
    return () => {
      alive = false;
    };
  }, [company.id]);

  if (!summaryEntry) {
    return (
      <p className="rounded-lg border border-dashed px-4 py-3 text-[13px] text-muted-foreground">
        수집된 재무 정보가 없습니다.
      </p>
    );
  }

  if (history === null) return <FinancialSkeleton />;

  const series = history.length > 0 ? history : [summaryEntry];
  const latest = series[series.length - 1];
  const prev = series.length > 1 ? series[series.length - 2] : undefined;

  /* 공시 재무의 최신 연도가 2년 이상 지난 경우, 기본 정보의 매출액(웹 수집 최신값)과
     기준 시점이 달라 값이 어긋나 보인다. 그 차이를 명시해 오해를 막는다. */
  const scaleRevenue = compact(company.scale?.revenue, "");
  const yearsBehind = latest.year ? new Date().getFullYear() - latest.year : 0;
  const showBasisNote = Boolean(scaleRevenue) && yearsBehind >= 2;

  return (
    <div className="space-y-2">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 px-0.5 text-[11px] text-muted-foreground">
        <TrendingUp className="h-3.5 w-3.5" style={{ color: "var(--viz-blue)" }} aria-hidden="true" />
        {formatFinancialDate(latest.base_date ?? company.financials?.base_date)} 기준
        {compact(latest.statement_type ?? company.financials?.statement_type, "") && (
          <span className="rounded-full border px-1.5 py-px text-[10.5px]">
            {compact(latest.statement_type ?? company.financials?.statement_type)}
          </span>
        )}
        {series.length > 1 && (
          <span className="tabular-nums">
            {series[0].year}–{latest.year}년 · {series.length}개 연도
          </span>
        )}
      </p>

      {showBasisNote && (
        <p
          className="flex items-start gap-2 rounded-md px-3 py-2.5 text-[13.5px] leading-relaxed"
          style={{
            color: "var(--status-warning)",
            backgroundColor: "color-mix(in srgb, var(--status-warning) 9%, transparent)",
          }}
        >
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span className="text-foreground">
            공시 재무는 <b className="tabular-nums">FY {latest.year}</b>까지입니다. 기본 정보의{" "}
            <b>매출액 {scaleRevenue}</b>이 더 최신 값이라 아래 수치와 다를 수 있습니다.
          </span>
        </p>
      )}

      <KpiTiles latest={latest} prev={prev} />

      {series.length > 1 && (
        <div className="rounded-lg border bg-card px-3 pb-2 pt-3">
          <TrendChart entries={series} />
        </div>
      )}

      <div className="flex gap-2">
        <Gauge
          label="영업이익률"
          value={latest.operating_profit_margin ?? null}
          min={-20}
          max={40}
          markZero
          judge={(value) =>
            value < 0
              ? { color: "var(--status-critical)", tag: "적자" }
              : { color: "var(--viz-blue)" }
          }
        />
        <Gauge
          label="부채비율"
          value={latest.debt_ratio ?? null}
          min={0}
          max={400}
          judge={(value) =>
            value < 100
              ? { color: "var(--viz-blue)", tag: "양호" }
              : value < 200
                ? { color: "var(--status-warning)", tag: "보통" }
                : { color: "var(--status-critical)", tag: "높음" }
          }
        />
      </div>

      <CompositionBar latest={latest} />

      <Collapsible>
        <CollapsibleTrigger className="group flex w-full items-center justify-between rounded-md px-1 py-1.5 text-[12.5px] font-medium text-muted-foreground transition-colors hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
          연도별 상세 수치 보기
          <ChevronDown
            className="h-4 w-4 transition-transform group-data-[state=open]:rotate-180"
            aria-hidden="true"
          />
        </CollapsibleTrigger>
        <CollapsibleContent className="collapse-anim">
          <div className="pt-1.5">
            <YearTable entries={series} />
          </div>
        </CollapsibleContent>
      </Collapsible>
    </div>
  );
}
