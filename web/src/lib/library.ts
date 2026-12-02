/**
 * 研究库（PLAN §10.3 v4.16）：一项研究一张卡片；同一组车型做过多次的叠成一张，露出最近做完的那次。
 * 进行中的研究不叠，单独一张，方便看进度；做完以后并进它那一叠。
 */

import type { StudySummary } from "../api/types";

export interface StudyStack {
  /** 露在外面的那次 */
  front: StudySummary;
  /** 同一组车型的其他几次，新的在前 */
  others: StudySummary[];
}

/** 车型标题：最多写 3 款，多了写「等 N 款」。 */
export function studyTitle(series: string[]): string {
  return series.length > 3 ? `${series.slice(0, 3).join(" · ")} 等 ${series.length} 款` : series.join(" · ");
}

function vehicleKey(s: StudySummary): string {
  return [...s.series_ids].sort((a, b) => a - b).join(",");
}

const isActive = (s: StudySummary) => s.status === "pending" || s.status === "running";

/** studies 按发起时间新的在前；结果按每叠里最新的一次排，新的在前。 */
export function stackStudies(studies: StudySummary[]): StudyStack[] {
  const stacks: StudyStack[] = [];
  const groups = new Map<string, StudySummary[]>();
  for (const s of studies) {
    if (isActive(s)) {
      stacks.push({ front: s, others: [] });
      continue;
    }
    const key = vehicleKey(s);
    const list = groups.get(key);
    if (list) list.push(s);
    else groups.set(key, [s]);
  }
  for (const list of groups.values()) {
    const front = list.find((s) => s.status === "done") ?? list[0];
    stacks.push({ front, others: list.filter((s) => s !== front) });
  }
  const newest = (st: StudyStack) =>
    Math.max(...[st.front, ...st.others].map((s) => new Date(s.created_at).getTime()));
  return stacks.sort((a, b) => newest(b) - newest(a));
}

/** 每款车被研究过几次（车型搜索结果里的「研究过 N 次」）。 */
export function studyCounts(studies: StudySummary[]): Map<number, number> {
  const counts = new Map<number, number>();
  for (const s of studies) for (const id of new Set(s.series_ids)) counts.set(id, (counts.get(id) ?? 0) + 1);
  return counts;
}

/** 点进一项研究去哪：做完的进 Idea（旧版进场景卡）；进行中、出错的进主题总览（最上面是研究过程，v4.17）。 */
export function studyHome(s: Pick<StudySummary, "id" | "status" | "pipeline">): string {
  if (s.status !== "done") return `/studies/${s.id}/themes`;
  return `/studies/${s.id}/${s.pipeline === "ideas" ? "ideas" : "cards"}`;
}
