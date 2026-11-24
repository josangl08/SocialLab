// Shared types and helpers for Studio Mind components (AD-17)
import { driveThumbnailUrl, postThumbnailUrl } from '../../../api/media';
import type {
  BrandRule,
  ConfidenceSource,
  ContextBlockStat,
  ContextGroupKey,
  DecisionContextBlock,
  DecisionContextDetail,
  DecisionContextRef,
  DecisionContextSummary,
  DecisionOutcome,
  RuleConflictRef,
  RuleConflictResolution,
  RuleConflictStatus,
} from '../../../types';

export type {
  BrandRule,
  ConfidenceSource,
  ContextBlockStat,
  ContextGroupKey,
  DecisionContextBlock,
  DecisionContextDetail,
  DecisionContextRef,
  DecisionContextSummary,
  DecisionOutcome,
  RuleConflictRef,
  RuleConflictResolution,
  RuleConflictStatus,
};

export type SourceKind = 'strategy' | 'campaign' | 'rule' | 'output';

export interface Source {
  key: string;
  label: string;
  kind: SourceKind;
  count: number;
  conflict?: boolean;
}

export interface DecisionSummary {
  id: number;
  decision_type: string;
  confidence_score: number | null;
  confidence?: number | null;
  confidence_source?: ConfidenceSource | null;
  outcome?: DecisionOutcome;
  thumbnail_url?: string | null;
  context?: DecisionContextSummary;
  applied_rule_labels: string[];
  rationale: string;
  status: 'active' | 'overridden' | 'suggested' | 'accepted' | 'dismissed' | 'auto_applied';
  created_at: string;
  target_label?: string | null;
  campaign_label?: string | null;
  campaign_id?: string | null;
  related_post_id?: number | null;
  related_proposal_id?: string | null;
  proposal_week_start?: string | null;
  media_url?: string | null;
  post_type?: string | null;
  drive_file_id?: string | null;
  tool_args?: Record<string, unknown> | null;
  previous_value?: Record<string, unknown> | null;
  substep_id?: number | null;
}

export const CONTEXT_GROUP_ORDER: ContextGroupKey[] = [
  'perfil',
  'campana',
  'invest',
  'leccion',
  'correccion',
  'limite',
  'material',
];

export const CONTEXT_GROUP_META: Record<
  ContextGroupKey,
  { singular: string; plural?: string; initial: string }
> = {
  perfil: { singular: 'Perfil', initial: 'P' },
  campana: { singular: 'Campaña', initial: 'C' },
  invest: { singular: 'Investigación', plural: 'investigaciones', initial: 'I' },
  leccion: { singular: 'Lección', plural: 'lecciones', initial: 'L' },
  correccion: { singular: 'Corrección', plural: 'correcciones', initial: 'Co' },
  limite: { singular: 'Límite', initial: 'Lí' },
  material: { singular: 'Materia prima', initial: 'MP' },
};

export function contextGroupLabel(group: ContextGroupKey | string, count = 1): string {
  const meta = CONTEXT_GROUP_META[group as ContextGroupKey];
  if (!meta) return group;
  if (count > 1 && meta.plural) {
    return `${count} ${meta.plural}`;
  }
  return meta.singular;
}

export function postImageSrc(
  mediaUrl: string | null | undefined,
  driveFileId: string | null | undefined,
  token: string | null,
  postId?: number | null,
): string | null {
  if (postId && token && (mediaUrl || driveFileId)) {
    return postThumbnailUrl({ id: postId, media_url: mediaUrl, drive_file_id: driveFileId }, token);
  }
  if (driveFileId && token) return driveThumbnailUrl(driveFileId, token);
  return mediaUrl ?? null;
}

export interface DecisionsResponse {
  data: DecisionSummary[];
  meta: { total: number; page: number; per_page: number };
}

export interface GraphNode {
  id: string;
  type: string;
  data: Record<string, unknown>;
}

export interface ContextGraphResponse {
  nodes: GraphNode[];
  edges: { id: string; source: string; target: string; type?: string }[];
}

export interface StrategyNodeData {
  tone?: string | null;
  style_guide?: string | null;
  target_audience?: string | null;
  hashtag_strategy?: string | null;
  posting_frequency?: string | null;
  best_times?: unknown;
  content_type_mix?: unknown;
  memory_summary?: string | null;
}

export interface CampaignNodeData {
  title?: string | null;
  description?: string | null;
  strategy_mode?: string | null;
  weekly_focus?: Record<string, string> | null;
  milestones?: { date: string; event: string }[] | null;
  status?: string | null;
}

export interface RuleNodeData {
  rule_type?: string | null;
  rule_text?: string | null;
  conflicts_with?: { id: number; rule_text: string } | null;
}

export function findNode(graph: ContextGraphResponse | null, id: string): GraphNode | null {
  return graph?.nodes.find((n) => n.id === id) ?? null;
}

export function findNodeByType(graph: ContextGraphResponse | null, type: string): GraphNode | null {
  return graph?.nodes.find((n) => n.type === type) ?? null;
}

export interface PostDetail {
  id: number;
  post_type: string | null;
  scheduled_at: string | null;
  content: string | null;
  media_url: string | null;
  status: string | null;
  drive_file_id: string | null;
}

export interface CorrectionRow {
  id: number;
  content?: { edit_type?: string; user_message?: string; resolution?: string };
}

export interface DecisionDetail {
  decision: DecisionSummary & { applied_rule_ids?: number[] };
  applied_rules: BrandRule[];
  post: PostDetail | null;
  proposal: { id: string; week_start: string | null; status: string | null; slots: number } | null;
}

export interface AuditTrail {
  decision: DecisionSummary;
  applied_rules: BrandRule[];
  source_corrections: CorrectionRow[];
}

const VERBS: Record<string, string> = {
  supabase_create_post: 'Creó un post',
  supabase_create_proposal: 'Creó una propuesta',
  suggest_schedule_change: 'Sugirió un horario',
  suggest_mix_change: 'Sugirió una mezcla',
  suggest_pillars_change: 'Sugirió pilares',
  rapid_reaction_angle: 'Eligió el ángulo',
  daily_stories_angle: 'Eligió el enfoque',
  repurposing_evergreen_concept: 'Seleccionó el concepto',
  rapid_panel: 'Consultó al panel',
  rapid_extract: 'Eligió el extracto',
  rapid_angles: 'Propuso ángulos',
  rapid_piece: 'Creó la pieza',
  editorial_panel: 'Consultó al panel',
  editorial_plan_slot: 'Planificó una pieza',
  editorial_slot_caption: 'Redactó el caption',
  stories_sequence: 'Creó la secuencia',
  repurposing_thesis: 'Extrajo la tesis',
  repurposing_piece: 'Reformuló la pieza',
  radar_synthesis: 'Sintetizó hallazgos',
};

export function verbFor(decisionType: string): string {
  return VERBS[decisionType] ?? decisionType;
}

/** Color por tipo de decisión (no por formato de pieza): crear, sugerir, elegir, consultar o descartar */
export type DecisionTone = 'create' | 'suggest' | 'choose' | 'consult' | 'discard';

const TONE_OF: Record<string, DecisionTone> = {
  supabase_create_post: 'create',
  supabase_create_proposal: 'create',
  editorial_plan_slot: 'create',
  editorial_slot_caption: 'create',
  stories_sequence: 'create',
  repurposing_piece: 'create',
  suggest_schedule_change: 'suggest',
  suggest_mix_change: 'suggest',
  suggest_pillars_change: 'suggest',
  rapid_reaction_angle: 'choose',
  daily_stories_angle: 'choose',
  repurposing_evergreen_concept: 'choose',
  repurposing_thesis: 'choose',
  rapid_panel: 'consult',
  rapid_extract: 'choose',
  rapid_angles: 'choose',
  rapid_piece: 'create',
  editorial_panel: 'consult',
  radar_synthesis: 'consult',
};

export const TONE_LABEL: Record<DecisionTone, string> = {
  create: 'Creó',
  suggest: 'Sugirió',
  choose: 'Eligió',
  consult: 'Consultó',
  discard: 'Descartó',
};

export function decisionTone(d: { decision_type: string; status: DecisionSummary['status'] }): DecisionTone {
  if (d.status === 'dismissed' || d.status === 'overridden') return 'discard';
  return TONE_OF[d.decision_type] ?? 'consult';
}

const STATUS_LABEL: Record<DecisionSummary['status'], string> = {
  active: 'registrada',
  overridden: 'anulada',
  suggested: 'sugerencia',
  accepted: 'aceptada',
  dismissed: 'descartada',
  auto_applied: 'auto-aplicada',
};

export function statusLabel(s: DecisionSummary['status']): string {
  return STATUS_LABEL[s] ?? s;
}

export function fromReferences(d: { tool_args?: Record<string, unknown> | null }): boolean {
  return d.tool_args?.source === 'reference_accounts';
}

export function isSuggestion(d: { decision_type: string }): boolean {
  return (
    d.decision_type === 'suggest_schedule_change' ||
    d.decision_type === 'suggest_mix_change' ||
    d.decision_type === 'suggest_pillars_change'
  );
}

const RELATIVE = new Intl.RelativeTimeFormat('es', { numeric: 'auto' });
export function relativeTime(iso: string): string {
  const diffMs = Date.now() - new Date(iso).getTime();
  const days = Math.round(diffMs / 86_400_000);
  if (Math.abs(days) >= 1) return RELATIVE.format(-days, 'day');
  const hours = Math.round(diffMs / 3_600_000);
  if (Math.abs(hours) >= 1) return RELATIVE.format(-hours, 'hour');
  const mins = Math.round(diffMs / 60_000);
  return RELATIVE.format(-mins, 'minute');
}
