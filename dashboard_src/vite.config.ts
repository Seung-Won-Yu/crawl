import path from "path";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const basePath = process.env.VITE_BASE_PATH || "/";
const normalizedBasePath = basePath.endsWith("/") ? basePath : `${basePath}/`;

// Pretendard 웹폰트 + 파비콘 주입 (parcel 번들 경로는 postbuild.js가 담당)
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
  },
  // vite preview(dist 확인용)에서 /api를 로컬 FastAPI(:8000)로 넘긴다 — 빌드 결과물에는 영향 없음
  preview: {
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
}));
