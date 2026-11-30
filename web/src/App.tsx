import { Route, Routes } from "react-router";

import MarkProvider from "./components/marks/MarkProvider";
import ScrollManager from "./components/ScrollManager";
import TopBar from "./components/TopBar";
import Home from "./routes/Home";
import NotFound from "./routes/NotFound";
import CandidatesPage from "./routes/candidates/CandidatesPage";
import MergedCardsPage from "./routes/cards/MergedCardsPage";
import ProbePage from "./routes/probe/ProbePage";
import SettingsPage from "./routes/settings/SettingsPage";
import CardDetailPage from "./routes/cards/CardDetailPage";
import CardListPage from "./routes/cards/CardListPage";
import NewStudyPage from "./routes/studies/NewStudyPage";
import StudyListPage from "./routes/studies/StudyListPage";
import StudyDetailPage from "./routes/studies/StudyDetailPage";
import ThemesPage from "./routes/studies/ThemesPage";

export default function App() {
  return (
    <MarkProvider>
      <ScrollManager />
      <TopBar />
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/studies" element={<StudyListPage />} />
        <Route path="/studies/new" element={<NewStudyPage />} />
        <Route path="/studies/:id" element={<StudyDetailPage />} />
        <Route path="/studies/:id/themes" element={<ThemesPage />} />
        <Route path="/studies/:id/cards" element={<CardListPage />} />
        <Route path="/studies/:id/cards/:cardNo" element={<CardDetailPage />} />
        {/* 出座舱 idea 的研究（v4.15）：Idea 页和草稿页，和场景卡共用页面组件 */}
        <Route path="/studies/:id/ideas" element={<CardListPage />} />
        <Route path="/studies/:id/ideas/:cardNo" element={<CardDetailPage />} />
        <Route path="/cards" element={<MergedCardsPage />} />
        <Route path="/candidates" element={<CandidatesPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/probe" element={<ProbePage />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </MarkProvider>
  );
}
