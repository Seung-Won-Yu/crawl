import { useMemo, useState, type ReactNode } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  ArrowUpRight,
  AtSign,
  Building2,
  Factory,
  Gauge,
  Globe,
  Layers,
  Mail,
  MapPin,
  Phone,
  Printer,
  Share2,
} from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
  type AggRow,
  type Filters,
  UNKNOWN,
  checkCount,
  districtAgg,
  flagCounts,
  formatNumber,
  formatShare,
  industryAgg,
  regionAgg,
  scaleAgg,
  supportsSubregionFilter,
  totalCompanies,
} from "@/lib/companies";
import { BarList, MeterList, type BarDatum, type MeterDatum } from "@/components/charts";

type OverviewProps = {
  goToList: (patch: Partial<Filters>) => void;
};

/* ---------------- stat tiles ---------------- */

type StatTone = "blue" | "warning" | "aqua" | "violet";

const toneColor: Record<StatTone, string> = {
  blue: "var(--viz-blue)",
  warning: "var(--status-warning)",
  aqua: "var(--viz-aqua)",
  violet: "var(--viz-violet)",
};

type StatTileProps = {
  label: string;
  value: number;
  sub: string;
  tone: StatTone;
  icon: ReactNode;
  onClick?: () => void;
};

function StatTile({ label, value, sub, tone, icon, onClick }: StatTileProps) {
  const color = toneColor[tone];
  const clickable = Boolean(onClick);
  const Tile = (clickable ? "button" : "div") as "button";
  return (
    <Tile
      type={clickable ? "button" : undefined}
      onClick={onClick}
      className={cn(
        "group relative overflow-hidden rounded-lg border bg-card px-5 py-4 text-left shadow-sm",
        clickable &&
          "cursor-pointer transition-[transform,box-shadow] duration-200 [transition-timing-function:var(--ease-out-strong)] hover:-translate-y-0.5 hover:shadow-md active:translate-y-0 active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none motion-reduce:hover:translate-y-0 motion-reduce:active:scale-100",
      )}
      style={{ borderColor: `color-mix(in srgb, ${color} 30%, hsl(var(--border)))` }}
    >
      {/* 톤 워시 — 좌상단에서 은은하게 빠지는 틴트 */}
      <span
        className="pointer-events-none absolute inset-0"
        style={{
          background: `linear-gradient(135deg, color-mix(in srgb, ${color} 9%, transparent), transparent 60%)`,
        }}
        aria-hidden="true"
      />
      <span className="relative flex items-center gap-2.5">
        <span
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px]"
          style={{ backgroundColor: `color-mix(in srgb, ${color} 15%, transparent)`, color }}
          aria-hidden="true"
        >
          {icon}
        </span>
        <span className="text-[13px] font-medium text-muted-foreground">{label}</span>
        {clickable && (
          <ArrowUpRight
            className="absolute right-0 top-0 h-4 w-4 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100"
            aria-hidden="true"
          />
        )}
      </span>
      <b className="relative mt-2.5 block text-[28px] font-semibold leading-tight tracking-tight text-foreground">
        {formatNumber(value)}
      </b>
      <span className="relative mt-0.5 block text-xs text-muted-foreground">{sub}</span>
    </Tile>
  );
}

/* ---------------- card header icon chip ---------------- */

function CardIcon({ color, children }: { color: string; children: ReactNode }) {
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

/* ---------------- tinted chart card ----------------
 * 카드 hue를 프레임(상단 액센트 바 + 헤더 틴트 + 보더)에만 입히고
 * 플롯 영역은 card 표면으로 되돌려 막대 읽기를 방해하지 않는다. */

function ChartCard({ color, children }: { color: string; children: ReactNode }) {
  return (
    <Card
      className="relative overflow-hidden shadow-sm"
      style={{
        borderColor: `color-mix(in srgb, ${color} 32%, hsl(var(--border)))`,
        background: `linear-gradient(180deg, color-mix(in srgb, ${color} 10%, hsl(var(--card))) 0%, hsl(var(--card)) 42%)`,
      }}
    >
      <span
        className="absolute inset-x-0 top-0 h-[3px]"
        style={{ backgroundColor: color }}
        aria-hidden="true"
      />
      {children}
    </Card>
  );
}

/* ---------------- fold helper ---------------- */

function foldRows(rows: AggRow[], visibleCount: number, expanded: boolean) {
  if (expanded || rows.length <= visibleCount + 1) {
    return { shown: rows, folded: [] as AggRow[] };
  }
  return { shown: rows.slice(0, visibleCount), folded: rows.slice(visibleCount) };
}

function FoldToggle({
  foldedCount,
  foldedSum,
  expanded,
  onToggle,
  unitLabel,
}: {
  foldedCount: number;
  foldedSum: number;
  expanded: boolean;
  onToggle: () => void;
  unitLabel: string;
}) {
  if (foldedCount === 0 && !expanded) return null;
  return (
    <button
      type="button"
      onClick={onToggle}
      className="mt-1 flex w-full items-center justify-between rounded-md px-2 py-1.5 text-xs text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {expanded ? (
        <span>접기</span>
      ) : (
        <span>
          그 외 {unitLabel} {formatNumber(foldedCount)}곳 · {formatNumber(foldedSum)}개 기업 모두 보기
        </span>
      )}
      <span aria-hidden="true">{expanded ? "↑" : "↓"}</span>
    </button>
  );
}

/* ---------------- region card (with district drill-down) ---------------- */

function RegionCard({ goToList }: OverviewProps) {
  const [drillRegion, setDrillRegion] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);

  const drillRows = useMemo(
    () => (drillRegion ? districtAgg(drillRegion) : []),
    [drillRegion],
  );
  const drillTotal = useMemo(
    () => drillRows.reduce((sum, row) => sum + row.count, 0),
    [drillRows],
  );

  const openDrill = (region: string) => {
    if (supportsSubregionFilter(region)) {
      setDrillRegion(region);
      setExpanded(false);
    } else {
      goToList({ region: [region] });
    }
  };

  const closeDrill = () => {
    setDrillRegion(null);
    setExpanded(false);
  };

  const rows: AggRow[] = drillRegion ? drillRows : regionAgg;
  const { shown, folded } = foldRows(rows, drillRegion ? 10 : 8, expanded);
  const foldedSum = folded.reduce((sum, row) => sum + row.count, 0);

  const data: BarDatum[] = shown.map((row) => ({
    key: row.key,
    label: row.key,
    count: row.count,
    onClick: drillRegion
      ? () =>
          row.key === UNKNOWN
            ? goToList({ region: [drillRegion] })
            : goToList({ region: [drillRegion], district: [row.key] })
      : () => openDrill(row.key),
  }));
  return (
    <ChartCard color="var(--viz-blue)">
      <CardHeader className="flex-row items-start justify-between space-y-0 pb-3">
        <div className="flex items-start gap-3">
          <CardIcon color="var(--viz-blue)">
            <MapPin className="h-4 w-4" />
          </CardIcon>
          <div className="space-y-1">
            {drillRegion ? (
              <>
                <CardTitle className="flex items-center gap-2 text-[15px] font-semibold">
                  <button
                    type="button"
                    onClick={closeDrill}
                    className="inline-flex h-6 w-6 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    aria-label="전체 지역으로 돌아가기"
                  >
                    <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                  </button>
                  {drillRegion} 세부지역 분포
                </CardTitle>
                <CardDescription className="text-xs">
                  {formatNumber(drillTotal)}개 기업 · 세부지역을 선택하면 기업 목록으로 이동합니다
                </CardDescription>
              </>
            ) : (
              <>
                <CardTitle className="text-[15px] font-semibold">지역별 기업 분포</CardTitle>
                <CardDescription className="text-xs">
                  지역을 선택하면 세부지역 분포를 볼 수 있습니다
                </CardDescription>
              </>
            )}
          </div>
        </div>
      </CardHeader>
      <CardContent className="pb-4">
        {/* 드릴다운 전환 시 remount → grow-in 스태거가 다시 재생 (상태 변화 표시) */}
        <BarList
          key={drillRegion ?? "__all"}
          data={data}
          total={drillRegion ? drillTotal : totalCompanies}
        />
        <FoldToggle
          foldedCount={folded.length}
          foldedSum={foldedSum}
          expanded={expanded}
          onToggle={() => setExpanded((value) => !value)}
          unitLabel={drillRegion ? "세부지역" : "지역"}
        />
        {drillRegion && (
          <Button
            variant="outline"
            size="sm"
            className="mt-3 w-full justify-between"
            onClick={() => goToList({ region: [drillRegion] })}
          >
            {drillRegion} 기업 {formatNumber(drillTotal)}개 목록 보기
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Button>
        )}
      </CardContent>
    </ChartCard>
  );
}

/* ---------------- industry card ---------------- */

function IndustryCard({ goToList }: OverviewProps) {
  const [expanded, setExpanded] = useState(false);
  const { shown, folded } = foldRows(industryAgg, 10, expanded);
  const foldedSum = folded.reduce((sum, row) => sum + row.count, 0);

  const data: BarDatum[] = shown.map((row) => ({
    key: row.key,
    label: row.key,
    count: row.count,
    onClick: () => goToList({ industry: [row.key] }),
  }));

  return (
    <ChartCard color="var(--viz-aqua)">
      <CardHeader className="pb-3">
        <div className="flex items-start gap-3">
          <CardIcon color="var(--viz-aqua)">
            <Factory className="h-4 w-4" />
          </CardIcon>
          <div className="space-y-1">
            <CardTitle className="text-[15px] font-semibold">업종별 기업 분포</CardTitle>
            <CardDescription className="text-xs">
              업종을 선택하면 해당 기업 목록으로 이동합니다
            </CardDescription>
          </div>
        </div>
      </CardHeader>
      <CardContent className="pb-4">
        <BarList data={data} total={totalCompanies} color="var(--viz-aqua)" />
        <FoldToggle
          foldedCount={folded.length}
          foldedSum={foldedSum}
          expanded={expanded}
          onToggle={() => setExpanded((value) => !value)}
          unitLabel="업종"
        />
      </CardContent>
    </ChartCard>
  );
}

/* ---------------- scale card ---------------- */

function ScaleCard({ goToList }: OverviewProps) {
  const data: BarDatum[] = scaleAgg.map((row) => ({
    key: row.key,
    label: row.key,
    count: row.count,
    muted: row.key === UNKNOWN,
    onClick: () => goToList({ scale: [row.key] }),
  }));

  return (
    <ChartCard color="var(--viz-orange)">
      <CardHeader className="pb-3">
        <div className="flex items-start gap-3">
          <CardIcon color="var(--viz-orange)">
            <Layers className="h-4 w-4" />
          </CardIcon>
          <div className="space-y-1">
            <CardTitle className="text-[15px] font-semibold">기업 규모</CardTitle>
            <CardDescription className="text-xs">기업 유형 분류 기준</CardDescription>
          </div>
        </div>
      </CardHeader>
      <CardContent className="pb-4">
        <BarList data={data} total={totalCompanies} color="var(--viz-orange)" />
      </CardContent>
    </ChartCard>
  );
}

/* ---------------- coverage card ---------------- */

/** 연락처 유형별 고정 hue — CompanyDetail의 연락처 아이콘과 동일한 매핑 */
const coverageHues: Record<string, { color: string; track: string }> = {
  phone: { color: "var(--viz-blue)", track: "var(--viz-blue-track)" },
  fax: { color: "var(--viz-orange)", track: "var(--viz-orange-track)" },
  homepage: { color: "var(--viz-aqua)", track: "var(--viz-aqua-track)" },
  email: { color: "var(--viz-violet)", track: "var(--viz-violet-track)" },
  sns: { color: "var(--viz-magenta)", track: "var(--viz-magenta-track)" },
};

function CoverageCard() {
  const iconClass = "h-3.5 w-3.5 shrink-0";
  const rows = [
    { key: "phone", label: "전화", icon: <Phone className={iconClass} aria-hidden="true" />, count: flagCounts.has_phone },
    { key: "fax", label: "팩스", icon: <Printer className={iconClass} aria-hidden="true" />, count: flagCounts.has_fax },
    { key: "homepage", label: "홈페이지", icon: <Globe className={iconClass} aria-hidden="true" />, count: flagCounts.has_homepage },
    { key: "email", label: "이메일", icon: <Mail className={iconClass} aria-hidden="true" />, count: flagCounts.has_email },
    { key: "sns", label: "SNS", icon: <Share2 className={iconClass} aria-hidden="true" />, count: flagCounts.has_sns },
  ];

  const data: MeterDatum[] = rows.map((row) => {
    const hue = coverageHues[row.key];
    return {
      ...row,
      icon: (
        <span style={{ color: hue.color }} aria-hidden="true">
          {row.icon}
        </span>
      ),
      color: hue.color,
      track: hue.track,
    };
  });

  return (
    <ChartCard color="var(--viz-violet)">
      <CardHeader className="pb-3">
        <div className="flex items-start gap-3">
          <CardIcon color="var(--viz-violet)">
            <Gauge className="h-4 w-4" />
          </CardIcon>
          <div className="space-y-1">
            <CardTitle className="text-[15px] font-semibold">연락처 · 정보 보유율</CardTitle>
            <CardDescription className="text-xs">전체 기업 대비 보유 비율</CardDescription>
          </div>
        </div>
      </CardHeader>
      <CardContent className="pb-5">
        <MeterList data={data} total={totalCompanies} />
      </CardContent>
    </ChartCard>
  );
}

/* ---------------- overview ---------------- */

export function Overview({ goToList }: OverviewProps) {
  return (
    <div className="flex flex-col gap-4">
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-label="요약 지표">
        <StatTile
          label="전체 기업"
          value={totalCompanies}
          sub={`${formatNumber(regionAgg.length)}개 지역 · ${formatNumber(industryAgg.length)}개 업종`}
          tone="blue"
          icon={<Building2 className="h-[18px] w-[18px]" />}
        />
        <StatTile
          label="확인 필요"
          value={checkCount}
          sub={`전체의 ${formatShare(checkCount, totalCompanies)}`}
          tone="warning"
          icon={<AlertTriangle className="h-[18px] w-[18px]" />}
          onClick={() => goToList({ status: ["check"] })}
        />
        <StatTile
          label="홈페이지 보유"
          value={flagCounts.has_homepage}
          sub={`전체의 ${formatShare(flagCounts.has_homepage, totalCompanies)}`}
          tone="aqua"
          icon={<Globe className="h-[18px] w-[18px]" />}
        />
        <StatTile
          label="이메일 · SNS 보유"
          value={flagCounts.has_email_or_sns}
          sub={`전체의 ${formatShare(flagCounts.has_email_or_sns, totalCompanies)}`}
          tone="violet"
          icon={<AtSign className="h-[18px] w-[18px]" />}
          onClick={() => goToList({ contact: ["has"] })}
        />
      </section>

      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2" aria-label="분포 차트">
        <RegionCard goToList={goToList} />
        <IndustryCard goToList={goToList} />
      </section>

      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2" aria-label="구성 차트">
        <ScaleCard goToList={goToList} />
        <CoverageCard />
      </section>
    </div>
  );
}
