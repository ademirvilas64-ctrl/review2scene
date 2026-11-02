/** TanStack Query：请求缓存、详情预取、证据列表按游标翻页（PLAN §10.4）。 */

import { useInfiniteQuery, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api } from "./client";
import type { CardDetail, CardList, EvidencePage, ReviewDetail, ThemeDetail, ThemeOverview } from "./types";

export const EVIDENCE_PAGE = 30;

export function useStudyCards(studyId: number) {
  return useQuery({
    queryKey: ["study-cards", studyId],
    queryFn: () => api<CardList>(`/api/studies/${studyId}/cards`),
  });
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
  view: "support" | "counter";
  node: string | null;
  veh: number | null;
}

function evidenceUrl(cardNo: string, f: EvidenceFilter, cursor: number): string {
  const sp = new URLSearchParams({ view: f.view, cursor: String(cursor), limit: String(EVIDENCE_PAGE) });
  if (f.node) sp.set("node", f.node);
  if (f.veh !== null) sp.set("vehicle", String(f.veh));
  return `/api/cards/${encodeURIComponent(cardNo)}/evidence?${sp}`;
}

function evidenceOptions(cardNo: string, f: EvidenceFilter) {
  return {
    queryKey: ["evidence", cardNo, f.view, f.node, f.veh] as const,
    queryFn: ({ pageParam }: { pageParam: number }) => api<EvidencePage>(evidenceUrl(cardNo, f, pageParam)),
    initialPageParam: 0,
    getNextPageParam: (last: EvidencePage) => last.next_cursor ?? undefined,
  };
}

export function useEvidence(cardNo: string, f: EvidenceFilter) {
  return useInfiniteQuery(evidenceOptions(cardNo, f));
}

/** 详情打开时预取第一页口碑摘要，切到"口碑原文"页签时不用等。 */
export function usePrefetchEvidence(cardNo: string) {
  const qc = useQueryClient();
  useEffect(() => {
    void prefetchEvidence(qc, cardNo);
  }, [qc, cardNo]);
}

export function prefetchEvidence(qc: QueryClient, cardNo: string) {
  return qc.prefetchInfiniteQuery(evidenceOptions(cardNo, { view: "support", node: null, veh: null }));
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
