export type PostStatus =
  | 'draft'
  | 'scheduled'
  | 'published'
  | 'failed'
  | 'publish_uncertain'
  | 'sent_to_telegram'
  | 'sequence_done';

export interface CarouselChild {
  thumbnail_base: string;
  media_type: 'IMAGE' | 'VIDEO';
}

export interface SequenceFrameMetrics {
  views?: number | null;
  reach?: number | null;
  replies?: number | null;
}

export interface Post {
  id: number;
  user_id: string;
  content: string;
  media_url: string | null;
  post_type: string;
  status: PostStatus;
  scheduled_at: string | null;
  created_at: string;
  publication_date?: string | null;
  is_ai_generated?: boolean | null;
  drive_file_id?: string | null;
  thumbnail_url_base?: string | null; // miniaturas guardadas en Storage: añadir `_{size}.webp`
  media_thumbnail_url?: string | null; // portada de los vídeos de Instagram
  instagram_account_id?: number | null;
  content_format?: 'post' | 'reel' | 'carousel' | 'story' | null;
  content_structure?: ContentStructure | null;
  quality_report?: QualityReport | null;
  matrix_role?: string | null;
  trial_graduation?: 'MANUAL' | 'SS_PERFORMANCE' | null;
  collaborators?: string[] | null; // usernames invitados como colaboradores (máx. 3)
  story_metrics?: StoryMetrics | null; // solo en GET /api/posts/{id} de una Story
  sequence_metrics?: (SequenceFrameMetrics | null)[] | null; // métricas por pantalla de secuencia
  post_metrics?: PostMetrics | null; // solo en GET /api/posts/{id} de una publicada que no es Story
  carousel_children?: CarouselChild[] | null; // lista ordenada de hijos de un carrusel (AD-20)
}

export interface PostMetrics {
  impressions?: number | null;
  reach?: number | null;
  likes?: number | null;
  comments?: number | null;
  saves?: number | null;
  shares?: number | null;
  reels_skip_rate?: number | null;
}

export interface StoryNavigation {
  tap_forward?: number | null;
  tap_back?: number | null;
  tap_exit?: number | null;
  swipe_forward?: number | null;
}

export interface StoryMetrics {
  views?: number | null;
  reach?: number | null;
  likes?: number | null;
  replies?: number | null;
  link_clicks?: number | null;
  story_navigation?: StoryNavigation | null;
}

export type LoginType = 'facebook' | 'instagram';

export interface InstagramAccount {
  id: number;
  username: string | null;
  account_name: string | null;
  login_type?: LoginType;
  profile_picture_url?: string | null;
  followers_count?: number | null;
  expires_at?: string | null;
  token_invalid?: boolean;
  is_active?: boolean;
  telegram_chat_id?: string | null;
  drive_folder_id?: string | null;
  account_type?: string;
  sector?: string;
  purpose?: string;
  target_audience?: string;
  style_guide?: string;
  default_tone?: string;
  default_language?: string;
  posting_frequency?: string;
  best_times?: string[];
  content_pillars?: string[];
  hashtag_strategy?: string;
  last_agent_sync?: string | null;
  humanizer_enabled?: boolean;
  banned_phrases?: string[];
  primary_timezone?: string | null;
  secondary_timezone?: string | null;
  detected_timezone?: string | null;
}

export interface AccountSummary {
  published: number;
  scheduled: number;
  draft: number;
  total: number;
}

export interface CalendarSlot {
  day: string;
  post_id?: number | null;
  scheduled_at?: string | null;
  image_id?: string | null;
  media_url?: string | null;
  theme: string;
  caption: string;
  post_type?: string;
  matrix_role?: string;
  hook_candidates?: string[];
}

export interface ContentProposal {
  id: string;
  account_id: string;
  week_start: string;
  slots: CalendarSlot[];
  status: 'pending_approval' | 'approved' | 'rejected';
  created_at?: string;
}

export interface AgentLog {
  id: string;
  account_id: number;
  run_at: string;
  images_scanned: number;
  images_analyzed: number;
  posts_drafted: number;
  error: string | null;
  duration_ms: number | null;
}

// --- Content Studio & Content Quality Types ---

export type StrategyMode = 'commercial_campaign' | 'personal_storyline';

export type HashtagStrategy = 'minimal' | 'moderate' | 'maximum';

export interface ContentTypeMix {
  post: number;
  reel: number;
  carousel: number;
  story: number;
}

export interface StrategyWizardAnswers {
  dedica: string[];
  contenido: string[];
  objetivo: string[];
  referentes: string[];
  answered_at?: string;
}

/** Configuración de estrategia del agente (GET /api/agent/config/{id}). */
export interface AgentStrategyConfig {
  account_type: 'personal' | 'professional';
  sector: string;
  purpose: string;
  target_audience: string;
  style_guide: string;
  default_tone: 'energetic' | 'professional' | 'casual' | 'inspirational';
  default_language: 'es' | 'en';
  best_times: string[];
  content_pillars: string[];
  hashtag_strategy: HashtagStrategy;
  caption_voice: 'personal' | 'professional' | null;
  reference_accounts: string[];
  posts_per_week: number;
  scheduling_mode: 'fixed' | 'flexible';
  preferred_days: string[];
  content_type_mix: ContentTypeMix;
  humanizer_enabled: boolean;
  banned_phrases: string[];
  auto_tuning_enabled?: boolean;
  strategy_wizard_answers?: StrategyWizardAnswers | null;
}

export type AgentConfigPatch = Partial<Omit<AgentStrategyConfig, 'strategy_wizard_answers' | 'posts_per_week'>>;

export type StrategyTab = 'marca' | 'publicacion' | 'campana' | 'referentes' | 'diagnostico';

export interface StrategyIssue {
  code: string;
  severity: 'error' | 'warning' | 'info';
  field: string;
  tab: Exclude<StrategyTab, 'diagnostico' | 'campana'>;
  message: string;
}

export interface StrategyDiagnostics {
  issues: StrategyIssue[];
  context_preview: string;
  profile_audit: ProfileAuditResponse;
}

/** Sugerencia pendiente de Hermes (agent_decisions con status='suggested'). */
export interface AgentSuggestion {
  id: number;
  decision_type: string;
  rationale: string | null;
  status: string;
  created_at?: string;
  tool_args?: Record<string, unknown> | null;
  confidence_score?: number;
}

export interface ReferenceTopPost {
  caption_first_line: string;
  media_type: 'REELS' | 'CAROUSEL_ALBUM' | 'IMAGE';
  engagement_rate: number;
  permalink?: string | null;
  timestamp?: string | null;
  hook_formula?: string | null;
}

export interface ReferenceAnalysis {
  username: string;
  status: 'ok' | 'not_professional' | 'not_found' | 'error';
  error_message?: string | null;
  followers?: number | null;
  posts_per_week?: number | null;
  format_mix?: Record<'REELS' | 'CAROUSEL_ALBUM' | 'IMAGE', number> | null;
  top_posts?: ReferenceTopPost[] | null;
  hook_formulas?: string[] | null;
  /** false: más de 50 veces tus seguidores (no se usa para sugerir mix ni frecuencia) */
  comparable?: boolean | null;
  fetched_at?: string | null;
}

export interface ReferenceAccountsResponse {
  references: ReferenceAnalysis[];
  summary: string;
  refreshed: boolean;
}

export interface Milestone {
  date: string;
  event: string;
}

export interface ShotItem {
  format: ContentFormat;
  brief: string;
}

export interface PlanGap {
  content_type: ContentFormat | string;
  photos_needed: number;
  videos_needed: number;
  photos_available: number;
  brief?: string | null;
}

export interface MonthlyCampaign {
  id?: string;
  account_id: number;
  month_date: string;
  strategy_mode: StrategyMode;
  title: string;
  description: string;
  milestones: Milestone[];
  weekly_focus: Record<string, string>;
  shot_list?: Record<string, ShotItem[]>;
  status?: 'pending_approval' | 'approved' | 'rejected';
  generated_by?: 'manual' | 'hermes';
  resolved_at?: string | null;
}

/** Rangos de hashtags que usa el agente (AD-2); única fuente para la UI. */
export const HASHTAG_LEVELS: { value: HashtagStrategy; label: string; range: string }[] = [
  { value: 'minimal',  label: 'Mínimos',   range: '1–2' },
  { value: 'moderate', label: 'Moderados', range: '3–4' },
  { value: 'maximum',  label: 'Máximos',   range: '5'   },
];
export type ContentFormat = 'post' | 'reel' | 'carousel' | 'story';

export interface LintRequest {
  caption: string;
  keywords?: string[];
  format?: 'post' | 'reel' | 'carousel';
}

export interface SlopHit {
  term: string;
  index: number;
  suggestion: string;
}

export interface SlopReport {
  score: number;
  hits: SlopHit[];
  invisible_chars: number;
  em_dash_count: number;
}

export interface HookReport {
  formula_id?: number | null;
  formula_name?: string | null;
  score: number;
  dealbreakers: string[];
}

export interface QualityWarning {
  code: string;
  message: string;
}

export interface QualityReport {
  visible_text: string;
  visible_length: number;
  truncated: boolean;
  hashtag_count: number;
  hashtag_limit: number;
  hashtags_over_limit: string[];
  keywords_missing_in_visible: string[];
  slop: SlopReport;
  hook: HookReport;
  warnings: QualityWarning[];
  /** Hermes movió el post a un día permitido (días específicos, AD-3). Fechas en hora local de la cuenta. */
  schedule_adjustment?: { from: string; to: string; reason: 'fixed_days' };
}

export interface HumanizeRequest {
  text: string;
  language?: 'es' | 'en';
  extra_banned?: string[];
}

export interface HumanizeChange {
  from: string;
  to: string;
  rule: string;
}

export interface HumanizeResponse {
  text: string;
  changes: HumanizeChange[];
}

export interface HookScoreRequest {
  hook: string;
  strategy_mode?: StrategyMode;
}

export interface HookAlternative {
  formula_id: number;
  name: string;
  template: string;
}

export interface HookFormula {
  id: number;
  name: string;
  template: string;
  best_for: string[];
}

export interface HookScoreResponse {
  formula_id?: number | null;
  formula_name?: string | null;
  score: number;
  dealbreakers: string[];
  alternatives: HookAlternative[];
}

export interface BeatItemInput {
  label: string;
  text: string;
}

export interface BeatsRequest {
  beats: BeatItemInput[];
  wpm?: number;
}

export interface BeatItemOutput {
  label: string;
  text?: string;
  start_s: number;
  end_s: number;
  duration_s: number;
  alert?: 'OVER_4S' | null;
}

export interface BeatsResponse {
  beats: BeatItemOutput[];
  total_s: number;
  loops_to_hook: boolean;
}

export interface ProfileAuditItem {
  id: string;
  label: string;
  passed: boolean;
  weight: number;
  tip: string;
}

export interface ProfileAuditResponse {
  score: number;
  items: ProfileAuditItem[];
  bio_rewrite?: string | null;
}

// --- Generadores de Formato (Fase C) ---

export interface ReelHookCandidate {
  text: string;
  score: number;
  formula_id?: number | null;
  formula_name?: string | null;
}

export interface ReelOut {
  hooks: ReelHookCandidate[];
  beats: BeatsResponse;
  on_screen_text: string[];
  caption: string;
  report: QualityReport;
}

// posts.content_structure: slides (carrusel) | hooks + beats + texto en pantalla (Reel)
export interface ContentStructure {
  topic?: string | null;
  delivery?: 'instagram' | 'telegram' | null;
  failed_frame_index?: number | null;
  frames?: StoryFrame[];
  slides?: CarouselSlide[];
  hooks?: ReelHookCandidate[];
  beats?: BeatsResponse;
  on_screen_text?: string[];
}

export type CarouselSlideRole = 'cover' | 'stake' | 'idea' | 'recap' | 'cta' | 'photo';

export interface CarouselSlide {
  index: number;
  role: CarouselSlideRole;
  text: string;
  word_count?: number;
  drive_file_id?: string | null;
  media_url?: string | null;
  crop_anchor?: number | null;
}

export interface CarouselOut {
  slides: CarouselSlide[];
  caption: string;
  report: QualityReport;
  warnings?: string[];
}

export type StoryStickerType = 'poll' | 'question' | 'link' | 'dm_cta' | 'none';

export type StoryLayout = 'auto' | 'title' | 'labels' | 'framed';

export interface StoryFrame {
  index: number;
  role: string;
  text: string;
  sticker: StoryStickerType;
  sticker_payload?: Record<string, unknown> | null;
  media_type?: 'image' | 'video' | null;
  drive_file_id?: string | null;
  source_path?: string | null;
  source_url?: string | null;
  cover_url?: string | null;
  rendered_url?: string | null;
  layout?: StoryLayout | null;
  applied_layout?: Exclude<StoryLayout, 'auto'> | null;
  duration_seconds?: number | null;
  state?: 'pending' | 'publishing' | 'published' | 'sent' | string;
  instagram_post_id?: string | null;
  published_at?: string | null;
}

export interface StoryOut {
  frames: StoryFrame[];
  caption?: string | null;
  report?: QualityReport | null;
}

export interface RepurposeOut {
  reels: ReelOut[];
  carousels: CarouselOut[];
}

export interface ReelRequest {
  account_id: number;
  topic: string;
  strategy_mode?: StrategyMode;
  language?: 'es' | 'en';
}

export interface CarouselRequest {
  account_id: number;
  topic: string;
  slides?: number;
  strategy_mode?: StrategyMode;
  language?: 'es' | 'en';
}

export interface StoryRequest {
  account_id: number;
  topic?: string;
  strategy_mode?: StrategyMode;
  language?: 'es' | 'en';
}

export interface RepurposeRequest {
  account_id: number;
  transcript: string;
  strategy_mode?: StrategyMode;
  language?: 'es' | 'en';
}

// --- Profile Audit & Swipe File (Fase E) ---

export interface SwipeFileItem {
  post_id: string | number | null;
  hook_text: string;
  formula_id?: number | null;
  formula_name?: string | null;
  outlier_multiple?: number | null;
  sends_per_reach?: number | null;
  is_trial?: boolean;
  reels_skip_rate?: number | null;
  is_competitor?: boolean;
  post_type?: string | null;
  reference_username?: string | null;
  permalink?: string | null;
}

export type SwipeFileSource = 'own' | 'competitors' | 'all';

export interface SwipeFileByFormula {
  formula_id: number;
  formula_name?: string | null;
  count: number;
  avg_outlier?: number | null;
}

export interface SwipeFileResponse {
  items: SwipeFileItem[];
  by_formula: SwipeFileByFormula[];
}

// --- Conversión y Comunidad (Fase F) ---

export type CommentTriageLabel = 'lead' | 'question' | 'objection' | 'support' | 'noise';

export type CommentTriageSource = 'api' | 'unavailable' | 'manual';

export interface CommentTriageItem {
  id: string | number;
  text: string;
  username?: string | null;
  label: CommentTriageLabel;
  suggested_reply: string;
}

export type CommentTriageUnavailableReason = 'not_published' | 'story' | 'collaboration' | 'api_error';

export interface CommentsTriageResponse {
  source: CommentTriageSource;
  comments: CommentTriageItem[];
  unavailable_reason?: CommentTriageUnavailableReason | null;
}

export interface CommentsTriageManualRequest {
  comments: string[];
  account_id?: number;
  strategy_mode?: StrategyMode;
  language?: 'es' | 'en';
}

export interface ProspectCommentItem {
  type: number;
  type_name: string;
  text: string;
}

export interface ProspectCommentsRequest {
  target_post_text: string;
  account_id?: number;
  strategy_mode?: StrategyMode;
  language?: 'es' | 'en';
}

export interface ProspectCommentsResponse {
  suggestions: ProspectCommentItem[];
}

export interface DmFunnelRequest {
  keyword: string;
  resource_description: string;
  account_id?: number;
  language?: 'es' | 'en';
}

export interface DmFunnelResponse {
  delivery_dm: string;
  follow_ups: string[];
}

// --- Hermes Studio y Capa de Aprendizaje (AD-2, AD-3, AD-5, AD-12) ---

export type WorkshopType =
  | 'editorial_planner'
  | 'rapid_reaction'
  | 'daily_stories'
  | 'repurposing_evergreen'
  | 'radar_intelligence';

export type FactoryType = WorkshopType | 'learning' | 'telegram';

export interface MindLatestDecision {
  decision_id: number | string;
  verb: string;
  decision_type?: string;
  confidence?: number | null;
  created_at?: string | null;
}

export interface MindInfluenceRef {
  id: number | string;
  title?: string | null;
}

export interface MindInfluences {
  directives: (MindInfluenceRef | number | string)[];
  lessons: (MindInfluenceRef | number | string)[];
  rules?: (MindInfluenceRef | number | string)[];
}

export interface FactoryMindSummary {
  latest?: MindLatestDecision | null;
  influences: MindInfluences;
  influence_counts?: Record<string, number>;
  rule_count?: number;
  edited_posts_of?: string[];
  edited_counts?: Record<string, number>;
}

export interface RuleConflictRef {
  id: number | string;
  rule_text?: string | null;
}

export type RuleConflictStatus = 'pending' | 'kept_both' | 'replaced' | null;
export type RuleConflictResolution = 'replaced' | 'kept_both' | 'cancelled';

export interface BrandRule {
  id: number | string;
  rule_type: string;
  rule_text: string;
  conflicts_with_id?: number | null;
  conflicts_with?: RuleConflictRef | null;
  conflict_status?: RuleConflictStatus;
  source_correction_id?: number | null;
  workshop_type?: string | null;
  is_active?: boolean;
}

export type WorkshopStage = 'input' | 'fabrication' | 'review' | 'destination';

export type WorkshopSessionStatus =
  | 'queued'
  | 'running'
  | 'paused'
  | 'review'
  | 'needs_review'
  | 'ready'
  | 'stored'
  | 'dispatched'
  | 'failed'
  | 'discarded';

export type WorkshopSubstepStatus =
  | 'pending'
  | 'running'
  | 'done'
  | 'review'
  | 'needs_review'
  | 'error'
  | 'failed'
  | 'skipped';

export type GateMode = 'auto' | 'review' | 'on_issue';

export type ReviewMode = 'always' | 'on_issue' | 'none';

export interface WorkshopSubstep {
  id?: number;
  session_id?: string;
  position: number;
  step_key: string;
  status: WorkshopSubstepStatus;
  payload: Record<string, unknown>;
  decision_ids?: number[];
  created_at?: string;
  updated_at?: string;
}

export interface ReviewComment {
  id?: number;
  session_id?: string;
  piece_ref: string;
  body: string;
  correction_id?: number | null;
  rule_id?: number | null;
  author_user_id?: string | null;
  author_name?: string | null;
  created_at?: string;
}

export interface WorkshopSession {
  id: string;
  account_id: number;
  workshop_type: WorkshopType;
  trigger?: 'manual' | 'scheduled' | 'chained' | 'queue';
  stage: WorkshopStage;
  status: WorkshopSessionStatus;
  queue_position?: number | null;
  input: Record<string, unknown>;
  metadata: Record<string, unknown>;
  substeps?: WorkshopSubstep[];
  review_comments?: ReviewComment[];
  created_at?: string;
  updated_at?: string;
}

export type ScheduleFreq = 'daily' | 'weekly' | 'biweekly';

export interface WorkshopSchedule {
  freq: ScheduleFreq;
  day: number | null;
  hour: number;
  timezone: string;
}

export interface WorkshopScheduleRequest {
  account_id: number;
  workshop_type: WorkshopType;
  freq: ScheduleFreq;
  day?: number | null;
  hour: number;
}

export interface WorkshopScheduleResponse {
  workshop_type: WorkshopType;
  schedule: {
    freq: ScheduleFreq;
    day: number | null;
    hour: number;
  };
  next_run: string;
  plans_week_of?: string | null;
}

export interface WorkshopHubItem {
  workshop_type: WorkshopType;
  autorun: boolean;
  state: 'idle' | 'running' | 'review' | 'failed' | 'stored' | string;
  session_id?: string | null;
  stage?: WorkshopStage | null;
  substep_progress?: string | null;
  step_key?: string | null;
  failure_code?: string | null;
  queue_count: number;
  stored_count: number;
  summary?: string | null;
  schedule?: WorkshopSchedule | null;
  next_run?: string | null;
  plans_week_of?: string | null;
}

export interface WorkshopStartRequest {
  account_id: number;
  workshop_type: WorkshopType;
  input?: Record<string, unknown>;
}
export type StartRequest = WorkshopStartRequest;

export interface WorkshopContinueRequest {
  payload?: Record<string, unknown> | null;
}
export type ContinueRequest = WorkshopContinueRequest;

export interface WorkshopRunSubstepRequest {
  slot_index?: number | null;
  custom_instructions?: string | null;
}
export type RunSubstepRequest = WorkshopRunSubstepRequest;

export interface WorkshopPatchSubstepRequest {
  payload: Record<string, unknown>;
}
export type PatchSubstepRequest = WorkshopPatchSubstepRequest;

export interface ReviewCommentCreateRequest {
  piece_ref: string;
  body: string;
  regenerate?: boolean;
}
export type ReviewCommentCreate = ReviewCommentCreateRequest;

export type LatePostAction = 'skip' | 'reschedule' | 'publish_now';

export interface LatePostDecision {
  post_id: number;
  action: LatePostAction;
  scheduled_at?: string;
}

export interface LatePostInfo {
  post_id: number;
  scheduled_at: string | null;
  suggested_at: string | null;
}

export interface WorkshopDispatchRequest {
  dispatch_action: 'calendar' | 'publish_now' | 'in_2h' | 'save_draft';
  decisions?: LatePostDecision[];
}
export type DispatchRequest = WorkshopDispatchRequest;

export interface WorkshopAutorunRequest {
  account_id: number;
  workshop_type: WorkshopType;
  enabled: boolean;
}
export type AutorunRequest = WorkshopAutorunRequest;

export interface WorkshopQueuePatchRequest {
  position?: number | null;
  remove?: boolean;
}
export type QueuePatchRequest = WorkshopQueuePatchRequest;

export type PerformanceInsightType =
  | 'format_traction'
  | 'schedule_peak'
  | 'hook_retention'
  | 'topic_resonance'
  | 'algorithm_directive';

export interface PerformanceInsight {
  id: number;
  account_id: number;
  insight_type: PerformanceInsightType;
  insight_key: string;
  title: string;
  summary: string;
  metrics_payload?: Record<string, unknown>;
  confidence_score: number;
  generated_at: string;
  expires_at?: string | null;
  status?: 'pending' | 'approved' | 'discarded' | 'superseded' | string;
  category?: string;
  fit?: string;
  fit_reason?: string;
  action?: Record<string, unknown>;
  relation?: string | null;
  related_insight_id?: number | null;
  sources?: Array<{ title?: string; domain?: string; url?: string }>;
  created_at?: string;
}

export interface RadarRecommendation {
  id: number;
  account_id: number;
  insight_type: string;
  insight_key: string;
  title: string;
  summary: string;
  status: 'pending' | 'approved' | 'discarded' | 'superseded';
  category?: 'horarios' | 'formatos' | 'estilo' | 'temas' | 'descripciones';
  fit?: 'encaja' | 'neutral' | 'choca';
  fit_reason?: string;
  action?: {
    type: 'context' | 'strategy' | 'idea';
    workshops?: string[];
    patch?: Record<string, unknown>;
  };
  relation?: 'sustituye' | 'suma' | null;
  related_insight_id?: number | null;
  related_title?: string | null;
  sources?: Array<{ title?: string; domain?: string; url?: string }>;
  decision_id?: number | null;
  created_at?: string;
}

export type ContextGroupKey =
  | 'perfil'
  | 'campana'
  | 'invest'
  | 'leccion'
  | 'correccion'
  | 'limite'
  | 'material';

export type ConfidenceSource = 'measured' | 'model' | 'none';
export type DecisionOutcome = 'good' | 'bad' | 'pending';

export interface DecisionContextRef {
  id: string;
  title?: string | null;
}

export interface DecisionContextSummary {
  recorded: boolean;
  groups: Partial<Record<ContextGroupKey | string, DecisionContextRef[]>>;
}

export interface DecisionContextBlock {
  id: string;
  title?: string | null;
  text: string;
  source_kind?: string | null;
  source_id?: string | null;
  is_active?: boolean;
  status?: string | null;
  conflicts_with_id?: number | null;
  conflicts_with?: RuleConflictRef | null;
  conflict_status?: RuleConflictStatus;
}

export interface DecisionContextDetail {
  recorded: boolean;
  sent_at?: string | null;
  groups: Partial<Record<ContextGroupKey | string, DecisionContextBlock[]>>;
}

export interface ContextBlockStat {
  id?: string;
  block_id?: string;
  group: ContextGroupKey | string;
  title?: string | null;
  text?: string | null;
  source_kind?: string | null;
  source_id?: string | null;
  uses: number;
  good: number;
  bad: number;
  decision_ids: number[];
  is_active?: boolean;
  status?: string | null;
  conflicts_with_id?: number | null;
  conflicts_with?: RuleConflictRef | null;
  conflict_status?: RuleConflictStatus;
}

export interface MindDecisionItem {
  id: number;
  decision_type: string;
  confidence_score: number | null;
  confidence?: number | null;
  confidence_source?: ConfidenceSource | null;
  outcome?: DecisionOutcome;
  thumbnail_url?: string | null;
  context?: DecisionContextSummary;
  applied_rule_labels?: string[];
  rationale: string;
  status: string;
  factory?: string;
  previous_value?: unknown;
  applied_rule_ids?: string[];
  created_at?: string;
  tool_args?: Record<string, unknown> | null;
  verb?: string;
  topic?: string;
  summary?: string;
  origin?: string;
}

export type { TelegramSettings, TelegramDestination, TelegramSettingsPatch } from '../api/telegram';

