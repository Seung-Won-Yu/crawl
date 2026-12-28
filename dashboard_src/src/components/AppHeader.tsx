import { useEffect, useRef, useState } from "react";
import { Moon, Search, Sun, X } from "lucide-react";
import { PyxisLogo } from "@/components/PyxisLogo";
import { cn } from "@/lib/utils";

/* ---------------------------------------------------------------------------
 * 전역 헤더 — 브랜드 / 주 메뉴 / 글로벌 검색 / 상태·설정 4개 존으로 구성.
 * 검색은 실제 동작한다: Enter 시 기업 조회 화면으로 이동하며 통합 검색어를 적용.
 * ------------------------------------------------------------------------- */

export type HeaderNavItem = { view: string; label: string };

type AppHeaderProps = {
  items: readonly HeaderNavItem[];
  active: string;
  onNavigate: (view: string) => void;
  dark: boolean;
  onToggleTheme: () => void;
  generatedAt?: string;
  /** 헤더 검색 제출 — 기업 조회 화면으로 이동시킨다 */
  onSearch: (query: string) => void;
};

export function AppHeader({
  items,
  active,
  onNavigate,
  dark,
  onToggleTheme,
  generatedAt,
  onSearch,
}: AppHeaderProps) {
  const [query, setQuery] = useState("");
  const [focused, setFocused] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  /** 페이지 스크롤 진행률(0~1) — 헤더 하단 라인이 이만큼 채워진다 */
  const [progress, setProgress] = useState(0);
  const searchRef = useRef<HTMLInputElement>(null);
  const navRef = useRef<HTMLElement>(null);

  // 휴대폰에서는 메뉴가 옆으로 넘어가므로 지금 화면의 메뉴가 보이게 한다
  useEffect(() => {
    navRef.current
      ?.querySelector("[aria-current]")
      ?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [active]);

  // 스크롤하면 헤더가 본문 위로 떠 보이도록 그림자를 강화
  useEffect(() => {
    const onScroll = () => {
      setScrolled(window.scrollY > 4);
      // 스크롤 가능 높이가 0이면(짧은 화면) 진행률을 0으로 둔다
      const scrollable = document.documentElement.scrollHeight - window.innerHeight;
      setProgress(scrollable > 0 ? Math.min(1, Math.max(0, window.scrollY / scrollable)) : 0);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, []);

  // "/" 로 검색창 포커스 (입력 중일 때는 무시)
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = document.activeElement as HTMLElement | null;
      const tag = target?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || target?.isContentEditable) return;
      event.preventDefault();
      searchRef.current?.focus();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const submit = () => {
    const value = query.trim();
    if (!value) return;
    onSearch(value);
    searchRef.current?.blur();
  };

  return (
    <header
      className={cn(
        "sticky top-0 z-30 transition-shadow duration-200",
        scrolled
          ? "shadow-[0_8px_28px_-6px_rgba(6,17,39,0.55)]"
          : "shadow-[0_1px_0_rgba(255,255,255,0.05)]",
      )}
    >
      <div className="brand-band text-white">
        {/* 본문 컨테이너(1320px)보다 약간 넓게 — 커진 메뉴·검색이 들어갈 폭을
            확보하면서 로고가 본문 열에서 크게 벗어나지 않는 절충값 */}
        <div className="mx-auto flex h-[84px] max-w-[1440px] items-center gap-3 px-4 sm:px-6 lg:h-[104px]">
          {/* 브랜드 — 클릭 시 대시보드로 */}
          <button
            type="button"
            onClick={() => onNavigate(items[0]?.view ?? active)}
            className="group flex shrink-0 items-center gap-2.5 rounded-md pr-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--viz-blue)]"
            aria-label="Pyxis 홈"
          >
            <PyxisLogo className="h-[46px] w-[46px] shrink-0 sm:h-[56px] sm:w-[56px] lg:h-[66px] lg:w-[66px] drop-shadow-[0_2px_14px_rgba(59,130,246,0.45)] transition-transform duration-300 group-hover:scale-[1.04]" />
            <span className="flex items-baseline gap-3 max-sm:hidden">
              <span className="text-[25px] font-bold leading-none tracking-[-0.01em] text-white sm:text-[30px] lg:text-[36px]">
                Pyxis
              </span>
              <span className="hidden text-[13.5px] font-medium uppercase leading-none tracking-[0.16em] text-slate-400 2xl:inline">
                Company Intelligence
              </span>
            </span>
          </button>

          <span className="mx-2.5 hidden h-7 w-px shrink-0 bg-white/[0.14] md:block" aria-hidden="true" />

          {/* 주 메뉴 */}
          <nav
            ref={navRef}
            className="no-scrollbar -mx-1 flex h-full min-w-0 shrink-0 items-center gap-0.5 overflow-x-auto px-1 max-md:flex-1"
            aria-label="주 메뉴"
          >
            {items.map((item) => {
              const isActive = active === item.view;
              return (
                <button
                  key={item.view}
                  type="button"
                  onClick={() => onNavigate(item.view)}
                  aria-current={isActive ? "page" : undefined}
                  className={cn(
                    "group relative flex h-full shrink-0 items-center px-3.5 text-[19px] transition-colors max-sm:px-3 max-sm:text-[16px] lg:px-4 xl:px-5 xl:text-[20px] duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--viz-blue)]",
                    isActive
                      ? "font-semibold text-white"
                      : "font-medium text-slate-400 hover:text-white",
                  )}
                >
                  {/* 선택 상태는 파란 알약, 비선택은 호버 시 은은한 하이라이트 */}
                  <span
                    className={cn(
                      "absolute inset-x-1 inset-y-[14px] rounded-md transition-colors duration-150 lg:inset-y-[18px]",
                      isActive ? "shadow-[0_2px_10px_-2px_rgba(37,99,235,0.65)]" : "group-hover:bg-white/[0.06]",
                    )}
                    style={{ backgroundColor: isActive ? "var(--nav-active)" : undefined }}
                    aria-hidden="true"
                  />
                  <span className="relative">{item.label}</span>
                </button>
              );
            })}
          </nav>

          {/* 우측 — 검색 / 수집 기준 / 테마.
              min-w-0 + flex-1로 남는 폭을 흡수하므로 메뉴를 밀어내지 않는다. */}
          <div className="flex min-w-0 flex-1 items-center justify-end gap-2">
            <div className="relative hidden min-w-0 max-w-[340px] flex-1 lg:block">
              <Search
                className="pointer-events-none absolute left-3.5 top-1/2 h-[20px] w-[20px] -translate-y-1/2 text-slate-400"
                aria-hidden="true"
              />
              <input
                ref={searchRef}
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                onFocus={() => setFocused(true)}
                onBlur={() => setFocused(false)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") submit();
                  if (event.key === "Escape") {
                    setQuery("");
                    event.currentTarget.blur();
                  }
                }}
                placeholder="기업 검색"
                aria-label="기업 통합 검색"
                className="h-12 w-full min-w-[150px] rounded-md border border-white/[0.14] bg-white/[0.07] pl-11 pr-11 text-[17px] text-white caret-[var(--viz-blue)] transition-[background-color,border-color] duration-200 [transition-timing-function:var(--ease-out-strong)] placeholder:text-slate-400 focus:border-[color-mix(in_srgb,var(--viz-blue)_65%,transparent)] focus:bg-white/[0.12] focus:outline-none [&::-webkit-search-cancel-button]:hidden"
              />
              {query ? (
                <button
                  type="button"
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => {
                    setQuery("");
                    searchRef.current?.focus();
                  }}
                  className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 transition-colors hover:text-white"
                  aria-label="검색어 지우기"
                >
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              ) : (
                !focused && (
                  <kbd
                    className="pointer-events-none absolute right-2.5 top-1/2 hidden -translate-y-1/2 rounded border border-white/[0.16] bg-white/[0.06] px-1.5 py-px font-mono text-[11px] leading-[1.5] text-slate-400 lg:block"
                    aria-hidden="true"
                  >
                    /
                  </kbd>
                )
              )}
            </div>

            {generatedAt && (
              <>
                <span className="hidden h-7 w-px bg-white/[0.14] xl:block" aria-hidden="true" />
                <span className="hidden items-center gap-1.5 whitespace-nowrap text-[15px] text-slate-400 2xl:flex">
                  <span
                    className="h-1.5 w-1.5 shrink-0 rounded-full"
                    style={{ backgroundColor: "var(--viz-aqua)" }}
                    aria-hidden="true"
                  />
                  수집 기준 <span className="tabular-nums text-slate-300">{generatedAt}</span>
                </span>
              </>
            )}

            <button
              type="button"
              onClick={onToggleTheme}
              className="flex h-10 w-10 items-center justify-center rounded-md text-slate-300 transition-colors hover:bg-white/[0.1] hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--viz-blue)]"
              aria-label={dark ? "라이트 모드로 전환" : "다크 모드로 전환"}
            >
              {dark ? <Sun className="h-5 w-5" /> : <Moon className="h-5 w-5" />}
            </button>
          </div>
        </div>
      </div>
      {/* 스크롤 진행 바 — 오른쪽 스크롤바 대신 헤더 하단 라인이 채워진다.
          비어 있는 구간도 옅게 보여 트랙임을 알 수 있게 한다. */}
      <div
        className="relative h-[4px] overflow-hidden bg-[#0b1a35]"
        role="progressbar"
        aria-label="페이지 스크롤 진행률"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(progress * 100)}
      >
        <span
          className="brand-hairline absolute inset-y-0 left-0 block will-change-[width]"
          style={{ width: `${progress * 100}%` }}
          aria-hidden="true"
        />
      </div>
    </header>
  );
}
