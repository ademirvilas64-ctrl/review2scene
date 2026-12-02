/**
 * Idea 详情抽屉（PLAN §7.11 v4.16）的网址状态：和所在列表的筛选写在同一个查询串里。
 * 例：/studies/12/ideas?dir=身心关怀&idea=R2S-12-05&tab=evidence&review=3088
 * 车型筛选两边都叫 veh，抽屉里的（口碑原文按车型看）改叫 dveh，免得和列表的车型筛选打架。
 */

import { DEFAULT_DETAIL, parseDetail, type DetailState } from "./urlState";

const DETAIL_KEYS = ["tab", "view", "node", "dveh", "review"] as const;
export const DRAWER_KEYS = ["idea", ...DETAIL_KEYS] as const;

export interface DrawerState {
  idea: string | null;
  detail: DetailState;
}

export function parseDrawer(sp: URLSearchParams): DrawerState {
  const idea = sp.get("idea");
  const detailSp = new URLSearchParams();
  for (const k of DETAIL_KEYS) {
    const v = sp.get(k);
    if (v !== null) detailSp.set(k === "dveh" ? "veh" : k, v);
  }
  return { idea: idea && idea.length <= 40 ? idea : null, detail: parseDetail(detailSp) };
}

export function withoutDrawer(sp: URLSearchParams): URLSearchParams {
  const next = new URLSearchParams(sp);
  for (const k of DRAWER_KEYS) next.delete(k);
  return next;
}

/** 在 sp（列表自己的筛选）上打开抽屉：idea 为空表示关掉。 */
export function withDrawer(sp: URLSearchParams, idea: string | null, detail: DetailState = DEFAULT_DETAIL): URLSearchParams {
  const next = withoutDrawer(sp);
  if (!idea) return next;
  next.set("idea", idea);
  if (detail.tab !== "card") next.set("tab", detail.tab);
  if (detail.view !== "support") next.set("view", detail.view);
  if (detail.node) next.set("node", detail.node);
  if (detail.veh !== null) next.set("dveh", String(detail.veh));
  if (detail.review !== null) next.set("review", String(detail.review));
  return next;
}

/** 列表换筛选时把抽屉带上（from：现在的查询串，into：新的列表查询串）。 */
export function keepDrawer(from: URLSearchParams, into: URLSearchParams): URLSearchParams {
  const state = parseDrawer(from);
  return withDrawer(into, state.idea, state.detail);
}

/** 打开某条 idea 的网址：所在研究的 Idea 页加抽屉。 */
export function ideaLink(studyId: number, no: string, detail: DetailState = DEFAULT_DETAIL): string {
  return `/studies/${studyId}/ideas?${withDrawer(new URLSearchParams(), no, detail)}`;
}
