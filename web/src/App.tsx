import { Navigate, Route, Routes, useLocation, useParams, useSearchParams } from "react-router";

import MarkProvider from "./components/marks/MarkProvider";
import ScrollManager from "./components/ScrollManager";
import TopBar from "./components/TopBar";
import Home from "./routes/Home";
import NotFound from "./routes/NotFound";
import CandidatesPage from "./routes/candidates/CandidatesPage";
import CardDetailPage from "./routes/cards/CardDetailPage";
import CardListPage from "./routes/cards/CardListPage";
import MergedCardsPage from "./routes/cards/MergedCardsPage";
import SettingsPage from "./routes/settings/SettingsPage";
import ExperiencesPage from "./routes/studies/ExperiencesPage";
import StudyIndex from "./routes/studies/StudyIndex";
import ThemesPage from "./routes/studies/ThemesPage";

/** 旧的研究记录页（/studies?q=）并进首页的研究库（v4.16） */
function OldStudyList() {
  const [sp] = useSearchParams();
  const q = sp.get("q");
  return <Navigate to={q ? `/?${new URLSearchParams({ q })}` : "/"} replace />;
}

/** 旧的发起研究页（/studies/new?q=）并进首页：关键词带进车型搜索框（v4.16） */
function OldNewStudy() {
  const [sp] = useSearchParams();
  const q = sp.get("q");
  return <Navigate to={q ? `/?${new URLSearchParams({ start: q })}` : "/"} replace />;
}

/** 研究过程页（v4.16）并进主题总览最上面（v4.17），#filtered 带过去 */
function OldProcess() {
  const { id } = useParams();
  const { hash } = useLocation();
  return <Navigate to={`/studies/${id}/themes${hash}`} replace />;
}

export default function App() {
  return (
    <MarkProvider>
      <ScrollManager />
      <TopBar />
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/studies" element={<OldStudyList />} />
        <Route path="/studies/new" element={<OldNewStudy />} />
        <Route path="/studies/:id" element={<StudyIndex />} />
        {/* 研究过程并进主题总览（v4.17） */}
        <Route path="/studies/:id/process" element={<OldProcess />} />
        <Route path="/studies/:id/experiences" element={<ExperiencesPage />} />
        <Route path="/studies/:id/themes" element={<ThemesPage />} />
        <Route path="/studies/:id/cards" element={<CardListPage />} />
        <Route path="/studies/:id/cards/:cardNo" element={<CardDetailPage />} />
        {/* 出座舱 idea 的研究（v4.15）：Idea 页和场景卡共用页面组件；详情是 Idea 页的右侧抽屉（v4.16），旧链接跳过去 */}
        <Route path="/studies/:id/ideas" element={<CardListPage />} />
        <Route path="/studies/:id/ideas/:cardNo" element={<CardDetailPage />} />
        <Route path="/cards" element={<MergedCardsPage />} />
        <Route path="/candidates" element={<CandidatesPage />} />
        <Route path="/settings" element={<Navigate to="/settings/status" replace />} />
        <Route path="/settings/:tab" element={<SettingsPage />} />
        {/* 平台检测并进设置的运行状态（v4.16） */}
        <Route path="/probe" element={<Navigate to="/settings/status" replace />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </MarkProvider>
  );
}
