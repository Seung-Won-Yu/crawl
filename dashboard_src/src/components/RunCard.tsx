import type { ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Loader2, XCircle } from "lucide-react";
import { cn } from "@/lib/utils";

/* 데이터 수집과 연결 설정 화면이 함께 쓰는 조각 */

const PHASE_META: Record<string, { label: string; color: string; busy?: boolean }> = {
  starting: { label: "준비 중", color: "var(--viz-blue)", busy: true },
  selecting: { label: "수집 대상 조회", color: "var(--viz-blue)", busy: true },
  crawling: { label: "수집 중", color: "var(--viz-blue)", busy: true },
  working: { label: "진행 중", color: "var(--viz-blue)", busy: true },
  stopping: { label: "멈추는 중", color: "var(--status-warning)", busy: true },
  done: { label: "완료", color: "var(--status-good)" },
  failed: { label: "실패", color: "var(--status-critical)" },
  stopped: { label: "중단됨", color: "var(--status-warning)" },
};

export function PhaseBadge({ phase }: { phase?: string }) {
  const meta = PHASE_META[phase ?? ""] ?? { label: phase || "알 수 없음", color: "var(--ink-muted)" };
  return (
    <span
      className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-xs font-semibold"
      style={{
        color: meta.color,
        borderColor: `color-mix(in srgb, ${meta.color} 40%, transparent)`,
        backgroundColor: `color-mix(in srgb, ${meta.color} 10%, transparent)`,
      }}
    >
      {meta.busy ? (
        <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
      ) : phase === "done" ? (
        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
      ) : phase === "failed" ? (
        <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
      ) : (
        <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
      )}
      {meta.label}
    </span>
  );
}

export function SectionCard({
  color,
  icon,
  title,
  right,
  children,
  className,
}: {
  color: string;
  icon: ReactNode;
  title: string;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={cn("relative overflow-hidden rounded-lg border bg-card shadow-sm", className)}
      style={{ borderColor: `color-mix(in srgb, ${color} 30%, hsl(var(--border)))` }}
    >
      <span className="absolute inset-x-0 top-0 h-[3px]" style={{ backgroundColor: color }} aria-hidden="true" />
      <div className="flex items-center justify-between gap-2 px-4 pb-3 pt-4">
        <span className="flex items-center gap-2.5">
          <span
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg"
            style={{ backgroundColor: `color-mix(in srgb, ${color} 14%, transparent)`, color }}
            aria-hidden="true"
          >
            {icon}
          </span>
          <span className="text-sm font-semibold">{title}</span>
        </span>
        {right}
      </div>
      <div className="px-4 pb-4">{children}</div>
    </section>
  );
}

/** 이 브라우저에서는 할 수 없는 이유 */
export function LockedNotice({ children }: { children: ReactNode }) {
  return (
    <p
      className="flex items-start gap-2.5 rounded-lg border px-4 py-3 text-[13px]"
      style={{
        borderColor: "color-mix(in srgb, var(--status-warning) 42%, hsl(var(--border)))",
        backgroundColor: "color-mix(in srgb, var(--status-warning) 8%, hsl(var(--card)))",
      }}
    >
      <AlertTriangle
        className="mt-0.5 h-4 w-4 shrink-0"
        style={{ color: "var(--status-warning)" }}
        aria-hidden="true"
      />
      <span className="min-w-0">{children}</span>
    </p>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <p
      role="alert"
      className="flex items-start gap-1.5 rounded-md px-3 py-2 text-[12.5px] font-medium"
      style={{
        color: "var(--status-critical)",
        backgroundColor: "color-mix(in srgb, var(--status-critical) 9%, transparent)",
      }}
    >
      <AlertTriangle className="mt-px h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      <span className="min-w-0 break-words">{children}</span>
    </p>
  );
}

export const LOG_CLASS =
  "overflow-auto rounded-md border bg-[#0b1120] px-3 py-2.5 font-mono text-[11.5px] leading-relaxed text-slate-300";
