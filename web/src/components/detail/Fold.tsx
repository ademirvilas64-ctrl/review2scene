import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { usePref } from "../../lib/prefs";

/**
 * 详情页里可以收起的一块（PLAN §7.4 v4.14）：产品方案、背景信息、导出默认收起；
 * 展开、收起记在这台浏览器上，打开别的卡也一样。标题行写着要点，不点开也知道是什么。
 */
export default function Fold({
  id,
  title,
  summary,
  defaultOpen = false,
  children,
}: {
  id: string;
  title: string;
  /** 收起时标题后面的一句话，例如「概念：换电补能」 */
  summary?: ReactNode;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = usePref(`detail:fold:${id}`, defaultOpen);
  const bodyId = `fold-${id}`;
  return (
    <section className={`fold${open ? " open" : ""}`}>
      <h3>
        <button type="button" className="fold-toggle" aria-expanded={open} aria-controls={bodyId} onClick={() => setOpen(!open)}>
          <ChevronRight size={14} className="fold-caret" aria-hidden="true" />
          {title}
          {summary && <span className="fold-summary"> · {summary}</span>}
        </button>
      </h3>
      {open && <div id={bodyId}>{children}</div>}
    </section>
  );
}
