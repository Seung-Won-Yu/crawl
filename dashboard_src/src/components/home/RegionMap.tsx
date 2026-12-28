import { useMemo, useState } from "react";
import { regionIndustryAgg, stats } from "@/lib/companies";
import { formatNumber, UNKNOWN } from "@/lib/format";

/* ---------------------------------------------------------------------------
 * 지역 분포 미니 지도 — 시도 경계가 있는 단순화 대한민국 지도.
 *
 * 외부 GeoJSON 없이 해안선·도 경계의 대표 꼭짓점을 직접 담아 그린다.
 * 인접한 도는 접점(T_*)과 경계 체인(B_*)의 "같은 배열"을 공유해 조립하므로
 * 폴리곤 사이에 틈이나 겹침이 생기지 않는다.
 * 통계지도 관례대로 9개 도는 면(폴리곤)으로, 8개 광역·특별시는 점(마커)으로
 * 표시하고, 시도마다 고유 색을 배정해 다크 모드에서도 영역이 뚜렷하다.
 * 원 크기 대신 색·라벨·우측 패널로 수치를 전달한다 (거대 버블 없음).
 * ------------------------------------------------------------------------- */

type LonLat = [number, number];

/* 정사각 투영 — 위도 36° 부근의 경선 수축(cos 36° ≈ 0.81)을 반영 */
const LON0 = 126.0;
const LAT0 = 38.8;
const KX = 16.99;
const KY = 21;
const px = (lon: number) => (lon - LON0) * KX;
const py = (lat: number) => (LAT0 - lat) * KY;
const rev = (points: LonLat[]): LonLat[] => [...points].reverse();
const toPath = (ring: LonLat[]) =>
  ring
    .map(([lon, lat], i) => `${i ? "L" : "M"}${px(lon).toFixed(2)},${py(lat).toFixed(2)}`)
    .join(" ") + " Z";

/* ── 시도 접점 — 3개 도가 만나는 자리. 인접 폴리곤이 반드시 공유한다 ── */
const T_GG_GW_CB: LonLat = [127.7, 37.1]; // 경기·강원·충북 (여주-원주-충주)
const T_GW_CB_GB: LonLat = [128.65, 37.0]; // 강원·충북·경북 (영월-단양-영주)
const T_GG_CN_CB: LonLat = [127.3, 36.98]; // 경기·충남·충북 (안성-천안-진천)
const T_CN_CB_JB: LonLat = [127.5, 36.05]; // 충남·충북·전북 (금산 부근)
const T_CB_JB_GB: LonLat = [127.9, 36.02]; // 충북·전북·경북 (무주-영동-김천)
const T_JB_JN_GN: LonLat = [127.55, 35.32]; // 전북·전남·경남 (지리산)
const T_JB_GB_GN: LonLat = [127.95, 35.7]; // 전북·경북·경남 (덕유산 북쪽)

/* ── 도 경계 체인 (표기 방향: 첫 접점 → 끝 접점) ── */
const B_GG_GW: LonLat[] = [[127.45, 37.95], [127.55, 37.6], [127.5, 37.3]]; // 휴전선 → T_GG_GW_CB
const B_GW_CB: LonLat[] = [[128.0, 37.0], [128.35, 37.05]]; // T_GG_GW_CB → T_GW_CB_GB
const B_GW_GB: LonLat[] = [[128.9, 37.0], [129.05, 37.0]]; // T_GW_CB_GB → 동해안(울진)
const B_GG_CB: LonLat[] = [[127.5, 37.02]]; // T_GG_GW_CB → T_GG_CN_CB
const B_GG_CN: LonLat[] = [[127.05, 36.98]]; // T_GG_CN_CB → 아산만
const B_CN_CB: LonLat[] = [[127.3, 36.65], [127.5, 36.35]]; // T_GG_CN_CB → T_CN_CB_JB
const B_CN_JB: LonLat[] = [[127.3, 36.0], [127.0, 36.05]]; // T_CN_CB_JB → 금강 하구
const B_CB_JB: LonLat[] = [[127.7, 35.98]]; // T_CN_CB_JB → T_CB_JB_GB
const B_CB_GB: LonLat[] = [[128.15, 36.3], [128.3, 36.6], [128.5, 36.85]]; // T_CB_JB_GB → T_GW_CB_GB
const B_JB_JN: LonLat[] = [[127.45, 35.3], [127.1, 35.35], [126.7, 35.4]]; // T_JB_JN_GN → 서해안(고창)
const B_JB_GN: LonLat[] = [[127.75, 35.5]]; // T_JB_GB_GN → T_JB_JN_GN
const B_JN_GN: LonLat[] = [[127.7, 35.15]]; // T_JB_JN_GN → 섬진강 하구
const B_GB_GN: LonLat[] = [[128.3, 35.68], [128.7, 35.6], [129.05, 35.55]]; // T_JB_GB_GN → 동해안(울산 북)

/* ── 시도 폴리곤 — 해안선 + 공유 경계 체인으로 조립 ── */
const RING_GYEONGGI: LonLat[] = [
  [126.68, 37.83], [127.0, 38.02], [127.35, 38.3], // 휴전선 서측
  ...B_GG_GW, T_GG_GW_CB, ...B_GG_CB, T_GG_CN_CB, ...B_GG_CN,
  [126.78, 37.08], // 아산만
  [126.58, 37.22], [126.68, 37.42], [126.52, 37.58], [126.42, 37.68], [126.58, 37.78], // 서해안 북부
];

const RING_GANGWON: LonLat[] = [
  [127.35, 38.3], [127.75, 38.32], [128.05, 38.28], [128.36, 38.62], // 휴전선 동측 → 고성
  [128.55, 38.25], [128.75, 37.95], [128.9, 37.6], [129.02, 37.35], [129.3, 37.05], // 동해안
  ...rev(B_GW_GB), T_GW_CB_GB, ...rev(B_GW_CB), T_GG_GW_CB, ...rev(B_GG_GW),
];

const RING_CHUNGBUK: LonLat[] = [
  T_GG_CN_CB, ...rev(B_GG_CB), T_GG_GW_CB, ...B_GW_CB, T_GW_CB_GB,
  ...rev(B_CB_GB), T_CB_JB_GB, ...rev(B_CB_JB), T_CN_CB_JB, ...rev(B_CN_CB),
];

const RING_CHUNGNAM: LonLat[] = [
  [126.62, 36.08], // 금강 하구
  [126.52, 36.25], [126.48, 36.45], [126.32, 36.58], [126.28, 36.78], [126.12, 36.88], // 태안 방면
  [126.32, 36.98], [126.52, 37.02], [126.78, 37.08], // 아산만
  ...rev(B_GG_CN), T_GG_CN_CB, ...B_CN_CB, T_CN_CB_JB, ...B_CN_JB,
];

const RING_JEONBUK: LonLat[] = [
  [126.35, 35.42], // 고창-영광 경계 해안
  [126.32, 35.52], [126.45, 35.72], [126.62, 35.88], [126.42, 35.98], [126.62, 36.08], // 서해안
  ...rev(B_CN_JB), T_CN_CB_JB, ...B_CB_JB, T_CB_JB_GB,
  T_JB_GB_GN, ...B_JB_GN, T_JB_JN_GN, ...B_JB_JN,
];

const RING_JEONNAM: LonLat[] = [
  [126.35, 35.42],
  ...rev(B_JB_JN), T_JB_JN_GN, ...B_JN_GN,
  [127.85, 34.98], // 섬진강 하구
  [127.75, 34.82], [127.62, 34.9], [127.45, 34.78], [127.32, 34.58], [127.15, 34.7], // 남해안 (여수·고흥)
  [127.0, 34.5], [126.88, 34.32], // 해남 땅끝
  [126.72, 34.45], [126.58, 34.62], [126.45, 34.8], [126.38, 34.95], [126.28, 35.12], [126.42, 35.32], // 서남해안
];

const RING_GYEONGBUK: LonLat[] = [
  [129.3, 37.05], // 울진 (강원 경계 해안)
  [129.42, 36.72], [129.44, 36.35], [129.38, 36.1], [129.57, 35.99], [129.42, 35.88], [129.35, 35.62], // 동해안·호미곶
  ...rev(B_GB_GN), T_JB_GB_GN, T_CB_JB_GB, ...B_CB_GB, T_GW_CB_GB, ...B_GW_GB,
];

const RING_GYEONGNAM: LonLat[] = [
  [127.85, 34.98], // 섬진강 하구
  [128.02, 34.92], [128.2, 34.95], [128.45, 34.9], [128.62, 34.82], [128.72, 34.98], [128.92, 35.02], // 남해안
  [129.1, 35.12], [129.2, 35.28], [129.3, 35.45], [129.35, 35.62], // 부산 → 울산 방면 해안
  ...rev(B_GB_GN), T_JB_GB_GN, ...rev(B_JB_GN), T_JB_JN_GN, ...rev(B_JN_GN),
];

type Province = {
  key: string;
  label: string;
  color: string;
  labelAt: LonLat;
  d?: string;
  ellipse?: { cx: number; cy: number; rx: number; ry: number };
};

/* 시도 고유색 — 브랜드 블루 축을 중심으로 한 조화 팔레트.
   데이터가 가장 많은 전남·광주가 브랜드 블루 계열을 가져간다. */
const PROVINCES: Province[] = [
  { key: "경기도", label: "경기", color: "#5b9bff", labelAt: [127.28, 37.44], d: toPath(RING_GYEONGGI) },
  { key: "강원특별자치도", label: "강원", color: "#2dd4bf", labelAt: [128.32, 37.7], d: toPath(RING_GANGWON) },
  { key: "충청북도", label: "충북", color: "#a78bfa", labelAt: [127.92, 36.72], d: toPath(RING_CHUNGBUK) },
  { key: "충청남도", label: "충남", color: "#f0a35e", labelAt: [126.7, 36.6], d: toPath(RING_CHUNGNAM) },
  { key: "전북특별자치도", label: "전북", color: "#f47fa1", labelAt: [127.02, 35.72], d: toPath(RING_JEONBUK) },
  { key: "전라남도", label: "전남", color: "#4d8dff", labelAt: [127.05, 34.86], d: toPath(RING_JEONNAM) },
  { key: "경상북도", label: "경북", color: "#7dd3fc", labelAt: [128.62, 36.45], d: toPath(RING_GYEONGBUK) },
  { key: "경상남도", label: "경남", color: "#8bd17c", labelAt: [128.35, 35.4], d: toPath(RING_GYEONGNAM) },
  {
    key: "제주특별자치도", label: "제주", color: "#c4b5fd", labelAt: [126.53, 33.45],
    ellipse: { cx: px(126.53), cy: py(33.4), rx: 0.42 * KX, ry: 0.2 * KY },
  },
];

type City = {
  key: string;
  label: string;
  color: string;
  lon: number;
  lat: number;
  side?: "left" | "right";
  always?: boolean; // 라벨 상시 표시 (수집 최다 지역)
};

const CITIES: City[] = [
  { key: "서울특별시", label: "서울", color: "#3b82f6", lon: 126.98, lat: 37.55 },
  { key: "인천광역시", label: "인천", color: "#38bdf8", lon: 126.66, lat: 37.45, side: "left" },
  { key: "세종특별자치시", label: "세종", color: "#22c9b1", lon: 127.27, lat: 36.56, side: "left" },
  { key: "대전광역시", label: "대전", color: "#b391f5", lon: 127.42, lat: 36.31 },
  { key: "광주광역시", label: "광주", color: "#2563eb", lon: 126.85, lat: 35.16, always: true },
  { key: "대구광역시", label: "대구", color: "#93c5fd", lon: 128.6, lat: 35.85 },
  { key: "울산광역시", label: "울산", color: "#5eead4", lon: 129.26, lat: 35.54 },
  { key: "부산광역시", label: "부산", color: "#60a5fa", lon: 129.05, lat: 35.16 },
];

/* 지도 엔티티가 아닌 집계 키 — 데이터 표기 그대로 노출하면 어색한 것들 */
const SPECIAL_LABEL: Record<string, string> = {
  전남광주통합특별시: "광주·전남 통합",
  미확인: "지역 미확인",
};

const ENTITY_LABEL = new Map<string, string>();
const ENTITY_COLOR = new Map<string, string>();
for (const entity of [...PROVINCES, ...CITIES]) {
  ENTITY_LABEL.set(entity.key, entity.label);
  ENTITY_COLOR.set(entity.key, entity.color);
}

/* 호버 업종 카드 앵커 — 각 지역 라벨 지점의 viewBox 좌표 */
const ANCHORS = new Map<string, { x: number; y: number }>();
for (const prov of PROVINCES) ANCHORS.set(prov.key, { x: px(prov.labelAt[0]), y: py(prov.labelAt[1]) });
for (const city of CITIES) ANCHORS.set(city.key, { x: px(city.lon), y: py(city.lat) });
/* viewBox "-4 -2 70 126" 기준 — 앵커를 컨테이너 % 좌표로 변환 */
const anchorLeftPct = (x: number) => ((x + 4) / 70) * 100;
const anchorTopPct = (y: number) => ((y + 2) / 126) * 100;

type RegionMapProps = {
  onSelect: (region: string) => void;
};

export function RegionMap({ onSelect }: RegionMapProps) {
  const [active, setActive] = useState<string | null>(null);
  /* 지도 도형 위에 커서가 실제로 있을 때만 값이 있다 — 떠 있는 업종 카드 전용.
     (active는 우측 목록 호버로도 바뀌므로 카드 트리거로 쓰면 목록 호버에도 카드가 뜬다) */
  const [mapHover, setMapHover] = useState<string | null>(null);

  const counts = useMemo(() => new Map(stats.region.map((row) => [row.key, row.count])), []);
  const maxLog = useMemo(
    () => Math.log1p(Math.max(1, ...stats.region.map((row) => row.count))),
    [],
  );
  const countOf = (key: string) => counts.get(key) ?? 0;
  const labelOf = (key: string) => ENTITY_LABEL.get(key) ?? SPECIAL_LABEL[key] ?? key;

  /* 지도에 없는 집계 키(광주·전남 통합, 미확인 등)는 칩으로 노출 */
  const unmatched = useMemo(
    () => stats.region.filter((row) => row.count > 0 && !ENTITY_LABEL.has(row.key)),
    [],
  );
  const presentCount = useMemo(
    () => [...ENTITY_LABEL.keys()].filter((key) => (counts.get(key) ?? 0) > 0).length,
    [counts],
  );
  const missing = ENTITY_LABEL.size - presentCount;
  const topRows = useMemo(
    () => [...stats.region].sort((a, b) => b.count - a.count).slice(0, 4),
    [],
  );

  const interactive = (key: string, name: string) => ({
    onMouseEnter: () => setActive(key),
    onFocus: () => setActive(key),
    onClick: () => onSelect(key),
    tabIndex: 0,
    role: "button" as const,
    "aria-label": `${name} ${formatNumber(countOf(key))}개 기업 조회`,
    onKeyDown: (event: React.KeyboardEvent) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        onSelect(key);
      }
    },
  });

  /* 지도 도형 전용 — 도형에서 커서가 벗어나면 즉시 호버(업종 카드)를 해제한다.
     인접 지역으로 넘어가면 leave 직후 enter가 이어져 끊김 없이 전환된다.
     (우측 목록은 행 사이 여백에서 깜빡이므로 기존의 컨테이너 단위 해제를 유지) */
  const mapInteractive = (key: string, name: string) => ({
    ...interactive(key, name),
    onMouseEnter: () => {
      setActive(key);
      setMapHover(key);
    },
    onFocus: () => {
      setActive(key);
      setMapHover(key);
    },
    onMouseLeave: () => {
      setActive((current) => (current === key ? null : current));
      setMapHover((current) => (current === key ? null : current));
    },
  });

  return (
    /* 호버 해제는 이 영역을 완전히 벗어날 때만 한다. 항목마다 해제하면
       행 사이 여백을 지나는 순간 기본 문구가 깜빡이며 나타난다. */
    <div
      className="grid gap-8 lg:grid-cols-[minmax(0,1.1fr)_380px] lg:gap-12"
      onMouseLeave={() => {
        setActive(null);
        setMapHover(null);
      }}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
          setActive(null);
          setMapHover(null);
        }
      }}
    >
      {/* ── 지도 (바다 느낌의 프레임 안에) ── */}
      <div
        className="order-2 rounded-2xl border px-3 py-4 sm:px-5 lg:order-none"
        style={{ backgroundColor: "color-mix(in srgb, var(--viz-blue) 6%, hsl(var(--background)))" }}
      >
        {/* 지도와 호버 카드가 같은 좌표계를 쓰도록 SVG 크기에 딱 맞는 래퍼 */}
        <div className="relative mx-auto w-full max-w-[430px] lg:h-[680px] lg:w-fit lg:max-w-none">
        <svg
          viewBox="-4 -2 70 126"
          className="block h-auto w-full lg:h-full lg:w-auto"
          aria-label="시도별 수집 기업 분포 지도"
        >
          {/* 정적 그림자 — SVG filter는 호버로 재렌더될 때 래스터가 미세하게
              어긋나 지도 전체가 떨려 보이므로, 같은 도형을 오프셋해 깔아
              그림자를 흉내낸다 (호버와 무관하게 항상 동일) */}
          <g className="pointer-events-none" transform="translate(0.4 0.9)" opacity="0.2" aria-hidden="true">
            {PROVINCES.map((prov) =>
              prov.d ? (
                <path key={`shadow-${prov.key}`} d={prov.d} fill="#0b1526" />
              ) : (
                <ellipse
                  key={`shadow-${prov.key}`}
                  cx={prov.ellipse!.cx}
                  cy={prov.ellipse!.cy}
                  rx={prov.ellipse!.rx}
                  ry={prov.ellipse!.ry}
                  fill="#0b1526"
                />
              ),
            )}
          </g>

          {/* 도 폴리곤 — 시도별 고유색 면 + 경계선 */}
          <g>
            {PROVINCES.map((prov) => {
              const count = countOf(prov.key);
              const isActive = active === prov.key;
              const fill =
                count > 0
                  ? `color-mix(in srgb, ${prov.color} ${isActive ? 46 : 30}%, hsl(var(--card)))`
                  : "color-mix(in srgb, hsl(var(--muted-foreground)) 14%, hsl(var(--card)))";
              const stroke =
                count > 0
                  ? `color-mix(in srgb, ${prov.color} ${isActive ? 95 : 65}%, hsl(var(--border)))`
                  : "hsl(var(--border))";
              const shapeProps = {
                fill,
                stroke,
                strokeWidth: isActive ? 0.7 : 0.35,
                strokeLinejoin: "round" as const,
              };
              return (
                <g
                  key={prov.key}
                  data-kind="province"
                  data-key={prov.key}
                  className={count > 0 ? "cursor-pointer" : undefined}
                  {...(count > 0 ? mapInteractive(prov.key, prov.label) : {})}
                >
                  {prov.d ? (
                    <path d={prov.d} {...shapeProps} />
                  ) : (
                    <ellipse
                      cx={prov.ellipse!.cx}
                      cy={prov.ellipse!.cy}
                      rx={prov.ellipse!.rx}
                      ry={prov.ellipse!.ry}
                      {...shapeProps}
                    />
                  )}
                </g>
              );
            })}
          </g>

          {/* 도 이름 + 기업 수 라벨 */}
          {PROVINCES.map((prov) => {
            const count = countOf(prov.key);
            const lx = px(prov.labelAt[0]);
            const ly = py(prov.labelAt[1]);
            return (
              <g key={`label-${prov.key}`} className="pointer-events-none select-none">
                <text
                  x={lx}
                  y={ly}
                  textAnchor="middle"
                  fontSize="2.9"
                  fontWeight={600}
                  fill="hsl(var(--foreground))"
                  opacity={count > 0 ? 0.88 : 0.45}
                  stroke="hsl(var(--card))"
                  strokeWidth="0.7"
                  paintOrder="stroke"
                >
                  {prov.label}
                </text>
                {count > 0 && (
                  <text
                    x={lx}
                    y={ly + 3.2}
                    textAnchor="middle"
                    fontSize="2.3"
                    fill="hsl(var(--foreground))"
                    opacity={0.62}
                    stroke="hsl(var(--card))"
                    strokeWidth="0.55"
                    paintOrder="stroke"
                    className="tabular-nums"
                  >
                    {formatNumber(count)}
                  </text>
                )}
              </g>
            );
          })}

          {/* 광역·특별시 마커 — 크기는 로그 스케일이라 과장이 없다 */}
          {CITIES.map((city) => {
            const count = countOf(city.key);
            const isActive = active === city.key;
            const radius = 1.55 + (Math.log1p(count) / maxLog) * 1.45;
            const cx = px(city.lon);
            const cy = py(city.lat);
            const showLabel = city.always || isActive;
            const labelX = city.side === "left" ? cx - radius - 1.4 : cx + radius + 1.4;
            return (
              <g
                key={city.key}
                data-kind="city"
                data-key={city.key}
                className="cursor-pointer"
                {...mapInteractive(city.key, city.label)}
              >
                <circle cx={cx} cy={cy} r={Math.max(radius + 1.1, 3)} fill="transparent" />
                {isActive && (
                  <circle
                    cx={cx}
                    cy={cy}
                    r={radius + 1.5}
                    fill="none"
                    stroke={city.color}
                    strokeWidth="0.4"
                    opacity="0.9"
                  />
                )}
                <circle cx={cx} cy={cy} r={radius} fill={city.color} stroke="hsl(var(--card))" strokeWidth="0.5" />
                {showLabel && (
                  <text
                    x={labelX}
                    y={cy + 1}
                    textAnchor={city.side === "left" ? "end" : "start"}
                    fontSize="2.8"
                    fontWeight={700}
                    fill="hsl(var(--foreground))"
                    stroke="hsl(var(--card))"
                    strokeWidth="0.7"
                    paintOrder="stroke"
                    className="pointer-events-none select-none tabular-nums"
                  >
                    {city.label} {formatNumber(count)}
                  </text>
                )}
              </g>
            );
          })}
        </svg>

        {/* 지도 도형을 직접 호버했을 때만 옆에 뜨는 주요 업종 카드 — 포인터를 막지 않는다 */}
        {(() => {
          if (!mapHover) return null;
          const anchor = ANCHORS.get(mapHover);
          const total = countOf(mapHover);
          if (!anchor || total <= 0) return null;
          const color = ENTITY_COLOR.get(mapHover) ?? "var(--viz-blue)";
          const industries = regionIndustryAgg(mapHover)
            .filter((row) => row.key && row.key !== UNKNOWN)
            .slice(0, 3);
          const flip = anchor.x + 4 > 36;
          return (
            <div
              className="pointer-events-none absolute z-[3] hidden w-[218px] rounded-xl border px-3.5 py-3 shadow-[0_18px_44px_-18px_rgba(2,8,22,0.7)] backdrop-blur-[3px] lg:block"
              style={{
                left: `${anchorLeftPct(anchor.x)}%`,
                top: `clamp(14%, ${anchorTopPct(anchor.y)}%, 84%)`,
                transform: flip ? "translate(calc(-100% - 16px), -50%)" : "translate(16px, -50%)",
                borderColor: `color-mix(in srgb, ${color} 55%, transparent)`,
                backgroundColor: "color-mix(in srgb, hsl(var(--card)) 94%, transparent)",
              }}
              aria-hidden="true"
            >
              <div className="flex items-baseline justify-between gap-2">
                <span className="flex items-center gap-1.5 text-[13px] font-bold text-foreground">
                  <span
                    className="h-2 w-2 shrink-0 rounded-full"
                    style={{ backgroundColor: color, boxShadow: `0 0 8px ${color}` }}
                  />
                  {labelOf(mapHover)}
                </span>
                <span className="text-[11.5px] font-semibold tabular-nums text-muted-foreground">
                  {formatNumber(total)}개
                </span>
              </div>
              {industries.length > 0 ? (
                <div className="mt-2.5 space-y-2">
                  <p className="text-[10px] font-semibold tracking-[0.12em] text-muted-foreground">
                    주요 업종
                  </p>
                  {industries.map((row) => (
                    <div key={row.key}>
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="min-w-0 truncate text-[11.5px] font-medium text-foreground">
                          {row.key}
                        </span>
                        <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground">
                          {formatNumber(row.count)}
                        </span>
                      </div>
                      <span
                        className="mt-[3px] block h-[3px] overflow-hidden rounded-full"
                        style={{
                          backgroundColor:
                            "color-mix(in srgb, hsl(var(--muted-foreground)) 18%, transparent)",
                        }}
                      >
                        <span
                          className="block h-full rounded-full"
                          style={{
                            width: `${Math.max(6, (row.count / total) * 100)}%`,
                            backgroundColor: color,
                          }}
                        />
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="mt-2 text-[11px] text-muted-foreground">업종 정보 없음</p>
              )}
            </div>
          );
        })()}
        </div>
        <p className="mt-2.5 text-center text-[12px] text-muted-foreground">
          도는 면으로, 광역·특별시는 점으로 표시됩니다
        </p>
      </div>

      {/* ── 섹션 제목 + 호버 상세 + 상위 지역 ── */}
      <div className="order-1 flex flex-col justify-center lg:order-none">
        <div className="mb-12">
          <p className="text-[13px] font-semibold uppercase tracking-[0.16em] text-primary">지역 분포</p>
          {/* 제목 칼럼이 lg에서 380px 고정이라, 줄바꿈 없이 항상 한 줄에 들어가는
              크기(clamp)로 맞춘다 — 380px 기준 25px면 여유 있게 들어간다 */}
          <h2 className="mt-2.5 whitespace-nowrap text-[clamp(18px,5.6vw,25px)] font-bold leading-tight tracking-tight text-foreground">
            어느 지역에 얼마나 있는지 한눈에
          </h2>
          <p className="mt-3.5 text-[15px] leading-relaxed text-muted-foreground">
            수집이 완료된 기업의 시도별 분포 지도입니다. 시도마다 색으로 구분되며, 지역을
            누르면 해당 조건으로 기업 조회가 열립니다.
          </p>
        </div>
        {/* 상세 카드 — 상태가 바뀌어도 3줄 구조·최소 높이를 고정한다.
            높이가 출렁이면 아래 목록이 밀려나 커서 밑에서 hover가
            풀렸다 걸리기를 반복하는 떨림이 생긴다. */}
        <div className="min-h-[134px] rounded-lg border bg-background px-4 py-4">
          <p className="flex items-center gap-1.5 text-[14px] text-muted-foreground">
            {active ? (
              <>
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: ENTITY_COLOR.get(active) ?? "var(--viz-blue)" }}
                  aria-hidden="true"
                />
                {labelOf(active)}
              </>
            ) : (
              "수집 지역"
            )}
          </p>
          <p className="mt-1 flex items-baseline gap-2">
            {active ? (
              <>
                <b className="text-[30px] font-bold leading-none tabular-nums">
                  {formatNumber(countOf(active))}
                </b>
                <span className="text-[14px] font-semibold tabular-nums text-primary">
                  {stats.total > 0 ? ((countOf(active) / stats.total) * 100).toFixed(1) : "0.0"}%
                </span>
              </>
            ) : (
              <>
                <b className="text-[30px] font-bold leading-none tabular-nums">{presentCount}</b>
                <span className="text-[14px] text-muted-foreground">개 시도</span>
              </>
            )}
          </p>
          {/* 세 번째 줄은 항상 한 줄 고정 높이 — 상태 전환 시 카드가 늘어나지 않는다 */}
          <div className="mt-3 h-[19px] overflow-hidden text-[13.5px] leading-[19px]">
            {active ? (
              countOf(active) > 0 ? (
                <button
                  type="button"
                  onClick={() => onSelect(active)}
                  className="font-semibold text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  이 지역 기업 보기 →
                </button>
              ) : (
                <span className="text-muted-foreground">수집 이력이 없습니다</span>
              )
            ) : (
              <span className="block truncate text-muted-foreground">
                지역을 누르면 해당 조건으로 조회됩니다
              </span>
            )}
          </div>
        </div>

        <div className="mt-4 space-y-1.5">
          {topRows.map((row) => (
            <button
              key={row.key}
              type="button"
              onMouseEnter={() => setActive(row.key)}
              onFocus={() => setActive(row.key)}
              onClick={() => onSelect(row.key)}
              className="flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span
                className="h-2 w-2 shrink-0 rounded-full"
                style={{ backgroundColor: ENTITY_COLOR.get(row.key) ?? "hsl(var(--muted-foreground))" }}
                aria-hidden="true"
              />
              <span className="min-w-0 flex-1 truncate text-[14.5px]">{labelOf(row.key)}</span>
              <b className="text-[14.5px] font-semibold tabular-nums">{formatNumber(row.count)}</b>
              <span className="w-[48px] text-right text-[12.5px] tabular-nums text-muted-foreground">
                {((row.count / stats.total) * 100).toFixed(1)}%
              </span>
            </button>
          ))}
        </div>

        {unmatched.length > 0 && (
          <div className="mt-4 px-2">
            <p className="text-[12.5px] text-muted-foreground">지도에 표시되지 않는 분류</p>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {unmatched.map((row) => (
                <button
                  key={row.key}
                  type="button"
                  onMouseEnter={() => setActive(row.key)}
                  onFocus={() => setActive(row.key)}
                  onClick={() => onSelect(row.key)}
                  className="rounded-full border px-3 py-1.5 text-[12.5px] transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {labelOf(row.key)} <b className="tabular-nums">{formatNumber(row.count)}</b>
                </button>
              ))}
            </div>
          </div>
        )}

        {missing > 0 && (
          <p className="mt-3 px-2 text-[11.5px] text-muted-foreground">
            아직 수집 이력이 없는 시도 {missing}곳은 회색으로 표시됩니다.
          </p>
        )}
      </div>
    </div>
  );
}
