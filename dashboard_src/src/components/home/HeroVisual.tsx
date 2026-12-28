import { useEffect, useRef, useState } from "react";
import { publicUrl } from "@/lib/data-source";

/* ---------------------------------------------------------------------------
 * 히어로 배경 비주얼.
 * - 기본: 12초 루프 배경 영상 (H.264 mp4)
 * - 첫 프레임 포스터를 함께 깔아 디코딩 전에도 같은 그림이 보이게 한다
 * - 감속 모션 선호 / 재생 실패 / 파일 미제공(단일 파일 번들) → 정적 SVG 성좌
 * - 히어로가 화면 밖으로 나가면 재생을 멈춰 CPU·배터리를 아낀다
 * ------------------------------------------------------------------------- */

const HERO_MP4 = "pyxis-space-hero-loop.mp4";
/** 영상 첫 프레임 — 로딩 중 화면을 채워 그림이 두 번 바뀌지 않게 한다 */
const HERO_POSTER = "pyxis-space-hero-loop.jpg";

export function HeroVisual() {
  // 감속 모션을 선호하는 사용자에게는 처음부터 영상을 붙이지 않는다
  const [useVideo, setUseVideo] = useState(
    () =>
      typeof window === "undefined" ||
      !window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  const boxRef = useRef<HTMLDivElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);

  /* 화면 밖으로 나가면 정지 — 스크롤해 내려간 동안 디코딩을 계속할 이유가 없다 */
  useEffect(() => {
    const node = boxRef.current;
    if (!node || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        const video = videoRef.current;
        if (!video) return;
        if (entry.isIntersecting) void video.play().catch(() => undefined);
        else video.pause();
      },
      { rootMargin: "120px 0px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [useVideo]);

  return (
    <div ref={boxRef} className="pointer-events-none absolute inset-0" aria-hidden="true">
      {useVideo && (
        <video
          ref={videoRef}
          /* 페이드인 없음 — 포스터가 곧 첫 프레임이라 그림이 바뀌지 않는다.
             투명도를 걸면 포스터까지 같이 가려져 오히려 빈 화면이 생긴다. */
          className="absolute inset-0 h-full w-full object-cover"
          autoPlay
          loop
          muted
          playsInline
          preload="auto"
          poster={publicUrl(`hero/${HERO_POSTER}`)}
          /* 파일을 못 받으면(단일 파일 번들 등) 정적 성좌로 내려간다 */
          onError={() => setUseVideo(false)}
        >
          <source src={publicUrl(`hero/${HERO_MP4}`)} type="video/mp4" />
        </video>
      )}
      {/* 폴백은 '영상을 아예 쓰지 않을 때'만 그린다.
          로딩 중에 잠깐 띄우면 성좌 화면이 스쳤다가 영상으로 바뀌어 깜빡임처럼 보인다.
          영상이 준비될 때까지는 히어로 섹션의 배경 그라디언트만 남긴다.
          배경 별밭은 화면 전체를 덮고(slice), 성좌는 잘리지 않게 맞춘다(meet) */}
      {!useVideo && (
        <>
          <StaticStarField />
          <StaticPyxis />
        </>
      )}
    </div>
  );
}

/** 전면 배경 별밭 — 어떤 화면비에서도 여백 없이 덮는다 */
function StaticStarField() {
  return (
    <svg
      viewBox="0 0 900 560"
      className="absolute inset-0 h-full w-full"
      preserveAspectRatio="xMidYMid slice"
    >
      <defs>
        <radialGradient id="pyx-field-neb" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#3b82f6" stopOpacity="0.22" />
          <stop offset="60%" stopColor="#1d4ed8" stopOpacity="0.07" />
          <stop offset="100%" stopColor="#1e3a8a" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="pyx-milky" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#aebfe8" stopOpacity="0.15" />
          <stop offset="60%" stopColor="#8fa6d8" stopOpacity="0.06" />
          <stop offset="100%" stopColor="#7f96c8" stopOpacity="0" />
        </radialGradient>
        {/* 은하 중심 방향의 온색 광휘 — 3D 씬의 황금 코어와 같은 위치 논리 */}
        <radialGradient id="pyx-warm-core" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#ffd8aa" stopOpacity="0.14" />
          <stop offset="55%" stopColor="#ffbe82" stopOpacity="0.05" />
          <stop offset="100%" stopColor="#ffbe82" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="pyx-galaxy" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#ffeeda" stopOpacity="0.5" />
          <stop offset="45%" stopColor="#cfe0ff" stopOpacity="0.14" />
          <stop offset="100%" stopColor="#cfe0ff" stopOpacity="0" />
        </radialGradient>
      </defs>
      <ellipse
        cx="470"
        cy="270"
        rx="620"
        ry="150"
        transform="rotate(-19 470 270)"
        fill="url(#pyx-milky)"
      />
      <ellipse
        cx="640"
        cy="210"
        rx="230"
        ry="110"
        transform="rotate(-19 640 210)"
        fill="url(#pyx-warm-core)"
      />
      {/* 원거리 은하 힌트 — 심우주 스케일 신호 */}
      <ellipse cx="812" cy="92" rx="26" ry="15" transform="rotate(24 812 92)" fill="url(#pyx-galaxy)" />
      <ellipse cx="128" cy="470" rx="30" ry="8" transform="rotate(-12 128 470)" fill="url(#pyx-galaxy)" />
      <circle cx="250" cy="150" r="260" fill="url(#pyx-field-neb)" />
      <circle cx="690" cy="430" r="280" fill="url(#pyx-field-neb)" />
      {FIELD_STARS.map((s, i) => (
        <circle
          key={i}
          cx={s.x}
          cy={s.y}
          r={s.r}
          fill={s.warm ? "#ffe7c8" : "#cfe0ff"}
          fillOpacity={s.o}
        />
      ))}
    </svg>
  );
}

/* ---------------- 정적 폴백 — 정보의 바다 속 나침반자리 ----------------
 * 3D 장면과 같은 회전·정렬 좌표를 SVG로 재현한다. 성좌선은 그리기 애니메이션,
 * α별 나침반 링은 지연 페이드 인(pyx-fade)으로 "점등" 연출을 남긴다. */

const PYXIS_STARS = [
  { id: "alpha", x: 697, y: 399, r: 6.2 },
  { id: "beta", x: 795, y: 466, r: 5.4 },
  { id: "gamma", x: 456, y: 210, r: 5.3 },
  { id: "delta", x: 409, y: 243, r: 4.2 },
  { id: "epsilon", x: 346, y: 436, r: 3.4 },
  { id: "zeta", x: 613, y: 218, r: 4.2 },
  { id: "eta", x: 484, y: 85, r: 3.8 },
  { id: "theta", x: 135, y: 341, r: 4.4 },
  { id: "kappa", x: 256, y: 248, r: 4.5 },
  { id: "lambda", x: 206, y: 475, r: 4.4 },
] as const;

/** 모든 별을 차례로 잇는 순회 경로 — 3D 장면과 동일한 순서 */
const CHAIN = [
  "beta", "alpha", "zeta", "gamma", "eta", "delta", "kappa", "theta", "lambda", "epsilon",
] as const;
const CHAIN_LINES = CHAIN.slice(0, -1).map((from, i) => ({ from, to: CHAIN[i + 1] }));

/** 배경 별밭 — 모듈 로드 시 한 번 계산되는 결정적 좌표 (정보의 바다) */
const FIELD_STARS = (() => {
  let seed = 20260729;
  const rand = () => {
    seed = (seed * 1664525 + 1013904223) % 4294967296;
    return seed / 4294967296;
  };
  // 실제 밤하늘처럼 대부분 아주 작고 희미하게, 소수만 또렷하게 (거듭제곱 분포)
  return Array.from({ length: 520 }, () => {
    const magnitude = Math.pow(rand(), 3);
    return {
      x: rand() * 900,
      y: rand() * 560,
      r: +(0.32 + magnitude * 1.5).toFixed(2),
      o: +(0.2 + magnitude * 0.78).toFixed(2),
      warm: rand() < 0.14,
    };
  });
})();

/** 십자 광조가 있는 밝은 별 — 우주 사진의 포인트 (성좌를 가리지 않는 위치) */
const BRIGHT_FIELD = [
  { x: 78, y: 96, s: 9, warm: false },
  { x: 828, y: 128, s: 7, warm: true },
  { x: 566, y: 512, s: 8, warm: false },
  { x: 92, y: 508, s: 6.5, warm: false },
  { x: 388, y: 358, s: 6, warm: true },
  { x: 742, y: 320, s: 6.5, warm: false },
  { x: 300, y: 158, s: 6, warm: false },
  { x: 630, y: 30, s: 7, warm: false },
] as const;

function StaticPyxis() {
  const star = (id: string) => PYXIS_STARS.find((s) => s.id === id)!;
  const alpha = star("alpha");

  return (
    <svg
      viewBox="0 0 900 560"
      /* hero-float(무한 상하 이동)는 뺀다 — 회절 스파이크·별 코어 같은 작은 밝은 점이
         계속 움직이면 서브픽셀 리샘플링으로 반짝여 보인다. 폴백은 완전 정지. */
      className="absolute inset-y-0 right-0 h-full w-full max-w-[980px] max-lg:left-1/2 max-lg:w-[820px] max-lg:max-w-none max-lg:-translate-x-1/2 max-lg:opacity-55 lg:left-auto"
      preserveAspectRatio="xMidYMid meet"
    >
      <defs>
        {/* 파비콘과 같은 영롱한 블루 발광 */}
        <radialGradient id="pyx-halo" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#cfe4ff" stopOpacity="0.92" />
          <stop offset="30%" stopColor="#5b9bff" stopOpacity="0.42" />
          <stop offset="100%" stopColor="#2f66cc" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="pyx-core" cx="38%" cy="32%" r="70%">
          <stop offset="0%" stopColor="#ffffff" />
          <stop offset="42%" stopColor="#6ba7ff" />
          <stop offset="100%" stopColor="#1c4899" />
        </radialGradient>
        <radialGradient id="pyx-core-glow" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#bcd9ff" stopOpacity="0.82" />
          <stop offset="24%" stopColor="#5b9bff" stopOpacity="0.38" />
          <stop offset="62%" stopColor="#3b82f6" stopOpacity="0.12" />
          <stop offset="100%" stopColor="#1c4899" stopOpacity="0" />
        </radialGradient>
      </defs>

      {/* 배경 별밭·은하수는 StaticStarField가 화면 전체에 그린다.
          이 레이어는 성좌와 강조 별만 담당한다. */}

      {/* 산개된 밝은 별 — 십자 광조 */}
      {BRIGHT_FIELD.map((s, i) => (
        <g key={i} transform={`translate(${s.x} ${s.y})`}>
          <circle r={s.s * 1.7} fill="url(#pyx-halo)" opacity="0.4" />
          <g fill={s.warm ? "#ffe7c8" : "#e8f2ff"}>
            {Array.from({ length: 4 }, (_, k) => (
              <polygon
                key={k}
                points={`-0.9,0 0,${-s.s * 2.6} 0.9,0`}
                transform={`rotate(${k * 90})`}
                fillOpacity="0.45"
              />
            ))}
          </g>
          <circle r={s.s * 0.34} fill={s.warm ? "#fff3e2" : "#f2f7ff"} />
        </g>
      ))}

      {/* 성좌선 — 별들을 차례차례 잇는 순차 그리기 애니메이션 */}
      {CHAIN_LINES.map((line, i) => {
        const a = star(line.from);
        const b = star(line.to);
        const length = Math.hypot(b.x - a.x, b.y - a.y);
        return (
          <line
            key={`${line.from}-${line.to}`}
            className="pyx-draw"
            style={
              {
                "--len": length,
                animationDelay: `${1.1 + i * 0.22}s`,
              } as React.CSSProperties
            }
            x1={a.x}
            y1={a.y}
            x2={b.x}
            y2={b.y}
            stroke="#5b9bff"
            strokeOpacity={0.5}
            strokeWidth={1.2}
          />
        );
      })}

      {/* 성좌 항성 — 십자 스파클로 '별'답게 */}
      {PYXIS_STARS.filter((s) => s.id !== "alpha").map((s) => (
        <g key={s.id} className="pyx-star">
          <circle cx={s.x} cy={s.y} r={s.r * 3.4} fill="url(#pyx-halo)" opacity="0.6" />
          <g transform={`translate(${s.x} ${s.y})`} fill="#6aa4ff">
            {Array.from({ length: 4 }, (_, i) => (
              <polygon
                key={i}
                points={`${-1.1},0 0,${-s.r * 3.6} ${1.1},0`}
                transform={`rotate(${i * 90})`}
                fillOpacity="0.55"
              />
            ))}
          </g>
          <circle cx={s.x} cy={s.y} r={s.r * 0.62} fill="#dcecff" />
        </g>
      ))}

      {/* α Pyxidis — 파비콘처럼 영롱한 파란빛으로 점등되는 별 */}
      <g transform={`translate(${alpha.x} ${alpha.y})`}>
        <circle r="130" fill="url(#pyx-core-glow)" className="pyx-fade" />

        {/* 회절 광조 (4방위 길게 + 4방위 짧게) */}
        <g fill="#6aa4ff" className="pyx-fade">
          {Array.from({ length: 8 }, (_, i) => {
            const long = i % 2 === 0;
            const length = long ? 92 : 36;
            const width = long ? 3.2 : 2;
            return (
              <polygon
                key={i}
                points={`${-width / 2},0 0,${-length} ${width / 2},0`}
                transform={`rotate(${i * 45})`}
                fillOpacity={long ? 0.5 : 0.26}
              />
            );
          })}
        </g>

        {/* 발광 코어 */}
        <circle r={alpha.r * 2.7} fill="#4d8dff" fillOpacity="0.2" />
        <circle r={alpha.r * 1.45} fill="url(#pyx-core)" />
        <circle cx={-alpha.r * 0.4} cy={-alpha.r * 0.48} r={alpha.r * 0.4} fill="#ffffff" fillOpacity="0.75" />
      </g>
    </svg>
  );
}
