import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";
import { parseDrawer, withDrawer, withoutDrawer } from "../../lib/drawer";
import type { DetailState } from "../../lib/urlState";

/**
 * 列表页上的 Idea 抽屉（PLAN §7.11 v4.16），状态都在网址里：
 * 打开记一条历史（浏览器「后退」就是关掉）；换上一条 / 下一条、切页签不记历史；关掉时把抽屉从网址里去掉。
 */
export function useIdeaDrawer() {
  const [sp, setSp] = useSearchParams();
  const state = useMemo(() => parseDrawer(sp), [sp]);

  const open = useCallback(
    (no: string, detail?: DetailState) => setSp((prev) => withDrawer(prev, no, detail)),
    [setSp],
  );
  const go = useCallback(
    (no: string, detail?: DetailState) => setSp((prev) => withDrawer(prev, no, detail), { replace: true }),
    [setSp],
  );
  const setDetail = useCallback(
    (patch: Partial<DetailState>) =>
      setSp((prev) => {
        const cur = parseDrawer(prev);
        return withDrawer(prev, cur.idea, { ...cur.detail, ...patch });
      }, { replace: true }),
    [setSp],
  );
  const close = useCallback(() => setSp((prev) => withoutDrawer(prev), { replace: true }), [setSp]);

  return { idea: state.idea, detail: state.detail, open, go, setDetail, close };
}
