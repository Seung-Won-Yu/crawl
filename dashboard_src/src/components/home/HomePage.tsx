import { useEffect, useRef, useState } from "react";
import { MotionConfig, animate, motion, useInView, useReducedMotion } from "framer-motion";
import {
  ArrowRight,
  ChevronDown,
  Database,
  FileSearch,
  LineChart,
  PhoneCall,
  ShieldCheck,
  SlidersHorizontal,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { HeroVisual } from "@/components/home/HeroVisual";
import { RegionMap } from "@/components/home/RegionMap";
import { FeatureFlow, type FlowStep } from "@/components/home/FeatureFlow";
import { FinancePreview } from "@/components/home/FeaturePreviews";
import {
  type Filters,
  contactableCount,
  dashboardData,
  flagCounts,
  formatNumber,
  industryAgg,
  regionAgg,
  totalCompanies,
  withFinancialsCount,
} from "@/lib/companies";

/* ---------------------------------------------------------------------------
 * 메인 화면 — B2B 기업 데이터 플랫폼 랜딩.
 * White(여백) + Navy(타이포·주요 밴드) + Blue(CTA·데이터 강조) 체계.
 * 모든 수치는 현재 DB 스냅샷에서 계산한 실제 값이다.
 * ------------------------------------------------------------------------- */

type HomePageProps = {
  goToList: (patch: Partial<Filters>) => void;
  goTo: (view: string) => void;
};

/** 크롤링 대상(crawl_targets 뷰: 계속사업자·영리) 기업 수 — 히어로 카피에 사용.
 *  상태 refresh 후 수치가 달라지면 여기만 갱신한다 (2026-08-03: 375,285). */
const SOURCE_UNIVERSE = 375285;

function formatGeneratedAt(value?: string) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return `${date.getFullYear()}.${String(date.getMonth() + 1).padStart(2, "0")}.${String(
    date.getDate(),
  ).padStart(2, "0")}`;
}

/** 스크롤 진입 시 0 → 값 카운트업.
 *  감속 모션이면 즉시 표시하고, rAF가 멈춘 환경(백그라운드 탭·절전)에서도
 *  최종 값이 반드시 표시되도록 보장 타이머를 둔다. */
function CountUp({ value, className }: { value: number; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const inView = useInView(ref, { once: true, margin: "-40px" });
  const reduced = useReducedMotion();
  const [display, setDisplay] = useState(0);
  const [started, setStarted] = useState(false);

  // IntersectionObserver 미발화 대비: 마운트/스크롤 시 직접 가시성 검사
  useEffect(() => {
    if (started) return;
    const check = () => {
      const node = ref.current;
      if (!node) return;
      const rect = node.getBoundingClientRect();
      if (rect.top < window.innerHeight && rect.bottom > 0) setStarted(true);
    };
    check();
    window.addEventListener("scroll", check, { passive: true });
    return () => window.removeEventListener("scroll", check);
  }, [started]);

  useEffect(() => {
    if (inView) setStarted(true);
  }, [inView]);

  useEffect(() => {
    if (!started) return;
    if (reduced) {
      setDisplay(value);
      return;
    }
    const controls = animate(0, value, {
      duration: 1.3,
      ease: [0.22, 1, 0.36, 1],
      onUpdate: (v) => setDisplay(Math.round(v)),
    });
    // rAF가 돌지 않아도 최종 값 보장
    const guarantee = window.setTimeout(() => setDisplay(value), 1700);
    return () => {
      controls.stop();
      window.clearTimeout(guarantee);
    };
  }, [started, reduced, value]);

  return (
    <span ref={ref} className={className}>
      {formatNumber(display)}
    </span>
  );
}

const rise = {
  hidden: { opacity: 0, y: 22 },
  show: { opacity: 1, y: 0, transition: { duration: 0.55, ease: [0.22, 1, 0.36, 1] } },
} as const;

/** 스크롤 진입 감지 — IntersectionObserver가 발화하지 않는 환경도 대비해
 *  즉시 검사 + 스크롤/리사이즈 폴백을 함께 둔다 (CountUp과 같은 방식) */
function useRevealed<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [revealed, setRevealed] = useState(false);

  useEffect(() => {
    if (revealed) return;
    const check = () => {
      const node = ref.current;
      if (!node) return;
      const rect = node.getBoundingClientRect();
      if (rect.top < window.innerHeight * 0.95 && rect.bottom > 0) setRevealed(true);
    };
    check();
    window.addEventListener("scroll", check, { passive: true });
    window.addEventListener("resize", check);
    let observer: IntersectionObserver | undefined;
    if (typeof IntersectionObserver !== "undefined" && ref.current) {
      observer = new IntersectionObserver(
        ([entry]) => {
          if (entry.isIntersecting) setRevealed(true);
        },
        { rootMargin: "-40px 0px" },
      );
      observer.observe(ref.current);
    }
    return () => {
      window.removeEventListener("scroll", check);
      window.removeEventListener("resize", check);
      observer?.disconnect();
    };
  }, [revealed]);

  return { ref, revealed };
}

/** 비율 막대 — 스크롤 진입 시 좌→우로 채워진다 (감속 모션이면 즉시 표시).
 *  네이비 밴드 위에서도 읽히도록 트랙을 밝게 두고 채움에 옅은 발광을 준다. */
function RatioBar({
  ratio,
  color,
  delay = 0,
  glow = false,
  wrapperClassName = "mt-3 h-[6px] w-full bg-white/[0.22]",
}: {
  ratio: number;
  color: string;
  delay?: number;
  glow?: boolean;
  wrapperClassName?: string;
}) {
  const { ref, revealed } = useRevealed<HTMLSpanElement>();
  return (
    <span ref={ref} className={`block overflow-hidden rounded-full ${wrapperClassName}`}>
      <span
        className="block h-full rounded-full transition-[width] duration-[900ms] [transition-timing-function:var(--ease-out-strong)] motion-reduce:transition-none"
        style={{
          backgroundColor: color,
          width: revealed ? `${Math.max(ratio * 100, ratio > 0 ? 1.5 : 0)}%` : "0%",
          transitionDelay: `${delay}s`,
          boxShadow: glow ? `0 0 10px ${color}80` : undefined,
        }}
      />
    </span>
  );
}

export function HomePage({ goToList, goTo }: HomePageProps) {
  const generatedAt = formatGeneratedAt(dashboardData.generated_at);

  // 집계는 서버(/api/stats)에서 계산해 둔 값을 쓴다 — 전체 목록을 받지 않기 때문.
  const contactable = contactableCount;
  const withFinancials = withFinancialsCount;

  /* 각 항목이 전체 수집 기업 대비 몇 %인지 함께 보여준다 (share=null이면 막대 대신 기준선) */
  const stats = [
    {
      label: "수집 기업",
      value: totalCompanies,
      note: `${regionAgg.length}개 지역 · ${industryAgg.length}개 업종`,
      share: null,
      color: "#60a5fa",
    },
    {
      label: "연락 가능 기업",
      value: contactable,
      note: "전화 · 이메일 · SNS 중 1개 이상",
      share: totalCompanies > 0 ? contactable / totalCompanies : 0,
      color: "#22c9b1",
    },
    {
      label: "재무정보 보유",
      value: withFinancials,
      note: "연도별 요약재무제표 연동",
      share: totalCompanies > 0 ? withFinancials / totalCompanies : 0,
      color: "#9b8bf4",
    },
    {
      label: "홈페이지 확인",
      value: flagCounts.has_homepage,
      note: "공식 홈페이지 검증 완료",
      share: totalCompanies > 0 ? flagCounts.has_homepage / totalCompanies : 0,
      color: "#f59260",
    },
  ];

  /* 주요 기능 — 좌측 고정 캔버스와 이어지는 5단계 흐름 */
  const flowSteps: FlowStep[] = [
    {
      no: "01",
      node: "조건 탐색",
      nodeSub: "필터 조합으로 대상 추리기",
      coreStatus: "조건을 겹치는 중",
      eyebrow: "탐색",
      icon: <SlidersHorizontal className="h-5 w-5" aria-hidden="true" />,
      title: "조건으로 좁히는 기업 탐색",
      description:
        "지역·세부지역, 업종, 기업 규모, 직원수, 연락처 보유 여부를 조합해 대상 기업을 바로 추립니다. 같은 항목은 여러 개를 더할 수 있고, 회사명·대표자명·법인등록번호 통합 검색을 지원합니다.",
      chips: [`지역 ${regionAgg.length}`, `업종 ${industryAgg.length}`, "규모 · 직원수 구간"],
      action: { label: "기업 조회 시작", onClick: () => goToList({}) },
    },
    {
      no: "02",
      node: "연락처 확인",
      nodeSub: "검증된 연락처만 남기기",
      coreStatus: "연락 가능 기업 분리 중",
      eyebrow: "선별",
      icon: <PhoneCall className="h-5 w-5" aria-hidden="true" />,
      title: "연락 가능한 기업만 골라내기",
      description:
        "공식 홈페이지, 전화, 이메일, SNS가 확인된 기업을 필터 한 번으로 분리합니다. 영업·아웃리치 리스트를 만드는 데 걸리는 시간을 줄입니다.",
      chips: [
        `전화 ${formatNumber(flagCounts.has_phone)}`,
        `이메일 ${formatNumber(flagCounts.has_email)}`,
        `SNS ${formatNumber(flagCounts.has_sns)}`,
      ],
      action: { label: "연락 가능 기업 보기", onClick: () => goToList({ contact: ["has"] }) },
    },
    {
      no: "03",
      node: "재무 분석",
      nodeSub: "연도별 추이로 규모 판단",
      coreStatus: "연도별 재무를 읽는 중",
      eyebrow: "분석",
      icon: <LineChart className="h-5 w-5" aria-hidden="true" />,
      title: "연도별 재무 추이 분석",
      description:
        "기업 상세에서 매출액·영업이익·당기순이익 추이와 이익률·부채비율 게이지, 자산 구성까지 시각화로 확인합니다. 목록에서는 매출액·YoY로 정렬할 수 있습니다.",
      chips: [`재무 보유 ${formatNumber(withFinancials)}`, "최대 11개년 추이", "YoY 증감"],
      preview: <FinancePreview />,
      action: { label: "재무 데이터 탐색", onClick: () => goToList({}) },
    },
    {
      no: "04",
      node: "수집 운영",
      nodeSub: "신규분 크롤링 · DB 적재",
      coreStatus: "신규분을 채우는 중",
      eyebrow: "운영",
      icon: <Database className="h-5 w-5" aria-hidden="true" />,
      title: "수집 파이프라인 운영",
      description:
        "전처리 원천 70.8만 기업에서 신규분을 선별해 크롤링하고 DB 적재까지 자동으로 이어집니다. 실행 상태·로그·이력을 화면에서 모니터링합니다.",
      chips: [`원천 ${formatNumber(SOURCE_UNIVERSE)} 기업`, "신규분 자동 선별", "실행 이력 관리"],
      action: { label: "수집 현황 보기", onClick: () => goTo("pipeline") },
    },
    {
      no: "05",
      node: "수집 출처",
      nodeSub: "공공데이터 · 웹 크롤링",
      coreStatus: "필드별 근거를 남기는 중",
      eyebrow: "출처",
      icon: <FileSearch className="h-5 w-5" aria-hidden="true" />,
      title: (
        <>
          어디서 온 데이터인지까지
          <br />
          투명하게
        </>
      ),
      description:
        "금융위원회 공공데이터와 자체 웹 크롤링으로 수집하며, 모든 필드는 어떤 출처에서 왔는지 근거와 함께 저장됩니다. 기업 상세의 “근거 출처”에서 필드별 수집 근거 링크를 확인할 수 있습니다.",
      chips: [],
      action: { label: "기업 상세에서 근거 확인", onClick: () => goToList({}) },
    },
  ];

  return (
    <MotionConfig reducedMotion="user">
      <div className="bg-card">
        {/* ── 첫 화면 = 히어로 + 데이터 현황.
             컨테이너를 화면 높이(헤더 제외)로 고정하고 히어로가 남는 공간을
             흡수하게 해, 두 영역이 항상 한 화면에 함께 보인다. ── */}
        <div className="flex min-h-[calc(100svh-88px)] flex-col lg:min-h-[calc(100svh-108px)]">
        {/* ─────────── 히어로 (심우주 패널 — 라이트/다크 공용) ─────────── */}
        <section
          className="relative flex min-h-0 flex-1 overflow-hidden border-b border-white/10"
          style={{
            /* 3중 빛 논리: 주광 에코(우상단, α별·은하수 코어 방향) + 심연 베이스.
               캔버스가 그리는 씬과 같은 방향의 빛이라 배경-씬이 한 그림이 된다. */
            background:
              "radial-gradient(85% 90% at 82% 8%, rgba(30,58,138,0.55) 0%, transparent 55%), radial-gradient(130% 140% at 74% 14%, #102145 0%, #081226 42%, #04070f 76%, #02040a 100%)",
          }}
        >
          <HeroVisual />
          {/* 비네트 + 좌측 정온존 — 가장자리를 눌러 시선을 성좌로 모으고,
              왼쪽 텍스트 구역의 배경 소음을 낮춘다 (GPU 비용 0) */}
          <div
            className="pointer-events-none absolute inset-0"
            style={{
              background:
                "linear-gradient(to right, rgba(2,4,10,0.4), rgba(2,4,10,0.12) 30%, transparent 48%), radial-gradient(125% 115% at 58% 42%, transparent 58%, rgba(1,2,6,0.42) 100%)",
            }}
            aria-hidden="true"
          />
          {/* 하단 페이드 — 아래 섹션으로 자연스럽게 이어짐 */}
          <div
            className="pointer-events-none absolute inset-x-0 bottom-0 h-28"
            style={{ background: "linear-gradient(to bottom, transparent, rgba(2,4,10,0.88))" }}
            aria-hidden="true"
          />

          <div className="relative mx-auto flex w-full max-w-[1320px] items-center px-5 py-10 sm:px-6 lg:py-12 [@media(max-height:860px)]:py-6 [@media(max-height:760px)]:py-4">
            <div className="max-w-[620px]">
              <motion.p
                variants={rise}
                initial="hidden"
                animate="show"
                className="text-[13px] font-semibold uppercase tracking-[0.2em] text-[#7dd3fc]"
              >
                Pyxis · Company Intelligence
              </motion.p>
              <motion.h1
                variants={rise}
                initial="hidden"
                animate="show"
                transition={{ delay: 0.06 }}
                className="mt-4 text-[40px] font-bold leading-[1.14] tracking-[-0.02em] text-white [text-shadow:0_2px_24px_rgba(6,12,30,0.55)] sm:text-[52px] lg:text-[60px]"
              >
                AX 컨설팅을 위한
                <br />
                <span className="text-[#60a5fa]">기업 데이터</span> 탐색
              </motion.h1>
              <motion.p
                variants={rise}
                initial="hidden"
                animate="show"
                transition={{ delay: 0.12 }}
                className="mt-6 max-w-[540px] text-[16px] leading-relaxed text-slate-300 sm:text-[17px]"
              >
                복잡한 정보의 바다에서 방향을 잡아주는 나침반 —{" "}
                전국 {formatNumber(SOURCE_UNIVERSE)}개 기업의 기본 정보와 연락처, 연도별 재무를
                한곳에서 조회해보세요.
              </motion.p>

              <motion.div
                variants={rise}
                initial="hidden"
                animate="show"
                transition={{ delay: 0.18 }}
                className="mt-9 flex flex-wrap items-center gap-3"
              >
                <Button
                  size="lg"
                  className="h-12 px-7 text-[15px] font-semibold shadow-[0_8px_24px_-8px_rgba(37,99,235,0.55)]"
                  onClick={() => goToList({})}
                >
                  기업 조회 시작
                  <ArrowRight className="ml-2 h-4 w-4" aria-hidden="true" />
                </Button>
                <Button
                  size="lg"
                  variant="outline"
                  className="h-12 border-white/25 bg-white/[0.04] px-6 text-[15px] text-white backdrop-blur-sm hover:bg-white/10 hover:text-white"
                  onClick={() => goTo("overview")}
                >
                  데이터 현황 보기
                </Button>
              </motion.div>

              <motion.div
                variants={rise}
                initial="hidden"
                animate="show"
                transition={{ delay: 0.24 }}
                className="mt-9 flex flex-wrap items-center gap-x-5 gap-y-2 text-[12.5px] text-slate-400"
              >
                <span className="flex items-center gap-1.5">
                  <ShieldCheck className="h-3.5 w-3.5 text-[#60a5fa]" aria-hidden="true" />
                  금융위원회 공공데이터 + 웹 크롤링
                </span>
                {generatedAt && <span className="tabular-nums">수집 기준 {generatedAt}</span>}
              </motion.div>
            </div>
          </div>

          {/* 스크롤 큐 */}
          <motion.div
            className="pointer-events-none absolute bottom-4 left-1/2 hidden -translate-x-1/2 text-slate-400 lg:block"
            animate={{ y: [0, 7, 0] }}
            transition={{ duration: 1.8, repeat: Infinity, ease: "easeInOut" }}
            aria-hidden="true"
          >
            <ChevronDown className="h-5 w-5" />
          </motion.div>
        </section>

        {/* ─────────── 데이터 현황 (네이비 밴드) ─────────── */}
        <section id="stats" className="relative bg-[#0f172a] text-white">
          <span
            className="absolute inset-x-0 top-0 h-[3px]"
            style={{ background: "linear-gradient(90deg, #2563eb, #3b82f6 55%, #60a5fa)" }}
            aria-hidden="true"
          />
          <div className="mx-auto grid max-w-[1320px] grid-cols-2 gap-x-6 gap-y-7 px-5 py-8 sm:px-6 lg:grid-cols-4 lg:py-9 [@media(max-height:860px)]:py-6 [@media(max-height:760px)]:py-4">
            {stats.map((stat, index) => (
              <motion.div
                key={stat.label}
                variants={rise}
                initial="hidden"
                whileInView="show"
                viewport={{ once: true, margin: "-60px" }}
                transition={{ delay: index * 0.07 }}
              >
                <p className="text-[13px] font-medium text-slate-400">{stat.label}</p>
                <p className="mt-2 flex items-baseline gap-2 text-[34px] font-bold leading-none tracking-tight tabular-nums sm:text-[40px]">
                  <CountUp value={stat.value} />
                  {stat.share != null && (
                    <span className="text-[15px] font-semibold" style={{ color: stat.color }}>
                      {(stat.share * 100).toFixed(1)}%
                    </span>
                  )}
                </p>
                {/* 전체 수집 기업 대비 비율 — 첫 타일은 기준(100%)이므로 꽉 찬 실선 */}
                <RatioBar ratio={stat.share ?? 1} color={stat.color} delay={index * 0.07} glow />
                <p className="mt-2.5 text-[12.5px] leading-relaxed text-slate-400">{stat.note}</p>
              </motion.div>
            ))}
          </div>
        </section>

        </div>

        {/* ─────────── 지역 분포 — 제목은 지도 오른쪽 패널 상단에 ─────────── */}
        <section id="regions" className="bg-card">
          <div className="mx-auto max-w-[1320px] px-5 py-12 sm:px-6 lg:py-16">
            <motion.div
              variants={rise}
              initial="hidden"
              whileInView="show"
              viewport={{ once: true, margin: "-60px" }}
            >
              <RegionMap onSelect={(region) => goToList({ region: [region] })} />
            </motion.div>
          </div>
        </section>

        {/* ─────────── 주요 기능 ─────────── */}
        {/* ─────────── 주요 기능 — 머리글 없이 캔버스가 바로 화면에 걸린다 ─────────── */}
        <section id="features" className="bg-background">
          <h2 className="sr-only">주요 기능</h2>
          <div className="mx-auto max-w-[1320px] px-5 py-10 sm:px-6 lg:py-14">
            <FeatureFlow steps={flowSteps} />
          </div>
        </section>

        {/* ─────────── 마감 CTA (네이비 밴드) ─────────── */}
        <section className="relative bg-[#0f172a] text-white">
          <span
            className="absolute inset-x-0 top-0 h-[3px]"
            style={{ background: "linear-gradient(90deg, #2563eb, #3b82f6 55%, #60a5fa)" }}
            aria-hidden="true"
          />
          <div className="mx-auto flex max-w-[1320px] flex-col items-start gap-7 px-5 py-16 sm:px-6 lg:flex-row lg:items-center lg:justify-between lg:py-20">
            <motion.div
              variants={rise}
              initial="hidden"
              whileInView="show"
              viewport={{ once: true, margin: "-60px" }}
            >
              <h2 className="text-[26px] font-bold leading-tight tracking-tight sm:text-[32px]">
                지금 {formatNumber(totalCompanies)}개 기업 데이터를 탐색해 보세요
              </h2>
              <p className="mt-3 max-w-[560px] text-[14.5px] leading-relaxed text-slate-400">
                조건 필터로 대상을 좁히고, 연락처와 재무 추이까지 한 화면에서 확인합니다.
              </p>
            </motion.div>
            <motion.div
              variants={rise}
              initial="hidden"
              whileInView="show"
              viewport={{ once: true, margin: "-60px" }}
              transition={{ delay: 0.08 }}
              className="flex shrink-0 flex-wrap gap-3"
            >
              <Button
                size="lg"
                className="h-12 px-7 text-[15px] font-semibold"
                onClick={() => goToList({})}
              >
                기업 조회 시작
                <ArrowRight className="ml-2 h-4 w-4" aria-hidden="true" />
              </Button>
              <Button
                size="lg"
                variant="outline"
                className="h-12 border-white/25 bg-transparent px-6 text-[15px] text-white hover:bg-white/10 hover:text-white"
                onClick={() => goTo("pipeline")}
              >
                데이터 수집 현황
              </Button>
            </motion.div>
          </div>

          {/* 푸터 */}
          <div className="border-t border-white/10">
            <div className="mx-auto flex max-w-[1320px] flex-wrap items-center justify-between gap-3 px-5 py-6 text-[12.5px] text-slate-400 sm:px-6">
              <span className="font-semibold tracking-wide text-slate-300">
                Pyxis · Company Intelligence
              </span>
              <span className="tabular-nums">
                {generatedAt && `수집 기준 ${generatedAt} · `}금융위원회 공공데이터 + 웹 크롤링 · 근거 기반 수집
              </span>
            </div>
          </div>
        </section>
      </div>
    </MotionConfig>
  );
}
