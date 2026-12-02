/** 标记操作（PLAN §7.9 v4.12）：标记、取消与撤销、第一次标记时问称呼（发起研究时填过发起人的不再问，v4.16）、底部提示条。
 *  标记存在平台数据库里，这里不做本地状态：每次操作后重新取一遍，所有页面看到的是同一份。 */

import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";

import { api, errorText } from "../../api/client";
import type { MarkResult } from "../../api/types";
import { NAME_MAX, markerLabel, operatorAsked, operatorCode, operatorName, setOperatorName } from "../../lib/operator";

type Target = { markIds?: number[]; cardIds?: number[] };

interface MarkApi {
  /** 这台浏览器的称呼（没填是空串）和显示用的名字 */
  name: string;
  label: string;
  mark: (cardIds: number[]) => Promise<void>;
  unmark: (target: Target) => Promise<void>;
  /** 重算后的变化提示点「知道了」 */
  ack: (markIds: number[]) => Promise<void>;
  editName: () => void;
  /** 发起研究时填的发起人就是这个称呼（v4.16）：记下来，标记时不再问 */
  saveName: (name: string) => void;
  notify: (text: string, tone?: "info" | "error") => void;
}

const MarkContext = createContext<MarkApi | null>(null);

export function useMarkActions(): MarkApi {
  const value = useContext(MarkContext);
  if (!value) throw new Error("useMarkActions 要在 MarkProvider 里面用");
  return value;
}

type Toast = { key: number; text: string; tone: "info" | "error"; undo?: number[] };
type Asking = { pending: number[] | null };

const UNDO_MS = 10_000;
const NOTE_MS = 6_000;

export default function MarkProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [name, setName] = useState(operatorName);
  const [asking, setAsking] = useState<Asking | null>(null);
  const [draft, setDraft] = useState("");
  const [toast, setToast] = useState<Toast | null>(null);
  const seq = useRef(0);

  const refresh = useCallback(() => queryClient.invalidateQueries({ queryKey: ["marks"] }), [queryClient]);

  const notify = useCallback((text: string, tone: "info" | "error" = "info", undo?: number[]) => {
    seq.current += 1;
    setToast({ key: seq.current, text, tone, undo });
  }, []);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), toast.undo ? UNDO_MS : NOTE_MS);
    return () => clearTimeout(timer);
  }, [toast]);

  const send = useCallback(
    async (cardIds: number[]) => {
      try {
        const result = await api<MarkResult>("/api/marks", {
          method: "POST",
          body: { card_ids: cardIds, name: operatorName(), code: operatorCode() },
        });
        if (result.rejected.length > 0) {
          const where =
            cardIds.length === 1 ? "这个研究" : result.full_studies.map((s) => s.short_id).join("、");
          const missed = cardIds.length === 1 ? "" : `（${result.rejected.length} 张没标上）`;
          notify(`${where}已经标了 ${result.limit} 张，先取消几张${missed}`, "error");
        } else if (cardIds.length > 1) {
          const already = result.already.length > 0 ? `，另有 ${result.already.length} 张之前已标记` : "";
          notify(`已标记 ${result.marked.length} 张${already}`);
        }
      } catch (error) {
        notify(errorText(error), "error");
      } finally {
        await refresh();
      }
    },
    [notify, refresh],
  );

  const mark = useCallback(
    async (cardIds: number[]) => {
      if (cardIds.length === 0) return;
      if (!operatorAsked()) {
        // 第一次标记：先问一次称呼，填完或跳过后再标
        setDraft("");
        setAsking({ pending: cardIds });
        return;
      }
      await send(cardIds);
    },
    [send],
  );

  const restore = useCallback(
    async (markIds: number[]) => {
      setToast(null);
      try {
        const result = await api<{ restored: number[]; rejected: number[]; limit: number }>("/api/marks/restore", {
          method: "POST",
          body: { mark_ids: markIds },
        });
        if (result.rejected.length > 0) {
          notify(`有 ${result.rejected.length} 张没恢复：研究已经标满 ${result.limit} 张`, "error");
        } else if (result.restored.length < markIds.length) {
          notify("有标记没能恢复，可以重新标一次", "error");
        }
      } catch (error) {
        notify(errorText(error), "error");
      } finally {
        await refresh();
      }
    },
    [notify, refresh],
  );

  const unmark = useCallback(
    async ({ markIds = [], cardIds = [] }: Target) => {
      if (markIds.length === 0 && cardIds.length === 0) return;
      try {
        const result = await api<{ removed: number[] }>("/api/marks/remove", {
          method: "POST",
          body: { mark_ids: markIds, card_ids: cardIds },
        });
        if (result.removed.length > 0) {
          const count = result.removed.length > 1 ? `（${result.removed.length} 张）` : "";
          notify(`已取消标记${count}`, "info", result.removed);
        }
      } catch (error) {
        notify(errorText(error), "error");
      } finally {
        await refresh();
      }
    },
    [notify, refresh],
  );

  const ack = useCallback(
    async (markIds: number[]) => {
      if (markIds.length === 0) return;
      try {
        await api("/api/marks/ack", { method: "POST", body: { mark_ids: markIds } });
      } catch (error) {
        notify(errorText(error), "error");
      } finally {
        await refresh();
      }
    },
    [notify, refresh],
  );

  const editName = useCallback(() => {
    setDraft(operatorName());
    setAsking({ pending: null });
  }, []);

  const saveName = useCallback((value: string) => {
    setOperatorName(value);
    setName(operatorName());
  }, []);

  function settle(value: string) {
    const pending = asking?.pending ?? null;
    setOperatorName(value);
    setName(operatorName());
    setAsking(null);
    if (pending) void send(pending);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    settle(draft);
  }

  const value = useMemo<MarkApi>(
    () => ({ name, label: markerLabel(name, operatorCode()), mark, unmark, ack, editName, saveName, notify }),
    [name, mark, unmark, ack, editName, saveName, notify],
  );

  return (
    <MarkContext.Provider value={value}>
      {children}
      {asking && (
        <div
          className="mark-overlay"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setAsking(null);
          }}
          onKeyDown={(event) => {
            // 详情页也在听 Esc（返回列表）：弹层开着时只关弹层
            event.stopPropagation();
            if (event.key === "Escape") setAsking(null);
          }}
        >
          <form className="mark-dialog" role="dialog" aria-modal="true" aria-labelledby="mark-name-title" onSubmit={submit}>
            <h2 id="mark-name-title">怎么称呼你</h2>
            <p className="meta">
              {asking.pending
                ? "标记会写上是谁标的，方便大家协作。可以填名字，也可以跳过；这台浏览器会记住，不再问。"
                : "改了以后，之后新标的卡用新称呼；已经标过的不变。留空就是不署名。"}
            </p>
            <input
              autoFocus
              value={draft}
              maxLength={NAME_MAX}
              placeholder="例如：张三"
              aria-label="称呼"
              onChange={(event) => setDraft(event.target.value)}
            />
            <p className="meta">不填的话显示成「{markerLabel("", operatorCode())}」，后面四位是这台浏览器的随机代号。</p>
            <div className="mark-dialog-actions">
              {asking.pending ? (
                <button type="button" className="secondary" onClick={() => settle("")}>跳过</button>
              ) : (
                <button type="button" className="secondary" onClick={() => setAsking(null)}>取消</button>
              )}
              <button type="submit">{asking.pending ? "确定并标记" : "保存"}</button>
            </div>
          </form>
        </div>
      )}
      {toast && (
        <div className={`mark-toast${toast.tone === "error" ? " error" : ""}`} role="status" key={toast.key}>
          <span>{toast.text}</span>
          {toast.undo && (
            <button type="button" className="mark-toast-undo" onClick={() => void restore(toast.undo ?? [])}>撤销</button>
          )}
          <button type="button" className="mark-toast-close" aria-label="关闭提示" onClick={() => setToast(null)}>×</button>
        </div>
      )}
    </MarkContext.Provider>
  );
}
