/** TanStack Query：请求缓存、详情预取、证据列表按游标翻页（PLAN §10.4）。 */

import { keepPreviousData, useInfiniteQuery, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api } from "./client";
import type {
  CandidatePage,
  CardDetail,
  CardList,
  DeletePreviewItem,
  EvidencePage,
  FilteredVoices,
  MergedCardList,
  PlatformStatus,
  ReviewDetail,
  StudyMarks,
  StudyBrief,
  StudyProgress,
  StudySummary,
  ThemeDetail,
  ThemeOverview,
  VehicleSearch,
  XhsAccount,
} from "./types";

export const EVIDENCE_PAGE = 30;

export function useStudyCards(studyId: number) {
  return useQuery({
    queryKey: ["study-cards", studyId],
    queryFn: () => api<CardList>(`/api/studies/${studyId}/cards`),
  });
}

/** 被挡在外面的原声（v4.15）：研究进度页点开「已过滤」时才取。 */
export function useFiltered(studyId: number, enabled: boolean) {
  return useQuery({
    queryKey: ["filtered", studyId],
    queryFn: () => api<FilteredVoices>(`/api/studies/${studyId}/filtered`),
    enabled,
  });
}

/** 改座舱 idea 的 3.0 方向（v4.15）：谁都能改，按 idea 身份记。 */
export async function setIdeaDirection(cardNo: string, direction: string, by: string): Promise<{ direction: string }> {
  return api(`/api/cards/${encodeURIComponent(cardNo)}/direction`, { method: "POST", body: { direction, by } });
}

export function useThemes(studyId: number) {
  return useQuery({
    queryKey: ["themes", studyId],
    queryFn: () => api<ThemeOverview>(`/api/studies/${studyId}/themes`),
  });
}

export function useThemeDetail(studyId: number, theme: string) {
  return useQuery({
    queryKey: ["theme", studyId, theme],
    queryFn: () => api<ThemeDetail>(`/api/studies/${studyId}/theme?${new URLSearchParams({ name: theme })}`),
  });
}

export function useCard(cardNo: string) {
  return useQuery({
    queryKey: ["card", cardNo],
    queryFn: () => api<CardDetail>(`/api/cards/${encodeURIComponent(cardNo)}`),
  });
}

export interface EvidenceFilter {
  view: "support" | "counter" | "evaluation";
  node: string | null;
  veh: number | null;
}

/** Idea 抽屉里的口碑原文一次铺 10 条（v4.17） */
export const IDEA_EVIDENCE_PAGE = 10;

function evidenceUrl(cardNo: string, f: EvidenceFilter, cursor: number, limit: number): string {
  const sp = new URLSearchParams({ view: f.view, cursor: String(cursor), limit: String(limit) });
  if (f.node) sp.set("node", f.node);
  if (f.veh !== null) sp.set("vehicle", String(f.veh));
  return `/api/cards/${encodeURIComponent(cardNo)}/evidence?${sp}`;
}

function evidenceOptions(cardNo: string, f: EvidenceFilter, limit = EVIDENCE_PAGE) {
  return {
    queryKey: ["evidence", cardNo, f.view, f.node, f.veh, limit] as const,
    queryFn: ({ pageParam }: { pageParam: number }) => api<EvidencePage>(evidenceUrl(cardNo, f, pageParam, limit)),
    initialPageParam: 0,
    getNextPageParam: (last: EvidencePage) => last.next_cursor ?? undefined,
  };
}

export function useEvidence(cardNo: string, f: EvidenceFilter, limit = EVIDENCE_PAGE, enabled = true) {
  return useInfiniteQuery({ ...evidenceOptions(cardNo, f, limit), enabled });
}

/** 详情打开时预取第一页口碑摘要，切到"口碑原文"页签时不用等。 */
export function usePrefetchEvidence(cardNo: string) {
  const qc = useQueryClient();
  useEffect(() => {
    void prefetchEvidence(qc, cardNo);
  }, [qc, cardNo]);
}

export function prefetchEvidence(qc: QueryClient, cardNo: string, limit = EVIDENCE_PAGE) {
  return qc.prefetchInfiniteQuery(evidenceOptions(cardNo, { view: "support", node: null, veh: null }, limit));
}

export function useReview(reviewId: number | null, cardNo: string) {
  return useQuery({
    queryKey: ["review", reviewId, cardNo],
    queryFn: () => api<ReviewDetail>(`/api/reviews/${reviewId}?card=${encodeURIComponent(cardNo)}`),
    enabled: reviewId !== null,
  });
}

export function exportUrl(
  studyId: number,
  format: "csv" | "xlsx" | "json",
  cardIds: number[],
  nickname: boolean,
  kind: "cards" | "append" = "cards",
): string {
  const sp = new URLSearchParams({ format, kind, cards: cardIds.join(","), nickname: String(nickname) });
  return `/api/studies/${studyId}/export?${sp}`;
}

/** 标记是大家共用的一份：每 30 秒同步一次，切回窗口时也同步（PLAN §7.9 v4.12）。 */
const LIVE = { refetchInterval: 30_000, refetchOnWindowFocus: true } as const;

/** 这几个研究里已标记的卡（卡面、详情页的书签用）。 */
export function useStudyMarks(studyIds: number[]) {
  const ids = studyIds.join(",");
  return useQuery({
    queryKey: ["marks", "by-study", ids],
    queryFn: () => api<StudyMarks>(`/api/marks/by-study?studies=${ids}`),
    enabled: studyIds.length > 0,
    ...LIVE,
  });
}

/** 顶部导航上的数字：一共标了多少张、有几张需要看一下。 */
export function useMarkSummary() {
  return useQuery({
    queryKey: ["marks", "summary"],
    queryFn: () => api<{ total: number; attention: number }>("/api/marks/summary"),
    ...LIVE,
  });
}

/** 入库候选：筛选排序在服务器上做，每批 100 行，滚到底接着取。search 形如 "?veh=1&sort=reviews" 或 ""。 */
export function useCandidates(search: string) {
  return useInfiniteQuery({
    queryKey: ["marks", "list", search],
    queryFn: ({ pageParam }) => {
      const sp = new URLSearchParams(search);
      if (pageParam) sp.set("cursor", String(pageParam));
      const query = sp.toString();
      return api<CandidatePage>(`/api/marks${query ? `?${query}` : ""}`);
    },
    initialPageParam: 0,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    placeholderData: (previous) => previous,
    // 定时同步会把已经取过的每一批都重取一遍：滚得深了（超过 3 批）就只在切回窗口时同步
    refetchInterval: (query) => ((query.state.data?.pages.length ?? 0) > 3 ? false : LIVE.refetchInterval),
    refetchOnWindowFocus: true,
  });
}

/** 多研究合并查看（PLAN §7.10 v4.12）。 */
export function useMergedCards(studyIds: number[]) {
  const ids = studyIds.join(",");
  return useQuery({
    queryKey: ["merged-cards", ids],
    queryFn: () => api<MergedCardList>(`/api/merged/cards?studies=${ids}`),
    enabled: studyIds.length > 0,
  });
}

/** 小红书账号状态、今日额度、搜索词表（设置页、发起研究页共用）。 */
export function useXhsAccount() {
  return useQuery({
    queryKey: ["xhs-account"],
    queryFn: () => api<XhsAccount>("/api/xhs/account"),
  });
}

/** 车型搜索（v4.14）：输入停下就搜，换关键词时先留着上一次的结果，不闪。 */
export function useVehicleSearch(q: string) {
  return useQuery({
    queryKey: ["vehicle-search", q],
    queryFn: () => api<VehicleSearch>(`/api/vehicles/search?${new URLSearchParams({ q })}`),
    enabled: q.length > 0,
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  });
}

/** 研究库（v4.16）：有进行中的研究时每 5 秒刷新一次，卡片上的进度跟着走。 */
export function useStudies() {
  return useQuery({
    queryKey: ["studies"],
    queryFn: () => api<StudySummary[]>("/api/studies"),
    refetchInterval: (q) => (q.state.data?.some((s) => s.status === "pending" || s.status === "running") ? 5000 : false),
  });
}

/** 一项研究的进度（结果页页头、研究过程页签共用）：做完以前每 3 秒刷新。 */
export function useStudyProgress(studyId: number) {
  return useQuery({
    queryKey: ["progress", studyId],
    queryFn: () => api<StudyProgress>(`/api/studies/${studyId}/progress`),
    refetchInterval: (q) => (q.state.data && ["done", "failed"].includes(q.state.data.status) ? false : 3000),
  });
}

/** 运行状态（v4.16）：所有人可看。 */
export function useStatus() {
  return useQuery({
    queryKey: ["status"],
    queryFn: () => api<PlatformStatus>("/api/status"),
    refetchInterval: 30_000,
  });
}

/** 最近删除（v4.18）：3 天以内删掉的研究。 */
export function useDeletedStudies() {
  return useQuery({
    queryKey: ["studies", "deleted"],
    queryFn: () => api<{ items: StudyBrief[]; restore_days: number }>("/api/studies/deleted"),
  });
}

export function deletePreview(ids: number[]) {
  return api<{ items: DeletePreviewItem[]; restore_days: number }>("/api/studies/delete-preview", {
    method: "POST", body: { ids },
  });
}

export function deleteStudies(ids: number[], name: string, code: string) {
  return api<{ deleted: number[]; restore_days: number }>("/api/studies/delete", {
    method: "POST", body: { ids, name, code },
  });
}

export function restoreStudies(ids: number[]) {
  return api<{ restored: number[] }>("/api/studies/restore", { method: "POST", body: { ids } });
}

/** 删除、恢复以后要重取的：研究库、搜索、最近删除、入库候选、运行状态、车型搜索的「研究过」 */
export function refreshAfterTrash(qc: QueryClient) {
  for (const key of ["studies", "study-search", "marks", "status", "vehicle-search", "progress", "merged-cards"]) {
    void qc.invalidateQueries({ queryKey: [key] });
  }
}

/** 研究库搜索（v4.14）：返回对上的研究 id。 */
export function useStudySearch(q: string) {
  return useQuery({
    queryKey: ["study-search", q],
    queryFn: () => api<{ ids: number[]; total: number }>(`/api/studies/search?${new URLSearchParams({ q })}`),
    enabled: q.length > 0,
    placeholderData: keepPreviousData,
  });
}
