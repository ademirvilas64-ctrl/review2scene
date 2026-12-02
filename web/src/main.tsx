import App from "./App";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter } from "react-router";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/cards.css";
import "./styles/detail.css";
import "./styles/evidence.css";
import "./styles/marks.css";
import "./styles/ideas.css";
import "./styles/home.css";
import "./styles/study.css";

// 返回、前进、刷新时的滚动位置由页面自己恢复（PLAN §7.3 v4.14），不让浏览器在内容还没画出来时乱滚
if ("scrollRestoration" in history) history.scrollRestoration = "manual";

const root = document.getElementById("root");
if (!root) throw new Error("缺少 #root 节点");

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false } },
});

createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
