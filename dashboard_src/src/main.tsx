import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import App from "./App.tsx";
import { loadStats } from "./lib/companies";

// 집계만 먼저 받고 목록은 화면에서 한 쪽씩 가져온다 (기업이 수십만 개까지 늘기 때문)
void loadStats().then(() => {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
});
