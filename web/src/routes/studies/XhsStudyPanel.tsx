/** 研究详情页的小红书部分（PLAN §5.2 v4.13）：进度、每个搜索词的效果、笔记清单（保留的、筛掉的都列出）。 */

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api/client";

export type XhsQuery = {
  id: number;
  vehicle: string;
  seq: number;
  word: string | null;
  query: string;
  status: "pending" | "done" | "failed" | "stopped";
  found: number;
  kept: number;
  in_cards: number;
  error: string | null;
};

export type XhsProgress = {
  queries: XhsQuery[];
  searched: number;
  candidates: number;
  fetched: number;
  kept: number;
  screened_out: number;
  not_fetched: number;
  pending: number;
  stopped: string | null;
};

type XhsNote = {
  note_id: string;
  vehicle: string;
  title: string;
  author: string;
  status: string;
  status_label: string;
  verdict: string | null;
  reason: string | null;
  queries: string[];
  url: string;
  date: string | null;
  review_id: number | null;
};

const QUERY_STATUS: Record<string, string> = { pending: "待搜", done: "已搜", failed: "没搜成", stopped: "停了没搜" };
const KEEP = "车主真实体验";

/** 笔记清单的筛选分组：模型判过的按判定，其余按处理到哪一步。 */
function groupOf(n: XhsNote): string {
  if (n.status === "kept" || n.status === "model_out") return n.verdict ?? n.status_label;
  if (n.status === "rule_out") return "规则筛掉";
  if (["over_cap", "stopped", "failed"].includes(n.status)) return "没取详情";
  return "处理中";
}

export function XhsProgressBlock({ xhs, running }: { xhs: XhsProgress; running: boolean }) {
  return (
    <section className="section">
      <h2>小红书</h2>
      <p className="hint">
        搜了 {xhs.searched}/{xhs.queries.length} 个词 · 候选 {xhs.candidates} 篇 · 筛掉 {xhs.screened_out} 篇 · 保留 {xhs.kept} 篇
        {xhs.not_fetched > 0 ? ` · 没取详情 ${xhs.not_fetched} 篇` : ""}
        {xhs.pending > 0 ? ` · 处理中 ${xhs.pending} 篇` : ""}
      </p>
      {xhs.stopped && (
        <p className="warn-line">
          小红书只抓到 {xhs.fetched} 篇，原因是：{xhs.stopped}。汽车之家照常出卡；想补齐可以处理好后重新发起一次研究，已抓的笔记不重抓。
        </p>
      )}
      <table className="result-table" style={{ marginTop: 8 }}>
        <thead>
          <tr><th>车型</th><th>搜索词</th><th>搜到</th><th>筛后留下</th><th>进了场景卡的体验</th><th>状态</th></tr>
        </thead>
        <tbody>
          {xhs.queries.map((q) => (
            <tr key={q.id}>
              <td className="meta">{q.vehicle}</td>
              <td>{q.query}</td>
              <td>{q.status === "done" ? q.found : "—"}</td>
              <td>{q.status === "done" ? q.kept : "—"}</td>
              <td>{q.status === "done" ? q.in_cards : "—"}</td>
              <td className={q.status === "failed" || q.status === "stopped" ? "fail" : "meta"} title={q.error ?? undefined}>
                {QUERY_STATUS[q.status] ?? q.status}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {running && <p className="meta">同一篇被几个词搜到只算一篇；「进了场景卡的体验」在出卡后才有数。</p>}
    </section>
  );
}

export function XhsNoteList({ studyId, running }: { studyId: number; running: boolean }) {
  const [group, setGroup] = useState("全部");
  const { data, error } = useQuery({
    queryKey: ["xhs-notes", studyId],
    queryFn: () => api<{ items: XhsNote[]; verdicts: string[] }>(`/api/xhs/studies/${studyId}/notes`),
    refetchInterval: running ? 10000 : false,
  });
  if (error) return <div className="error-box">{(error as Error).message}</div>;
  if (!data) return null;

  const counts = new Map<string, number>();
  for (const n of data.items) counts.set(groupOf(n), (counts.get(groupOf(n)) ?? 0) + 1);
  const order = [KEEP, ...data.verdicts.filter((v) => v !== KEEP), "规则筛掉", "没取详情", "处理中"];
  const groups = order.filter((g) => counts.has(g));
  const shown = group === "全部" ? data.items : data.items.filter((n) => groupOf(n) === group);

  return (
    <section className="section">
      <div className="section-head">
        <h2>小红书笔记 <span className="hint">（共 {data.items.length} 篇）</span></h2>
        <div className="chip-row">
          <button className={`chip${group === "全部" ? " on" : ""}`} onClick={() => setGroup("全部")}>全部</button>
          {groups.map((g) => (
            <button key={g} className={`chip${group === g ? " on" : ""}`} onClick={() => setGroup(g)}>
              {g === KEEP ? "保留" : g} {counts.get(g)}
            </button>
          ))}
        </div>
      </div>
      {data.items.length === 0 && <p className="hint">还没有搜到笔记。</p>}
      <table className="result-table">
        <thead><tr><th>标题</th><th>车型</th><th>发布</th><th>判定</th><th>理由</th><th /></tr></thead>
        <tbody>
          {shown.map((n) => (
            <tr key={`${n.vehicle}-${n.note_id}`}>
              <td>
                {n.title || <span className="meta">（无标题）</span>}
                <div className="meta">{n.author} · 搜索词：{n.queries.join("、")}</div>
              </td>
              <td className="meta">{n.vehicle}</td>
              <td className="meta">{n.date ?? ""}</td>
              <td className={n.status === "kept" ? "pass" : "meta"}>{n.status === "kept" ? "保留" : n.verdict ?? n.status_label}</td>
              <td className="meta">{n.reason ?? ""}</td>
              <td><a href={n.url} target="_blank" rel="noopener noreferrer">小红书原文 ↗</a></td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
