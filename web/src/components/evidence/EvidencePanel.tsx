import { useCallback, useEffect } from "react";
import { useEvidence } from "../../api/queries";
import type { CardDetail } from "../../api/types";
import { isTyping } from "../../lib/keys";
import type { DetailState } from "../../lib/urlState";
import EvidenceList from "./EvidenceList";
import Legend from "./Legend";
import ReviewReader from "./ReviewReader";

/**
 * "口碑原文"页签（PLAN §7.5）：支撑 / 反向声音切换，按拆招节点、车型筛选；左边口碑列表，右边阅读器。
 * J / K 在口碑之间切换；所选口碑、节点、车型都写进链接。
 */
export default function EvidencePanel({
  card,
  studyId,
  state,
  setState,
}: {
  card: CardDetail;
  studyId: number;
  state: DetailState;
  setState: (patch: Partial<DetailState>, replace?: boolean) => void;
}) {
  const query = useEvidence(card.no, { view: state.view, node: state.node, veh: state.veh });
  const items = query.data?.pages.flatMap((p) => p.items) ?? [];
  const first = query.data?.pages[0];
  const counter = state.view === "counter";
  // 座舱 idea（v4.15）：另一个页签是「也支持这一点的评价」，不是反向声音；节点是时刻、卡在哪、怎么变通、原话
  const idea = card.kind === "idea";
  const evaluation = state.view === "evaluation";
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = query;

  const loadMore = useCallback(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);

  // 没选口碑时默认选第一条。从别的卡"这条口碑还支撑"跳过来的口碑即使不在已加载的几页里，阅读器也按 id 直接打开
  const firstId = items[0]?.review_id ?? null;
  useEffect(() => {
    if (firstId !== null && state.review === null) setState({ review: firstId }, true);
  }, [firstId, state.review, setState]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isTyping(e) || !items.length) return;
      const i = items.findIndex((it) => it.review_id === state.review);
      if (e.key === "j" || e.key === "J") {
        if (i < items.length - 1) setState({ review: items[i + 1].review_id }, true);
        else loadMore();
      }
      if ((e.key === "k" || e.key === "K") && i > 0) setState({ review: items[i - 1].review_id }, true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [items, state.review, setState, loadMore]);

  return (
    <div className="ev-panel">
      <div className="ev-bar">
        {idea ? (
          <div className="seg" role="group" aria-label="车主原声或评价">
            <button className={evaluation ? "" : "on"} onClick={() => setState({ view: "support", node: null, review: null })}>
              车主原声 {card.review_count}
            </button>
            <button
              className={evaluation ? "on" : ""}
              onClick={() => setState({ view: "evaluation", node: null, review: null })}
              disabled={!card.idea?.eval_count}
            >
              也支持这一点的评价 {card.idea?.eval_count ?? 0}
            </button>
          </div>
        ) : (
          <div className="seg" role="group" aria-label="支撑或反向">
            <button
              className={counter ? "" : "on"}
              onClick={() => setState({ view: "support", node: null, review: null })}
            >
              支持 {card.review_count}
            </button>
            <button
              className={counter ? "on" : ""}
              onClick={() => setState({ view: "counter", node: null, review: null })}
              disabled={card.counter_count === 0}
            >
              反向声音 {card.counter_count}
            </button>
          </div>
        )}
        {!counter && !evaluation && first && (
          <div className="chip-row" role="group" aria-label="按拆招节点筛选">
            <span className="chip-label">{idea ? "原话" : "拆招"}</span>
            <button className={`chip${state.node ? "" : " on"}`} onClick={() => setState({ node: null, review: null }, true)}>
              全部
            </button>
            {first.facets.nodes.map((n) => (
              <button
                key={n.key}
                className={`chip${state.node === n.key ? " on" : ""}`}
                onClick={() => setState({ node: n.key, review: null }, true)}
              >
                {n.label} {n.reviews}
              </button>
            ))}
          </div>
        )}
        {first && first.facets.vehicles.length > 0 && (
          <div className="chip-row" role="group" aria-label="按车型筛选">
            <span className="chip-label">车型</span>
            <button className={`chip${state.veh === null ? " on" : ""}`} onClick={() => setState({ veh: null, review: null }, true)}>
              全部
            </button>
            {first.facets.vehicles.map((v) => (
              <button
                key={v.series_id}
                className={`chip${state.veh === v.series_id ? " on" : ""}`}
                onClick={() => setState({ veh: v.series_id, review: null }, true)}
              >
                {v.name} {v.reviews}
              </button>
            ))}
          </div>
        )}
      </div>
      <Legend counter={counter} />
      {query.isLoading && <p className="hint">加载口碑…</p>}
      {query.error && <div className="error-box">{(query.error as Error).message}</div>}
      {first && first.total === 0 && <p className="hint">当前筛选下没有口碑。</p>}
      {items.length > 0 && (
        <div className="ev-main">
          <div className="ev-left">
            <p className="meta">共 {first?.total ?? 0} 条口碑</p>
            <EvidenceList
              items={items}
              selected={state.review}
              active={state.node}
              counter={counter}
              hasMore={!!hasNextPage}
              loading={isFetchingNextPage}
              onSelect={(rid) => setState({ review: rid }, true)}
              onLoadMore={loadMore}
            />
          </div>
          <div className="ev-reader">
            {state.review !== null ? (
              <ReviewReader reviewId={state.review} cardNo={card.no} studyId={studyId} active={state.node} />
            ) : (
              <p className="hint">左边选一条口碑查看原文。</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
