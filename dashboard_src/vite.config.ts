import path from "path";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const basePath = process.env.VITE_BASE_PATH || "/";
const normalizedBasePath = basePath.endsWith("/") ? basePath : `${basePath}/`;

const apiProxy = { "/api": process.env.PYXIS_API_URL || "http://127.0.0.1:8000" };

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
  // npm run dev·preview에서 /api를 로컬 서버로 넘긴다 (빌드 결과에는 영향 없음)
  server: { proxy: apiProxy },
  preview: { proxy: apiProxy },
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
}));
