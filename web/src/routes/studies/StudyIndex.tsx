import { Navigate, useLocation, useParams } from "react-router";
import { useStudyProgress } from "../../api/queries";
import { studyHome } from "../../lib/library";

/**
 * /studies/:id（v4.16 起没有单独的研究进度页）：做完的进 Idea（旧版进场景卡），进行中、出错的进主题总览（最上面是研究过程）。
 * 以前发出去的 /studies/:id?theme=…#experiences（主题总览跳体验原文）进「车主体验」并带上筛选。
 */
export default function StudyIndex() {
  const studyId = Number(useParams().id);
  const { search, hash } = useLocation();
  const { data, error } = useStudyProgress(studyId);
  if (error) return <main className="page"><div className="error-box">{(error as Error).message}</div></main>;
  if (hash === "#experiences" || new URLSearchParams(search).has("theme")) {
    return <Navigate to={`/studies/${studyId}/experiences${search}`} replace />;
  }
  if (!data) return <main className="page"><p className="hint">加载中…</p></main>;
  return <Navigate to={studyHome({ id: studyId, status: data.status, pipeline: data.pipeline ?? "cards" })} replace />;
}
