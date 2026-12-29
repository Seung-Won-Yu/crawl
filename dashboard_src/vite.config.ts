import path from "path";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const basePath = process.env.VITE_BASE_PATH || "/";
const normalizedBasePath = basePath.endsWith("/") ? basePath : `${basePath}/`;

// xfwd: 다른 컴퓨터에서 온 요청인지 서버가 알 수 있게 원래 주소를 함께 넘긴다
const apiProxy = {
  "/api": { target: process.env.PYXIS_API_URL || "http://127.0.0.1:8000", xfwd: true },
};

// Pretendard 웹폰트와 파비콘을 넣는다
function pretendardFont(): Plugin {
  return {
    name: "inject-head-extras",
    transformIndexHtml: () => [
      {
        tag: "link",
        attrs: { rel: "icon", type: "image/svg+xml", href: `${normalizedBasePath}favicon.svg` },
        injectTo: "head",
      },
      {
        tag: "link",
        attrs: { rel: "preconnect", href: "https://cdn.jsdelivr.net", crossorigin: "anonymous" },
        injectTo: "head",
      },
      {
        tag: "link",
        attrs: {
          rel: "stylesheet",
          href: "https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css",
          // 글꼴 주소가 막힌 사내망에서도 화면이 먼저 뜨도록 기다리지 않는다
          media: "print",
          onload: "this.media='all'",
        },
        injectTo: "head",
      },
    ],
  };
}

export default defineConfig(({ mode }) => ({
  base: normalizedBasePath,
  plugins: [react(), pretendardFont()],
  build: {
    outDir: mode === "static" ? "dist-static" : "dist",
    // 한 파일로 둔다. 화면별로 나눠 재 보니 첫 화면이 0.1초에서 0.4초로 늦어졌다
    chunkSizeWarningLimit: 700,
  },
  // npm run dev·preview에서 /api를 로컬 서버로 넘긴다 (빌드 결과에는 영향 없음)
  server: { proxy: apiProxy },
  preview: { proxy: apiProxy },
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "./src"),
    },
  },
}));
