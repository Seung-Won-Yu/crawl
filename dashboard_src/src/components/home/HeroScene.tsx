import { useEffect, useMemo, useRef } from "react";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Billboard, Line } from "@react-three/drei";
import * as THREE from "three";
import type { Line2 } from "three-stdlib";

/* ---------------------------------------------------------------------------
 * 히어로 3D — "정보의 바다 속 나침반자리".
 *
 * 연출: 수만 개의 별이 깔린 심우주(구조화된 은하수 밴드 + 원거리 은하 +
 * 색 온도가 다른 별들)가 어둠에서 떠오르고(1.8초), 카메라가 나침반자리
 * (Pyxis)로 다가가는 동안(약 3.5초) 성좌의 별들이 밝아지고 → 성좌선이
 * 그려지고 → 가장 밝은 α Pyxidis 둘레에 나침반 링이 점등된다. 이후에는
 * 완만한 차등 패럴랙스만 남는다. (슬로건: 복잡한 정보의 바다에서 나침반)
 *
 * 좌표는 실제 적경/적위 평면 투영을 +35.5° 회전·중심 정렬한 것.
 * 성능: 텍스처는 런타임 캔버스 생성(외부 애셋 0), 별밭은 레이어당 Points
 * 1드로우콜, 후처리 없이 가산합성. pointer-events는 받지 않는다.
 *
 * 반짝임 금지 원칙: 점(별) 요소는 어떤 애니메이션에도 넣지 않는다.
 * 1~2px 점이 서브픽셀로 움직이면 픽셀 경계에서 밝기가 변해 반짝여 보인다.
 * 움직임은 크고 부드러운 텍스처(성운)와 대형 연속 지오메트리(성좌·링)에만
 * 허용하고, 밝기 변화는 인트로의 1회성 단조증가뿐이다.
 * ------------------------------------------------------------------------- */

/* ---------------- 좌표 (회전·중심 정렬을 모듈 로드 시 계산) ---------------- */

const RAW_STARS = [
  { id: "alpha", raw: [1.631, -1.099, 0.16], mag: 3.68 },
  { id: "beta", raw: [1.954, -1.99, -0.2], mag: 3.97 },
  { id: "gamma", raw: [1.0, 1.202, 0.26], mag: 4.01 },
  { id: "delta", raw: [0.545, 1.213, -0.3], mag: 4.89 },
  { id: "epsilon", raw: [-0.766, 0.24, 0.22], mag: 5.59 },
  { id: "zeta", raw: [1.987, 0.422, -0.14], mag: 4.89 },
  { id: "eta", raw: [1.767, 1.885, 0.3], mag: 5.24 },
  { id: "theta", raw: [-1.83, 1.934, -0.26], mag: 4.71 },
  { id: "kappa", raw: [-0.601, 1.976, 0.12], mag: 4.58 },
  { id: "lambda", raw: [-1.989, 0.73, -0.22], mag: 4.69 },
] as const;

type Star = { id: string; pos: [number, number, number]; mag: number };

const STARS: Star[] = (() => {
  const ROT = 0.62; // +35.5° — β–α–γ 주선이 대각선이 되도록
  const SCALE = 0.8;
  const cos = Math.cos(ROT);
  const sin = Math.sin(ROT);
  const rotated = RAW_STARS.map((s) => ({
    id: s.id,
    mag: s.mag,
    x: s.raw[0] * cos - s.raw[1] * sin,
    y: s.raw[0] * sin + s.raw[1] * cos,
    z: s.raw[2],
  }));
  const xs = rotated.map((s) => s.x);
  const ys = rotated.map((s) => s.y);
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2;
  const cy = (Math.min(...ys) + Math.max(...ys)) / 2;
  return rotated.map((s) => ({
    id: s.id,
    mag: s.mag,
    pos: [(s.x - cx) * SCALE, (s.y - cy) * SCALE, s.z] as [number, number, number],
  }));
})();

const byId = (id: string) => STARS.find((s) => s.id === id)!;

/** 모든 별을 차례로 잇는 순회 경로 — β에서 시작해 성좌 전체를 한 붓으로 연결 */
const CHAIN = [
  "beta", "alpha", "zeta", "gamma", "eta", "delta", "kappa", "theta", "lambda", "epsilon",
];
const SEGMENTS = CHAIN.slice(0, -1).map((from, i) => {
  const to = CHAIN[i + 1];
  const a = byId(from).pos;
  const b = byId(to).pos;
  const len = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
  return { from, to, a, b, len };
});

const starRadius = (mag: number) => Math.max(0.034, 0.082 - (mag - 3.68) * 0.014);

/* ---------------- 화면을 빈틈없이 덮는 별밭 크기 ----------------
 * 별밭 상자가 카메라 시야보다 작으면 그 경계가 사각형 테두리로 드러난다.
 * 각 레이어의 가장 먼 z까지 고려해 절두체를 덮는 크기를 계산하고,
 * 밀도(단위 면적당 별 수)로 개수를 정해 어느 깊이든 균일하게 보이게 한다. */
const CAMERA_Z = 6.6;
const HALF_FOV = (42 / 2) * (Math.PI / 180);
const COVER_ASPECT = 3.6; // 초광폭 모니터까지 커버
const COVER_MARGIN = 1.15; // 표류·패럴랙스 여유

function layerBox(depth: number, density: number) {
  const far = CAMERA_Z + depth * 1.6; // StarLayer의 z 분산 최대치
  const halfHeight = Math.tan(HALF_FOV) * far;
  const halfWidth = halfHeight * COVER_ASPECT;
  const spreadX = halfWidth * 2 * COVER_MARGIN;
  const spreadY = halfHeight * 2 * COVER_MARGIN;
  return { spreadX, spreadY, count: Math.round(density * spreadX * spreadY) };
}

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));
const easeInOutCubic = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
const smoothstep = (a: number, b: number, v: number) => {
  const t = clamp01((v - a) / (b - a));
  return t * t * (3 - 2 * t);
};

function mulberry32(seed: number) {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/* ---------------- 런타임 캔버스 텍스처 ---------------- */

function makeGlowTexture(inner: string, mid: string, midStop = 0.28) {
  const size = 128;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const gradient = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  gradient.addColorStop(0, inner);
  gradient.addColorStop(midStop, mid);
  gradient.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, size, size);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/** 배경 항성 점 — 단단한 코어 + 짧은 감쇠.
 *  부드러운 큰 글로우를 쓰면 1~2px로 찍힐 때 미프맵 평균으로 뿌옇게 뭉개지므로
 *  작은 캔버스 + 미프맵 비활성 + 급한 falloff로 점처럼 또렷하게 만든다. */
function makeStarDotTexture() {
  const size = 32;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const c = size / 2;
  const gradient = ctx.createRadialGradient(c, c, 0, c, c, c);
  gradient.addColorStop(0, "rgba(255,255,255,1)");
  gradient.addColorStop(0.26, "rgba(255,255,255,0.96)"); // 단단한 코어
  gradient.addColorStop(0.42, "rgba(255,255,255,0.4)");
  gradient.addColorStop(0.64, "rgba(255,255,255,0.08)");
  gradient.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, size, size);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.generateMipmaps = false;
  texture.minFilter = THREE.LinearFilter;
  texture.magFilter = THREE.LinearFilter;
  return texture;
}

/** 십자 회절 스파클 — 별을 "별"처럼 보이게 하는 4방위 광조 */
function makeSparkleTexture() {
  const size = 128;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const c = size / 2;
  const halo = ctx.createRadialGradient(c, c, 0, c, c, c * 0.5);
  halo.addColorStop(0, "rgba(255,255,255,0.9)");
  halo.addColorStop(1, "rgba(214,235,255,0)");
  ctx.fillStyle = halo;
  ctx.fillRect(0, 0, size, size);
  ctx.translate(c, c);
  for (let i = 0; i < 4; i += 1) {
    const length = c * 0.92;
    ctx.save();
    ctx.rotate((Math.PI / 2) * i);
    const ray = ctx.createLinearGradient(0, 0, 0, -length);
    ray.addColorStop(0, "rgba(255,255,255,0.85)");
    ray.addColorStop(0.4, "rgba(205,230,255,0.28)");
    ray.addColorStop(1, "rgba(160,200,255,0)");
    ctx.fillStyle = ray;
    ctx.beginPath();
    ctx.moveTo(-2.6, 0);
    ctx.lineTo(0, -length);
    ctx.lineTo(2.6, 0);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/* ---------------- 은하수 밴드 v2 — 별구름 + 대암흑대 + 황금 코어 ----------------
 * 실제 은하수 사진의 장엄함은 밝음이 아니라 구조에서 온다: 밝은 별구름 덩어리를
 * 검은 성간먼지 띠(Great Rift)가 세로로 가르고, 은하 중심 방향만 온색으로 빛난다.
 * 전부 한 번 그려서 고정하는 텍스처라 반짝임 위험이 없다. */
function makeMilkyWayTexture() {
  const w = 1024;
  const h = 512;
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d")!;
  const rand = mulberry32(20260731);
  // 곧은 띠가 아닌 완만한 굴곡의 중심선
  const yc = (x: number) => h / 2 + Math.sin((x / w) * Math.PI * 1.1) * h * 0.06;

  const softBlob = (x: number, y: number, r: number, rgba: string) => {
    const g = ctx.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, rgba);
    g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fill();
  };

  // (1) 베이스 광대역 — 넓고 옅은 냉색 블롭
  ctx.globalCompositeOperation = "lighter";
  for (let i = 0; i < 40; i += 1) {
    const x = rand() * w;
    const y = yc(x) + (rand() - 0.5) * 80;
    softBlob(x, y, 60 + rand() * 80, `rgba(150,180,235,${0.05 + rand() * 0.04})`);
  }
  // (2) 별구름 덩어리 — 오른쪽(코어 방향)에 집중
  for (let i = 0; i < 24; i += 1) {
    const x = w * (0.5 + rand() * 0.35);
    const y = yc(x) + (rand() - 0.5) * 60;
    softBlob(x, y, 20 + rand() * 35, `rgba(210,225,255,${0.1 + rand() * 0.06})`);
  }
  // (3) 황금 코어 — 은하 팽대부 (늙은 별 = 온색)
  const coreX = w * 0.68;
  const coreY = yc(coreX) - 10;
  softBlob(coreX, coreY, 200, "rgba(255,196,130,0.07)");
  softBlob(coreX, coreY, 140, "rgba(255,205,150,0.1)");
  softBlob(coreX, coreY, 90, "rgba(255,214,165,0.14)");
  // (4) 입자화 — 수천 개의 미세 항성 (가우시안 y 분포로 중심선 밀집)
  for (let i = 0; i < 4000; i += 1) {
    const x = rand() * w;
    const y = yc(x) + ((rand() + rand() + rand() - 1.5) / 1.5) * h * 0.26;
    const r = 0.3 + rand() * 0.6;
    const nearCore = Math.abs(x - coreX) < w * 0.16 && rand() < 0.5;
    const a = 0.08 + rand() * 0.37;
    ctx.fillStyle = nearCore ? `rgba(255,225,190,${a})` : `rgba(225,238,255,${a})`;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fill();
  }
  // (5) 대암흑대(Great Rift) — 밴드를 세로로 찢는 검은 성간먼지 균열
  ctx.globalCompositeOperation = "destination-out";
  const rift = (offsetY: number, phase: number, count: number, span: [number, number]) => {
    for (let i = 0; i < count; i += 1) {
      const t = span[0] + (i / (count - 1)) * (span[1] - span[0]);
      const x = t * w;
      const y = yc(x) + offsetY + Math.sin(t * Math.PI * 3 + phase) * h * 0.04;
      const r = 18 + rand() * 28;
      ctx.save();
      ctx.translate(x, y);
      ctx.scale(2.2, 1); // 가로로 신장된 먼지 타원
      const g = ctx.createRadialGradient(0, 0, 0, 0, 0, r);
      g.addColorStop(0, "rgba(0,0,0,0.5)");
      g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(0, 0, r, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }
  };
  rift(h * 0.03, 1.3, 60, [0, 1]); // 본류
  rift(-h * 0.055, 3.9, 20, [0.3, 0.55]); // 가는 분기

  // (6) 가장자리 페이드 — 왼쪽(텍스트 존)은 더 깊게 지운다 (비대칭)
  ctx.globalCompositeOperation = "destination-in";
  const horizontal = ctx.createLinearGradient(0, 0, w, 0);
  horizontal.addColorStop(0, "rgba(0,0,0,0)");
  horizontal.addColorStop(0.12, "rgba(0,0,0,0)");
  horizontal.addColorStop(0.34, "rgba(0,0,0,1)");
  horizontal.addColorStop(0.8, "rgba(0,0,0,1)");
  horizontal.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = horizontal;
  ctx.fillRect(0, 0, w, h);
  const vertical = ctx.createLinearGradient(0, 0, 0, h);
  vertical.addColorStop(0, "rgba(0,0,0,0)");
  vertical.addColorStop(0.3, "rgba(0,0,0,1)");
  vertical.addColorStop(0.7, "rgba(0,0,0,1)");
  vertical.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = vertical;
  ctx.fillRect(0, 0, w, h);
  ctx.globalCompositeOperation = "source-over";

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/* ---------------- 구조화된 성운 — 밝은 덩어리 + 어두운 만(灣) ----------------
 * 균일한 radial 글로우는 뿌연 얼룩으로 보인다. 블롭 뭉치와 어두운 균열이 있는
 * 텍스처는 옅은 불투명도로도 형태가 읽혀 깊이를 만든다. */
function makeNebulaTexture(seed: number, cool: [number, number, number], accent: [number, number, number]) {
  const size = 512;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const rand = mulberry32(seed);
  const c = size / 2;
  const gauss = () => (rand() + rand() + rand() - 1.5) / 1.5;

  ctx.globalCompositeOperation = "lighter";
  for (let i = 0; i < 180; i += 1) {
    const dx = gauss() * size * 0.3;
    const dy = gauss() * size * 0.24;
    const dist = Math.hypot(dx / (size * 0.38), dy / (size * 0.3));
    const r = (12 + rand() * 58) * Math.max(0.25, 1 - dist * 0.7);
    const warm = rand() < 0.15;
    const [cr, cg, cb] = warm ? accent : cool;
    const a = warm ? 0.02 + rand() * 0.02 : 0.03 + rand() * 0.04;
    const g = ctx.createRadialGradient(c + dx, c + dy, 0, c + dx, c + dy, r);
    g.addColorStop(0, `rgba(${cr},${cg},${cb},${a})`);
    g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(c + dx, c + dy, r, 0, Math.PI * 2);
    ctx.fill();
  }
  // 어두운 만 — 한 사분면을 파고드는 균열이 구조감을 만든다
  ctx.globalCompositeOperation = "destination-out";
  for (let i = 0; i < 25; i += 1) {
    const x = c - (0.08 + rand() * 0.45) * size * 0.38;
    const y = c + (0.08 + rand() * 0.45) * size * 0.3;
    const r = 20 + rand() * 30;
    const g = ctx.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, "rgba(0,0,0,0.5)");
    g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fill();
  }
  // 외곽 완전 페이드
  ctx.globalCompositeOperation = "destination-in";
  const falloff = ctx.createRadialGradient(c, c, 0, c, c, c);
  falloff.addColorStop(0, "rgba(0,0,0,1)");
  falloff.addColorStop(0.6, "rgba(0,0,0,0.85)");
  falloff.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = falloff;
  ctx.fillRect(0, 0, size, size);
  ctx.globalCompositeOperation = "source-over";

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/* ---------------- 원거리 은하 — 심우주 스케일 신호 ----------------
 * 별은 우리 은하 안이지만, 별 사이로 다른 은하가 보이면 씬의 깊이가
 * 수백만 광년으로 확장된다. 3개면 충분하고 많으면 싸구려가 된다. */
function makeSpiralGalaxyTexture() {
  const size = 256;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const rand = mulberry32(9101);
  const c = size / 2;

  ctx.globalCompositeOperation = "lighter";
  // 나선팔 2개 — 로그 나선, 약간 기울여(y*0.62) 원반의 원근을 준다
  for (const arm of [0, Math.PI]) {
    for (let theta = 0.3; theta < 3.4 * Math.PI; theta += 0.045 * Math.PI) {
      const r = 5.2 * Math.exp(0.185 * theta);
      if (r > 108) break;
      const x = c + Math.cos(theta + arm) * r + (rand() - 0.5) * 5;
      const y = c + Math.sin(theta + arm) * r * 0.62 + (rand() - 0.5) * 5;
      const dotR = 1.8 + rand() * 2.2;
      const a = 0.5 * Math.max(0.1, 1 - r / 110);
      const g = ctx.createRadialGradient(x, y, 0, x, y, dotR * 2.4);
      g.addColorStop(0, `rgba(190,215,255,${a})`);
      g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(x, y, dotR * 2.4, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  // 중심 벌지 — 늙은 별의 온색
  const bulge = ctx.createRadialGradient(c, c, 0, c, c, 34);
  bulge.addColorStop(0, "rgba(255,242,221,0.9)");
  bulge.addColorStop(0.4, "rgba(255,236,205,0.3)");
  bulge.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = bulge;
  ctx.beginPath();
  ctx.arc(c, c, 34, 0, Math.PI * 2);
  ctx.fill();
  // 팔 안쪽 먼지 흔적
  ctx.globalCompositeOperation = "destination-out";
  for (let i = 0; i < 20; i += 1) {
    const theta = 0.6 + rand() * 2.6 * Math.PI;
    const r = 5.2 * Math.exp(0.185 * theta) * 0.86;
    if (r > 100) continue;
    const x = c + Math.cos(theta) * r;
    const y = c + Math.sin(theta) * r * 0.62;
    const g = ctx.createRadialGradient(x, y, 0, x, y, 3);
    g.addColorStop(0, "rgba(0,0,0,0.35)");
    g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(x, y, 3, 0, Math.PI * 2);
    ctx.fill();
  }
  // 외곽 페이드
  ctx.globalCompositeOperation = "destination-in";
  const falloff = ctx.createRadialGradient(c, c, 0, c, c, c);
  falloff.addColorStop(0, "rgba(0,0,0,1)");
  falloff.addColorStop(0.7, "rgba(0,0,0,0.9)");
  falloff.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = falloff;
  ctx.fillRect(0, 0, size, size);
  ctx.globalCompositeOperation = "source-over";

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/** 측면 원반 은하 — 얇은 원반 + 온색 벌지 + 중앙 먼지 띠 (솜브레로 실루엣) */
function makeEdgeGalaxyTexture() {
  const size = 256;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const c = size / 2;

  ctx.globalCompositeOperation = "lighter";
  // 가로로 신장된 원반
  ctx.save();
  ctx.translate(c, c);
  ctx.scale(3.2, 1);
  const disk = ctx.createRadialGradient(0, 0, 0, 0, 0, 38);
  disk.addColorStop(0, "rgba(230,238,255,0.85)");
  disk.addColorStop(0.55, "rgba(210,225,255,0.3)");
  disk.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = disk;
  ctx.beginPath();
  ctx.arc(0, 0, 38, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
  // 중앙 벌지 (온색, 세로로 도톰)
  ctx.save();
  ctx.translate(c, c);
  ctx.scale(1.6, 1);
  const bulge = ctx.createRadialGradient(0, 0, 0, 0, 0, 22);
  bulge.addColorStop(0, "rgba(255,238,214,0.8)");
  bulge.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = bulge;
  ctx.beginPath();
  ctx.arc(0, 0, 22, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
  // 중앙 먼지 띠 — 원반을 수평으로 가르는 검은 선
  ctx.globalCompositeOperation = "destination-out";
  const lane = ctx.createLinearGradient(0, c - 5, 0, c + 5);
  lane.addColorStop(0, "rgba(0,0,0,0)");
  lane.addColorStop(0.5, "rgba(0,0,0,0.7)");
  lane.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = lane;
  ctx.fillRect(16, c - 5, size - 32, 10);
  ctx.globalCompositeOperation = "source-over";

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/** 왜소 타원 은하 — 급감쇠하는 온색 타원 빛무리 */
function makeDwarfGalaxyTexture() {
  const size = 256;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  const c = size / 2;
  const g = ctx.createRadialGradient(c, c, 0, c, c, 80);
  g.addColorStop(0, "rgba(255,235,210,0.7)");
  g.addColorStop(0.5, "rgba(255,235,210,0.08)");
  g.addColorStop(1, "rgba(0,0,0,0)");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, size, size);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/* ---------------- 심우주 별밭 (정보의 바다) ---------------- */

/* 색 온도 팔레트 — 대부분 청백/백, 일부 온색 */
const STAR_TINTS = [
  [1, 1, 1],
  [0.87, 0.92, 1],
  [0.8, 0.87, 1],
  [0.73, 0.82, 1],
  [1, 0.93, 0.82],
  [1, 0.87, 0.72],
] as const;

function StarLayer({
  depth,
  density,
  size,
  opacity,
  seed,
  sprite,
  dimExponent = 3,
  brightnessBase = 0.08,
  brightnessSpan = 0.92,
}: {
  depth: number;
  density: number;
  size: number;
  opacity: number;
  seed: number;
  sprite: THREE.Texture;
  /** 클수록 어두운 별의 비중이 커진다 — 실제 등급 분포 흉내 */
  dimExponent?: number;
  brightnessBase?: number;
  brightnessSpan?: number;
}) {
  const geometry = useMemo(() => {
    const { spreadX, spreadY, count } = layerBox(depth, density);
    const rand = mulberry32(seed);
    const positions = new Float32Array(count * 3);
    const colors = new Float32Array(count * 3);
    for (let i = 0; i < count; i += 1) {
      positions[i * 3] = (rand() - 0.5) * spreadX;
      positions[i * 3 + 1] = (rand() - 0.5) * spreadY;
      positions[i * 3 + 2] = -depth - rand() * depth * 0.6;
      const roll = rand();
      const tint =
        STAR_TINTS[roll < 0.3 ? 0 : roll < 0.55 ? 1 : roll < 0.75 ? 2 : roll < 0.86 ? 3 : roll < 0.95 ? 4 : 5];
      // 실제 밤하늘처럼 등급 편차를 준다 — 대부분 희미하고 소수만 밝게 (거듭제곱 분포).
      // 가산합성이므로 정점 색의 크기가 곧 밝기가 된다.
      const brightness = brightnessBase + Math.pow(rand(), dimExponent) * brightnessSpan;
      colors[i * 3] = tint[0] * brightness;
      colors[i * 3 + 1] = tint[1] * brightness;
      colors[i * 3 + 2] = tint[2] * brightness;
    }
    const buffer = new THREE.BufferGeometry();
    buffer.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    buffer.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    return buffer;
  }, [depth, density, seed, dimExponent, brightnessBase, brightnessSpan]);

  useEffect(() => () => geometry.dispose(), [geometry]);

  return (
    <points geometry={geometry}>
      <pointsMaterial
        map={sprite}
        size={size}
        sizeAttenuation
        vertexColors
        transparent
        opacity={opacity}
        depthWrite={false}
        blending={THREE.AdditiveBlending}
      />
    </points>
  );
}

/* 앵커 항성 — 별밭 위에 서는 소수의 밝은 별 (등급 위계의 정점).
 * 밝은 별일수록 거성 비율이 높아 온색이 많다는 사실을 반영해 30%를 온색으로. */
function AnchorStars({ sprite }: { sprite: THREE.Texture }) {
  const geometry = useMemo(() => {
    const rand = mulberry32(555);
    const positions: number[] = [];
    const colors: number[] = [];
    let placed = 0;
    let guard = 0;
    while (placed < 18 && guard < 400) {
      guard += 1;
      const x = (rand() - 0.5) * 22;
      const y = (rand() - 0.5) * 10;
      const z = -2 - rand() * 4;
      // 왼쪽 텍스트 존 회피
      if (x < -1.2 && x > -8 && y > -2.2 && y < 2.6) continue;
      const warm = rand() < 0.3;
      const tint = warm ? STAR_TINTS[4 + (rand() < 0.5 ? 0 : 1)] : STAR_TINTS[rand() < 0.5 ? 0 : 1];
      const brightness = 0.7 + rand() * 0.3;
      positions.push(x, y, z);
      colors.push(tint[0] * brightness, tint[1] * brightness, tint[2] * brightness);
      placed += 1;
    }
    const buffer = new THREE.BufferGeometry();
    buffer.setAttribute("position", new THREE.BufferAttribute(new Float32Array(positions), 3));
    buffer.setAttribute("color", new THREE.BufferAttribute(new Float32Array(colors), 3));
    return buffer;
  }, []);

  useEffect(() => () => geometry.dispose(), [geometry]);

  return (
    <points geometry={geometry}>
      <pointsMaterial
        map={sprite}
        size={0.085}
        sizeAttenuation
        vertexColors
        transparent
        opacity={1}
        depthWrite={false}
        blending={THREE.AdditiveBlending}
      />
    </points>
  );
}

/* 산개된 밝은 별 — 십자 광조가 있는 개별 별 (우주 사진의 포인트) */
function FieldFlares({ sparkle }: { sparkle: THREE.Texture }) {
  const flares = useMemo(() => {
    const rand = mulberry32(4242);
    return Array.from({ length: 14 }, () => ({
      pos: [
        (rand() - 0.5) * 15,
        (rand() - 0.5) * 8,
        -1.8 - rand() * 5,
      ] as [number, number, number],
      scale: 0.2 + rand() * 0.34,
      opacity: 0.22 + rand() * 0.3,
      phase: rand() * Math.PI * 2,
      warm: rand() < 0.2,
    }));
  }, []);
  return (
    <group>
      {flares.map((f, i) => (
        <Billboard key={i} position={f.pos}>
          <mesh scale={f.scale}>
            <planeGeometry args={[1, 1]} />
            <meshBasicMaterial
              map={sparkle}
              color={f.warm ? "#ffe3c4" : "#dcebff"}
              transparent
              opacity={f.opacity}
              depthWrite={false}
              blending={THREE.AdditiveBlending}
            />
          </mesh>
        </Billboard>
      ))}
    </group>
  );
}

/* ---------------- 배경 대형 요소 — 인트로에서 함께 떠오른다 ---------------- */

type Fx = { reveal: number; line: number; ring: number; awaken: number };

/** 은하수 밴드 + 코어 광휘 — 완전 정지, 인트로 페이드인만 */
function MilkyWay({
  milky,
  coreGlow,
  fx,
}: {
  milky: THREE.Texture;
  coreGlow: THREE.Texture;
  fx: React.MutableRefObject<Fx>;
}) {
  const bandMat = useRef<THREE.MeshBasicMaterial>(null);
  const coreMat = useRef<THREE.MeshBasicMaterial>(null);

  useFrame(() => {
    const awaken = fx.current.awaken;
    if (bandMat.current) bandMat.current.opacity = 0.34 * awaken;
    if (coreMat.current) coreMat.current.opacity = 0.16 * awaken;
  });

  return (
    <group>
      <mesh position={[1.2, 0.4, -9]} rotation={[0, 0, -0.32]}>
        <planeGeometry args={[64, 22]} />
        <meshBasicMaterial
          ref={bandMat}
          map={milky}
          transparent
          opacity={0}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
        />
      </mesh>
      {/* 코어 광휘 — 은하 중심 방향의 온색 무게중심 (우상단) */}
      <mesh position={[3.1, 1.0, -8.8]} rotation={[0, 0, -0.32]}>
        <planeGeometry args={[9, 5]} />
        <meshBasicMaterial
          ref={coreMat}
          map={coreGlow}
          transparent
          opacity={0}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
        />
      </mesh>
    </group>
  );
}

/** 원거리 은하 3점 — 절대 정지 (작은 스프라이트는 움직이면 반짝여 보인다) */
function Galaxies({
  spiral,
  edge,
  dwarf,
  fx,
}: {
  spiral: THREE.Texture;
  edge: THREE.Texture;
  dwarf: THREE.Texture;
  fx: React.MutableRefObject<Fx>;
}) {
  const mats = useRef<(THREE.MeshBasicMaterial | null)[]>([]);
  const items = useMemo(
    () => [
      { map: spiral, pos: [4.7, 1.9, -8], scale: [1.15, 1.15, 1], rot: 0.4, base: 0.5 },
      { map: edge, pos: [-4.6, -2.1, -7.5], scale: [1.0, 0.45, 1], rot: -0.18, base: 0.32 },
      { map: dwarf, pos: [2.2, -2.3, -8.5], scale: [0.4, 0.32, 1], rot: 0, base: 0.35 },
    ],
    [spiral, edge, dwarf],
  );

  useFrame(() => {
    const awaken = fx.current.awaken;
    items.forEach((item, i) => {
      const mat = mats.current[i];
      if (mat) mat.opacity = item.base * awaken;
    });
  });

  return (
    <group>
      {items.map((item, i) => (
        <mesh
          key={i}
          position={item.pos as [number, number, number]}
          scale={item.scale as [number, number, number]}
          rotation={[0, 0, item.rot]}
        >
          <planeGeometry args={[1, 1]} />
          <meshBasicMaterial
            ref={(el) => {
              mats.current[i] = el;
            }}
            map={item.map}
            transparent
            opacity={0}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      ))}
    </group>
  );
}

/** 구조화된 성운 — 유일하게 지속 모션이 허용되는 요소 (대형 소프트 텍스처).
 * 두 장이 서로 반대 방향으로 초저속 회전 — 매끈한 필드의 합은 항상 매끈하므로
 * 픽셀 단위 밝기 진동(반짝임)이 원리적으로 없다. */
const NEBULA_SPIN = 0.0006; // rad/s — 한 바퀴에 약 3시간, 사실상 정지에 가까운 생동감

function Nebula({ textures, fx }: { textures: THREE.Texture[]; fx: React.MutableRefObject<Fx> }) {
  const meshes = useRef<(THREE.Mesh | null)[]>([]);
  const mats = useRef<(THREE.MeshBasicMaterial | null)[]>([]);
  const clouds = useMemo(
    () => [
      { pos: [3.4, -0.4, -6], scale: 11, texture: 0, base: 0.13, spin: NEBULA_SPIN },
      { pos: [5.2, 2.2, -7], scale: 8, texture: 1, base: 0.09, spin: -NEBULA_SPIN * 1.15 },
    ],
    [],
  );

  useFrame((_, delta) => {
    const awaken = fx.current.awaken;
    clouds.forEach((cloud, i) => {
      const mat = mats.current[i];
      if (mat) mat.opacity = cloud.base * awaken;
      const mesh = meshes.current[i];
      if (mesh) mesh.rotation.z += cloud.spin * delta;
    });
  });

  return (
    <group>
      {clouds.map((cloud, index) => (
        <Billboard key={index} position={cloud.pos as [number, number, number]}>
          <mesh
            ref={(el) => {
              meshes.current[index] = el;
            }}
            scale={cloud.scale}
          >
            <planeGeometry args={[1, 1]} />
            <meshBasicMaterial
              ref={(el) => {
                mats.current[index] = el;
              }}
              map={textures[cloud.texture]}
              transparent
              opacity={0}
              depthWrite={false}
              blending={THREE.AdditiveBlending}
            />
          </mesh>
        </Billboard>
      ))}
    </group>
  );
}

/* ---------------- 성좌 항성 (α 제외) ---------------- */

function ConstellationStar({
  star,
  glow,
  sparkle,
  fx,
}: {
  star: Star;
  glow: THREE.Texture;
  sparkle: THREE.Texture;
  fx: React.MutableRefObject<Fx>;
}) {
  const radius = starRadius(star.mag);
  const haloMat = useRef<THREE.MeshBasicMaterial>(null);
  const sparkMat = useRef<THREE.MeshBasicMaterial>(null);

  useFrame(() => {
    // 반짝임 없음 — 인트로 점등(reveal)만 반영해 고요하게 유지
    const reveal = fx.current.reveal;
    if (haloMat.current) haloMat.current.opacity = 0.3 + 0.5 * reveal;
    if (sparkMat.current) sparkMat.current.opacity = 0.18 + 0.45 * reveal;
  });

  return (
    <group position={star.pos}>
      <mesh>
        <sphereGeometry args={[radius, 16, 16]} />
        <meshBasicMaterial color="#dcecff" />
      </mesh>
      <Billboard>
        <mesh>
          <planeGeometry args={[radius * 5.4, radius * 5.4]} />
          <meshBasicMaterial
            ref={haloMat}
            map={glow}
            color="#4d8dff"
            transparent
            opacity={0.24}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      </Billboard>
      {/* 십자 스파클 — 흰 공이 아니라 '별'로 읽히게 (파비콘 블루) */}
      <Billboard>
        <mesh>
          <planeGeometry args={[radius * 12, radius * 12]} />
          <meshBasicMaterial
            ref={sparkMat}
            map={sparkle}
            color="#6aa4ff"
            transparent
            opacity={0.14}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      </Billboard>
    </group>
  );
}

/* ---------------- α Pyxidis — 점등되는 나침반 (밝은 항성) ---------------- */

function CompassAlpha({
  glow,
  sparkle,
  fx,
}: {
  glow: THREE.Texture;
  sparkle: THREE.Texture;
  fx: React.MutableRefObject<Fx>;
}) {
  const light = useRef<THREE.PointLight>(null);
  const tightMat = useRef<THREE.MeshBasicMaterial>(null);
  const wideMat = useRef<THREE.MeshBasicMaterial>(null);
  const burstMat = useRef<THREE.MeshBasicMaterial>(null);
  const crossMat = useRef<THREE.MeshBasicMaterial>(null);
  const ringMat = useRef<THREE.MeshBasicMaterial>(null);

  // 나침반 링 눈금 4개가 공유하는 재질 — ref 하나로 점등을 구동
  const tickMaterial = useMemo(
    () =>
      new THREE.MeshBasicMaterial({
        color: "#7fb2ff",
        transparent: true,
        opacity: 0,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
      }),
    [],
  );
  useEffect(() => () => tickMaterial.dispose(), [tickMaterial]);

  useFrame(() => {
    const { reveal, ring } = fx.current;
    // 맥동 없음 — 점등된 뒤에는 밝기가 고정된다
    if (tightMat.current) tightMat.current.opacity = 0.5 + 0.45 * reveal;
    if (wideMat.current) wideMat.current.opacity = 0.22 + 0.36 * reveal;
    if (burstMat.current) burstMat.current.opacity = 0.68 * ring;
    if (crossMat.current) crossMat.current.opacity = 0.34 * ring;
    if (ringMat.current) ringMat.current.opacity = 0.28 * ring;
    tickMaterial.opacity = 0.35 * ring;
    if (light.current) light.current.intensity = 3 + 16 * reveal;
  });

  return (
    <group position={byId("alpha").pos}>
      {/* 발광 코어 — 파비콘처럼 흰 중심에서 파란빛으로 번지는 별 */}
      <mesh>
        <sphereGeometry args={[0.088, 24, 24]} />
        <meshBasicMaterial color="#dcecff" />
      </mesh>
      {/* 근접 헤일로 (진하고 좁게 — 영롱한 블루) */}
      <Billboard>
        <mesh>
          <planeGeometry args={[0.95, 0.95]} />
          <meshBasicMaterial
            ref={tightMat}
            map={glow}
            color="#5b9bff"
            transparent
            opacity={0.5}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      </Billboard>
      {/* 광역 헤일로 (넓고 옅게) */}
      <Billboard>
        <mesh>
          <planeGeometry args={[2.4, 2.4]} />
          <meshBasicMaterial
            ref={wideMat}
            map={glow}
            color="#3b82f6"
            transparent
            opacity={0.2}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      </Billboard>
      {/* 십자 회절 광조 — 주 4방위 */}
      <Billboard>
        <mesh>
          <planeGeometry args={[3.1, 3.1]} />
          <meshBasicMaterial
            ref={burstMat}
            map={sparkle}
            color="#6aa4ff"
            transparent
            opacity={0}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      </Billboard>
      {/* 보조 회절 광조 — 대각 4방위 (짧고 옅게). 합쳐서 JWST식 8방위 왕관 */}
      <Billboard>
        <mesh rotation={[0, 0, Math.PI / 4]}>
          <planeGeometry args={[1.7, 1.7]} />
          <meshBasicMaterial
            ref={crossMat}
            map={sparkle}
            color="#8fb8ff"
            transparent
            opacity={0}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      </Billboard>
      {/* 나침반 링 — 점등의 마침표. 가늘고 또렷한 '관측 기기' 오버레이.
          대형 연속 지오메트리라 패럴랙스를 따라가도 반짝임이 없다. */}
      <Billboard>
        <mesh>
          <ringGeometry args={[0.52, 0.545, 96]} />
          <meshBasicMaterial
            ref={ringMat}
            color="#5b9bff"
            transparent
            opacity={0}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
            side={THREE.DoubleSide}
          />
        </mesh>
        {/* 눈금 N/E/S/W */}
        {[0, 1, 2, 3].map((k) => (
          <group key={k} rotation={[0, 0, (Math.PI / 2) * k]}>
            <mesh position={[0, 0.585, 0]}>
              <planeGeometry args={[0.014, 0.07]} />
              <primitive object={tickMaterial} attach="material" />
            </mesh>
          </group>
        ))}
      </Billboard>
      <pointLight ref={light} color="#5b9bff" intensity={3} distance={6.5} decay={2} />
    </group>
  );
}

/* ---------------- 장면 루트 ---------------- */

function SceneRoot() {
  const sky = useRef<THREE.Group>(null);
  const farParallax = useRef<THREE.Group>(null);
  const intro = useRef<THREE.Group>(null);
  const lines = useRef<(Line2 | null)[]>([]);
  const fx = useRef<Fx>({ reveal: 0, line: 0, ring: 0, awaken: 0 });
  const pointer = useRef({ x: 0, y: 0 });
  const { viewport } = useThree();

  const glow = useMemo(
    () => makeGlowTexture("rgba(255,255,255,0.95)", "rgba(255,255,255,0.34)", 0.24),
    [],
  );
  const sparkle = useMemo(() => makeSparkleTexture(), []);
  const dot = useMemo(() => makeStarDotTexture(), []);
  const milky = useMemo(() => makeMilkyWayTexture(), []);
  const coreGlow = useMemo(
    () => makeGlowTexture("rgba(255,216,170,0.5)", "rgba(255,190,130,0.14)", 0.2),
    [],
  );
  const spiralGalaxy = useMemo(() => makeSpiralGalaxyTexture(), []);
  const edgeGalaxy = useMemo(() => makeEdgeGalaxyTexture(), []);
  const dwarfGalaxy = useMemo(() => makeDwarfGalaxyTexture(), []);
  const nebulaTextures = useMemo(
    () => [
      makeNebulaTexture(3101, [30, 58, 138], [56, 189, 248]), // 딥블루 + 청록 액센트
      makeNebulaTexture(7207, [67, 56, 202], [129, 140, 248]), // 인디고 + 보라 액센트
    ],
    [],
  );

  useEffect(
    () => () => {
      [glow, sparkle, dot, milky, coreGlow, spiralGalaxy, edgeGalaxy, dwarfGalaxy, ...nebulaTextures].forEach(
        (texture) => texture.dispose(),
      );
    },
    [glow, sparkle, dot, milky, coreGlow, spiralGalaxy, edgeGalaxy, dwarfGalaxy, nebulaTextures],
  );

  useEffect(() => {
    const onMove = (event: PointerEvent) => {
      pointer.current.x = (event.clientX / window.innerWidth) * 2 - 1;
      pointer.current.y = (event.clientY / window.innerHeight) * 2 - 1;
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => window.removeEventListener("pointermove", onMove);
  }, []);

  useFrame((state, delta) => {
    const t = state.clock.elapsedTime;

    /* 인트로 타임라인:
       0.1s~1.9s  우주가 깨어난다 — 은하수·성운·은하가 어둠에서 떠오름 (1회성 단조증가)
       0.35s~3.55s 나침반자리 접근(줌인) → 후반에 점등 */
    fx.current.awaken = smoothstep(0, 1, clamp01((t - 0.1) / 1.8));
    const p = easeInOutCubic(clamp01((t - 0.35) / 3.2));
    fx.current.reveal = smoothstep(0.42, 0.88, p);
    fx.current.line = smoothstep(0.45, 1, p);
    fx.current.ring = smoothstep(0.78, 1, p);

    if (intro.current) {
      // 뒤(멀리)에서 다가오는 접근 — 별밭은 그대로 두어 깊이감을 만든다.
      // 인트로가 끝나면 값이 고정되어 더 이상 움직이지 않는다.
      intro.current.position.z = -2.4 * (1 - p);
      intro.current.scale.setScalar(0.62 + 0.38 * p);
    }

    /* 성좌선 그리기 — 모든 별을 차례차례 잇는 순차 draw-on */
    const sequence = fx.current.line * SEGMENTS.length;
    lines.current.forEach((line, i) => {
      if (!line) return;
      const segment = SEGMENTS[i];
      const progress = clamp01(sequence - i);
      const material = line.material as THREE.Material & {
        dashOffset: number;
        opacity: number;
      };
      material.dashOffset = segment.len * (1 - progress);
      material.opacity = 0.5 * progress;
    });

    /* 차등 패럴랙스 — 점 별밭은 손대지 않는다.
       1~2px 점을 미세하게 움직이면 픽셀 경계를 넘을 때마다 밝기가 변해
       반짝이는 것처럼 보이므로, 별밭은 완전히 고정한다.
       성좌(전경)와 배경 대형 요소(은하수·성운·은하)는 서로 반대 방향으로
       미세하게 반응해 공간의 부피를 만든다 — 전부 크고 부드러운 요소라
       움직여도 반짝임이 없고, 포인터가 멈추면 목표값에 스냅해 잔떨림도 없다. */
    const scroll = Math.min(window.scrollY, 700);
    const ease = Math.min(1, delta * 2);
    const settle = (current: number, target: number) =>
      Math.abs(target - current) < 0.0004 ? target : current + (target - current) * ease;

    const node = sky.current;
    if (node) {
      const targetY = pointer.current.x * 0.05;
      const targetX = pointer.current.y * 0.03 + scroll * 0.00022;
      node.rotation.y = settle(node.rotation.y, targetY);
      node.rotation.x = settle(node.rotation.x, targetX);
      node.position.y = scroll * -0.0008;
    }
    const far = farParallax.current;
    if (far) {
      // 배경은 전경의 약 1/3 진폭, 반대 부호 — 깊이 분리
      far.rotation.y = settle(far.rotation.y, pointer.current.x * -0.016);
      far.rotation.x = settle(far.rotation.x, pointer.current.y * -0.009);
    }
  });

  const wide = viewport.width > 6.2;
  const layoutScale = wide ? 0.92 : Math.max(0.55, viewport.width / 10.5);

  return (
    <group>
      {/* ── 배경 대형 요소 — 차등 패럴랙스 그룹 ──
          은하수·성운·은하는 크고 부드러운 텍스처라 미세하게 움직여도
          반짝임이 없다. 점 별밭은 절대 이 그룹에 넣지 않는다. */}
      <group ref={farParallax}>
        <MilkyWay milky={milky} coreGlow={coreGlow} fx={fx} />
        <Nebula textures={nebulaTextures} fx={fx} />
        <Galaxies spiral={spiralGalaxy} edge={edgeGalaxy} dwarf={dwarfGalaxy} fx={fx} />
      </group>

      {/* ── 완전히 고정된 별밭 ──
          어떤 애니메이션 그룹에도 넣지 않는다. 1~2px 점을 서브픽셀로
          움직이면 픽셀 경계를 넘을 때 밝기가 변해 반짝여 보인다. */}
      {/* 정보의 바다 — 5중 시차 별밭. 개수는 밀도×덮개면적으로 자동 산출.
          최심층은 '항성 먼지' — 거의 안 보이는 별 1만여 개가 무한한 깊이를 만든다. */}
      <StarLayer depth={12} density={6.0} size={0.016} opacity={0.55} seed={131} sprite={dot} dimExponent={4.5} brightnessBase={0.05} brightnessSpan={0.5} />
      <StarLayer depth={9} density={3.0} size={0.026} opacity={0.9} seed={11} sprite={dot} />
      <StarLayer depth={6.5} density={2.2} size={0.032} opacity={0.95} seed={29} sprite={dot} />
      <StarLayer depth={4} density={1.6} size={0.042} opacity={1} seed={73} sprite={dot} />
      <StarLayer depth={2.4} density={0.5} size={0.06} opacity={1} seed={97} sprite={dot} />
      <AnchorStars sprite={dot} />
      <FieldFlares sparkle={sparkle} />

      {/* ── 나침반자리만 인트로/전경 패럴랙스 대상 ── */}
      <group ref={sky}>
        <group position={wide ? [1.58, 0.1, 0] : [0, 0.35, -0.8]} scale={layoutScale}>
        <group ref={intro}>
          {SEGMENTS.map((segment, i) => (
            <Line
              key={`${segment.from}-${segment.to}`}
              ref={(el: Line2 | null) => {
                lines.current[i] = el;
              }}
              points={[segment.a, segment.b]}
              color="#5b9bff"
              lineWidth={1.15}
              transparent
              opacity={0}
              dashed
              dashSize={segment.len}
              gapSize={segment.len}
              dashScale={1}
            />
          ))}
          {STARS.filter((s) => s.id !== "alpha").map((star) => (
            <ConstellationStar key={star.id} star={star} glow={glow} sparkle={sparkle} fx={fx} />
          ))}
          <CompassAlpha glow={glow} sparkle={sparkle} fx={fx} />
        </group>
        </group>
      </group>
    </group>
  );
}


export default function HeroScene() {
  return (
    <Canvas
      dpr={[1, 1.75]}
      camera={{ position: [0, 0.2, 6.6], fov: 42 }}
      gl={{ alpha: true, antialias: true, powerPreference: "high-performance" }}
      style={{ pointerEvents: "none" }}
      aria-hidden="true"
    >
      <ambientLight intensity={0.4} />
      <pointLight position={[-6, 3, 2]} intensity={16} color="#3b82f6" decay={2} />
      <SceneRoot />
    </Canvas>
  );
}
