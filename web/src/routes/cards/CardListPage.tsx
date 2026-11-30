import { Download } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { exportUrl, useStudyCards, useStudyMarks } from "../../api/queries";
import CardBoard from "../../components/card/CardBoard";
import IdeaBoard from "../../components/idea/IdeaBoard";
import StudyTabs from "../../components/StudyTabs";

/**
 * 场景卡列表（PLAN §7.3）；v4.15 起出座舱 idea 的研究是 Idea 页（§7.11）：10 个用车场景分组、展开收起，
 * 每条 idea 一个两栏长条（用户需求 | 解决方案），点进是草稿页。两种研究共用这一页的头部、标记、勾选导出。
 */
export default function CardListPage() {
  const studyId = Number(useParams().id);
  const { data, isLoading, error } = useStudyCards(studyId);
  const { data: marks } = useStudyMarks([studyId]);
  const [selecting, setSelecting] = useState(false);
  const stats = marks?.studies[String(studyId)];
  const ideas = data?.pipeline === "ideas";
  const unit = ideas ? "条" : "张";

  return (
    <main className="page wide">
      <div className="section-head">
        <div>
          <p className="meta">
            <Link to={`/studies/${studyId}`}>← 研究进度</Link>
          </p>
          <h1>{ideas ? "Idea" : "场景卡"}{data ? ` · ${data.total} ${unit}` : ""}</h1>
          {data && <p className="lead">研究 {data.study.short_id}</p>}
          <StudyTabs studyId={studyId} cardCount={data?.total} ideas={ideas} />
        </div>
        {data && data.total > 0 && (
          <div className="head-actions">
            {marks && stats && (
              <span className="mark-count" title={`每个研究最多标 ${marks.limit} ${unit}入库候选`}>
                已标记 <b>{stats.count}</b> / {marks.limit}
              </span>
            )}
            <button className={selecting ? "" : "secondary"} onClick={() => setSelecting(!selecting)}>
              <Download size={14} aria-hidden="true" /> {selecting ? "完成勾选" : "勾选导出"}
            </button>
          </div>
        )}
      </div>

      {isLoading && <p className="hint">加载中…</p>}
      {error && <div className="error-box">{(error as Error).message}</div>}
      {stats && stats.gone > 0 && (
        <p className="mark-alert">
          这个研究重算后有 {stats.gone} {unit}标记的{ideas ? " idea" : "卡"}不在了。
          <Link to={`/candidates?study=${studyId}&state=gone`}>到入库候选页看一下 →</Link>
        </p>
      )}
      {data && data.total === 0 && !(ideas && data.topics?.length) && (
        <p className="hint">
          {ideas
            ? "这个研究还没有 idea。写 idea 在抓取和抽取都结束后进行，可以回研究进度页看进展。"
            : "这个研究还没有场景卡。写卡在抓取和抽取都结束后进行，可以回研究进度页看进展。"}
        </p>
      )}

      {data && ideas && (data.total > 0 || (data.topics?.length ?? 0) > 0) && (
        <IdeaBoard
          items={data.items}
          sceneOrder={data.scene_order}
          vehicles={data.vehicles}
          topics={data.topics ?? []}
          notes={data.notes}
          scope={studyId}
          selecting={selecting}
          marks={marks}
          renderExport={(ids, nickname, evidence) => (
            <>
              <a className="button" href={exportUrl(studyId, "xlsx", ids, nickname)}>导出 XLSX</a>
              <a className="button secondary" href={exportUrl(studyId, "csv", ids, nickname)}>CSV</a>
              <a className="button secondary" href={exportUrl(studyId, "json", ids, nickname)}>stories.json</a>
              {evidence > 0 && (
                <a className="button secondary" href={exportUrl(studyId, "csv", ids, nickname, "append")}>
                  追加证据清单 CSV（{evidence}）
                </a>
              )}
            </>
          )}
        />
      )}

      {data && !ideas && data.total > 0 && (
        <CardBoard
          data={data}
          scope={studyId}
          selecting={selecting}
          marks={marks}
          renderExport={(ids, nickname, evidence) => (
            <>
              <a className="button" href={exportUrl(studyId, "xlsx", ids, nickname)}>导出 XLSX</a>
              <a className="button secondary" href={exportUrl(studyId, "csv", ids, nickname)}>CSV</a>
              <a className="button secondary" href={exportUrl(studyId, "json", ids, nickname)}>stories.json</a>
              {evidence > 0 && (
                <a className="button secondary" href={exportUrl(studyId, "csv", ids, nickname, "append")}>
                  追加证据清单 CSV（{evidence}）
                </a>
              )}
            </>
          )}
        />
      )}
    </main>
  );
}
