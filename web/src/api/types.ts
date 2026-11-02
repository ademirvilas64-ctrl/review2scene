/** 场景卡、证据、口碑、主题总览接口的返回结构（与 app/api/studies.py、cards.py、reviews.py、themes.py 对应）。 */

export type Polarity = "好评" | "值得分享" | "不满" | "不及预期";
export type Direction = "正向" | "负向";
export type Relation = "新卡" | "有相关" | "补证据";

export interface RelationRef {
  id: string;
  title: string;
  score: number;
}

export interface VehicleCount {
  series_id: number;
  name: string;
  reviews: number;
  owners?: number;
}

export interface CardFace {
  id: number;
  no: string;
  short: string;
  short_no: number;
  polarity: Polarity;
  direction: Direction;
  theme: string;
  /** 要点（PLAN §6.4 v4.8）；要点归并之前的老研究为空 */
  point: string | null;
  /** 同主题、同要点、同方向的车主数（全部场景版本） */
  point_owners: number;
  /** 场景未说明的卡：主场景、子场景、用车阶段都为空 */
  no_scene: boolean;
  title: string;
  type: "产品" | "概念";
  product_subcategory: string;
  category: string;
  positioning: string;
  domain: string;
  main_scene: string | null;
  main_scene_label: string;
  sub_scene: string | null;
  stage: string | null;
  value_theme: string;
  user_value: string;
  story_preview: string;
  insight: string;
  review_count: number;
  owner_count: number;
  counter_count: number;
  relation: Relation;
  relation_refs: RelationRef[];
  issue_count: number;
  vehicles: VehicleCount[];
}

export interface Dist {
  name: string;
  count: number;
}

export interface Coverage {
  total: number;
  direction: Dist[];
  value_theme: Dist[];
  domain: Dist[];
  stage: Dist[];
  section: Dist[];
  warnings: string[];
}

export interface StageNotes {
  theme_cell?: {
    experiences: number; themes: number; with_scene: number; no_scene: number;
    theme_fallback?: number; scene_skipped?: number;
  };
  points?: {
    themes: number; merged_themes: number; aspects: number; points: number; threshold: number; owners: number;
    point_fallback: number; category_fallback: number;
  };
  /** v4.8 起按证据出卡；之前的研究是 candidates / target / shortfall */
  write_card?: {
    written: number; failed: number; with_issues: number;
    owners?: number; threshold?: number; cap?: number; points?: number; versions?: number; selected?: number;
    no_scene?: number; warning?: string | null;
    candidates?: number; target?: number; shortfall?: string | null;
  };
  relate?: { counts: Record<string, number>; library: { source: string | null; count: number }; warning?: string };
}

export interface CardList {
  study: { id: number; short_id: string; status: string };
  total: number;
  items: CardFace[];
  /** 有卡的主题：大类、提及车主数（按主题分组时的标题行） */
  themes: Record<string, { category: string; owners: number }>;
  /** 按主题分组时每个主题默认露出几个要点 */
  visible_points: number;
  vehicles: { series_id: number; name: string; cards: number }[];
  coverage: Coverage;
  notes: StageNotes;
}

export interface CardNode {
  key: string;
  role: string;
  label: string;
  text: string;
  owners: number;
  reviews: number;
  solo: boolean;
  derived: boolean;
}

export interface StoryParagraph {
  no: number;
  text: string;
  refs: string[];
  derived: boolean;
}

export interface NeighborCard {
  no: string;
  short: string;
  title: string;
}

export interface CardVersion {
  no: string;
  short: string;
  title: string;
  scene: string;
  owners: number;
}

export interface CardDetail {
  id: number;
  no: string;
  short: string;
  short_no: number;
  study: { id: number; short_id: string };
  theme: string;
  point: string | null;
  point_owners: number;
  /** 同一要点、同一方向的其他场景版本 */
  versions: CardVersion[];
  no_scene: boolean;
  /** 场景未说明的卡：没说明场景的车主数、零散的场景 */
  scene_note: { no_scene?: number; scattered?: { scene: string; owners: number }[] };
  polarity: Polarity;
  direction: Direction;
  aspect: string | null;
  domain: string;
  main_scene_label: string;
  fields: Record<string, string>;
  category: string;
  story: { title: string; paragraphs: StoryParagraph[] };
  nodes: CardNode[];
  missing_roles: string[];
  vehicles: VehicleCount[];
  review_count: number;
  owner_count: number;
  counter_count: number;
  no_scene_count: number;
  first_post: string | null;
  last_post: string | null;
  relation: Relation;
  relation_refs: RelationRef[];
  issues: string[];
  prev: NeighborCard | null;
  next: NeighborCard | null;
}

export interface Mark {
  start: number;
  end: number;
  key: string;
  role: string;
  label: string;
}

export interface EvidenceItem {
  review_id: number;
  vehicle: string;
  series_id: number;
  spec: string | null;
  date: string | null;
  nickname: string;
  platform: string;
  url: string;
  hit_count: number;
  hits: { key: string; role: string; label: string }[];
  snippet: { section: string; score: number | null; text: string; lead: boolean; tail: boolean; marks: Mark[] };
}

export interface EvidencePage {
  view: "support" | "counter";
  total: number;
  items: EvidenceItem[];
  next_cursor: number | null;
  facets: {
    nodes: { key: string; role: string; label: string; reviews: number }[];
    vehicles: { series_id: number; name: string; reviews: number }[];
  };
}

export interface ReviewSection {
  seq: number;
  name: string;
  score: number | null;
  note: string | null;
  text: string;
}

export interface ReviewHit {
  section: number;
  start: number;
  end: number;
  key: string;
  kind: "support" | "counter";
  role: string;
  label: string;
}

export interface ReviewDetail {
  id: number;
  vehicle: string;
  series_id: number;
  spec: string | null;
  date: string | null;
  nickname: string;
  platform: string;
  url: string;
  is_auth: boolean | null;
  distance: string | null;
  buy_price: string | null;
  bought_date: string | null;
  sections: ReviewSection[];
  hits: ReviewHit[];
  also_supports: NeighborCard[];
}

/** 主题总览（PLAN §7.8） */
export interface ThemeRow {
  theme: string;
  category: string;
  experiences: number;
  owners: number;
  share: number;
  pos_owners: number;
  neg_owners: number;
  neg_experiences: number;
  scene_rate: number;
  points: number;
  passing_points: number;
  cards: number;
}

export interface ThemeOverview {
  study: { id: number; short_id: string; status: string; card_count: number };
  totals: { experiences: number; reviews: number; owners: number; themes: number; threshold: number };
  categories: string[];
  themes: ThemeRow[];
}

export interface ThemePointCard {
  no: string;
  short: string;
  title: string;
  polarity: Polarity;
  direction: Direction;
  scene: string;
  owners: number;
}

export interface ThemePoint {
  point: string;
  pos_owners: number;
  neg_owners: number;
  pos_experiences: number;
  neg_experiences: number;
  pos_quote: string | null;
  neg_quote: string | null;
  pos_passing: boolean;
  neg_passing: boolean;
  cards: ThemePointCard[];
}

export interface ThemeDetail {
  theme: string;
  category: string;
  threshold: number;
  points: ThemePoint[];
  scenes: { scene: string; domain: string; owners: number }[];
  no_scene_owners: number;
  unlinked_cards: { no: string; short: string; title: string }[];
}
