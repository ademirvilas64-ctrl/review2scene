/** 图例（PLAN §7.5 高亮编码）。 */
const ITEMS: [string, string][] = [
  ["情境", "ctx"],
  ["触点", "tp"],
  ["体验", "exp"],
  ["原因", "why"],
  ["影响", "imp"],
  ["对照", "cmp"],
  ["应对", "cope"],
];

export default function Legend({ counter }: { counter: boolean }) {
  return (
    <div className="legend" aria-label="高亮图例">
      <span className="meta">图例</span>
      {ITEMS.map(([label, cls]) => (
        <span key={cls} className={`hl hl-${cls}${counter ? " hl-counter" : ""}`}>
          {label}
        </span>
      ))}
      {counter && <span className="meta">反向声音用与卡片相反的方向色</span>}
      <span className="spacer" />
      <span className="meta">
        <kbd>J</kbd>/<kbd>K</kbd> 上下条 · <kbd>N</kbd>/<kbd>P</kbd> 上下处
      </span>
    </div>
  );
}
