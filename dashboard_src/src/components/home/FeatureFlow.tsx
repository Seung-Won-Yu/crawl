import { useEffect, useRef, useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/* ---------------------------------------------------------------------------
 * 주요 기능 — 핀 고정 스크롤리텔링 + 궤도(오빗) 캔버스.
 *
 * lg 이상: 섹션이 화면에 고정(pinned)되고, 스크롤 양이 단계를 넘긴다.
 *   각 단계가 스크롤 약 70svh씩을 소비하므로 번호가 바뀔 때마다
 *   화면이 잠시 머무는(caught) 느낌이 난다. 좌측 캔버스는 궤도 링 위에
 *   아이콘 노드가 도는 레이더 구성 — 지나온 구간만큼 궤도 호가 시계방향으로
 *   차오르고, 방문한 노드는 초록 체크로 남는다.
 * lg 미만: 캔버스 없이 단계를 세로로 나열한다 (핀 없음).
 * ------------------------------------------------------------------------- */

export type FlowStep = {
  no: string;
  /** 캔버스 노드 이름 */
  node: string;
  /** 노드 보조 설명 — 활성 노드 캡션에 표시 */
  nodeSub: string;
  /** 중앙 원의 진행 문구 */
  coreStatus: string;
  /** 우측 단계 라벨 */
  eyebrow: string;
  icon: ReactNode;
  /** 단계 제목 — 줄바꿈 위치를 지정해야 할 때 <br />를 넣을 수 있다 */
  title: ReactNode;
  description: string;
  /** 비우면 칩 영역 자체를 그리지 않는다 */
  chips: string[];
  preview?: ReactNode;
  action: { label: string; onClick: () => void };
};

/** 노드 궤도 반지름(px) — 캔버스가 낮으면 전체 어셈블리가 균등 축소된다 */
const RADIUS = 195;
/** 노드 각도 — 12시 기준 시계방향(°). 꼭짓점이 아래로 향한 오각형:
 *  좌상(01) → 우상(02) → 우중(03) → 하단(04) → 좌중(05) 순서로 시계방향 한 바퀴 */
const NODE_ANGLES = [324, 36, 108, 180, 252];

/** 12시 기준 시계방향 각도(°) → 중심 원점 좌표(px) */
function pt(deg: number, r = RADIUS): [number, number] {
  const rad = (deg * Math.PI) / 180;
  return [Math.sin(rad) * r, -Math.cos(rad) * r];
}

/** 진행 호 — 노드 01 자리에서 시작해 시계방향으로 한 바퀴 도는 원 경로.
 *  pathLength=100 기준 stroke-dasharray로 지나온 구간만 그린다. */
function orbitPathD() {
  const [x0, y0] = pt(NODE_ANGLES[0]);
  const [x1, y1] = pt(NODE_ANGLES[0] + 180);
  return `M ${x0} ${y0} A ${RADIUS} ${RADIUS} 0 1 1 ${x1} ${y1} A ${RADIUS} ${RADIUS} 0 1 1 ${x0} ${y0}`;
}

type StepState = "complete" | "active" | "idle";

/* ── 좌측 궤도 캔버스 ─────────────────────────────────────────────────── */
function FlowCanvas({
  steps,
  active,
  onSelect,
}: {
  steps: FlowStep[];
  active: number;
  onSelect: (index: number) => void;
}) {
  const boxRef = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);

  /* 캔버스가 낮은 화면에서는 어셈블리(링+노드+캡션 ≈ 500px)를 통째로 줄인다 */
  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const update = () => setScale(Math.min(1, (el.clientHeight - 24) / 504));
    update();
    const observer = new ResizeObserver(update);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const current = steps[active] ?? steps[0];
  const stateOf = (index: number): StepState =>
    index === active ? "active" : index < active ? "complete" : "idle";

  /* 마지막 단계에 도달하면 사이클이 닫힌 것으로 보고 완료(초록)로 칠한다.
     진행 호도 같은 시점에 한 바퀴를 꽉 채우므로 동일한 논리다.
     '현재 단계' 강조(확대·글로우·흐르는 대시)는 그대로 유지한다. */
  const isDone = (index: number) =>
    index < active || (index === active && index === steps.length - 1);

  const tone = (index: number, state: StepState) =>
    isDone(index) ? "var(--status-good)" : state === "active" ? "var(--viz-blue)" : null;

  return (
    <div
      ref={boxRef}
      className="flow-canvas relative h-[min(580px,calc(100svh-230px))] min-h-[430px] overflow-hidden rounded-2xl border shadow-[0_32px_90px_-42px_rgba(37,99,235,0.45)]"
      style={{
        borderColor: "color-mix(in srgb, var(--viz-blue) 20%, var(--flow-edge))",
        backgroundImage:
          "linear-gradient(var(--flow-grid) 1px, transparent 1px), linear-gradient(90deg, var(--flow-grid) 1px, transparent 1px)",
        backgroundSize: "46px 46px",
        backgroundColor: "var(--flow-surface)",
      }}
    >
      {/* 격자를 중앙만 남기고 페이드 + 은은한 블루 글로우 */}
      <div
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            "radial-gradient(115% 105% at 50% 46%, transparent 30%, var(--flow-surface) 78%)",
        }}
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            "radial-gradient(closest-side at 50% 46%, color-mix(in srgb, var(--viz-blue) 13%, transparent) 0%, transparent 72%)",
        }}
        aria-hidden="true"
      />

      {/* 궤도 어셈블리 — 원점(0,0)이 링 중심. 캔버스 전체의 가운데에 놓는다 */}
      <div className="absolute inset-0 flex items-center justify-center py-3">
        <div className="relative h-0 w-0" style={{ transform: `scale(${scale})` }}>
          {/* 스포크(노드→중앙) + 궤도 트랙 + 진행 호 */}
          <svg
            className="pointer-events-none absolute"
            width={620}
            height={620}
            viewBox="-310 -310 620 620"
            style={{ left: -310, top: -310 }}
            aria-hidden="true"
          >
            <circle r={RADIUS} className="flow-track" />
            {/* 마지막 단계에서는 한 바퀴를 꽉 채워 사이클이 닫힌다 */}
            <path
              d={orbitPathD()}
              pathLength={100}
              className="flow-progress"
              style={{
                strokeDasharray: `${
                  active === steps.length - 1 ? 100 : active * (100 / steps.length)
                } 100`,
                opacity: active > 0 ? 1 : 0,
              }}
            />
            {steps.map((step, index) => {
              const [x, y] = pt(NODE_ANGLES[index] ?? NODE_ANGLES[0]);
              return (
                <path
                  key={step.no}
                  d={`M ${x} ${y} L 0 0`}
                  className={cn("flow-line", `is-${stateOf(index)}`, isDone(index) && "is-done")}
                />
              );
            })}
          </svg>

          {/* 아주 느리게 도는 안쪽 점선 링 */}
          <span
            className="flow-orbit pointer-events-none absolute rounded-full border border-dashed"
            style={{
              width: 236,
              height: 236,
              left: -118,
              top: -118,
              borderColor: "color-mix(in srgb, var(--viz-blue) 30%, transparent)",
            }}
            aria-hidden="true"
          />

          {/* 궤도 위 아이콘 노드 */}
          {steps.map((step, index) => {
            const [x, y] = pt(NODE_ANGLES[index] ?? NODE_ANGLES[0]);
            const state = stateOf(index);
            const done = isDone(index);
            const color = tone(index, state);
            const labelAbove = y < -RADIUS * 0.5;
            return (
              <button
                key={step.no}
                type="button"
                onClick={() => onSelect(index)}
                aria-label={`${step.no} ${step.node} 단계 보기`}
                aria-pressed={state === "active"}
                className="absolute z-[2] rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                style={{ left: x, top: y, transform: "translate(-50%, -50%)" }}
              >
                <span
                  className={cn(
                    "relative flex h-[46px] w-[46px] items-center justify-center rounded-full border transition-all [transition-duration:420ms]",
                    state === "active" && "scale-110",
                  )}
                  style={{
                    borderColor: color
                      ? `color-mix(in srgb, ${color} ${state === "active" ? 62 : 52}%, transparent)`
                      : "color-mix(in srgb, var(--flow-ink-muted) 42%, transparent)",
                    backgroundColor:
                      state === "active"
                        ? `color-mix(in srgb, ${
                            done ? "var(--status-good)" : "var(--viz-blue)"
                          } 15%, var(--flow-node-base))`
                        : done
                          ? "color-mix(in srgb, var(--status-good) 9%, var(--flow-node-base))"
                          : "color-mix(in srgb, var(--flow-ink-muted) 8%, var(--flow-node-base))",
                    color: color ?? "var(--flow-ink-muted)",
                    boxShadow:
                      state === "active"
                        ? `0 10px 32px -8px color-mix(in srgb, ${
                            done ? "var(--status-good)" : "var(--viz-blue)"
                          } 75%, transparent)`
                        : "0 6px 20px -12px rgba(2, 8, 22, 0.5)",
                  }}
                >
                  {step.icon}
                  {done && (
                    <span
                      className="absolute -right-1 -top-1 flex h-[15px] w-[15px] items-center justify-center rounded-full"
                      style={{ backgroundColor: "var(--status-good)" }}
                      aria-hidden="true"
                    >
                      <Check className="h-2.5 w-2.5 text-white" strokeWidth={3.2} />
                    </span>
                  )}
                </span>
                {/* 캡션 — 상단 노드는 위로, 나머지는 아래로 (절대 배치라 레이아웃을 밀지 않음) */}
                <span
                  className="absolute left-1/2 -translate-x-1/2 whitespace-nowrap text-center"
                  style={labelAbove ? { bottom: "calc(100% + 9px)" } : { top: "calc(100% + 9px)" }}
                >
                  <span className="flex items-center justify-center gap-1.5">
                    <span
                      className="font-mono text-[10px] font-semibold tabular-nums"
                      style={{ color: color ?? "var(--flow-ink-muted)" }}
                    >
                      {step.no}
                    </span>
                    <span
                      className="text-[12.5px] font-semibold transition-colors [transition-duration:420ms]"
                      style={{
                        color: state === "idle" ? "var(--flow-ink-muted)" : "var(--flow-ink)",
                      }}
                    >
                      {step.node}
                    </span>
                  </span>
                  {state === "active" && (
                    <span
                      className="mt-0.5 block text-[10.5px]"
                      style={{ color: "var(--flow-ink-muted)" }}
                    >
                      {step.nodeSub}
                    </span>
                  )}
                </span>
              </button>
            );
          })}

          {/* 중앙 원 — 현재 단계 */}
          <div
            className="absolute z-[2]"
            style={{ left: 0, top: 0, transform: "translate(-50%, -50%)" }}
          >
            <div className="relative flex h-[168px] w-[168px] items-center justify-center">
              <span
                className="absolute inset-[-22px] rounded-full"
                style={{
                  background:
                    "radial-gradient(circle, color-mix(in srgb, var(--viz-blue) 38%, transparent) 0%, transparent 70%)",
                }}
                aria-hidden="true"
              />
              <div
                className="relative flex h-full w-full items-center justify-center overflow-hidden rounded-full border text-center"
                style={{
                  borderColor: "color-mix(in srgb, var(--viz-blue) 48%, transparent)",
                  background:
                    "radial-gradient(circle at 50% 32%, color-mix(in srgb, var(--viz-blue) 15%, var(--flow-node-base)) 0%, var(--flow-node-base) 76%)",
                }}
              >
                <AnimatePresence mode="wait" initial={false}>
                  <motion.div
                    key={active}
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -10 }}
                    transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
                    className="flex flex-col items-center px-6"
                  >
                    <span
                      className="font-mono text-[10px] tracking-[0.14em]"
                      style={{ color: "var(--viz-blue)" }}
                    >
                      STEP {current.no}
                    </span>
                    <b
                      className="mt-1.5 text-[19px] font-bold leading-tight"
                      style={{ color: "var(--flow-ink)" }}
                    >
                      {current.node}
                    </b>
                    <span
                      className="mt-1 text-[11px] leading-snug"
                      style={{ color: "var(--flow-ink-muted)" }}
                    >
                      {current.coreStatus}
                    </span>
                  </motion.div>
                </AnimatePresence>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ── 단계 본문 (제목·설명·칩·미리보기·CTA) ──────────────────────────────── */
function StepBody({ step, compact = false }: { step: FlowStep; compact?: boolean }) {
  return (
    <>
      <h3
        className={cn(
          "font-bold leading-[1.2] tracking-tight text-foreground",
          compact ? "mt-5 text-[30px]" : "mt-3.5 text-[36px] sm:text-[41px]",
        )}
      >
        {step.title}
      </h3>
      <p className="mt-4 max-w-[580px] text-[17.5px] leading-relaxed text-muted-foreground">
        {step.description}
      </p>
      {step.chips.length > 0 && (
        <div className="mt-5 flex flex-wrap gap-2">
          {step.chips.map((chip) => (
            <span
              key={chip}
              className="flex items-center gap-1.5 rounded-full border border-border bg-background px-3.5 py-1.5 text-[14px] font-medium tabular-nums text-muted-foreground"
            >
              <span
                className="h-[6px] w-[6px] shrink-0 rounded-full"
                style={{ backgroundColor: "var(--viz-blue)", opacity: 0.75 }}
                aria-hidden="true"
              />
              {chip}
            </span>
          ))}
        </div>
      )}
      {step.preview}
      <Button
        size="lg"
        className="mt-7 h-12 px-7 text-[16px] font-semibold shadow-[0_10px_26px_-12px_rgba(37,99,235,0.65)]"
        onClick={step.action.onClick}
      >
        {step.action.label}
        <ArrowRight className="ml-2 h-[18px] w-[18px]" aria-hidden="true" />
      </Button>
    </>
  );
}

export function FeatureFlow({ steps }: { steps: FlowStep[] }) {
  const [active, setActive] = useState(0);
  const trackRef = useRef<HTMLDivElement>(null);

  /* 핀 구간에서 지나온 스크롤 비율로 현재 단계를 정한다 */
  useEffect(() => {
    const pick = () => {
      const track = trackRef.current;
      if (!track) return;
      const span = track.offsetHeight - window.innerHeight;
      if (span <= 0) return;
      const passed = Math.min(Math.max(-track.getBoundingClientRect().top, 0), span);
      const segment = span / steps.length;
      setActive(Math.min(steps.length - 1, Math.floor(passed / segment)));
    };
    pick();
    window.addEventListener("scroll", pick, { passive: true });
    window.addEventListener("resize", pick);
    return () => {
      window.removeEventListener("scroll", pick);
      window.removeEventListener("resize", pick);
    };
  }, [steps.length]);

  /* 배지·노드 클릭 → 해당 단계의 스크롤 구간 한가운데로 이동 */
  const jumpTo = (index: number) => {
    const track = trackRef.current;
    if (!track) return;
    const top = track.getBoundingClientRect().top + window.scrollY;
    const span = track.offsetHeight - window.innerHeight;
    const segment = span / steps.length;
    window.scrollTo({ top: top + segment * index + segment * 0.55, behavior: "smooth" });
  };

  const current = steps[active] ?? steps[0];

  return (
    <>
      {/* ── lg 이상: 핀 고정 스크롤리텔링 — 단계마다 스크롤이 잠시 머문다 ── */}
      <div
        ref={trackRef}
        className="relative hidden lg:block"
        style={{ height: `${steps.length * 72 + 96}svh` }}
      >
        <div className="sticky top-[108px] flex h-[calc(100svh-108px)] items-center py-5">
          <div className="grid w-full items-center gap-12 lg:grid-cols-[minmax(0,1.18fr)_minmax(360px,0.82fr)]">
            <FlowCanvas steps={steps} active={active} onSelect={jumpTo} />

            <div className="flex min-h-[500px] flex-col justify-center">
              {/* 단계 이동은 좌측 궤도 캔버스의 노드를 눌러서 한다 (배지 행 없음) */}
              <div className="min-h-[440px]">
                <AnimatePresence mode="wait" initial={false}>
                  <motion.div
                    key={active}
                    initial={{ opacity: 0, y: 20 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -14 }}
                    transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
                    className="relative"
                  >
                    <p
                      className="font-mono text-[13px] font-semibold tracking-[0.18em]"
                      style={{ color: "var(--viz-blue)" }}
                    >
                      STEP {current.no} · {current.eyebrow}
                    </p>
                    <StepBody step={current} />
                  </motion.div>
                </AnimatePresence>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* ── lg 미만: 세로 나열 (핀 없음) ── */}
      <div className="lg:hidden">
        {steps.map((step) => (
          <article
            key={step.no}
            className="border-t border-border py-8 first:border-t-0 first:pt-0"
          >
            <p
              className="font-mono text-[13px] font-semibold tracking-[0.18em]"
              style={{ color: "var(--viz-blue)" }}
            >
              STEP {step.no} · {step.eyebrow}
            </p>
            <StepBody step={step} compact />
          </article>
        ))}
      </div>
    </>
  );
}
