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

export interface PointCount {
  point: string;
  owners: number;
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
  /** 分组用的用车场景（PLAN §7.3 v4.10）；v4.10 前"场景未说明"的卡算通用 */
  scene: string;
  /** 卡面"场景未说明"：v4.10 前场景为空的卡，或通用卡里多数车主没说明场景 */
  no_scene: boolean;
  /** 第一条场景依据（原文句子或购车用途），卡面悬停显示 */
  scene_basis: string | null;
  /** 场景卡（v4.11，主题 × 场景）包含的要点，车主多的在前；通用卡为空 */
  points: PointCount[] | null;
  title: string;
  type: "产品" | "概念";
  product_subcategory: string;
  category: string;
  positioning: string;
  domain: string;
  main_scene: string | null;
  main_scene_label: string;
  /** v4.10 前的卡才有子场景、用车阶段、用户价值 */
  sub_scene: string | null;
  stage: string | null;
  value_theme: string;
  user_value: string | null;
  story_preview: string;
  insight: string;
  review_count: number;
  owner_count: number;
  counter_count: number;
  relation: Relation;
  relation_refs: RelationRef[];
  issue_count: number;
  vehicles: VehicleCount[];
  /** 来源构成（v4.13）：各平台的车主数 */
  sources?: PlatformCount[];
  /** 所属研究（合并查看时用来写来源行；单个研究的列表里也带） */
  study_id?: number;
  study_short?: string;
  /** 座舱 idea（v4.15）和场景卡同一个列表结构；kind = idea 时下面几项才有值 */
  kind?: "card" | "idea";
  /** 用户需求 */
  need?: string | null;
  /** 解法，第一个是长条上露的 */
  solutions?: { text: string }[];
  /** 3.0 方向（用户改过的优先） */
  agent_direction?: string | null;
  direction_changed?: boolean;
  /** story 有故事（至少一位车主是故事级）| clue 只有线索 */
  evidence_level?: "story" | "clue" | null;
  /** 也出现在的其他具体用车场景 */
  also_scenes?: { scene: string; owners: number }[];
  /** 也支持这一点的评价条数 */
  eval_count?: number;
  /** Idea 长条右栏的车主原声（v4.17）：最多 2 条，pieces 是高亮部分的逐字片段，按原文顺序 */
  voice_preview?: { pieces: string[]; vehicle: string; platform: string; title: string | null }[];
}

/** 话题小结（v4.15）：评价级按主题汇总，Idea 页底部默认收起 */
export interface TopicSummary {
  study_id: number;
  study_short: string;
  theme: string;
  category: string | null;
  summary: string;
  owners: number;
  positive: number;
  negative: number;
  quotes: { review_id: number; quote: string; vehicle: string; platform: string; date: string }[];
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
  scene: Dist[];
  section: Dist[];
  warnings: string[];
}

export interface StageNotes {
  theme_cell?: {
    experiences: number; themes: number; with_scene: number; no_scene: number;
    theme_fallback?: number; scene_skipped?: number;
    /** v4.10：归到具体用车场景的、属于补能停车等特殊情形的、按购车用途归的、依据核对不上的体验数 */
    specific?: number; general?: number; by_purpose?: number; basis_rejected?: number; aspect_skipped?: number;
  };
  points?: {
    themes: number; merged_themes: number; aspects: number; points: number; threshold: number; owners: number;
    point_fallback: number; category_fallback: number;
  };
  /** v4.8 起按证据出卡；之前的研究是 candidates / target / shortfall */
  write_card?: {
    written: number; failed: number; with_issues: number;
    owners?: number; threshold?: number; cap?: number; points?: number; versions?: number; selected?: number;
    /** v4.10：通用卡张数；no_scene 是其中多数车主没说明场景的张数（v4.10 前是"场景未说明"的卡数） */
    general?: number; no_scene?: number; warning?: string | null;
    /** v4.11：达到门槛的场景卡、写出的场景卡、场景卡门槛 */
    scene_cards?: number; scene_written?: number; scene_threshold?: number;
    candidates?: number; target?: number; shortfall?: string | null;
  };
  relate?: { counts: Record<string, number>; library: { source: string | null; count: number }; warning?: string };
  /** v4.17：研究概述（一段话）；没写成时 text 为空、failed 写原因 */
  overview?: { text: string | null; failed: string | null; version: string; written_at?: string };
  /** v4.15：范围与分级 */
  voices?: {
    experiences: number; story: number; clue: number; eval: number; out: number;
    out_reasons: Record<string, number>; downgraded: number; skipped: number;
  };
  /** v4.15：需求合并、草稿与 idea */
  write_idea?: {
    voices: number; evals: number; needs: number; written: number; failed: number; story: number; clue: number;
    with_issues: number; topics: number; merge_fallback: number; scenes: Record<string, number>; warning?: string | null;
  };
}

export interface CardList {
  study: { id: number; short_id: string; status: string; pipeline?: "cards" | "ideas" };
  /** 出什么（v4.15）：ideas 座舱 idea | cards 场景卡（v4.14 及以前发起的研究） */
  pipeline?: "cards" | "ideas";
  topics?: TopicSummary[];
  total: number;
  items: CardFace[];
  /** 有卡的主题：大类、提及车主数（按主题分组时的标题行） */
  themes: Record<string, { category: string; owners: number }>;
  /** 按主题分组时每个主题默认露出几个要点 */
  visible_points: number;
  /** 按场景分组的顺序：工作、家庭、个人在前，通用最后 */
  scene_order: string[];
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

/** 场景依据：原文句子（label 是「…」，review 是它所在的口碑）或购车用途 */
export interface SceneBasis {
  kind: "text" | "purpose";
  label: string;
  review: number | null;
  owners: number;
}

/** 卡的场景说明：通用卡另有没说明场景的、特殊情形的车主数和零散场景 */
export interface SceneNote {
  no_scene?: number;
  general?: number;
  stated?: number;
  scattered?: { scene: string; owners: number }[];
  basis?: SceneBasis[];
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
  scene: string;
  no_scene: boolean;
  scene_note: SceneNote;
  /** idea 座舱 idea（v4.15）| scene 场景卡（主题 × 场景，v4.11）| general 通用卡 | legacy v4.10 前按要点拆场景版本的卡 */
  kind: "idea" | "scene" | "general" | "legacy";
  /** 场景卡包含的要点 */
  scene_points: PointCount[];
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
  sources: PlatformCount[];
  review_count: number;
  owner_count: number;
  counter_count: number;
  no_scene_count: number;
  first_post: string | null;
  last_post: string | null;
  relation: Relation;
  relation_refs: RelationRef[];
  issues: string[];
  /** 用户原声（v4.14）：和导出的典型原声同一套挑法；默认露出支持 2 条、反向 1 条，其余是「再看」的。
   *  座舱 idea（v4.15）：support 是全部车主原声（主线车主在前），evaluation 是也支持这一点的评价 */
  voices: { support: Voice[]; counter: Voice[]; evaluation?: Voice[] };
  idea: IdeaDetail | null;
  prev: NeighborCard | null;
  next: NeighborCard | null;
}

/** 座舱 idea 的草稿页（v4.15）：用户需求、解法、3.0 方向、证据、也出现在的场景、草稿 7 栏 */
export interface IdeaDetail {
  need: string;
  solutions: string[];
  direction: string;
  direction_changed: boolean;
  /** 可选的方向：3.0 的 8 个方向加「待定」 */
  directions: string[];
  evidence: "story" | "clue";
  also_scenes: { scene: string; owners: number }[];
  main_review_id: number | null;
  eval_count: number;
  /** 谁 / 什么时候 / 卡在哪 / 怎么变通 / 痛点 / 期望的结果 / 解决后的样子；source 是「原话」或「推导」，空着的是原声没说到 */
  draft: { key: string; label: string; text: string; source: "原话" | "推导" | ""; review_id: number | null }[];
}

/** 被挡在外面的原声（v4.15）：不属于座舱里的事，按原因分组 */
export interface FilteredVoices {
  total: number;
  reasons: {
    reason: string;
    count: number;
    items: { experience_id: number; review_id: number; theme: string; quote: string; vehicle: string; spec: string | null;
      date: string | null; platform: string; url: string }[];
  }[];
}

/** 一条用户原声：车主原话的逐字片段，marks 是片段里命中处的 UTF-16 位置 */
export interface Voice {
  review_id: number;
  text: string;
  lead: boolean;
  tail: boolean;
  marks: Mark[];
  hits: { key: string; role: string; label: string }[];
  section: string;
  score: number | null;
  vehicle: string;
  spec: string | null;
  date: string | null;
  platform: string;
  platform_key: string;
  title: string | null;
  url: string;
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
  platform_key: string;
  /** 小红书笔记的标题；汽车之家为空 */
  title: string | null;
  url: string;
  hit_count: number;
  hits: { key: string; role: string; label: string }[];
  snippet: { section: string; score: number | null; text: string; lead: boolean; tail: boolean; marks: Mark[] };
  /** 座舱 idea（v4.17）：是不是主线车主那条；命中的分段整段（marks 是 UTF-16 位置）；这条口碑还支撑的其他 idea */
  main?: boolean;
  sections?: { seq: number; name: string; score: number | null; text: string; marks: Mark[] }[];
  also?: NeighborCard[];
}

export interface EvidencePage {
  view: "support" | "counter" | "evaluation";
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
  kind: "support" | "counter" | "evaluation";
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
  platform_key: string;
  /** 小红书笔记的标题和抓取时间（v4.13） */
  title: string | null;
  fetched_at: string | null;
  url: string;
  is_auth: boolean | null;
  distance: string | null;
  buy_price: string | null;
  bought_date: string | null;
  /** 车主勾选的购车用途（2023 年及以前的口碑才有） */
  purposes: string[];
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

/** 按需求类别（价值主题）汇总的卡（PLAN §7.8 v4.10） */
export interface NeedRow {
  value_theme: string;
  cards: number;
  pos_cards: number;
  neg_cards: number;
  owners: number;
  share: number;
  themes: { theme: string; cards: number }[];
}

export interface ThemeOverview {
  study: { id: number; short_id: string; status: string; card_count: number };
  totals: { experiences: number; reviews: number; owners: number; themes: number; threshold: number };
  categories: string[];
  themes: ThemeRow[];
  needs: NeedRow[];
}

export interface ThemePointCard {
  no: string;
  short: string;
  title: string;
  polarity: Polarity;
  direction: Direction;
  scene: string;
  owners: number;
  /** 场景卡（v4.11）：一张卡含几个要点，point_owners 是这个要点在卡里的车主数 */
  scene_card?: boolean;
  point_owners?: number;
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

/** 卡片标记（入库候选，PLAN §7.9 v4.12）。和上面的 Mark（原文高亮位置）是两回事。 */
export interface CardMark {
  id: number;
  card_id: number;
  study_id: number;
  name: string;
  code: string;
  /** 标记人的显示：称呼，或「未署名（浏览器 A1B2）」 */
  label: string;
  marked_at: string;
  change: "renumbered" | "rewritten" | null;
  change_from: string | null;
}

export interface StudyMarks {
  limit: number;
  /** 键是研究 id；count 含原卡不在了的标记（它们也占名额） */
  studies: Record<string, { count: number; gone: number; changed: number }>;
  marks: CardMark[];
}

export interface MarkResult {
  marked: number[];
  already: number[];
  rejected: number[];
  limit: number;
  full_studies: { id: number; short_id: string }[];
}

export interface MergedStudy {
  id: number;
  short_id: string;
  status: string;
  cards: number;
  vehicles: string[];
  /** v4.15：出座舱 idea 的研究是 ideas */
  pipeline?: "cards" | "ideas";
}

/** 多研究合并查看（PLAN §7.10 v4.12）：形状同 CardList，study 换成 studies。 */
export type MergedCardList = Omit<CardList, "study"> & { studies: MergedStudy[]; /** 链接里已删除的研究编号（v4.18） */ deleted?: string[] };

export interface Facet {
  value: string | number;
  label: string;
  count: number;
}

export type MarkState = "ok" | "changed" | "gone" | "pending";

export interface CandidateItem {
  /** 标记 id（不是卡片 id） */
  id: number;
  /** idea 座舱 idea（v4.15）| card 场景卡；点开 idea 是抽屉（v4.16） */
  kind?: "card" | "idea";
  card_id: number | null;
  no: string;
  study: { id: number; short_id: string };
  state: MarkState;
  change: "renumbered" | "rewritten" | null;
  change_from: string | null;
  title: string;
  polarity: Polarity | null;
  direction: Direction | null;
  scene: string;
  theme: string | null;
  need: string | null;
  point: string | null;
  /** 原卡不在了时用研究的车型兜底，没有口碑数 */
  vehicles: { series_id: number; name: string; reviews: number | null }[];
  review_count: number | null;
  owner_count: number | null;
  relation: Relation | null;
  marker: { name: string; code: string; label: string };
  marked_at: string;
  exported_at: string | null;
  story_preview: string;
}

export interface CandidatePage {
  /** 当前筛选下的张数 */
  total: number;
  /** 全部入库候选的张数 */
  all: number;
  items: CandidateItem[];
  next_cursor: number | null;
  facets: {
    veh: Facet[];
    study: Facet[];
    scene: Facet[];
    rel: Facet[];
    time: Facet[];
    by: Facet[];
    state: Facet[];
    new: number;
  };
  attention: number;
  exportable: number;
  skipped: number;
  limit: number;
  sort: string;
  desc: boolean;
}

/** 小红书（PLAN §5.2 v4.13）：账号状态、今日用量、搜索词表（app/api/xhs.py）。 */
export type XhsState = "unbound" | "ok" | "expired" | "blocked";

export interface XhsAccount {
  configured: boolean;
  state: XhsState;
  state_label: string;
  reason: string | null;
  username: string | null;
  checked_at: string | null;
  searches_today: number;
  details_today: number;
  daily_cap: number;
  remaining: number;
  scene_words: string[];
  max_notes_per_vehicle: number;
}

/** 卡的来源构成：各平台的车主数。 */
export interface PlatformCount {
  platform: string;
  name: string;
  owners: number;
}

/** 车型搜索（PLAN §5.1 v4.14） */
export interface VehicleHit {
  seriesid: number;
  seriesname: string;
  brand: string;
  on_sale: boolean;
  /** exact 完全匹配 | brand 品牌 | prefix 前缀 | contains 包含 | pinyin 同音 | alias 别名 | autohome 汽车之家搜索 */
  match?: string;
  /** 同音、别名、汽车之家搜索命中的，写一句为什么会出来 */
  reason?: string;
  /** 汽车之家上的口碑总数；没研究过、一周内也没查过的为空 */
  review_count: number | null;
  count_fresh: boolean;
  studied: boolean;
}

export interface VehicleSearch {
  query: string;
  items: VehicleHit[];
  total: number;
  suggestions: VehicleHit[];
  source: "catalog" | "autohome";
  catalog_size: number;
}

/** 研究库的一项研究（PLAN §10.3 v4.16，GET /api/studies）。 */
export interface StudySummary {
  id: number;
  short_id: string;
  initiator: string | null;
  /** 研究用途（v4.16，选填） */
  purpose: string | null;
  series_ids: number[];
  series: string[];
  sources: string[];
  status: "pending" | "running" | "done" | "failed" | string;
  card_count: number;
  error_summary: string | null;
  created_at: string;
  updated_at: string;
  review_range: string;
  review_years: number | null;
  pipeline: "cards" | "ideas";
  /** 来源篇数：汽车之家是时间范围内的口碑，小红书是筛选后保留的笔记 */
  reviews: { autohome: number; xiaohongshu: number };
  /** 工作、家庭、个人、通用各有几条 idea（几张卡） */
  domains: { domain: string; count: number }[];
  /** 车主说得最多的一条 idea（有故事的优先） */
  top: { title: string; owners: number } | null;
  marked: number;
  /** 进行中的研究走到哪一步 */
  stage: { label: string; done: number; total: number } | null;
}

/** 一项研究的进度和各步统计（GET /api/studies/:id/progress）。 */
export interface StudyProgress {
  id: number;
  short_id: string;
  status: string;
  /** 删除（v4.18）：放在最近删除里的研究照样能打开；restorable 是还在 3 天以内 */
  deleted: { at: string; by: string | null; restorable: boolean } | null;
  created_at: string;
  initiator: string | null;
  purpose: string | null;
  series: string[];
  review_range: string;
  review_since: string | null;
  reviews_listed: number;
  reviews_fetched: number;
  reviews_extracted: number;
  card_count: number;
  error_summary: string | null;
  notes: StageNotes;
  tasks: Record<string, Record<string, number>>;
  failures: { task: string; error: string }[];
  sources: string[];
  xhs: { kept: number; [key: string]: unknown } | null;
  /** 出什么（v4.15）：ideas 座舱 idea | cards 场景卡 */
  pipeline?: "cards" | "ideas";
}

/** 运行状态（PLAN §8.1 v4.16，GET /api/status）：所有人可看，不含 Key。 */
export interface PlatformStatus {
  db: "ok" | "error";
  server: { version: string; uptime_s: number; cpu_limit: number | null; memory_limit_mib: number | null;
    memory_current_mib: number | null };
  models?: {
    items: { id: number; name: string; service: string; check: { ok: boolean; note: string; at: string } | null;
      last_success: string | null }[];
    /** 模型网关连续出错，正在暂停 */
    paused: boolean;
  };
  autohome?: { last_fetch: string | null; failed_today: number; last_error: string | null };
  xiaohongshu?: XhsAccount;
  tasks?: { studies: number; running: number; queued: number };
}

/** 重新检测的结果：多一项汽车之家访问结果。 */
export interface StatusCheck extends PlatformStatus {
  autohome_check?: { ok: boolean | null; note: string };
}

/** 删除确认框、最近删除里的一项研究（v4.18） */
export interface StudyBrief {
  id: number;
  short_id: string;
  series: string[];
  status: string;
  card_count: number;
  pipeline: "cards" | "ideas";
  created_at: string;
  review_range: string;
  review_years: number | null;
  deleted_at: string | null;
  deleted_by: string | null;
  /** 什么时候彻底删除 */
  purge_at: string | null;
}

export interface DeletePreviewItem extends StudyBrief {
  /** 入库候选标记几条、其中几条没导出过；是不是还在研究 */
  marks: number;
  unexported: number;
  active: boolean;
}
