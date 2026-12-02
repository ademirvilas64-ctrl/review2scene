import { useQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { api } from "../../api/client";
import StudyHeader from "../../components/study/StudyHeader";
import { parseTerms, splitByTerms } from "../../lib/terms";

type Experience = {
  extraction_id: number;
  show_id: string;
  spec_name: string | null;
  syear: number | null;
  post_time: string | null;
  platform: string;
  url: string;
  polarity: string;
  touchpoint: string;
  share_signal?: string;
  context?: { who?: string[]; where?: string; stage_hint?: string };
  nodes?: { role: string; text: string; quote: string }[];
};

const POLARITY_OPTIONS = ["全部", "好评", "值得分享", "不满", "不及预期"];
const LIMIT = 50;

function Marked({ text, terms }: { text: string; terms: string[] }) {
  if (!terms.length) return <>{text}</>;
  return (
    <>
      {splitByTerms(text, terms).map((p, i) => (p.hit ? <mark key={i}>{p.text}</mark> : <span key={i}>{p.text}</span>))}
    </>
  );
}

function ExperienceList({ studyId }: { studyId: number }) {
  // 类型、关键词、页码都写进链接，刷新或发给同事都能保留（PLAN §10.3）
  const [sp, setSp] = useSearchParams();
  const polarity = POLARITY_OPTIONS.includes(sp.get("type") ?? "") ? sp.get("type")! : "全部";
  const q = sp.get("q") ?? "";
  const theme = sp.get("theme") ?? "";
  const point = sp.get("point") ?? "";
  const offset = Math.max(0, Number(sp.get("offset")) || 0);
  const terms = parseTerms(q);
  const [draft, setDraft] = useState(q);
  useEffect(() => setDraft(q), [q]);

  function update(patch: { type?: string; q?: string; offset?: number; theme?: string }) {
    const next = new URLSearchParams(sp);
    const set = (k: string, v: string | undefined) => (v ? next.set(k, v) : next.delete(k));
    if ("type" in patch) set("type", patch.type === "全部" ? undefined : patch.type);
    if ("q" in patch) set("q", patch.q?.trim() || undefined);
    if ("theme" in patch) {
      set("theme", patch.theme || undefined);
      next.delete("point");
    }
    set("offset", patch.offset ? String(patch.offset) : undefined);
    setSp(next, { replace: true });
  }

  function handleSearch(e: FormEvent) {
    e.preventDefault();
    update({ q: draft });
  }

  const { data, isLoading, isFetching } = useQuery({
    queryKey: ["experiences", studyId, polarity, terms.join(" "), theme, point, offset],
    queryFn: () => {
      const params = new URLSearchParams({ limit: String(LIMIT), offset: String(offset) });
      if (polarity !== "全部") params.set("polarity", polarity);
      if (terms.length) params.set("q", terms.join(" "));
      if (theme) params.set("theme", theme);
      if (theme && point) params.set("point", point);
      return api<{ total: number; items: Experience[] }>(`/api/studies/${studyId}/experiences?${params}`);
    },
    placeholderData: (prev) => prev,
  });
  const total = data?.total ?? 0;
  const filtered = terms.length > 0 || polarity !== "全部" || !!theme;
  return (
    <section className="exp-section" id="experiences">
      <div className="section-head">
        <h2>体验列表 {data && (total > 0 || filtered) && <span className="hint">（共 {total} 条）</span>}</h2>
        <div className="chip-row">
          {POLARITY_OPTIONS.map((opt) => (
            <button key={opt} className={`chip${polarity === opt ? " on" : ""}`} onClick={() => update({ type: opt })}>
              {opt}
            </button>
          ))}
        </div>
      </div>
      <form className="row exp-search" onSubmit={handleSearch} role="search">
        <label htmlFor="exp-q" className="visually-hidden">搜索体验</label>
        <input
          id="exp-q"
          type="search"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="搜索触点、概括和原文，多个词用空格隔开，如：换电 排队"
          maxLength={200}
        />
        <button type="submit"><Search size={14} aria-hidden="true" /> 搜索</button>
        {q && (
          <button type="button" className="secondary" onClick={() => update({ q: "" })}>清除</button>
        )}
        {isFetching && !isLoading && <span className="meta">搜索中…</span>}
      </form>
      {theme && (
        <div className="chip-row exp-filter">
          <span className="chip-label">只看</span>
          <button className="chip on" onClick={() => update({ theme: "" })} aria-label="取消只看这个主题">
            主题「{theme}」{point ? ` · 要点「${point}」` : ""} <X size={12} aria-hidden="true" />
          </button>
          <Link to={`/studies/${studyId}/themes`} className="meta">回主题总览</Link>
        </div>
      )}
      {isLoading && <p className="hint">加载中…</p>}
      {data && data.items.length === 0 && (
        <p className="hint">{filtered ? "没有符合条件的体验。" : "暂无数据，采集和抽取完成后会出现在这里。"}</p>
      )}
      <div className="exp-list">
        {data?.items.map((exp, i) => (
          <div key={`${exp.extraction_id}-${i}`} className="exp-item">
            <div className="row">
              <span className={`polarity ${exp.polarity === "不满" || exp.polarity === "不及预期" ? "neg" : "pos"}`}>
                <span className="polarity-dot" aria-hidden="true" />{exp.polarity}
              </span>
              <strong><Marked text={exp.touchpoint} terms={terms} /></strong>
              {exp.share_signal && exp.share_signal !== "无" && <span className="tag">{exp.share_signal}</span>}
              <span className="spacer" />
              <span className="meta">
                {exp.platform} · {exp.spec_name || "款型不详"} · {exp.post_time ?? ""}{" "}
                <a href={exp.url} target="_blank" rel="noopener noreferrer">原文↗</a>
              </span>
            </div>
            <ol className="exp-nodes">
              {exp.nodes?.map((n, j) => (
                <li key={j}>
                  <span className="tag">{n.role}</span> <Marked text={n.text} terms={terms} />
                  {n.quote && <q className="meta"> <Marked text={n.quote} terms={terms} /></q>}
                </li>
              ))}
            </ol>
          </div>
        ))}
      </div>
      {total > LIMIT && (
        <div className="row pager">
          <button className="secondary" onClick={() => update({ offset: Math.max(0, offset - LIMIT) })} disabled={offset === 0}>上一页</button>
          <span className="hint">{offset + 1}–{Math.min(offset + LIMIT, total)} / {total}</span>
          <button className="secondary" onClick={() => update({ offset: offset + LIMIT })} disabled={offset + LIMIT >= total}>下一页</button>
        </div>
      )}
    </section>
  );
}

/** 「车主体验」页签（PLAN §10.3 v4.16）：原研究进度页下半截的体验列表，原样挪过来。 */
export default function ExperiencesPage() {
  const studyId = Number(useParams().id);
  return (
    <main className="page wide">
      <StudyHeader studyId={studyId} />
      <ExperienceList studyId={studyId} />
    </main>
  );
}
