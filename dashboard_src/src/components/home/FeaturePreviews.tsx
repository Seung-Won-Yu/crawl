import type { ReactNode } from "react";

/* ---------------------------------------------------------------------------
 * 첫 화면의 재무 카드에 붙는 실제 UI 조각 목업.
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

/** 재무 추이 미니 차트 (매출 막대 + 영업이익 라인) */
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
