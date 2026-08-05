import type { ReactNode } from "react";
import { Check, ExternalLink, Search } from "lucide-react";

/* ---------------------------------------------------------------------------
 * 주요 기능 카드에 붙는 실제 UI 조각 목업.
 * 스크린샷 이미지가 아니라 같은 토큰(색·테두리·타이포)으로 그린 축소 재현이라
 * 테마가 바뀌어도 함께 따라가고 유지보수가 필요 없다. 모두 장식이므로
 * aria-hidden 처리하고 실제 조작은 카드의 CTA가 담당한다.
 * ------------------------------------------------------------------------- */

function Frame({ children }: { children: ReactNode }) {
  return (
    <div
      className="mt-5 overflow-hidden rounded-md border bg-background"
      aria-hidden="true"
    >
      {children}
    </div>
  );
}

/** 01 — 조회 필터 바 */
export function FilterPreview() {
  const fields = [
    { label: "지역", value: "광주광역시", active: true },
    { label: "업종", value: "제조업", active: true },
    { label: "규모", value: "중소기업", active: false },
    { label: "직원수", value: "50–99명", active: false },
  ];
  return (
    <Frame>
      <div className="flex items-center gap-1.5 border-b px-2.5 py-2">
        <Search className="h-3 w-3 text-muted-foreground" />
        <span className="text-[10.5px] text-muted-foreground">회사명 · 대표자명 · 법인등록번호</span>
      </div>
      <div className="flex flex-wrap gap-1.5 p-2.5">
        {fields.map((field) => (
          <span
            key={field.label}
            className="flex items-center gap-1 rounded border px-1.5 py-1 text-[10px]"
            style={
              field.active
                ? {
                    borderColor: "color-mix(in srgb, var(--viz-blue) 45%, transparent)",
                    backgroundColor: "color-mix(in srgb, var(--viz-blue) 9%, transparent)",
                  }
                : undefined
            }
          >
            <span className="text-muted-foreground">{field.label}</span>
            <span
              className="font-semibold"
              style={field.active ? { color: "var(--viz-blue)" } : undefined}
            >
              {field.value}
            </span>
          </span>
        ))}
      </div>
      <div className="border-t px-2.5 py-1.5 text-[10px] text-muted-foreground">
        조건 일치 <b className="tabular-nums text-foreground">1,284</b>개 기업
      </div>
    </Frame>
  );
}

/** 02 — 연락처 보유 배지 행 */
export function ContactPreview() {
  const rows = [
    { name: "(주)금호타이어", channels: ["전화", "이메일", "SNS"] },
    { name: "조선내화 주식회사", channels: ["전화", "이메일"] },
    { name: "(주)디와이에이", channels: ["전화"] },
  ];
  const tone: Record<string, string> = {
    전화: "var(--viz-blue)",
    이메일: "var(--viz-violet)",
    SNS: "var(--viz-magenta)",
  };
  return (
    <Frame>
      <div className="divide-y">
        {rows.map((row) => (
          <div key={row.name} className="flex items-center justify-between gap-2 px-2.5 py-2">
            <span className="truncate text-[10.5px] font-medium">{row.name}</span>
            <span className="flex shrink-0 gap-1">
              {row.channels.map((channel) => (
                <span
                  key={channel}
                  className="rounded px-1 py-px text-[9px] font-semibold"
                  style={{
                    color: tone[channel],
                    backgroundColor: `color-mix(in srgb, ${tone[channel]} 12%, transparent)`,
                  }}
                >
                  {channel}
                </span>
              ))}
            </span>
          </div>
        ))}
      </div>
    </Frame>
  );
}

/** 03 — 재무 추이 미니 차트 (매출 막대 + 영업이익 라인) */
export function FinancePreview() {
  const sales = [58, 64, 61, 75, 82, 96];
  const profit = [22, 30, 26, 41, 38, 55];
  const width = 230;
  const height = 62;
  const slot = width / sales.length;
  const barWidth = slot * 0.46;
  const maxSales = Math.max(...sales);
  const maxProfit = Math.max(...profit);
  const line = profit
    .map((value, i) => {
      const x = slot * (i + 0.5);
      const y = height - (value / maxProfit) * (height * 0.72) - 6;
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <Frame>
      <div className="flex items-baseline justify-between px-2.5 pt-2">
        <span className="text-[10px] text-muted-foreground">매출액 · 영업이익 추이</span>
        <span className="text-[10px] font-semibold tabular-nums" style={{ color: "var(--delta-up)" }}>
          ▲ 17.1%
        </span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="block w-full px-1 pb-1.5">
        {sales.map((value, i) => {
          const barHeight = (value / maxSales) * (height - 12);
          return (
            <rect
              key={i}
              x={slot * (i + 0.5) - barWidth / 2}
              y={height - barHeight}
              width={barWidth}
              height={barHeight}
              rx="1.5"
              fill="var(--viz-blue)"
              opacity={i === sales.length - 1 ? 1 : 0.45}
            />
          );
        })}
        <path d={line} fill="none" stroke="var(--viz-violet)" strokeWidth="1.6" strokeLinejoin="round" />
        {profit.map((value, i) => (
          <circle
            key={i}
            cx={slot * (i + 0.5)}
            cy={height - (value / maxProfit) * (height * 0.72) - 6}
            r="1.9"
            fill="var(--viz-violet)"
          />
        ))}
      </svg>
      <div className="flex justify-between border-t px-2.5 py-1.5 text-[9.5px] tabular-nums text-muted-foreground">
        <span>2020</span>
        <span>2025</span>
      </div>
    </Frame>
  );
}

/** 04 — 수집 파이프라인 로그 */
export function PipelinePreview() {
  const lines = [
    { text: "selected 12,480 companies (신규분만)", done: true },
    { text: "group 3: 50 companies · workers 3", done: true },
    { text: "db committed: companies=50 contacts=63", done: true },
    { text: "pause: sleeping 10s", done: false },
  ];
  return (
    <Frame>
      <div className="flex items-center justify-between border-b px-2.5 py-1.5">
        <span className="text-[10px] font-semibold">실행 로그</span>
        <span
          className="flex items-center gap-1 rounded-full px-1.5 py-px text-[9px] font-semibold"
          style={{
            color: "var(--viz-blue)",
            backgroundColor: "color-mix(in srgb, var(--viz-blue) 12%, transparent)",
          }}
        >
          진행 중
        </span>
      </div>
      <div className="space-y-1 bg-[#0b1120] px-2.5 py-2 font-mono text-[9.5px] leading-relaxed text-slate-300">
        {lines.map((line) => (
          <p key={line.text} className="flex items-start gap-1.5">
            {line.done ? (
              <Check className="mt-px h-2.5 w-2.5 shrink-0" style={{ color: "var(--status-good)" }} />
            ) : (
              <span className="mt-[5px] h-1 w-1 shrink-0 rounded-full bg-slate-500" />
            )}
            <span className="truncate">{line.text}</span>
          </p>
        ))}
      </div>
    </Frame>
  );
}

/** 05 — 필드별 근거 출처 (기업 상세의 "근거 출처" 패널 축소판) */
export function SourcesPreview() {
  const rows = [
    {
      name: "금융위원회 공공데이터",
      kind: "공공데이터",
      fields: "연도별 요약재무제표 · 매출 · 영업이익 · 자산",
      tone: "var(--viz-blue)",
    },
    {
      name: "웹 크롤링",
      kind: "자체 수집",
      fields: "기업 개요 · 연락처 · SNS · 공식 홈페이지",
      tone: "var(--viz-aqua)",
    },
  ];
  return (
    <Frame>
      <div className="flex items-center justify-between border-b px-2.5 py-1.5">
        <span className="text-[10px] font-semibold">근거 출처</span>
        <span className="text-[9px] text-muted-foreground">모든 필드에 출처 저장</span>
      </div>
      <div className="divide-y">
        {rows.map((row) => (
          <div key={row.name} className="px-2.5 py-2">
            <div className="flex items-center justify-between gap-2">
              <span className="truncate text-[10.5px] font-medium">{row.name}</span>
              <span
                className="shrink-0 rounded-full px-1.5 py-px text-[9px] font-semibold"
                style={{
                  color: row.tone,
                  backgroundColor: `color-mix(in srgb, ${row.tone} 12%, transparent)`,
                }}
              >
                {row.kind}
              </span>
            </div>
            <p className="mt-0.5 truncate text-[9.5px] text-muted-foreground">{row.fields}</p>
          </div>
        ))}
      </div>
      <div className="flex items-center gap-1 border-t px-2.5 py-1.5 text-[9.5px] text-muted-foreground">
        <ExternalLink className="h-2.5 w-2.5 shrink-0" />
        기업 상세에서 필드별 근거 링크 확인
      </div>
    </Frame>
  );
}
