import type { Direction, Polarity } from "../../api/types";

/** 类型圆点：好评 / 值得分享为蓝色，不满 / 不及预期为红色（PLAN §7.3）。 */
export default function PolarityBadge({ polarity, direction }: { polarity: Polarity; direction: Direction }) {
  return (
    <span className={`polarity ${direction === "正向" ? "pos" : "neg"}`}>
      <span className="polarity-dot" aria-hidden="true" />
      {polarity}
    </span>
  );
}
