import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  AlertTriangle,
  BadgeCheck,
  CheckCircle2,
  ChevronDown,
  ExternalLink,
  Factory,
  Globe,
  HelpCircle,
  Landmark,
  Mail,
  Phone,
  Printer,
  Share2,
  XCircle,
} from "lucide-react";
import {
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { Separator } from "@/components/ui/separator";
import { FinancialSection } from "@/components/financial";
import { cn } from "@/lib/utils";
import {
  type Company,
  compact,
  contactLabels,
  formatNumber,
  isLinkUrl,
  scaleGroup,
  statusLabels,
  UNKNOWN,
} from "@/lib/companies";

function StatusPill({ status }: { status?: string }) {
  const key = status && statusLabels[status] ? status : "unknown";
  const meta: Record<string, { color: string; icon: ReactNode }> = {
    success: {
      color: "var(--status-good)",
      icon: <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />,
    },
    check: {
      color: "var(--status-warning)",
      icon: <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />,
    },
    failed: {
      color: "var(--ink-muted)",
      icon: <XCircle className="h-3.5 w-3.5" aria-hidden="true" />,
    },
    unknown: {
      color: "var(--ink-muted)",
      icon: <HelpCircle className="h-3.5 w-3.5" aria-hidden="true" />,
    },
  };
  const { color, icon } = meta[key];
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium text-white"
      style={{
        borderColor: `color-mix(in srgb, ${color} 55%, transparent)`,
        backgroundColor: `color-mix(in srgb, ${color} 22%, transparent)`,
      }}
    >
      <span style={{ color }}>{icon}</span>
      {statusLabels[key]}
    </span>
  );
}

function KvRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex gap-3 py-[7px] text-[13px] leading-relaxed">
      <dt className="w-[72px] shrink-0 text-muted-foreground">{label}</dt>
      <dd className="min-w-0 flex-1 break-words text-foreground">{children}</dd>
    </div>
  );
}

function SectionTitle({ color, children }: { color: string; children: ReactNode }) {
  return (
    <h3 className="flex items-center gap-2 text-[13px] font-semibold uppercase tracking-wide text-muted-foreground">
      <span
        className="h-3.5 w-1 shrink-0 rounded-full"
        style={{ backgroundColor: color }}
        aria-hidden="true"
      />
      {children}
    </h3>
  );
}

/** 데이터 출처 카드 — 이 기업 정보가 어느 원천에서 왔는지 항상 보이게 표기.
 *  수집 이력이 없으면 흐리게 처리해 "있음/없음"이 한눈에 구분된다. */
function OriginCard({
  color,
  icon,
  name,
  kind,
  detail,
  active,
}: {
  color: string;
  icon: ReactNode;
  name: string;
  kind: string;
  detail: string;
  active: boolean;
}) {
  return (
    <div
      className="flex items-start gap-2.5 rounded-lg border px-3 py-2.5"
      style={
        active
          ? {
              borderColor: `color-mix(in srgb, ${color} 32%, hsl(var(--border)))`,
              backgroundColor: `color-mix(in srgb, ${color} 6%, transparent)`,
            }
          : undefined
      }
    >
      <span
        className="mt-px flex h-7 w-7 shrink-0 items-center justify-center rounded-md"
        style={{
          color: active ? color : "hsl(var(--muted-foreground))",
          backgroundColor: `color-mix(in srgb, ${active ? color : "hsl(var(--muted-foreground))"} 13%, transparent)`,
        }}
        aria-hidden="true"
      >
        {icon}
      </span>
      <span className="min-w-0">
        <span className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
          <b className={cn("text-[13px] font-semibold", !active && "text-muted-foreground")}>{name}</b>
          <span
            className="rounded-full border px-1.5 py-px text-[10.5px] text-muted-foreground"
            style={active ? { borderColor: `color-mix(in srgb, ${color} 30%, transparent)` } : undefined}
          >
            {kind}
          </span>
        </span>
        <span className="mt-1 block text-[12px] leading-relaxed text-muted-foreground">{detail}</span>
      </span>
    </div>
  );
}

function ContactLink({ type, value }: { type: string; value: string }) {
  if (type === "email") {
    return (
      <a href={`mailto:${value}`} className="break-all text-primary hover:underline">
        {value}
      </a>
    );
  }
  if (type === "phone_number") {
    return (
      <a href={`tel:${value.replace(/[^\d+]/g, "")}`} className="text-primary hover:underline">
        {value}
      </a>
    );
  }
  if (isLinkUrl(value)) {
    return (
      <a
        href={value}
        target="_blank"
        rel="noopener noreferrer"
        className="break-all text-primary hover:underline"
      >
        {value}
      </a>
    );
  }
  return <span className="break-all">{value}</span>;
}

/* 연락처 유형별 hue — Overview의 보유율 미터와 동일한 매핑 */
const contactIcons: Record<string, ReactNode> = {
  phone_number: (
    <Phone className="h-3.5 w-3.5" style={{ color: "var(--viz-blue)" }} aria-hidden="true" />
  ),
  fax_number: (
    <Printer className="h-3.5 w-3.5" style={{ color: "var(--viz-orange)" }} aria-hidden="true" />
  ),
  email: (
    <Mail className="h-3.5 w-3.5" style={{ color: "var(--viz-violet)" }} aria-hidden="true" />
  ),
  sns: (
    <Share2 className="h-3.5 w-3.5" style={{ color: "var(--viz-magenta)" }} aria-hidden="true" />
  ),
};

type CompanyDetailProps = {
  company: Company | null;
  onClose: () => void;
};

export function CompanyDetail({ company, onClose }: CompanyDetailProps) {
  const contentRef = useRef<HTMLDivElement>(null);
  const contacts = (company?.contacts ?? []).filter((item) =>
    ["email", "sns", "phone_number", "fax_number"].includes(item.type),
  );
  const evidence = (company?.field_evidence ?? []).filter(
    (item) => item.source || item.source_url,
  );
  const sources = [...new Set(evidence.map((item) => item.source).filter(Boolean))] as string[];
  const homepageEvidence = (company?.field_evidence ?? []).find(
    (item) => item.field === "homepage" && item.source_url,
  );
  const scale = company ? scaleGroup(company.scale?.company_type) : "";

  /* 웹 크롤링이 이 기업에서 실제로 채운 항목 — 실존하는 값만 나열한다.
     (field_evidence는 현재 파이프라인에서 채우지 않으므로 개수로 표기하지 않는다) */
  const crawledItems = company
    ? [
        contacts.length > 0 ? `연락처 ${formatNumber(contacts.length)}건` : "",
        company.flags?.has_homepage || company.homepage ? "공식 홈페이지" : "",
        compact(company.business_overview, "") ? "기업 개요" : "",
        compact(company.scale?.employee_count, "") ? "사원수" : "",
        compact(company.scale?.revenue, "") ? "매출액(최신)" : "",
        compact(company.owner ?? company.representative?.name, "") ? "대표자" : "",
        (company.url_map?.length ?? 0) > 0 ? `주요 URL ${formatNumber(company.url_map!.length)}건` : "",
      ].filter(Boolean)
    : [];

  /** 시트 스크롤 진행률(0~1) — 헤더 하단 라인이 이만큼 채워진다 */
  const [sheetProgress, setSheetProgress] = useState(0);

  // 새 기업을 열 때 항상 맨 위부터 보이도록 스크롤 초기화
  useEffect(() => {
    contentRef.current?.scrollTo({ top: 0 });
    setSheetProgress(0);
  }, [company?.id]);

  /* 시트 자체가 스크롤 컨테이너(overflow-y-auto)다.
     ref로 addEventListener를 붙이는 대신 React onScroll을 쓴다 — scroll은
     버블링하지 않지만 React는 해당 요소에 직접 붙여주므로 확실히 동작한다. */
  const handleSheetScroll = (event: React.UIEvent<HTMLDivElement>) => {
    const node = event.currentTarget;
    const scrollable = node.scrollHeight - node.clientHeight;
    setSheetProgress(scrollable > 0 ? Math.min(1, Math.max(0, node.scrollTop / scrollable)) : 0);
  };

  return (
    <Sheet open={Boolean(company)} onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        ref={contentRef}
        className="no-scrollbar flex w-full flex-col gap-0 overflow-y-auto p-0 sm:max-w-[620px] [&>button]:hidden"
        onScroll={handleSheetScroll}
      >
        {company && (
          <>
            {/* 상단 고정 헤더 — 스크롤해도 회사명/상태가 항상 보임 */}
            <SheetHeader
              className="sticky top-0 z-30 shrink-0 space-y-2 overflow-hidden border-b border-white/10 px-6 pb-4 pr-14 pt-5 text-left shadow-[0_8px_24px_rgba(6,17,39,0.35)]"
              style={{
                background:
                  "linear-gradient(125deg, var(--brand-deep) 0%, var(--brand-mid) 58%, var(--brand-glow) 100%)",
              }}
            >
              {/* electric blue 글로우 — 헤더 우상단 포인트 */}
              <span
                className="pointer-events-none absolute -right-14 -top-24 h-52 w-52 rounded-full opacity-[0.32] blur-3xl"
                style={{ background: "var(--viz-blue)" }}
                aria-hidden="true"
              />
              {/* 스크롤 진행 바 — 시트 오른쪽 스크롤바 대신 헤더 하단 라인이 채워진다 */}
              <span
                className="pointer-events-none absolute inset-x-0 bottom-0 h-[3px] bg-white/[0.14]"
                role="progressbar"
                aria-label="상세 내용 스크롤 진행률"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.round(sheetProgress * 100)}
              >
                <span
                  className="absolute inset-y-0 left-0 block will-change-[width]"
                  style={{
                    width: `${sheetProgress * 100}%`,
                    background:
                      "linear-gradient(90deg, var(--viz-blue), color-mix(in srgb, var(--viz-blue) 55%, #7dd3fc))",
                  }}
                  aria-hidden="true"
                />
              </span>
              <div className="relative flex flex-wrap items-center gap-1.5">
                <StatusPill status={company.status} />
                {compact(company.industry_group, "") && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-white/25 bg-white/10 px-2.5 py-0.5 text-xs font-medium text-slate-100">
                    <Factory className="h-3 w-3 opacity-80" aria-hidden="true" />
                    {company.industry_group}
                  </span>
                )}
                {scale && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-white/25 bg-white/10 px-2.5 py-0.5 text-xs font-medium text-slate-100">
                    <BadgeCheck className="h-3 w-3 opacity-80" aria-hidden="true" />
                    {scale}
                  </span>
                )}
              </div>
              <SheetTitle className="relative truncate text-[18px] font-semibold leading-snug text-white">
                {compact(company.company_name)}
              </SheetTitle>
              <div className="relative flex flex-wrap items-center gap-x-3 gap-y-1.5">
                <SheetDescription className="text-xs text-slate-300/95">
                  법인등록번호 {compact(company.business_registration_number, "없음")}
                </SheetDescription>
                {company.homepage && (
                  <a
                    href={company.homepage}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 rounded-md bg-[var(--viz-blue)] px-2 py-[3px] text-[11px] font-medium text-white transition-colors hover:bg-[color-mix(in_srgb,var(--viz-blue)_85%,white)]"
                    title={homepageEvidence ? `근거: ${compact(homepageEvidence.source)}` : undefined}
                  >
                    <Globe className="h-3 w-3" aria-hidden="true" />
                    홈페이지
                    <ExternalLink className="h-2.5 w-2.5" aria-hidden="true" />
                  </a>
                )}
              </div>
              {/* 닫기 — sticky 헤더에 앵커: 스크롤·애니메이션과 무관하게 항상 같은 자리 */}
              <SheetClose className="absolute right-4 top-4 z-10 !mt-0 rounded-md p-1.5 text-slate-300 transition-colors hover:bg-white/10 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                <X className="h-4 w-4" aria-hidden="true" />
                <span className="sr-only">닫기</span>
              </SheetClose>
            </SheetHeader>

            <div className="flex flex-col gap-6 px-6 py-6">
              <section className="space-y-2">
                <SectionTitle color="var(--viz-blue)">기본 정보</SectionTitle>
                <dl className="divide-y divide-border/70 rounded-lg border px-4 py-1">
                  <KvRow label="대표자">{compact(company.owner)}</KvRow>
                  <KvRow label="주소">{compact(company.registered_address)}</KvRow>
                  <KvRow label="업종">{compact(company.industry_group)}</KvRow>
                  <KvRow label="업종 원문">{compact(company.industry)}</KvRow>
                  <KvRow label="규모">{scale || UNKNOWN}</KvRow>
                  <KvRow label="사원수">{compact(company.scale?.employee_count)}</KvRow>
                  {/* 웹 수집 최신값 — 아래 재무 정보(공시 기준 연도값)와 시점이 달라
                      값이 어긋나 보일 수 있으므로 '최신'임을 명시한다 */}
                  <KvRow label="매출액">
                    <span className="flex flex-wrap items-center gap-1.5">
                      {compact(company.scale?.revenue)}
                      {compact(company.scale?.revenue, "") && (
                        <span
                          className="rounded-full border px-1.5 py-px text-[10.5px] font-semibold"
                          style={{
                            color: "var(--viz-blue)",
                            borderColor: "color-mix(in srgb, var(--viz-blue) 40%, transparent)",
                            backgroundColor: "color-mix(in srgb, var(--viz-blue) 10%, transparent)",
                          }}
                          title="웹 수집 기준 최신 매출액입니다. 아래 재무 정보는 공시 기준 연도별 값입니다."
                        >
                          최신
                        </span>
                      )}
                    </span>
                  </KvRow>
                </dl>
              </section>

              <section className="space-y-2">
                <SectionTitle color="var(--viz-violet)">재무 정보</SectionTitle>
                <FinancialSection company={company} />
              </section>

              {compact(company.business_overview, "") && (
                <section className="space-y-2">
                  <SectionTitle color="var(--viz-aqua)">기업 개요</SectionTitle>
                  <p className="rounded-lg border px-4 py-3 text-[13px] leading-relaxed text-foreground">
                    {company.business_overview}
                  </p>
                </section>
              )}

              <section className="space-y-2">
                <SectionTitle color="var(--viz-orange)">연락처</SectionTitle>
                {contacts.length === 0 ? (
                  <p className="rounded-lg border border-dashed px-4 py-3 text-[13px] text-muted-foreground">
                    수집된 연락처가 없습니다.
                  </p>
                ) : (
                  <div className="divide-y divide-border/70 rounded-lg border px-4 py-1">
                    {contacts.map((item, index) => (
                      <div
                        key={`${item.type}-${index}`}
                        className="flex items-center gap-3 py-[9px] text-[13px]"
                      >
                        <span className="flex w-[72px] shrink-0 items-center gap-1.5 text-muted-foreground">
                          {contactIcons[item.type]}
                          {contactLabels[item.type] ?? item.type}
                        </span>
                        <span className="min-w-0 flex-1">
                          <ContactLink type={item.type} value={item.value} />
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <Separator />

              <section className="space-y-2.5">
                <SectionTitle color="var(--viz-aqua)">근거 출처</SectionTitle>
                {/* 두 원천을 항상 노출 — 재무는 공공데이터, 나머지는 자체 크롤링 */}
                <div className="grid gap-2 sm:grid-cols-2">
                  <OriginCard
                    color="var(--viz-violet)"
                    icon={<Landmark className="h-4 w-4" />}
                    name="금융위원회 공공데이터"
                    kind="공공데이터"
                    active={Boolean(company.financials)}
                    detail={
                      company.financials
                        ? `연도별 요약재무제표 — 매출·영업이익·순이익·자산·부채${
                            company.financials.business_year
                              ? ` (최신 FY ${company.financials.business_year})`
                              : ""
                          }`
                        : "이 기업의 공시 재무 데이터가 없습니다"
                    }
                  />
                  <OriginCard
                    color="var(--viz-aqua)"
                    icon={<Globe className="h-4 w-4" />}
                    name="웹 크롤링"
                    kind="자체 수집"
                    active={crawledItems.length > 0}
                    detail={
                      crawledItems.length > 0
                        ? crawledItems.join(" · ")
                        : "이 기업에서 수집된 웹 항목이 없습니다"
                    }
                  />
                </div>
              </section>

              {evidence.length > 0 && (
              <Collapsible>
                <CollapsibleTrigger className="group flex w-full items-center justify-between rounded-md px-1 py-1 text-[13px] font-medium transition-colors hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                  <span className="flex items-center gap-2">
                    <FileCheckIcon />
                    항목별 수집 근거
                    <Badge variant="secondary" className="rounded-full px-2 text-[11px] tabular-nums">
                      {formatNumber(evidence.length)}
                    </Badge>
                  </span>
                  <ChevronDown
                    className="h-4 w-4 text-muted-foreground transition-transform group-data-[state=open]:rotate-180"
                    aria-hidden="true"
                  />
                </CollapsibleTrigger>
                <CollapsibleContent>
                  <div className="mt-2 space-y-2">
                    {sources.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {sources.map((source) => (
                          <Badge key={source} variant="outline" className="rounded-full text-[11px]">
                            {source}
                          </Badge>
                        ))}
                      </div>
                    )}
                    {evidence.length === 0 ? (
                      <p className="rounded-lg border border-dashed px-4 py-3 text-[13px] text-muted-foreground">
                        항목별 수집 근거가 없습니다.
                      </p>
                    ) : (
                      <div className="divide-y divide-border/70 rounded-lg border px-4 py-1">
                        {evidence.map((item, index) => (
                          <div
                            key={`${item.field}-${index}`}
                            className="flex items-center gap-3 py-[9px] text-[13px]"
                          >
                            <span className="w-[150px] shrink-0 truncate text-muted-foreground" title={item.field}>
                              {compact(item.field)}
                            </span>
                            <span className="min-w-0 flex-1 truncate">{compact(item.source)}</span>
                            {item.source_url && (
                              <a
                                href={item.source_url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="shrink-0 text-primary hover:underline"
                              >
                                source
                              </a>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </CollapsibleContent>
              </Collapsible>
              )}

              {company.update_time && (
                <p className="text-[11px] text-muted-foreground">
                  마지막 업데이트 {company.update_time}
                </p>
              )}
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

function FileCheckIcon() {
  return <CheckCircle2 className="h-4 w-4" style={{ color: "var(--viz-aqua)" }} aria-hidden="true" />;
}
