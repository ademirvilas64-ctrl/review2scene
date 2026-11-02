import { ChevronDown, ChevronRight } from "lucide-react";
import { Fragment, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { useThemeDetail, useThemes } from "../../api/queries";
import type { ThemePoint, ThemeRow } from "../../api/types";
import StudyTabs from "../../components/StudyTabs";

/**
 * 主题总览（PLAN §7.8）：车主最常聊什么、哪里骂得最多、哪些出了卡。
 * 一行一个主题，可按大类筛选、按提及车主或负向车主排序；展开一个主题看它的要点、代表原话、场景分布和对应的卡。
 * 大类和排序写进链接。
 */
type Sort = "owners" | "neg";

const pct = (x: number) => `${Math.round(x * 100)}%`;

function ShareBar({ value }: { value: number }) {
  return (
    <span className="share-bar" aria-hidden="true">
      <span style={{ width: `${Math.min(100, value * 100)}%` }} />
    </span>
  );
}

function Quote({ text, neg }: { text: string | null; neg?: boolean }) {
  if (!text) return null;
  return <q className={`point-quote${neg ? " neg" : ""}`}>{text}</q>;
}

function PointRow({ studyId, theme, p, threshold }: { studyId: number; theme: string; p: ThemePoint; threshold: number }) {
  const evidence = `/studies/${studyId}?${new URLSearchParams({ theme, point: p.point })}#experiences`;
  const count = (n: number, passing: boolean) =>
    n ? <span className={passing ? "passing" : "muted"} title={passing ? "达到出卡门槛" : `不到出卡门槛 ${threshold} 位`}>{n}</span> : <span className="muted">—</span>;
  return (
    <tr>
      <td className="point-name">{p.point}</td>
      <td className="num pos">{count(p.pos_owners, p.pos_passing)}</td>
      <td className="num neg">{count(p.neg_owners, p.neg_passing)}</td>
      <td>
        <Quote text={p.pos_quote} />
        <Quote text={p.neg_quote} neg />
      </td>
      <td>
        {p.cards.length > 0 ? (
          <ul className="point-cards">
            {p.cards.map((c) => (
              <li key={c.no}>
                <span className={`polarity-dot ${c.direction === "负向" ? "neg" : "pos"}`} aria-hidden="true" />
                <Link to={`/studies/${studyId}/cards/${encodeURIComponent(c.no)}`}>{c.short} {c.title}</Link>
                <span className="meta"> · {c.scene} · {c.owners} 位</span>
              </li>
            ))}
          </ul>
        ) : (
          <span className="meta">未出卡</span>
        )}
        <Link to={evidence} className="meta point-evidence">看原文 →</Link>
      </td>
    </tr>
  );
}

function ThemeDetailPanel({ studyId, theme }: { studyId: number; theme: string }) {
  const { data, isLoading, error } = useThemeDetail(studyId, theme);
  if (isLoading) return <p className="hint">加载主题详情…</p>;
  if (error || !data) return <div className="error-box">{error ? (error as Error).message : "加载失败"}</div>;
  const sceneOwners = data.scenes.reduce((n, s) => n + s.owners, 0);
  return (
    <div className="theme-detail">
      <div className="row theme-detail-links">
        <Link to={`/studies/${studyId}/cards?${new URLSearchParams({ theme })}`}>看这个主题的卡 →</Link>
        <Link to={`/studies/${studyId}?${new URLSearchParams({ theme })}#experiences`}>看这个主题的全部体验原文 →</Link>
        <span className="meta">
          车主数达到 {data.threshold} 位的要点出卡（数字加粗）；没达到的也列在这里
        </span>
      </div>
      <table className="result-table point-table">
        <thead>
          <tr>
            <th>要点</th>
            <th className="num">正向车主</th>
            <th className="num">负向车主</th>
            <th>代表原话</th>
            <th>对应的卡</th>
          </tr>
        </thead>
        <tbody>
          {data.points.map((p) => (
            <PointRow key={p.point} studyId={studyId} theme={theme} p={p} threshold={data.threshold} />
          ))}
        </tbody>
      </table>
      {data.unlinked_cards.length > 0 && (
        <p className="meta">
          这个研究在要点归并之前写的卡：
          {data.unlinked_cards.map((c) => (
            <Fragment key={c.no}>
              {" "}<Link to={`/studies/${studyId}/cards/${encodeURIComponent(c.no)}`}>{c.short} {c.title}</Link>
            </Fragment>
          ))}
        </p>
      )}
      <div className="theme-scenes">
        <span className="cf-label">场景分布</span>
        {data.no_scene_owners > 0 && <span className="tag tag-muted">场景未说明 {data.no_scene_owners} 位</span>}
        {data.scenes.map((s) => (
          <span className="tag" key={s.scene}>{s.scene} {s.owners} 位</span>
        ))}
        {sceneOwners === 0 && <span className="meta">车主都没有交代具体场景</span>}
      </div>
    </div>
  );
}

function sortThemes(themes: ThemeRow[], sort: Sort): ThemeRow[] {
  if (sort === "owners") return themes;
  return [...themes].sort((a, b) => b.neg_owners - a.neg_owners || b.owners - a.owners);
}

export default function ThemesPage() {
  const studyId = Number(useParams().id);
  const [sp, setSp] = useSearchParams();
  const category = sp.get("cat");
  const sort: Sort = sp.get("sort") === "neg" ? "neg" : "owners";
  const { data, isLoading, error } = useThemes(studyId);
  const [open, setOpen] = useState<Set<string>>(new Set());

  function update(patch: { cat?: string | null; sort?: Sort }) {
    const next = new URLSearchParams(sp);
    if ("cat" in patch) {
      if (patch.cat) next.set("cat", patch.cat);
      else next.delete("cat");
    }
    if (patch.sort) {
      if (patch.sort === "neg") next.set("sort", "neg");
      else next.delete("sort");
    }
    setSp(next, { replace: true });
  }

  function toggle(theme: string) {
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(theme)) next.delete(theme);
      else next.add(theme);
      return next;
    });
  }

  const rows = useMemo(() => {
    if (!data) return [];
    const list = category ? data.themes.filter((t) => t.category === category) : data.themes;
    return sortThemes(list, sort);
  }, [data, category, sort]);
  const counts = useMemo(() => {
    const m = new Map<string, number>();
    for (const t of data?.themes ?? []) m.set(t.category, (m.get(t.category) ?? 0) + 1);
    return m;
  }, [data]);

  return (
    <main className="page wide">
      <div className="section-head">
        <div>
          <p className="meta"><Link to="/studies">← 研究记录</Link></p>
          <h1>主题总览</h1>
          {data && (
            <p className="lead">
              {data.study.short_id} · {data.totals.reviews} 条口碑 · {data.totals.owners} 位车主 ·{" "}
              {data.totals.experiences} 条体验 · {data.totals.themes} 个主题 · 出卡门槛 {data.totals.threshold} 位车主
            </p>
          )}
          <StudyTabs studyId={studyId} cardCount={data?.study.card_count} />
        </div>
      </div>

      {isLoading && <p className="hint">加载中…</p>}
      {error && <div className="error-box">{(error as Error).message}</div>}
      {data && data.themes.length === 0 && (
        <p className="hint">还没有主题。主题在抓取和抽取都结束后归并，可以回研究进度页看进展。</p>
      )}

      {data && data.themes.length > 0 && (
        <>
          <div className="toolbar">
            <div className="chip-row" role="group" aria-label="大类">
              <span className="chip-label">大类</span>
              <button className={`chip${category ? "" : " on"}`} onClick={() => update({ cat: null })}>
                全部 {data.themes.length}
              </button>
              {data.categories.map((c) => (
                <button key={c} className={`chip${category === c ? " on" : ""}`} onClick={() => update({ cat: c })}>
                  {c} {counts.get(c) ?? 0}
                </button>
              ))}
            </div>
            <div className="chip-row" role="group" aria-label="排序">
              <span className="chip-label">排序</span>
              <button className={`chip${sort === "owners" ? " on" : ""}`} onClick={() => update({ sort: "owners" })}>提及车主</button>
              <button className={`chip${sort === "neg" ? " on" : ""}`} onClick={() => update({ sort: "neg" })}>负向车主</button>
              <span className="meta">
                提及车主占比的分母是 {data.totals.owners} 位有体验的车主；"说明了场景"是这个主题的体验里车主交代了场景的比例
              </span>
            </div>
          </div>

          <table className="result-table theme-table">
            <thead>
              <tr>
                <th>主题</th>
                <th>大类</th>
                <th>提及车主</th>
                <th className="num">正向车主</th>
                <th className="num">负向车主</th>
                <th className="num">说明了场景</th>
                <th className="num" title="达到出卡门槛的要点 / 全部要点（正负方向分开算达门槛）">要点</th>
                <th className="num">出卡</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => {
                const isOpen = open.has(t.theme);
                return (
                  <Fragment key={t.theme}>
                    <tr className={`theme-row${isOpen ? " open" : ""}`}>
                      <td>
                        <button type="button" className="theme-toggle" aria-expanded={isOpen} onClick={() => toggle(t.theme)}>
                          {isOpen ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
                          {t.theme}
                        </button>
                      </td>
                      <td className="meta">{t.category}</td>
                      <td className="share-cell">
                        <ShareBar value={t.share} />
                        <span>{t.owners}</span> <span className="meta">{pct(t.share)}</span>
                      </td>
                      <td className="num pos">{t.pos_owners}</td>
                      <td className="num neg">{t.neg_owners}</td>
                      <td className="num">{pct(t.scene_rate)}</td>
                      <td className="num">{t.passing_points} / {t.points}</td>
                      <td className="num">
                        {t.cards > 0 ? (
                          <Link to={`/studies/${studyId}/cards?${new URLSearchParams({ theme: t.theme })}`}>{t.cards}</Link>
                        ) : (
                          <span className="muted">0</span>
                        )}
                      </td>
                    </tr>
                    {isOpen && (
                      <tr className="theme-detail-row">
                        <td colSpan={8}>
                          <ThemeDetailPanel studyId={studyId} theme={t.theme} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </>
      )}
    </main>
  );
}
