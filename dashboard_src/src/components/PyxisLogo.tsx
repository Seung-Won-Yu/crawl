/** Pyxis 로고 — 네이비 원 안의 8방향 별 (첨부 레퍼런스 재현 SVG) */
export function PyxisLogo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" className={className} aria-hidden="true">
      <defs>
        <radialGradient id="pyxis-bg" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#2f66cc" />
          <stop offset="55%" stopColor="#1c4899" />
          <stop offset="100%" stopColor="#113064" />
        </radialGradient>
        <radialGradient id="pyxis-core" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#ffffff" />
          <stop offset="40%" stopColor="#d9ecff" stopOpacity="0.9" />
          <stop offset="100%" stopColor="#7db8ff" stopOpacity="0" />
        </radialGradient>
      </defs>
      <circle cx="32" cy="32" r="30" fill="url(#pyxis-bg)" />
      {/* 흩뿌린 별점 — 중심부 위주, 은은하게 (외곽은 비움) */}
      <g fill="#ffffff" opacity="0.5">
        <circle cx="19" cy="16" r="0.8" />
        <circle cx="43" cy="14" r="0.7" />
        <circle cx="47" cy="23" r="0.8" />
        <circle cx="46" cy="40" r="0.9" />
        <circle cx="18" cy="40" r="0.8" />
        <circle cx="25" cy="47" r="0.7" />
        <circle cx="39" cy="48" r="0.7" />
        <circle cx="21.5" cy="22.5" r="0.6" />
      </g>
      {/* 8방향 광선 — 상하/좌우 장축, 대각 단축 */}
      <g fill="#86bdff">
        <path d="M32 7.5 L34.4 32 L32 56.5 L29.6 32 Z" />
        <path d="M7.5 32 L32 29.6 L56.5 32 L32 34.4 Z" />
        <path d="M32 13.5 L33.9 32 L32 50.5 L30.1 32 Z" transform="rotate(45 32 32)" opacity="0.95" />
        <path d="M32 13.5 L33.9 32 L32 50.5 L30.1 32 Z" transform="rotate(-45 32 32)" opacity="0.95" />
      </g>
      {/* 중심 발광 */}
      <circle cx="32" cy="32" r="10" fill="url(#pyxis-core)" />
    </svg>
  );
}
