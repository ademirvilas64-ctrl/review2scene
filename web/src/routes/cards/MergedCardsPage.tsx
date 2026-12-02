import { Download } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { download, errorText } from "../../api/client";
import { useMergedCards, useStudyMarks } from "../../api/queries";
import CardBoard, { sourceLine } from "../../components/card/CardBoard";
import IdeaBoard from "../../components/idea/IdeaBoard";
import { useMarkActions } from "../../components/marks/MarkProvider";
import { idList } from "../../lib/urlState";

/**
 * 多研究合并查看（PLAN §7.10 v4.12）：研究库里勾了几个研究（v4.16 前是研究记录页），它们的场景卡汇在一起看，
 * 排列、筛选、勾选导出、标记都和单个研究的场景卡页一样，每张卡多一行来源。
 * 勾了哪几个研究记在网址里（/cards?studies=4,6,8），可以直接发给同事。
 * v4.15：出座舱 idea 的研究按 Idea 页的样子（10 个用车场景分组）排在上面，场景卡研究的卡排在下面，各按各的样子显示。
 */
export default function MergedCardsPage() {
  const [sp] = useSearchParams();
  const ids = useMemo(() => idList(sp.get("studies")), [sp]);
  const { data, isLoading, error } = useMergedCards(ids);
  const { data: marks } = useStudyMarks(ids);
  const actions = useMarkActions();
  const [selecting, setSelecting] = useState(false);
  const [busy, setBusy] = useState(false);
  const ideaItems = useMemo(() => (data?.items ?? []).filter((c) => c.kind === "idea"), [data]);
  const cardData = useMemo(
    () => (data ? { ...data, items: data.items.filter((c) => c.kind !== "idea"), total: data.items.filter((c) => c.kind !== "idea").length } : null),
    [data],
  );

  async function save(cards: number[], nickname: boolean, format: "xlsx" | "csv" | "json", kind: "cards" | "append") {
    if (busy) return;
    setBusy(true);
    try {
      await download("/api/merged/export", { studies: ids, cards, format, kind, nickname });
    } catch (e) {
      actions.notify(errorText(e), "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="page wide">
      <div className="section-head">
        <div>
          <p className="meta">
            <Link to="/">← 研究库</Link>
          </p>
          <h1>合并查看{data ? ` · ${data.total} 张` : ""}</h1>
          {data && (
            <p className="merged-studies">
              <span>{data.studies.length} 个研究：</span>
              {data.studies.map((s) => (
                <Link key={s.id} to={`/studies/${s.id}/${s.pipeline === "ideas" ? "ideas" : "cards"}`} title={sourceLine(s).title}>
                  {sourceLine(s).text}（{s.cards} {s.pipeline === "ideas" ? "条 idea" : "张"}）
                </Link>
              ))}
            </p>
          )}
        </div>
        {data && data.total > 0 && (
          <div className="head-actions">
            <button className={selecting ? "" : "secondary"} onClick={() => setSelecting(!selecting)}>
              <Download size={14} aria-hidden="true" /> {selecting ? "完成勾选" : "勾选导出"}
            </button>
          </div>
        )}
      </div>

      {(data?.deleted?.length ?? 0) > 0 && (
        <p className="warn-line">其中 {data!.deleted!.join("、")} 已删除，这里只显示其余的研究。</p>
      )}
      {ids.length === 0 && (
        <p className="hint">
          还没选研究。回首页的<Link to="/">研究库</Link>，点「多选合并查看」勾选两个以上的研究，再点底部的「合并查看」。
        </p>
      )}
      {isLoading && <p className="hint">加载中…</p>}
      {error && <div className="error-box">{errorText(error)}</div>}
      {data && data.total === 0 && <p className="hint">这几个研究都还没有场景卡。</p>}

      {data && (ideaItems.length > 0 || (data.topics?.length ?? 0) > 0) && (
        <IdeaBoard
          items={ideaItems}
          sceneOrder={data.scene_order}
          vehicles={data.vehicles}
          topics={data.topics ?? []}
          scope={`mi:${ids.join(",")}`}
          merged={data.studies.filter((s) => s.pipeline === "ideas")}
          selecting={selecting}
          marks={marks}
          renderExport={(cards, nickname) => (
            <>
              <button disabled={busy} onClick={() => void save(cards, nickname, "xlsx", "cards")}>导出 XLSX</button>
              <button className="secondary" disabled={busy} onClick={() => void save(cards, nickname, "csv", "cards")}>CSV</button>
              <button className="secondary" disabled={busy} onClick={() => void save(cards, nickname, "json", "cards")}>stories.json</button>
            </>
          )}
        />
      )}
      {cardData && cardData.total > 0 && ideaItems.length > 0 && <h2 className="merged-cards-title">场景卡（v4.14 及以前的研究）</h2>}
      {data && cardData && cardData.total > 0 && (
        <CardBoard
          data={cardData}
          scope={`m:${ids.join(",")}`}
          merged={data.studies.filter((s) => s.pipeline !== "ideas")}
          selecting={selecting}
          marks={marks}
          renderExport={(cards, nickname, evidence) => (
            <>
              <button disabled={busy} onClick={() => void save(cards, nickname, "xlsx", "cards")}>导出 XLSX</button>
              <button className="secondary" disabled={busy} onClick={() => void save(cards, nickname, "csv", "cards")}>CSV</button>
              <button className="secondary" disabled={busy} onClick={() => void save(cards, nickname, "json", "cards")}>stories.json</button>
              {evidence > 0 && (
                <button className="secondary" disabled={busy} onClick={() => void save(cards, nickname, "csv", "append")}>
                  追加证据清单 CSV（{evidence}）
                </button>
              )}
            </>
          )}
        />
      )}
    </main>
  );
}
