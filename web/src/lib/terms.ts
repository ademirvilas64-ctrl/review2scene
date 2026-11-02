/**
 * 体验列表搜索（PLAN §10.3）：空格分隔的关键词，表示同时包含。
 * 命中词高亮只切片成文本片段，渲染时作为文本节点输出，不用 innerHTML。
 */

export function parseTerms(q: string): string[] {
  const out: string[] = [];
  for (const t of q.replace(/　/g, " ").split(/\s+/)) {
    if (t && !out.includes(t)) out.push(t);
  }
  return out.slice(0, 10);
}

export interface Piece {
  text: string;
  hit: boolean;
}

/** 按关键词切片，不区分大小写；重叠时取并集。 */
export function splitByTerms(text: string, terms: string[]): Piece[] {
  if (!text) return [];
  // 个别字符转小写后长度会变，那时退回区分大小写，保证下标对得上
  const folded = text.toLowerCase();
  const fold = folded.length === text.length;
  const lower = fold ? folded : text;
  const marks = new Array<boolean>(text.length).fill(false);
  for (const term of terms) {
    const t = fold ? term.toLowerCase() : term;
    if (!t) continue;
    for (let i = lower.indexOf(t); i >= 0; i = lower.indexOf(t, i + 1)) {
      for (let j = i; j < i + t.length; j++) marks[j] = true;
    }
  }
  const out: Piece[] = [];
  let start = 0;
  for (let i = 1; i <= text.length; i++) {
    if (i === text.length || marks[i] !== marks[start]) {
      out.push({ text: text.slice(start, i), hit: marks[start] });
      start = i;
    }
  }
  return out;
}
