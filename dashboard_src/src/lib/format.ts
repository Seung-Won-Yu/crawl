/** 숫자·금액·날짜를 화면에 쓰는 글자로 바꾼다. */

export const UNKNOWN = "미확인";

const numberFormat = new Intl.NumberFormat("ko-KR");
export const formatNumber = (value: number) => numberFormat.format(value || 0);

export const compact = (value?: string | null, fallback = "-") => {
  const text = String(value ?? "").trim();
  return text || fallback;
};

export const formatShare = (count: number, total: number) =>
  total > 0 ? `${((count / total) * 100).toFixed(1)}%` : "0%";

export const toFiniteNumber = (value?: string | number | null): number | null => {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  const text = String(value ?? "").trim();
  if (!text) return null;
  const number = Number(text);
  return Number.isFinite(number) ? number : null;
};

const MONEY_UNITS: [number, string][] = [
  [1_0000_0000_0000, "조"],
  [1_0000_0000, "억"],
];

/** 원 단위 금액을 조/억/만 단위로 줄인다 (예: 128_400_000_000 → "1,284억원") */
export const formatKoreanMoney = (value?: number | null, withUnit = true): string => {
  if (value == null || !Number.isFinite(value)) return UNKNOWN;
  const sign = value < 0 ? "-" : "";
  const abs = Math.abs(value);
  const suffix = withUnit ? "원" : "";
  for (const [size, name] of MONEY_UNITS) {
    if (abs < size) continue;
    const amount = abs / size;
    const text = amount >= 100 ? numberFormat.format(Math.round(amount)) : amount.toFixed(1);
    return `${sign}${text}${name}${suffix}`;
  }
  if (abs >= 1_0000) return `${sign}${numberFormat.format(Math.round(abs / 1_0000))}만${suffix}`;
  return `${sign}${numberFormat.format(Math.round(abs))}${suffix}`;
};

/** 전년 대비 증감률(%). 기준값이 0이거나 없으면 null */
export const yoyChange = (current?: number | null, previous?: number | null): number | null => {
  if (current == null || previous == null || previous === 0) return null;
  return ((current - previous) / Math.abs(previous)) * 100;
};

/** 날짜를 YYYY.MM.DD로. ISO 시각, YYYY-MM-DD, YYYYMMDD를 모두 받는다 */
export const formatDate = (value?: string | null): string => {
  const text = String(value ?? "").trim();
  const parts = text.match(/^(\d{4})-?(\d{2})-?(\d{2})(?!\d)/);
  return parts ? `${parts[1]}.${parts[2]}.${parts[3]}` : text;
};

export const formatDateTime = (value?: string | null): string => {
  const time = String(value ?? "").match(/T(\d{2}:\d{2})/);
  return time ? `${formatDate(value)} ${time[1]}` : formatDate(value);
};

/** 걸린 시간(초)을 "2시간 5분"처럼 */
export const formatDuration = (seconds: number): string => {
  if (!Number.isFinite(seconds) || seconds < 0) return "-";
  if (seconds < 60) return `${Math.floor(seconds)}초`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}분 ${Math.floor(seconds % 60)}초`;
  const hours = Math.floor(minutes / 60);
  return hours < 48 ? `${hours}시간 ${minutes % 60}분` : `${Math.floor(hours / 24)}일 ${hours % 24}시간`;
};

export const isLinkUrl = (value?: string) => /^(https?:|mailto:|tel:)/i.test(String(value ?? ""));
