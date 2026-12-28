import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  Loader2,
  Play,
  RefreshCw,
  ScrollText,
  Square,
  XCircle,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";
import { PipelineProgress } from "@/components/PipelineProgress";
import { isStatic } from "@/lib/data-source";
import { formatDateTime, formatDuration, formatNumber } from "@/lib/format";
import {
  type PipelineRun,
  type PipelineStatus,
  fetchPipelineStatus,
  startPipeline,
  stopPipeline,
} from "@/lib/pipeline";

/* 데이터 수집을 실행·중지하고 진행 상황을 보는 화면 (서버의 /api/pipeline/*) */

const PHASE_META: Record<string, { label: string; color: string; busy?: boolean }> = {
  starting: { label: "준비 중", color: "var(--viz-blue)", busy: true },
  selecting: { label: "수집 대상 조회", color: "var(--viz-blue)", busy: true },
  crawling: { label: "수집 중", color: "var(--viz-blue)", busy: true },
  stopping: { label: "멈추는 중", color: "var(--status-warning)", busy: true },
  done: { label: "완료", color: "var(--status-good)" },
  failed: { label: "실패", color: "var(--status-critical)" },
  stopped: { label: "중단됨", color: "var(--status-warning)" },
};

function elapsed(run: PipelineRun) {
  const end = run.finished_at ?? (run.running && !isStatic ? undefined : run.updated_at);
  const from = new Date(run.started_at ?? "").getTime();
  return formatDuration(((end ? new Date(end).getTime() : Date.now()) - from) / 1000);
}

function runModeLabel(run: PipelineRun) {
  const scope = run.skip_existing ? "신규분" : "전체";
  if (run.dry_run) return `연결 검증 · ${scope}`;
  if (run.limit != null) return `${scope} ${formatNumber(run.limit)}개`;
  return scope;
}

function PhaseBadge({ phase }: { phase?: string }) {
  const meta = PHASE_META[phase ?? ""] ?? { label: phase || "알 수 없음", color: "var(--ink-muted)" };
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold"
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

function MetaRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline gap-3 text-[13px]">
      <dt className="w-[76px] shrink-0 text-muted-foreground">{label}</dt>
      <dd className="min-w-0 flex-1 tabular-nums">{children}</dd>
    </div>
  );
}

function SectionCard({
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

export function PipelinePage() {
  const [status, setStatus] = useState<PipelineStatus | null>(null);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState(false);
  const [limitText, setLimitText] = useState("");
  const [dryRun, setDryRun] = useState(true);
  const [skipExisting, setSkipExisting] = useState(true);
  const [confirming, setConfirming] = useState(false);
  const logRef = useRef<HTMLPreElement>(null);

  const refresh = useCallback(async () => {
    try {
      setStatus(await fetchPipelineStatus());
      setLoadError("");
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : String(error));
    }
  }, []);

  const running = Boolean(status?.running);
  const current = status?.current ?? null;

  useEffect(() => {
    void refresh();
    if (isStatic) return;
    const timer = window.setInterval(() => void refresh(), running ? 4000 : 10000);
    return () => window.clearInterval(timer);
  }, [refresh, running]);

  useEffect(() => {
    const node = logRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [current?.log_tail]);

  const request = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setActionError("");
    setConfirming(false);
    try {
      await action();
      await refresh();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const start = () => {
    const limit = limitText.trim() === "" ? null : Number(limitText);
    if (limit !== null && (!Number.isInteger(limit) || limit <= 0)) {
      setActionError("처리 제한은 1 이상의 정수여야 합니다.");
      return;
    }
    void request(() => startPipeline({ limit, dry_run: dryRun, skip_existing: skipExisting }));
  };

  const locked = !status?.can_control;
  const lockedReason = isStatic
    ? "이 화면은 서버 없이 열려 있어 수집을 실행할 수 없습니다."
    : status?.can_control === false
      ? "수집 실행·중지와 로그 보기는 서버를 켠 컴퓨터에서 http://127.0.0.1 주소로 접속했을 때만 됩니다."
      : "";

  return (
    <div className="flex flex-col gap-4">
      {lockedReason && (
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
          {lockedReason}
        </p>
      )}
      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="flex min-w-0 flex-col gap-4">
          {/* 현재 실행 상태 */}
          <SectionCard
            color="var(--viz-blue)"
            icon={<Database className="h-4 w-4" />}
            title="수집 상태"
            right={current ? <PhaseBadge phase={current.phase} /> : undefined}
          >
            {loadError && status && (
              <p className="mb-3 rounded-lg border border-dashed px-3 py-2 text-[12.5px]" role="alert">
                서버와 연결이 끊겨 아래는 마지막으로 받은 상태입니다. {loadError}
              </p>
            )}
            {loadError && !status ? (
              <p className="rounded-lg border border-dashed px-4 py-6 text-center text-[13px] text-muted-foreground">
                {isStatic ? "서버 없이 연 화면이라 실행 상태가 없습니다." : loadError}
              </p>
            ) : !current ? (
              <p className="rounded-lg border border-dashed px-4 py-6 text-center text-[13px] text-muted-foreground">
                아직 실행 이력이 없습니다. '수집 실행'에서 시작하세요.
              </p>
            ) : (
              <div className="space-y-3">
                <dl className="space-y-1.5">
                  <MetaRow label="실행 ID">
                    <span className="font-mono text-[12.5px]">{current.run_id}</span>
                  </MetaRow>
                  <MetaRow label="모드">{runModeLabel(current)}</MetaRow>
                  <MetaRow label="대상 기업">
                    {current.company_count != null ? `${formatNumber(current.company_count)}개` : "집계 중"}
                  </MetaRow>
                  <MetaRow label="시작">{formatDateTime(current.started_at)}</MetaRow>
                  <MetaRow label={current.finished_at ? "종료" : "경과"}>
                    {current.finished_at
                      ? `${formatDateTime(current.finished_at)} (${elapsed(current)})`
                      : elapsed(current)}
                  </MetaRow>
                </dl>

                <PipelineProgress run={current} />

                {current.error && (
                  <p
                    className="flex items-start gap-1.5 rounded-md px-3 py-2 text-[12.5px] font-medium"
                    style={{
                      color: "var(--status-critical)",
                      backgroundColor: "color-mix(in srgb, var(--status-critical) 9%, transparent)",
                    }}
                  >
                    <AlertTriangle className="mt-px h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    {current.error}
                  </p>
                )}

                {current.phase === "done" && (
                  <div
                    className="flex flex-wrap items-center justify-between gap-2 rounded-md px-3 py-2.5"
                    style={{ backgroundColor: "color-mix(in srgb, var(--viz-blue) 9%, transparent)" }}
                  >
                    <span className="flex items-center gap-1.5 text-[12.5px] font-medium">
                      <CheckCircle2 className="h-4 w-4" style={{ color: "var(--status-good)" }} aria-hidden="true" />
                      {current.dry_run
                        ? "연결 검증이 끝났습니다. 수집은 하지 않았습니다."
                        : "수집이 끝났습니다. 대시보드에는 1분 안에 반영됩니다."}
                    </span>
                    {!current.dry_run && (
                      <Button size="sm" variant="outline" className="h-7" onClick={() => window.location.reload()}>
                        <RefreshCw className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                        대시보드 새로고침
                      </Button>
                    )}
                  </div>
                )}
              </div>
            )}
          </SectionCard>

          {/* 실행 로그 */}
          <SectionCard color="var(--viz-violet)" icon={<ScrollText className="h-4 w-4" />} title="실행 로그">
            <pre
              ref={logRef}
              className="h-[260px] overflow-auto rounded-md border bg-[#0b1120] px-3 py-2.5 font-mono text-[11.5px] leading-relaxed text-slate-300"
            >
              {current?.log_tail?.trimEnd() ||
                (locked && current ? "로그는 서버를 켠 컴퓨터에서만 보입니다." : "로그가 없습니다.")}
            </pre>
          </SectionCard>
        </div>

        {/* 실행 컨트롤 */}
        <SectionCard color="var(--viz-aqua)" icon={<Play className="h-4 w-4" />} title="수집 실행">
          <div className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="pipeline-limit" className="text-[12.5px] text-muted-foreground">
                처리 기업 수 제한
              </Label>
              <Input
                id="pipeline-limit"
                type="number"
                min={1}
                placeholder="비워두면 전체"
                value={limitText}
                onChange={(event) => setLimitText(event.target.value)}
                disabled={locked || running || busy}
                className="h-9"
              />
            </div>

            <div className="flex items-start gap-2.5">
              <Checkbox
                id="pipeline-dry-run"
                checked={dryRun}
                onCheckedChange={(value) => setDryRun(value === true)}
                disabled={locked || running || busy}
                className="mt-0.5"
              />
              <Label htmlFor="pipeline-dry-run" className="cursor-pointer text-[12.5px] leading-relaxed">
                연결 검증 모드 (dry-run)
                <span className="block text-[11.5px] font-normal text-muted-foreground">
                  수집하지 않고 대상 기업 수와 설정만 확인합니다.
                </span>
              </Label>
            </div>

            <div className="flex items-start gap-2.5">
              <Checkbox
                id="pipeline-skip-existing"
                checked={skipExisting}
                onCheckedChange={(value) => setSkipExisting(value === true)}
                disabled={locked || running || busy}
                className="mt-0.5"
              />
              <Label
                htmlFor="pipeline-skip-existing"
                className="cursor-pointer text-[12.5px] leading-relaxed"
              >
                이미 수집된 기업 제외 (신규분만)
                <span className="block text-[11.5px] font-normal text-muted-foreground">
                  이미 저장된 기업은 건너뜁니다. 해제하면 기존 수집 결과를 새 결과로 바꿉니다.
                </span>
              </Label>
            </div>

            {actionError && (
              <p className="text-[12px] font-medium" style={{ color: "var(--status-critical)" }}>
                {actionError}
              </p>
            )}

            {running ? (
              <div className="space-y-1.5">
                <Button
                  variant="outline"
                  className="w-full"
                  disabled={locked || busy}
                  onClick={() => void request(stopPipeline)}
                >
                  <Square className="mr-1.5 h-3.5 w-3.5" style={{ color: "var(--status-critical)" }} aria-hidden="true" />
                  {current?.phase === "stopping" ? "기다리지 않고 바로 끊기" : "실행 중지"}
                </Button>
                <p className="text-[11.5px] text-muted-foreground">
                  {current?.phase === "stopping"
                    ? "처리가 끝난 기업을 저장하는 중입니다. 최대 1분쯤 걸립니다."
                    : "처리가 끝난 기업까지 저장하고 멈춥니다."}
                </p>
              </div>
            ) : confirming ? (
              <div
                className="space-y-2.5 rounded-md border px-3 py-2.5"
                style={{
                  borderColor: "color-mix(in srgb, var(--status-warning) 45%, transparent)",
                  backgroundColor: "color-mix(in srgb, var(--status-warning) 8%, transparent)",
                }}
              >
                <p className="text-[12px] leading-relaxed">
                  <b>실제 수집을 시작합니다.</b>{" "}
                  {skipExisting ? "아직 수집되지 않은" : "이미 수집된 기업을 포함한 전체"} 기업 중{" "}
                  {limitText.trim() ? `${formatNumber(Number(limitText))}개` : "전부"}를 대상으로 사람인에
                  요청을 보내고, 50개를 처리할 때마다 DB에 저장합니다.
                  {!limitText.trim() && " 대상이 많으면 수 일 이상 걸릴 수 있습니다."}
                  {!skipExisting && " 기존 수집 결과는 새 결과로 바뀝니다."}
                </p>
                <div className="flex gap-2">
                  <Button size="sm" className="flex-1" disabled={busy} onClick={start}>
                    실행 확정
                  </Button>
                  <Button size="sm" variant="outline" className="flex-1" disabled={busy} onClick={() => setConfirming(false)}>
                    취소
                  </Button>
                </div>
              </div>
            ) : (
              <Button
                className="w-full"
                disabled={locked || busy}
                onClick={() => {
                  if (dryRun) start();
                  else setConfirming(true);
                }}
              >
                {busy ? (
                  <Loader2 className="mr-1.5 h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Play className="mr-1.5 h-4 w-4" aria-hidden="true" />
                )}
                {dryRun ? "연결 검증 실행" : "수집 시작"}
              </Button>
            )}

            <ol className="space-y-1 border-t pt-3 text-[11.5px] leading-relaxed text-muted-foreground">
              <li>1. 영업 중인 영리 기업 목록 조회</li>
              <li>2. 사람인·비즈노에서 같은 회사를 찾고 홈페이지에서 연락처 확인</li>
              <li>3. 50개마다 DB에 저장하고 파일로도 보관</li>
              <li>4. 대시보드에 자동 반영 (최대 1분)</li>
            </ol>
          </div>
        </SectionCard>
      </div>

      {/* 실행 이력 */}
      <SectionCard color="var(--viz-orange)" icon={<ScrollText className="h-4 w-4" />} title="최근 실행 이력">
        {!status?.history?.length ? (
          <p className="rounded-lg border border-dashed px-4 py-4 text-center text-[13px] text-muted-foreground">
            실행 이력이 없습니다.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[560px] border-collapse text-[12.5px]">
              <thead>
                <tr className="border-b bg-muted/60 text-left text-muted-foreground">
                  <th className="px-3 py-2 font-medium">실행 ID</th>
                  <th className="px-3 py-2 font-medium">모드</th>
                  <th className="px-3 py-2 font-medium">상태</th>
                  <th className="px-3 py-2 font-medium">대상</th>
                  <th className="px-3 py-2 font-medium">시작</th>
                  <th className="px-3 py-2 font-medium">소요</th>
                </tr>
              </thead>
              <tbody>
                {status.history.map((run) => (
                  <tr key={run.run_id} className="border-b last:border-0 even:bg-muted/25">
                    <td className="px-3 py-2 font-mono text-[11.5px]">{run.run_id}</td>
                    <td className="px-3 py-2">{runModeLabel(run)}</td>
                    <td className="px-3 py-2">
                      <PhaseBadge phase={run.phase} />
                    </td>
                    <td className="px-3 py-2 tabular-nums">
                      {run.company_count != null ? formatNumber(run.company_count) : "-"}
                    </td>
                    <td className="px-3 py-2 tabular-nums">{formatDateTime(run.started_at)}</td>
                    <td className="px-3 py-2 tabular-nums">
                      {run.finished_at ? elapsed(run) : "-"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>
    </div>
  );
}
