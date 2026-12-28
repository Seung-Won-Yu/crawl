import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Check, CheckCircle2, Database, ExternalLink, KeyRound, ListChecks, Loader2, RefreshCw, Square, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorNote, LOG_CLASS, LockedNotice, PhaseBadge, SectionCard } from "@/components/RunCard";
import { isStatic } from "@/lib/data-source";
import { loadError } from "@/lib/companies";
import { formatDate, formatNumber, formatShare } from "@/lib/format";
import {
  type DataCount,
  type DatabaseCheck,
  type KeyCheck,
  type PrepareRun,
  type PrepareStatus,
  type Settings,
  type StepName,
  checkApiKey,
  checkDatabase,
  fetchPrepareStatus,
  fetchSettings,
  saveSettings,
  startPrepare,
  stopPrepare,
} from "@/lib/settings";

/* DB와 공공데이터 키를 넣고, 자료를 순서대로 준비하는 화면 */

const reasonOf = (error: unknown) => (error instanceof Error ? error.message : String(error));

const KEY_PAGES: Pick<KeyCheck, "name" | "page">[] = [
  { name: "기업 목록 (금융위)", page: "https://www.data.go.kr/data/15043184/openapi.do" },
  { name: "기업 재무 (금융위)", page: "https://www.data.go.kr/data/15043459/openapi.do" },
  { name: "영업 상태 (국세청)", page: "https://www.data.go.kr/data/15081808/openapi.do" },
];

function Field({
  id,
  label,
  hint,
  ...input
}: { id: string; label: string; hint?: string } & React.ComponentProps<"input">) {
  return (
    <div className="min-w-0 space-y-1.5">
      <Label htmlFor={id} className="text-[12.5px] text-muted-foreground">
        {label}
      </Label>
      <Input
        id={id}
        className="h-9"
        spellCheck={false}
        autoComplete="off"
        aria-describedby={hint ? `${id}-hint` : undefined}
        {...input}
      />
      {hint && (
        <p id={`${id}-hint`} className="text-[11.5px] text-muted-foreground">
          {hint}
        </p>
      )}
    </div>
  );
}

function ResultLine({ ok, children }: { ok: boolean; children: ReactNode }) {
  const Icon = ok ? CheckCircle2 : XCircle;
  return (
    <div className="flex items-start gap-2 text-[13px] leading-relaxed">
      <Icon
        className="mt-0.5 h-4 w-4 shrink-0"
        style={{ color: ok ? "var(--status-good)" : "var(--status-critical)" }}
        aria-hidden="true"
      />
      <div className="min-w-0 flex-1">
        <span className="sr-only">{ok ? "정상: " : "문제: "}</span>
        {children}
      </div>
    </div>
  );
}

/** 원래 오류 문구. 도움을 청할 때 필요하지만 평소에는 접어 둔다 */
function Detail({ text }: { text: string }) {
  if (!text) return null;
  return (
    <details className="mt-1 text-[11.5px] text-muted-foreground">
      <summary className="w-fit cursor-pointer">원래 메시지 보기</summary>
      <p className="mt-1 break-words font-mono">{text}</p>
    </details>
  );
}

function SubmitButton({
  busy,
  disabled,
  settled,
  children,
}: {
  busy: boolean;
  disabled: boolean;
  /** 이미 확인이 끝나 더 할 일이 없으면 눈에 덜 띄게 한다 */
  settled: boolean;
  children: ReactNode;
}) {
  return (
    <Button
      type="submit"
      variant={settled ? "outline" : "default"}
      disabled={disabled || busy}
      className="w-full sm:w-auto"
    >
      {busy && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
      {children}
    </Button>
  );
}

/* ---------------- DB ---------------- */

function DatabaseForm({
  settings,
  check,
  checking,
  locked,
  onSaved,
}: {
  settings: Settings | null;
  check: DatabaseCheck | null;
  checking: boolean;
  locked: boolean;
  onSaved: (next: Settings) => Promise<void>;
}) {
  const [edited, setEdited] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const saved = settings?.values;
  const value = (name: "host" | "port" | "database") => edited[name] ?? saved?.[name] ?? "";
  const change = (name: string) => (event: React.ChangeEvent<HTMLInputElement>) =>
    setEdited((before) => ({ ...before, [name]: event.target.value }));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const next = await saveSettings(edited);
      setEdited({});
      await onSaved(next);
    } catch (failure) {
      setError(reasonOf(failure));
    } finally {
      setBusy(false);
    }
  };
  const dirty = Object.values(edited).some((text) => text.trim());

  return (
    <SectionCard color="var(--viz-blue)" icon={<Database className="h-4 w-4" />} title="DB 연결 (PostgreSQL)">
      <form onSubmit={submit} className="space-y-3">
        <div className="grid grid-cols-[minmax(0,1fr)_96px] gap-3">
          <Field id="db-host" label="주소" value={value("host")} onChange={change("host")} disabled={locked} />
          <Field
            id="db-port"
            label="포트"
            inputMode="numeric"
            value={value("port")}
            onChange={change("port")}
            disabled={locked}
          />
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            id="db-name"
            label="DB 이름"
            value={value("database")}
            onChange={change("database")}
            disabled={locked}
          />
          <Field
            id="db-password"
            label="비밀번호"
            type="password"
            autoComplete="new-password"
            placeholder={settings?.password_set ? "저장됨 (바꿀 때만 입력)" : "설치할 때 정한 비밀번호"}
            value={edited.password ?? ""}
            onChange={change("password")}
            disabled={locked}
          />
        </div>
        <SubmitButton busy={busy || checking} disabled={locked} settled={!dirty && check?.state === "ready"}>
          {dirty ? "저장하고 연결 확인" : "연결 확인"}
        </SubmitButton>
      </form>
      <div className="mt-3 border-t pt-3" aria-live="polite">
        {error ? (
          <ErrorNote>{error}</ErrorNote>
        ) : check ? (
          <ResultLine ok={check.state === "ready" || check.state === "not_prepared"}>
            {check.message}
            <Detail text={check.detail} />
          </ResultLine>
        ) : (
          <p className="text-[13px] text-muted-foreground">{checking ? "연결을 확인하는 중입니다." : "아직 확인하지 않았습니다."}</p>
        )}
      </div>
    </SectionCard>
  );
}

/* ---------------- 공공데이터 키 ---------------- */

function KeyForm({
  settings,
  locked,
  onSaved,
}: {
  settings: Settings | null;
  locked: boolean;
  onSaved: (next: Settings) => void;
}) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [results, setResults] = useState<KeyCheck[] | null>(null);
  const isSet = Boolean(settings?.api_key_set);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    setResults(null);
    try {
      if (key.trim()) {
        onSaved(await saveSettings({ api_key: key }));
        setKey("");
      }
      setResults((await checkApiKey()).services);
    } catch (failure) {
      setError(reasonOf(failure));
    } finally {
      setBusy(false);
    }
  };

  return (
    <SectionCard color="var(--viz-aqua)" icon={<KeyRound className="h-4 w-4" />} title="공공데이터포털 API 키">
      <form onSubmit={submit} className="space-y-3">
        <Field
          id="api-key"
          label="일반 인증키"
          hint="Encoding 키와 Decoding 키 중 아무거나 넣어도 됩니다. 확인할 때 아래 자료마다 요청을 한 건씩 보냅니다."
          type="password"
          autoComplete="new-password"
          placeholder={isSet ? "저장됨 (바꿀 때만 입력)" : "포털 마이페이지에서 복사한 키"}
          value={key}
          onChange={(event) => setKey(event.target.value)}
          disabled={locked}
        />
        <SubmitButton busy={busy} disabled={locked || (!isSet && !key.trim())} settled={isSet && !key.trim()}>
          {key.trim() ? "저장하고 키 확인" : "키 확인"}
        </SubmitButton>
      </form>
      <div className="mt-3 space-y-2 border-t pt-3" aria-live="polite">
        {error && <ErrorNote>{error}</ErrorNote>}
        {!results && (
          <p className="text-[13px] text-muted-foreground">
            키 하나로 세 자료를 받습니다. 포털에서 자료마다 활용신청을 해야 합니다.
          </p>
        )}
        <ul className="space-y-2">
          {(results ?? KEY_PAGES).map((item) => {
            const link = (
              <a
                href={item.page}
                target="_blank"
                rel="noreferrer"
                className="inline-flex shrink-0 items-center gap-1 text-[12.5px] font-medium underline-offset-4 hover:underline"
                style={{ color: "var(--viz-blue)" }}
              >
                활용신청
                <span className="sr-only"> 페이지 열기: {item.name}</span>
                <ExternalLink className="h-3 w-3" aria-hidden="true" />
              </a>
            );
            return (
              <li key={item.name} className="flex items-start justify-between gap-3">
                {"ok" in item ? (
                  <ResultLine ok={(item as KeyCheck).ok}>
                    <span className="font-medium">{item.name}</span>{" "}
                    <span className="text-muted-foreground">{(item as KeyCheck).message}</span>
                    <Detail text={(item as KeyCheck).detail} />
                  </ResultLine>
                ) : (
                  <span className="text-[13px]">{item.name}</span>
                )}
                {link}
              </li>
            );
          })}
        </ul>
      </div>
    </SectionCard>
  );
}

/* ---------------- 자료 준비 단계 ---------------- */

function RunProgress({ run }: { run: PrepareRun }) {
  const progress = run.progress;
  const share = progress?.total ? formatShare(progress.done, progress.total) : "";
  return (
    <div className="space-y-1.5">
      <p className="text-[12.5px] tabular-nums">
        <b className="font-semibold">
          {Math.min(run.completed + 1, run.commands)}/{run.commands} {run.part}
        </b>
        {progress && (
          <span className="text-muted-foreground">
            {" "}
            {formatNumber(progress.done)} / {formatNumber(progress.total)} ({share})
          </span>
        )}
      </p>
      {progress && (
        <div
          className="h-2 overflow-hidden rounded-full bg-muted"
          role="progressbar"
          aria-label={progress.label}
          aria-valuemin={0}
          aria-valuemax={progress.total}
          aria-valuenow={progress.done}
        >
          <span className="block h-full rounded-full" style={{ width: share, backgroundColor: "var(--viz-blue)" }} />
        </div>
      )}
    </div>
  );
}

function StepRow({
  number,
  title,
  description,
  state,
  done,
  run,
  action,
}: {
  number: number;
  title: string;
  description: string;
  state: string;
  done: boolean;
  run?: PrepareRun | null;
  action: ReactNode;
}) {
  const showRun = run && (run.running || run.phase === "failed" || run.phase === "stopped");
  return (
    <li className="grid gap-x-4 gap-y-3 py-4 first:pt-1 last:pb-1 sm:grid-cols-[28px_minmax(0,1fr)_auto]">
      <span
        className="hidden h-7 w-7 items-center justify-center rounded-full border text-[13px] font-semibold tabular-nums sm:flex"
        style={done ? { color: "var(--status-good)", borderColor: "currentColor" } : undefined}
        aria-hidden="true"
      >
        {done ? <Check className="h-4 w-4" /> : number}
      </span>
      <div className="min-w-0 space-y-2">
        <div>
          <h3 className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-sm font-semibold">
            <span>
              <span className="sm:hidden">{number}. </span>
              {title}
            </span>
            <span className="text-[12.5px] font-medium tabular-nums text-muted-foreground">{state}</span>
            {showRun && <PhaseBadge phase={run.phase} />}
          </h3>
          <p className="mt-0.5 text-[12.5px] leading-relaxed text-muted-foreground">{description}</p>
        </div>
        {run?.running && <RunProgress run={run} />}
        {showRun && run.error && (
          <ErrorNote>
            {run.part}: {run.error}
          </ErrorNote>
        )}
      </div>
      <div className="flex flex-col gap-1.5 sm:min-w-[132px] sm:items-stretch">{action}</div>
    </li>
  );
}

const countText = (item: DataCount | undefined, unit: string) =>
  !item ? "" : item.count ? `${formatNumber(item.count)}${unit}${item.date ? ` · ${formatDate(item.date)} 기준` : ""}` : "아직 없음";

export function SettingsPage({ onGoCollect }: { onGoCollect: () => void }) {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [check, setCheck] = useState<DatabaseCheck | null>(null);
  const [checking, setChecking] = useState(!isStatic);
  const [status, setStatus] = useState<PrepareStatus | null>(null);
  const [blocked, setBlocked] = useState("");
  const [offline, setOffline] = useState("");
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmingReset, setConfirmingReset] = useState(false);
  const logRef = useRef<HTMLPreElement>(null);

  const recheck = useCallback(async () => {
    setChecking(true);
    try {
      setCheck(await checkDatabase());
    } catch (failure) {
      setCheck(null);
      setOffline(reasonOf(failure));
    } finally {
      setChecking(false);
    }
  }, []);

  const refresh = useCallback(async () => {
    try {
      setStatus(await fetchPrepareStatus());
      setOffline("");
    } catch (failure) {
      setOffline(reasonOf(failure));
    }
  }, []);

  useEffect(() => {
    if (isStatic) return;
    fetchSettings()
      .then((next) => {
        setSettings(next);
        void recheck();
        void refresh();
      })
      .catch((failure) => {
        setBlocked(reasonOf(failure));
        setChecking(false);
      });
  }, [recheck, refresh]);

  const current = status?.current ?? null;
  const running = Boolean(current?.running);
  const ready = Boolean(settings);

  useEffect(() => {
    if (!ready) return;
    const timer = window.setInterval(() => void refresh(), running ? 2000 : 10000);
    return () => window.clearInterval(timer);
  }, [ready, refresh, running]);

  // 단계가 끝나면 건수와 연결 상태가 달라진다
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !running) void recheck();
    wasRunning.current = running;
  }, [running, recheck]);

  useEffect(() => {
    const node = logRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [current?.log_tail]);

  const act = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setActionError("");
    setConfirmingReset(false);
    try {
      await action();
      await refresh();
    } catch (failure) {
      setActionError(reasonOf(failure));
    } finally {
      setBusy(false);
    }
  };

  const locked = !settings;
  const database = check?.state;
  const reachable = database === "ready" || database === "not_prepared" || database === "accounts";
  const counts = check?.counts;
  const hasList = Boolean(counts?.companies.count);
  const next: StepName | "contacts" =
    database !== "ready" ? "database" : !hasList ? "companies" : !counts?.finance.count ? "finance" : "contacts";

  /** 지금 누를 수 없는 이유. 빈 문자열이면 누를 수 있다 */
  const waitingFor = (step: StepName) => {
    if (locked || status === null) return " ";
    if (status.crawling) return "연락처 수집이 끝난 뒤";
    if (running) return "다른 단계가 끝난 뒤";
    if (step === "database" && !reachable) return "DB 연결을 먼저 확인";
    if (step !== "companies" && !check?.admin_ok) return "관리 계정 비밀번호 확인";
    if (step === "database") return "";
    if (database !== "ready") return "DB 준비를 먼저";
    return settings.api_key_set ? "" : "API 키를 먼저 입력";
  };

  const stepAction = (step: StepName, labels: { first: string; again: string }, done: boolean) => {
    const info = status?.steps[step];
    if (info?.last?.running) {
      const stopping = info.last.phase === "stopping";
      return (
        <Button variant="outline" disabled={busy} onClick={() => void act(stopPrepare)}>
          <Square className="h-3.5 w-3.5" style={{ color: "var(--status-critical)" }} aria-hidden="true" />
          {stopping ? "바로 끊기" : "중지"}
        </Button>
      );
    }
    const reason = waitingFor(step);
    // 기업 목록은 받은 쪽을 저장해 두므로 첫 부분에서 끊겨도 이어진다
    const unfinished = info?.last?.phase === "failed" || info?.last?.phase === "stopped";
    const resumable = info?.skip || (step === "companies" && unfinished);
    const label = resumable ? "이어서 하기" : done ? labels.again : labels.first;
    return (
      <>
        <Button
          variant={next === step ? "default" : "outline"}
          disabled={Boolean(reason) || busy}
          onClick={() => void act(() => startPrepare(step))}
        >
          {label}
        </Button>
        {reason.trim() && <span className="text-center text-[11.5px] text-muted-foreground">{reason}</span>}
      </>
    );
  };

  // 화면을 열 때 DB를 읽지 못했거나, 그 뒤로 건수가 달라졌으면 다른 화면은 옛 내용을 보여 준다
  const openedWith = useRef("");
  const snapshot = counts ? JSON.stringify(counts) : "";
  useEffect(() => {
    openedWith.current ||= snapshot;
  }, [snapshot]);
  const changedSinceOpen =
    Boolean(loadError) || (!status?.crawling && openedWith.current !== "" && openedWith.current !== snapshot);

  const lastOf = (step: StepName) => status?.steps[step].last;

  return (
    <div className="flex flex-col gap-4">
      {(isStatic || blocked) && (
        <LockedNotice>
          {isStatic
            ? "이 화면은 서버 없이 열려 있어 설정을 바꿀 수 없습니다. 어떤 항목이 있는지만 볼 수 있습니다."
            : blocked}
        </LockedNotice>
      )}
      {offline && !blocked && <ErrorNote>서버와 연결이 끊겨 아래는 마지막으로 받은 상태입니다. {offline}</ErrorNote>}

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <DatabaseForm
          settings={settings}
          check={check}
          checking={checking}
          locked={locked || running}
          onSaved={async (saved) => {
            setSettings(saved);
            await recheck();
          }}
        />
        <KeyForm settings={settings} locked={locked || running} onSaved={setSettings} />
      </div>

      <SectionCard color="var(--viz-violet)" icon={<ListChecks className="h-4 w-4" />} title="자료 준비">
        {actionError && <ErrorNote>{actionError}</ErrorNote>}
        <ol className="divide-y divide-border/70">
          <StepRow
            number={1}
            title="DB 준비"
            description="DB와 계정, 테이블을 만듭니다. 이미 있는 자료는 그대로 둡니다. 프로그램을 새 버전으로 바꾼 뒤에도 한 번 실행하세요."
            state={database === "ready" ? "준비됨" : database === "not_prepared" ? "아직 없음" : ""}
            done={database === "ready"}
            run={lastOf("database")}
            action={
              database === "accounts" && !running ? (
                confirmingReset ? (
                  <>
                    <p className="max-w-[240px] text-[12px] leading-relaxed">
                      수집·갱신 계정의 비밀번호를 설정한 값으로 바꿉니다. 예전 비밀번호를 쓰는 다른 프로그램은 접속하지 못하게 됩니다.
                    </p>
                    <div className="flex gap-2">
                      <Button size="sm" className="flex-1" disabled={busy} onClick={() => void act(() => startPrepare("database", true))}>
                        바꾸기
                      </Button>
                      <Button size="sm" variant="outline" className="flex-1" onClick={() => setConfirmingReset(false)}>
                        취소
                      </Button>
                    </div>
                  </>
                ) : (
                  <Button disabled={busy || Boolean(waitingFor("database"))} onClick={() => setConfirmingReset(true)}>
                    계정 비밀번호 맞추기
                  </Button>
                )
              ) : (
                stepAction("database", { first: "DB 준비", again: "다시 실행" }, database === "ready")
              )
            }
          />
          <StepRow
            number={2}
            title="기업 목록과 영업 상태"
            description="금융위 기업 목록 전체를 받고 국세청에서 영업 상태를 확인합니다. 다시 받아도 모아 둔 연락처는 지워지지 않습니다."
            state={countText(counts?.companies, "개")}
            done={hasList}
            run={lastOf("companies")}
            action={stepAction("companies", { first: "목록 받기", again: "새로 받기" }, hasList)}
          />
          <StepRow
            number={3}
            title="재무"
            description="금융위 기업 재무를 모두 받아 기존 재무와 바꿉니다. 다 받은 뒤에만 바꿉니다."
            state={countText(counts?.finance, "개 기업")}
            done={Boolean(counts?.finance.count)}
            run={lastOf("finance")}
            action={stepAction("finance", { first: "재무 받기", again: "새로 받기" }, Boolean(counts?.finance.count))}
          />
          <StepRow
            number={4}
            title="연락처 수집"
            description={
              settings && !settings.browser_found
                ? "사람인·비즈노·기업 홈페이지에서 연락처를 모읍니다. 이 컴퓨터에서 Chrome이나 Edge를 찾지 못해 일부 홈페이지는 읽지 못합니다."
                : "사람인·비즈노·기업 홈페이지에서 연락처를 모읍니다. 범위를 정해 데이터 수집 화면에서 실행합니다."
            }
            state={countText(counts?.contacts, "개 기업")}
            done={Boolean(counts?.contacts.count)}
            action={
              <Button variant={next === "contacts" ? "default" : "outline"} disabled={!hasList} onClick={onGoCollect}>
                데이터 수집 열기
              </Button>
            }
          />
        </ol>

        {current && (
          <details className="mt-3 border-t pt-3 text-[12.5px]" open={running || current.phase === "failed"}>
            <summary className="w-fit cursor-pointer font-semibold">
              {status?.steps[current.step].label} 실행 로그
            </summary>
            <pre ref={logRef} className={`mt-2 max-h-[260px] ${LOG_CLASS}`}>
              {current.log_tail?.trimEnd() || "로그가 없습니다."}
            </pre>
          </details>
        )}

        {database === "ready" && !running && changedSinceOpen && (
          <div
            className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-md px-3 py-2.5"
            style={{ backgroundColor: "color-mix(in srgb, var(--viz-blue) 9%, transparent)" }}
          >
            <span className="text-[12.5px] font-medium">화면을 연 뒤에 자료가 바뀌었습니다.</span>
            <Button size="sm" variant="outline" className="h-7" onClick={() => window.location.reload()}>
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              대시보드 새로고침
            </Button>
          </div>
        )}
      </SectionCard>
    </div>
  );
}
