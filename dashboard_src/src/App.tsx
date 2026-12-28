import { useCallback, useEffect, useState } from "react";
import { Database } from "lucide-react";
import { isDemo } from "@/lib/data-source";
import { Overview } from "@/components/Overview";
import { CompanyList } from "@/components/CompanyList";
import { CompanyDetail } from "@/components/CompanyDetail";
import { PipelinePage } from "@/components/PipelinePage";
import { HomePage } from "@/components/home/HomePage";
import { AppHeader } from "@/components/AppHeader";
import {
  type Company,
  type Filters,
  defaultFilters,
  loadError,
  stats,
} from "@/lib/companies";
import { formatDate, formatNumber } from "@/lib/format";

const THEME_KEY = "ax-dashboard-theme";

function useTheme() {
  const [dark, setDark] = useState(() => {
    const stored = localStorage.getItem(THEME_KEY);
    if (stored === "dark") return true;
    if (stored === "light") return false;
    return window.matchMedia("(prefers-color-scheme: dark)").matches;
  });

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
  }, [dark]);

  const toggle = useCallback(() => {
    setDark((value) => {
      localStorage.setItem(THEME_KEY, value ? "light" : "dark");
      return !value;
    });
  }, []);

  return { dark, toggle };
}

function MissingData() {
  return (
    <div className="flex min-h-[70vh] items-center justify-center px-6">
      <div className="max-w-md rounded-lg border bg-card p-8 shadow-sm">
        <span
          className="flex h-11 w-11 items-center justify-center rounded-xl"
          style={{ backgroundColor: "color-mix(in srgb, var(--status-warning) 14%, transparent)" }}
        >
          <Database className="h-6 w-6" style={{ color: "var(--status-warning)" }} aria-hidden="true" />
        </span>
        <h2 className="mt-4 text-lg font-semibold">데이터를 불러오지 못했습니다</h2>
        <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
          {loadError}
        </p>
      </div>
    </div>
  );
}

/** API는 정상이지만 수집된 기업이 0건일 때 (수집 초기화 직후 등) */
function EmptyData({ onGoCollect }: { onGoCollect: () => void }) {
  return (
    <div className="flex min-h-[70vh] items-center justify-center px-6">
      <div className="max-w-md rounded-lg border bg-card p-8 shadow-sm">
        <span
          className="flex h-11 w-11 items-center justify-center rounded-xl"
          style={{ backgroundColor: "color-mix(in srgb, var(--viz-blue) 14%, transparent)" }}
        >
          <Database className="h-6 w-6" style={{ color: "var(--viz-blue)" }} aria-hidden="true" />
        </span>
        <h2 className="mt-4 text-lg font-semibold">아직 수집된 기업이 없습니다</h2>
        <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
          데이터 수집에서 크롤링을 시작하면 결과가 이곳에 쌓입니다.
        </p>
        <button
          type="button"
          onClick={onGoCollect}
          className="mt-5 inline-flex h-9 items-center rounded-md px-4 text-sm font-medium text-white"
          style={{ backgroundColor: "var(--viz-blue)" }}
        >
          데이터 수집으로 이동
        </button>
      </div>
    </div>
  );
}

type View = "home" | "overview" | "list" | "pipeline";

const VIEW_HASH: Record<View, string> = {
  home: "#home",
  overview: "#dashboard",
  list: "#list",
  pipeline: "#collect",
};

function viewFromHash(hash: string): View {
  if (hash === "#dashboard") return "overview";
  if (hash === "#list") return "list";
  if (hash === "#collect") return "pipeline";
  return "home";
}

const NAV_ITEMS: { view: View; label: string }[] = [
  { view: "home", label: "홈" },
  { view: "overview", label: "대시보드" },
  { view: "list", label: "기업 조회" },
  { view: "pipeline", label: "데이터 수집" },
];

const VIEW_HEADINGS: Record<View, { title: string; description: string }> = {
  home: { title: "", description: "" }, // 홈은 전용 풀블리드 레이아웃 사용
  overview: {
    title: "기업 데이터 현황",
    description: "기업 분포를 한눈에 살펴보고, 차트를 눌러 목록으로 이동하세요.",
  },
  list: {
    title: "기업 목록",
    description: "조건을 조합해 기업을 조회하고, 행을 선택해 상세 정보를 확인하세요.",
  },
  pipeline: {
    title: "데이터 수집",
    description: "기업 목록을 바탕으로 연락처를 수집하고 진행 상황과 실패 이유를 확인하세요.",
  },
};

export default function App() {
  const { dark, toggle } = useTheme();
  // 해시(#dashboard/#list/#collect)로 현재 메뉴를 기억한다
  const [view, setViewState] = useState<View>(() => viewFromHash(window.location.hash));
  const [filters, setFilters] = useState<Filters>(defaultFilters);
  const [selected, setSelected] = useState<Company | null>(null);

  const setView = useCallback((next: View) => {
    setViewState(next);
    history.replaceState(null, "", VIEW_HASH[next]);
  }, []);

  useEffect(() => {
    const onHashChange = () => {
      setViewState(viewFromHash(window.location.hash));
      setSelected(null); // 상세를 연 채 뒤로 가면 상세도 닫는다
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const goToList = useCallback(
    (patch: Partial<Filters>) => {
      setFilters({ ...defaultFilters, ...patch });
      setView("list");
      window.scrollTo({ top: 0 });
    },
    [setView],
  );

  const { crawled, registry, financial } = stats.data_dates;
  // 자료마다 기준 시점이 달라 함께 보여준다. 오래된 재무를 최신으로 오해하지 않게 한다
  const dataDates = [
    ["웹 수집", crawled],
    ["기업 목록", registry],
    ["재무", financial],
  ]
    .filter(([, value]) => value)
    .map(([label, value]) => `${label} ${formatDate(value)}`)
    .join(" · ");
  const heading = VIEW_HEADINGS[view];

  return (
    <div className="relative min-h-screen bg-background">
      <div
        className="page-wash pointer-events-none absolute inset-x-0 top-0 -z-10 h-[440px]"
        aria-hidden="true"
      />
      <AppHeader
        items={NAV_ITEMS}
        active={view}
        onNavigate={(next) => setView(next as View)}
        dark={dark}
        onToggleTheme={toggle}
        generatedAt={formatDate(crawled)}
        onSearch={(query) => goToList({ query })}
      />

      {isDemo && (
        <p
          className="px-5 py-2 text-center text-[13px] font-medium"
          style={{ backgroundColor: "color-mix(in srgb, var(--status-warning) 16%, hsl(var(--card)))" }}
        >
          표본 화면입니다. 회사명·연락처·재무 수치는 모두 지어낸 값이며 실제 기업이 아닙니다.
        </p>
      )}

      {loadError ? (
        <MissingData />
      ) : stats.total === 0 && view !== "pipeline" ? (
        /* DB가 비어 있어도 데이터 수집 화면은 항상 접근 가능해야 한다 */
        <EmptyData onGoCollect={() => setView("pipeline")} />
      ) : view === "home" ? (
        /* 홈은 히어로가 전체 폭을 쓰는 전용 레이아웃 */
        <main key="home" className="anim-rise">
          <HomePage goToList={goToList} goTo={(next) => setView(next as View)} />
        </main>
      ) : (
        <main className="mx-auto max-w-[1320px] px-5 pb-16 pt-6">
          <div className="mb-5">
            <div className="flex items-center gap-2.5">
              <span
                className="h-5 w-1 shrink-0 rounded-full"
                style={{ backgroundColor: "var(--viz-blue)" }}
                aria-hidden="true"
              />
              <h2 className="text-xl font-semibold tracking-tight">{heading.title}</h2>
            </div>
            <p className="mt-1 pl-3.5 text-sm text-muted-foreground">
              {view === "overview"
                ? `${formatNumber(stats.total)}개 기업의 분포를 한눈에 살펴보고, 차트를 눌러 목록으로 이동하세요.`
                : heading.description}
            </p>
            {view !== "pipeline" && dataDates && (
              <p className="mt-1 pl-3.5 text-[12.5px] tabular-nums text-muted-foreground">
                자료 기준일: {dataDates}
              </p>
            )}
          </div>

          {/* key로 뷰 전환마다 remount → 짧은 rise 진입 (내용 순간이동 방지) */}
          <div key={view} className="anim-rise">
            {view === "overview" ? (
              <Overview goToList={goToList} />
            ) : view === "list" ? (
              <CompanyList
                filters={filters}
                setFilters={setFilters}
                onSelect={setSelected}
                selectedId={selected?.id}
              />
            ) : (
              <PipelinePage />
            )}
          </div>
        </main>
      )}

      <CompanyDetail company={selected} onClose={() => setSelected(null)} />
    </div>
  );
}
