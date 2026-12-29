import type { ReactNode } from "react";

/** 카드 머리글 왼쪽의 색 있는 네모 아이콘 */
export function IconChip({ color, children }: { color: string; children: ReactNode }) {
  return (
    <span
      className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg"
      style={{ backgroundColor: `color-mix(in srgb, ${color} 14%, transparent)`, color }}
      aria-hidden="true"
    >
      {children}
    </span>
  );
}
