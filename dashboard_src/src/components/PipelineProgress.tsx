import type { ReactNode } from "react";
import type { PipelineProgress as Progress, PipelineRun } from "@/lib/pipeline";
import { formatDuration, formatNumber, formatShare } from "@/lib/format";

/* 수집 진행 상황 — 얼마나 됐는지, 언제 끝날지, 연락처를 얻지 못한 이유가 무엇인지 */

const OUTCOMES: { key: string; label: string; color: string }[] = [
  { key: "success", label: "이메일·SNS 확보", color: "var(--status-good)" },
  { key: "check", label: "홈페이지만 확인", color: "var(--viz-blue)" },
  { key: "failed", label: "찾지 못함", color: "var(--ink-muted)" },
  { key: "retry", label: "다음에 다시 시도", color: "var(--status-warning)" },
  { key: "error", label: "처리 오류", color: "var(--status-critical)" },
];
const REASON_LIMIT = 6;

function countsOf(progress: Progress): Record<string, number> {
  return { ...progress.statuses, retry: progress.retry, error: progress.error };
}

function remainingText(run: PipelineRun, progress: Progress): string {
  if (!run.running || run.phase !== "crawling" || !progress.done || !run.started_at) return "";
  const elapsed =
    (new Date(run.updated_at ?? Date.now()).getTime() - new Date(run.started_at).getTime()) / 1000;
  const left = (elapsed / progress.done) * (progress.total - progress.done);
  return `약 ${formatDuration(left)} 남음`;
}

function Heading({ children }: { children: ReactNode }) {
  return <h4 className="text-[12.5px] font-semibold">{children}</h4>;
}

export function PipelineProgress({ run }: { run: PipelineRun }) {
  const progress = run.progress;
  if (!progress || !progress.total) return null;

  const counts = countsOf(progress);
  const reasons = Object.entries(progress.reasons);
  const outcomeLabel = (key: string) => OUTCOMES.find((item) => item.key === key)?.label ?? key;

  return (
    <div className="space-y-4 border-t pt-3">
      <div className="space-y-1.5">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-[13px] tabular-nums">
          <span>
            <b className="text-base font-semibold">{formatNumber(progress.done)}</b> /{" "}
            {formatNumber(progress.total)}개 처리 ({formatShare(progress.done, progress.total)})
          </span>
          <span className="text-muted-foreground">{remainingText(run, progress)}</span>
        </div>
        <div
          className="flex h-2.5 overflow-hidden rounded-full bg-muted"
          role="progressbar"
          aria-label="수집 진행률"
          aria-valuemin={0}
          aria-valuemax={progress.total}
          aria-valuenow={progress.done}
        >
          {OUTCOMES.map(({ key, color }) => (
            <span
              key={key}
              style={{ width: formatShare(counts[key] ?? 0, progress.total), backgroundColor: color }}
            />
          ))}
        </div>
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[12.5px]">
          {OUTCOMES.filter(({ key }) => counts[key]).map(({ key, label, color }) => (
            <li key={key} className="flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} aria-hidden="true" />
              {label} <b className="font-semibold tabular-nums">{formatNumber(counts[key])}</b>
            </li>
          ))}
        </ul>
        <p className="text-[12.5px] text-muted-foreground">
          저장한 기업 {formatNumber(progress.saved)}개, 연락처 {formatNumber(progress.contacts)}개
          {progress.retry > 0 &&
            ". 다시 시도할 기업은 저장하지 않았고, '신규분만'으로 실행하면 이어서 처리합니다"}
        </p>
      </div>

      {reasons.length > 0 && (
        <div className="space-y-2">
          <Heading>연락처를 얻지 못한 이유</Heading>
          <ul className="space-y-1.5">
            {reasons.slice(0, REASON_LIMIT).map(([reason, count]) => (
              <li key={reason} className="flex items-center gap-3 text-[12.5px]">
                <span className="min-w-0 flex-1">{reason}</span>
                <span className="h-1.5 w-24 shrink-0 overflow-hidden rounded-full bg-muted" aria-hidden="true">
                  <span
                    className="block h-full rounded-full bg-[var(--ink-muted)]"
                    style={{ width: formatShare(count, reasons[0][1]) }}
                  />
                </span>
                <span className="w-12 shrink-0 text-right tabular-nums">{formatNumber(count)}개</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {progress.recent.length > 0 && (
        <details className="text-[12.5px]">
          <summary className="cursor-pointer font-semibold">최근 사례 {progress.recent.length}건</summary>
          <ul className="mt-2 max-h-[220px] divide-y divide-border/70 overflow-auto rounded-md border px-3">
            {progress.recent.map((item, index) => (
              <li key={index} className="flex flex-wrap gap-x-3 py-1.5">
                <span className="font-medium">{item.company}</span>
                <span className="text-muted-foreground">
                  {outcomeLabel(item.status)}: {item.reason}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
