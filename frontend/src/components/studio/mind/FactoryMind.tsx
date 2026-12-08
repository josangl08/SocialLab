import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { apiClient, ApiError } from '../../../api/client';
import { workshopsApi, type OverrideDecisionConflict } from '../../../api/workshops';
import { ExpedienteCard } from './ExpedienteCard';
import {
  type BrandRule,
  type ContextBlockStat,
  type ContextGroupKey,
  type DecisionContextBlock,
  type DecisionContextDetail,
  type DecisionSummary,
  type DecisionTone,
  type RuleConflictRef,
  type RuleConflictResolution,
  type RuleConflictStatus,
  CONTEXT_GROUP_META,
  CONTEXT_GROUP_ORDER,
  contextGroupLabel,
  decisionTone,
  isSuggestion,
  TONE_LABEL,
  verbFor,
} from './types';
import type { FactoryMindSummary, FactoryType } from '../../../types';
import './FactoryMind.css';

type InfluenceItem = { id: number | string; title?: string | null } | number | string;

interface Influences {
  directives?: InfluenceItem[];
  lessons?: InfluenceItem[];
}

const SHORT_MONTHS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

/** Lunes de la semana de una fecha ISO (hora local), como `YYYY-MM-DD`; vacío si la fecha no es válida. */
function weekStartOf(iso?: string | null): string {
  const date = iso ? new Date(iso) : null;
  if (!date || Number.isNaN(date.getTime())) return '';
  const monday = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
  const mm = String(monday.getMonth() + 1).padStart(2, '0');
  const dd = String(monday.getDate()).padStart(2, '0');
  return `${monday.getFullYear()}-${mm}-${dd}`;
}

function formatWeekHeader(dateStr: string): string {
  const parts = dateStr.split('-');
  if (parts.length === 3) {
    const d = parseInt(parts[2], 10);
    const m = parseInt(parts[1], 10);
    if (m >= 1 && m <= 12) {
      return `Semana del ${d} ${SHORT_MONTHS[m - 1]}`;
    }
  }
  return `Semana del ${dateStr}`;
}

function formatSentAt(iso?: string | null): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const day = date.getDate();
  const month = SHORT_MONTHS[date.getMonth()] ?? '';
  const hh = String(date.getHours()).padStart(2, '0');
  const mm = String(date.getMinutes()).padStart(2, '0');
  return `${day} ${month}, ${hh}:${mm}`;
}

export interface DecisionRegenOptions {
  stepKey?: string;
  slotIndex?: number;
  customInstructions?: string;
  decision?: DecisionSummary;
}

export interface FactoryMindProps {
  accountId?: number;
  factory: FactoryType | string;
  decisions?: DecisionSummary[];
  rules?: BrandRule[];
  influences?: Influences;
  influence?: string;
  summary?: FactoryMindSummary | null;
  mindSummary?: FactoryMindSummary | null;
  selectedDecisionId?: number | null;
  onStats?: (stats: { decisions: number; rules: number }) => void;
  onRegeneratePiece?: (decisionId: number, options?: DecisionRegenOptions) => void;
  failure?: { message: string; step?: string; stepLabel?: string; when?: string } | null;
  onBack?: () => void;
  previousStationLabel?: string;
  onRetry?: () => void;
  onRefresh?: () => void;
}

interface ActiveContextFilter {
  blockId: string;
  group: string;
  title: string;
  decisionIds: number[];
}

interface ContextViewerState {
  decisionId: number | null;
  title: string;
  sentAt?: string | null;
  availableGroups: ContextGroupKey[];
  activeGroup: ContextGroupKey;
  groups: Partial<Record<ContextGroupKey, DecisionContextBlock[]>>;
  error: string | null;
}

interface ConfirmCancelConflictState {
  ruleId: string | number;
  contradictedId?: number | string | null;
  fromOverride?: boolean;
}

const CONFLICT_RESOLUTION_OPTIONS: ReadonlyArray<{
  resolution: RuleConflictResolution;
  label: string;
  variant: 'primary' | 'default' | 'danger';
}> = [
  { resolution: 'replaced', label: 'Sustituir', variant: 'primary' },
  { resolution: 'kept_both', label: 'Mantener las dos', variant: 'default' },
  { resolution: 'cancelled', label: 'Cancelar', variant: 'default' },
];

const CONTEXT_CATALOG_GROUPS: Array<{
  key: 'invest' | 'leccion' | 'correccion';
  heading: string;
  emptyText: string;
}> = [
  {
    key: 'invest',
    heading: 'Investigaciones',
    emptyText: 'Sin investigaciones registradas todavía.',
  },
  {
    key: 'leccion',
    heading: 'Lecciones',
    emptyText: 'Sin lecciones registradas todavía.',
  },
  {
    key: 'correccion',
    heading: 'Correcciones',
    emptyText: 'Sin correcciones registradas todavía.',
  },
];

function formatBlockTitle(
  title?: string | null,
  text?: string | null,
  fallback = ''
): string {
  const cleanTitle = title?.trim() ?? '';
  const cleanText = text?.trim() ?? '';
  if (
    cleanText &&
    cleanTitle &&
    cleanText.startsWith(cleanTitle) &&
    cleanText.length > cleanTitle.length
  ) {
    return cleanText;
  }
  return cleanTitle || cleanText || fallback;
}

function matchesContextFilter(decision: DecisionSummary, filter: ActiveContextFilter): boolean {
  if (filter.decisionIds.includes(decision.id)) {
    return true;
  }
  const refs = decision.context?.groups?.[filter.group] ?? [];
  return refs.some(
    (ref) =>
      (filter.blockId && String(ref.id) === filter.blockId) ||
      (filter.title && ref.title === filter.title)
  );
}

export const FactoryMind: React.FC<FactoryMindProps> = ({
  accountId,
  factory,
  decisions: propDecisions,
  rules: propRules,
  influences: propInfluences,
  influence,
  summary: propSummaryParam,
  mindSummary: propMindSummaryParam,
  selectedDecisionId: propSelectedDecisionId,
  onStats,
  onRegeneratePiece,
  failure,
  onBack,
  previousStationLabel,
  onRetry,
  onRefresh,
}) => {
  const propSummary = propSummaryParam ?? propMindSummaryParam;
  const hasSummaryProp = propSummaryParam !== undefined || propMindSummaryParam !== undefined;

  const [decisions, setDecisions] = useState<DecisionSummary[]>(propDecisions ?? []);
  const [loading, setLoading] = useState<boolean>(!propDecisions && accountId != null);
  const [rules, setRules] = useState<BrandRule[]>(propRules ?? []);
  const [rulesLoaded, setRulesLoaded] = useState<boolean>(Boolean(propRules));
  const [contextStats, setContextStats] = useState<ContextBlockStat[]>([]);
  const [statsLoading, setStatsLoading] = useState<boolean>(accountId != null);
  const [activeView, setActiveView] = useState<'decisions' | 'context'>('decisions');
  const [toneFilter, setToneFilter] = useState<DecisionTone | null>(null);
  const [contextFilter, setContextFilter] = useState<ActiveContextFilter | null>(null);
  // Sin una decisión señalada, «Ver qué falló» resalta la última decisión del paso que falló (si la hubo)
  const failedStepDecisionId = failure?.step
    ? (decisions.find((d) => (d.tool_args as { step_key?: string } | undefined)?.step_key === failure.step)?.id ?? null)
    : null;
  const selectedId = propSelectedDecisionId ?? failedStepDecisionId;
  const [correctionOpen, setCorrectionOpen] = useState(false);
  const [correctionText, setCorrectionText] = useState('');
  const [learnedRule, setLearnedRule] = useState<string | null>(null);
  const [pendingOverrideConflict, setPendingOverrideConflict] = useState<OverrideDecisionConflict | null>(null);
  const [revertError, setRevertError] = useState<{ id: number; message: string } | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [viewer, setViewer] = useState<ContextViewerState | null>(null);
  const [openViewerItems, setOpenViewerItems] = useState<Record<string, boolean>>({});
  const [confirmDismissKey, setConfirmDismissKey] = useState<string | null>(null);
  const [resolvingConflictKey, setResolvingConflictKey] = useState<string | null>(null);
  const [ruleActiveOverrides, setRuleActiveOverrides] = useState<Record<string, boolean>>({});
  const [resolvedConflictOverrides, setResolvedConflictOverrides] = useState<Record<string, RuleConflictStatus>>({});
  const [cancelledRuleIds, setCancelledRuleIds] = useState<Record<string, boolean>>({});
  const [confirmCancelConflict, setConfirmCancelConflict] = useState<ConfirmCancelConflictState | null>(null);
  const [dismissedInsightIds, setDismissedInsightIds] = useState<Record<string, boolean>>({});
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [copiedViewer, setCopiedViewer] = useState(false);

  const viewerRef = useRef<ContextViewerState | null>(null);
  const viewerAsideRef = useRef<HTMLElement | null>(null);
  const viewerOpenerRef = useRef<HTMLElement | null>(null);
  const wasViewerOpenRef = useRef(false);
  const contextDetailCacheRef = useRef<Record<number, DecisionContextDetail>>({});
  const conservarBtnRef = useRef<HTMLButtonElement | null>(null);
  const cancelTriggerRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    viewerRef.current = viewer;
  }, [viewer]);

  useEffect(() => {
    if (propDecisions) {
      setDecisions(propDecisions);
      setLoading(false);
    }
  }, [propDecisions]);

  useEffect(() => {
    if (propRules) {
      setRules(propRules);
      setRulesLoaded(true);
    }
  }, [propRules]);

  useEffect(() => {
    if (propDecisions && propRules && (propInfluences || hasSummaryProp)) {
      setLoading(false);
      setStatsLoading(false);
      return;
    }
    if (accountId == null) {
      setLoading(false);
      setStatsLoading(false);
      return;
    }
    if (!propDecisions) {
      setLoading(true);
    }
    setStatsLoading(true);
    let isCancelled = false;

    const decPromise = !propDecisions && workshopsApi.listMindDecisions
      ? workshopsApi.listMindDecisions(accountId, { factory, ...(influence ? { influence } : {}) }).catch(() => null)
      : Promise.resolve(null);
    const rulesPromise =
      !propRules && workshopsApi.listRules
        ? workshopsApi.listRules(accountId, factory).catch(() => null)
        : Promise.resolve(null);
    const statsPromise = workshopsApi.getMindContextStats
      ? workshopsApi.getMindContextStats(accountId, factory).catch(() => null)
      : Promise.resolve(null);

    setRuleActiveOverrides({});
    setResolvedConflictOverrides({});
    setCancelledRuleIds({});
    setConfirmCancelConflict(null);
    setDismissedInsightIds({});
    setConfirmDismissKey(null);
    setResolvingConflictKey(null);
    setPendingOverrideConflict(null);
    setActionError(null);

    Promise.all([decPromise, rulesPromise, statsPromise])
      .then(([decRes, rulesRes, statsRes]) => {
        if (isCancelled) return;
        if (!propDecisions && decRes?.data) {
          setDecisions(decRes.data as DecisionSummary[]);
        }
        if (!propRules && rulesRes) {
          const rulesList = Array.isArray(rulesRes) ? rulesRes : (rulesRes as { data?: BrandRule[] })?.data ?? [];
          setRules(rulesList);
          setRulesLoaded(true);
        }
        if (statsRes?.data) {
          setContextStats(statsRes.data);
        }
      })
      .catch(() => {})
      .finally(() => {
        if (!isCancelled) {
          setLoading(false);
          setStatsLoading(false);
        }
      });

    return () => {
      isCancelled = true;
    };
  }, [accountId, factory, influence, propDecisions, propRules, propInfluences, propSummary, hasSummaryProp]);

  useEffect(() => {
    if (loading || (accountId == null && !propDecisions)) return;
    onStats?.({ decisions: decisions.length, rules: rules.filter((r) => r.is_active !== false).length });
  }, [loading, accountId, propDecisions, decisions.length, rules, onStats]);

  // Foco inicial en «Conservar» al abrir la confirmación de descarte de corrección
  useEffect(() => {
    if (!confirmCancelConflict) return;
    conservarBtnRef.current?.focus();
  }, [confirmCancelConflict]);

  // Foco inicial en el primer control del visor al abrir y retorno al cerrar
  const isViewerOpen = Boolean(viewer);
  useEffect(() => {
    if (isViewerOpen && !wasViewerOpenRef.current) {
      wasViewerOpenRef.current = true;
      if (!viewerOpenerRef.current) {
        viewerOpenerRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      }
      const aside = viewerAsideRef.current;
      if (aside) {
        const focusables = Array.from(
          aside.querySelectorAll<HTMLElement>(
            'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])'
          )
        ).filter(
          (el) =>
            !el.hasAttribute('hidden') &&
            el.getAttribute('aria-hidden') !== 'true' &&
            !el.closest('[hidden], [aria-hidden="true"]')
        );
        (focusables[0] ?? aside).focus();
      }
      return;
    }
    if (!isViewerOpen && wasViewerOpenRef.current) {
      wasViewerOpenRef.current = false;
      const opener = viewerOpenerRef.current;
      viewerOpenerRef.current = null;
      if (opener && opener.isConnected) {
        opener.focus();
      }
    }
  }, [isViewerOpen]);

  useEffect(() => {
    if (!isViewerOpen || confirmCancelConflict) return;
    const handleTabTrap = (event: KeyboardEvent) => {
      if (event.key !== 'Tab') return;
      const aside = viewerAsideRef.current;
      if (!aside) return;
      const focusables = Array.from(
        aside.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])'
        )
      ).filter(
        (el) =>
          !el.hasAttribute('hidden') &&
          el.getAttribute('aria-hidden') !== 'true' &&
          !el.closest('[hidden], [aria-hidden="true"]')
      );
      if (focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement;
      if (event.shiftKey) {
        if (active === first || !aside.contains(active)) {
          event.preventDefault();
          last.focus();
        }
      } else if (active === last || !aside.contains(active)) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', handleTabTrap);
    return () => document.removeEventListener('keydown', handleTabTrap);
  }, [isViewerOpen, confirmCancelConflict]);

  // Cerrar confirmación de conflicto o el visor con Escape sin propagar al cajón padre
  useEffect(() => {
    if (!viewer && !confirmCancelConflict) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        if (confirmCancelConflict) {
          setConfirmCancelConflict(null);
          setResolvingConflictKey(null);
          cancelTriggerRef.current?.focus?.();
          return;
        }
        setViewer(null);
      }
    };
    document.addEventListener('keydown', handleKeyDown, true);
    return () => document.removeEventListener('keydown', handleKeyDown, true);
  }, [viewer, confirmCancelConflict]);

  const correctionDecision = viewer?.decisionId != null
    ? (decisions.find((d) => d.id === viewer.decisionId) ?? null)
    : null;

  // «Corregir a Billy» abre el visor de la decisión con el panel de corrección a la vista
  const handleCorrectDecision = async (d: DecisionSummary, opener?: HTMLElement | null) => {
    setLearnedRule(null);
    setPendingOverrideConflict(null);
    setRevertError(null);
    setCorrectionText('');
    const firstGroup = CONTEXT_GROUP_ORDER.find((k) => (d.context?.groups?.[k]?.length ?? 0) > 0) ?? 'perfil';
    await handleOpenContextGroup(d, firstGroup, opener);
    if (!d.context?.recorded) {
      // Decisión anterior al registro: sin grupos que mostrar, solo el aviso y la corrección
      setViewer((curr) => (curr ? { ...curr, availableGroups: [], groups: {} } : curr));
    }
    setCorrectionOpen(true);
  };

  const refreshMindData = useCallback(async () => {
    contextDetailCacheRef.current = {};
    if (accountId == null) {
      onRefresh?.();
      return;
    }
    const activeViewerDecisionId = viewerRef.current?.decisionId ?? null;
    const decPromise =
      !propDecisions && workshopsApi.listMindDecisions
        ? workshopsApi.listMindDecisions(accountId, { factory, ...(influence ? { influence } : {}) }).catch(() => null)
        : Promise.resolve(null);
    const rulesPromise =
      !propRules && workshopsApi.listRules
        ? workshopsApi.listRules(accountId, factory).catch(() => null)
        : Promise.resolve(null);
    const statsPromise = workshopsApi.getMindContextStats
      ? workshopsApi.getMindContextStats(accountId, factory).catch(() => null)
      : Promise.resolve(null);
    const detailPromise =
      activeViewerDecisionId != null && workshopsApi.getDecisionContext
        ? workshopsApi.getDecisionContext(accountId, activeViewerDecisionId).catch(() => null)
        : Promise.resolve(null);

    const [decRes, rulesRes, statsRes, detailRes] = await Promise.all([
      decPromise,
      rulesPromise,
      statsPromise,
      detailPromise,
    ]);

    if (!propDecisions && decRes?.data) {
      setDecisions(decRes.data as DecisionSummary[]);
    }
    if (!propRules && rulesRes) {
      const rulesList = Array.isArray(rulesRes) ? rulesRes : (rulesRes as { data?: BrandRule[] })?.data ?? [];
      setRules(rulesList);
      setRulesLoaded(true);
    }
    if (statsRes?.data) {
      setContextStats(statsRes.data);
      setViewer((curr) => {
        if (!curr || curr.decisionId != null) return curr;
        const currentBlocks = curr.groups[curr.activeGroup] ?? [];
        const updatedBlocks = currentBlocks.map((b) => {
          const fresh = statsRes.data.find(
            (s) =>
              (s.block_id && String(s.block_id) === String(b.id)) ||
              (s.id && String(s.id) === String(b.id)) ||
              (s.source_id && b.source_id && String(s.source_id) === String(b.source_id) && s.group === curr.activeGroup)
          );
          if (!fresh) return b;
          return {
            ...b,
            is_active: fresh.is_active,
            status: fresh.status,
            conflicts_with_id: fresh.conflicts_with_id,
            conflicts_with: fresh.conflicts_with,
            conflict_status: fresh.conflict_status,
          };
        });
        return { ...curr, groups: { ...curr.groups, [curr.activeGroup]: updatedBlocks } };
      });
    }
    if (activeViewerDecisionId != null && detailRes) {
      contextDetailCacheRef.current[activeViewerDecisionId] = detailRes;
      setViewer((curr) => {
        if (!curr || curr.decisionId !== activeViewerDecisionId) return curr;
        const detailGroups = detailRes.groups ?? {};
        const orderedGroups = CONTEXT_GROUP_ORDER.filter(
          (k) => (detailGroups[k]?.length ?? 0) > 0 || curr.availableGroups.includes(k)
        );
        return {
          ...curr,
          sentAt: detailRes.sent_at ?? curr.sentAt,
          availableGroups: orderedGroups,
          groups: detailGroups,
        };
      });
    }
    onRefresh?.();
  }, [accountId, factory, influence, onRefresh, propDecisions, propRules]);

  const resolveRuleId = (sourceId?: string | null, title?: string | null): string | null => {
    if (sourceId != null && String(sourceId).trim() !== '') {
      return String(sourceId);
    }
    if (title) {
      const matchedByTitle = rules.find(
        (r) => r.rule_text === title || r.rule_text.startsWith(title)
      );
      if (matchedByTitle?.id != null) return String(matchedByTitle.id);
    }
    return null;
  };

  const isRuleActive = (ruleId: string | null, itemIsActive?: boolean): boolean => {
    if (ruleId && Object.prototype.hasOwnProperty.call(ruleActiveOverrides, ruleId)) {
      return ruleActiveOverrides[ruleId];
    }
    if (typeof itemIsActive === 'boolean') {
      return itemIsActive;
    }
    if (ruleId) {
      const matched = rules.find((r) => String(r.id) === ruleId);
      if (matched) return matched.is_active !== false;
      const matchedStat = contextStats.find(
        (s) => s.group === 'correccion' && String(s.source_id ?? '') === ruleId
      );
      if (typeof matchedStat?.is_active === 'boolean') return matchedStat.is_active;
      if (rulesLoaded) return false;
    }
    return true;
  };

  const getUnresolvedConflict = (
    ruleId: string | null,
    item?: {
      conflicts_with_id?: number | null;
      conflicts_with?: RuleConflictRef | null;
      conflict_status?: RuleConflictStatus;
    }
  ): { ruleId: string; contradictedId: number | string | null; contradictedText: string } | null => {
    if (!ruleId) return null;
    const matched = rules.find((r) => String(r.id) === ruleId);
    const matchedStat = contextStats.find(
      (s) => s.group === 'correccion' && String(s.source_id ?? '') === ruleId
    );
    const effectiveStatus = Object.prototype.hasOwnProperty.call(resolvedConflictOverrides, ruleId)
      ? resolvedConflictOverrides[ruleId]
      : (item?.conflict_status ?? matched?.conflict_status ?? matchedStat?.conflict_status ?? null);
    if (effectiveStatus === 'replaced' || effectiveStatus === 'kept_both') {
      return null;
    }
    const conflictsWith = item?.conflicts_with ?? matched?.conflicts_with ?? matchedStat?.conflicts_with ?? null;
    const conflictsWithId =
      conflictsWith?.id ??
      item?.conflicts_with_id ??
      matched?.conflicts_with_id ??
      matchedStat?.conflicts_with_id ??
      null;
    if (!conflictsWith && conflictsWithId == null) {
      return null;
    }
    const contradictedFromRules =
      conflictsWithId != null ? rules.find((r) => String(r.id) === String(conflictsWithId))?.rule_text : null;
    const contradictedText = conflictsWith?.rule_text || contradictedFromRules || 'otra regla activa';
    return {
      ruleId,
      contradictedId: conflictsWithId,
      contradictedText,
    };
  };

  const handleToggleRuleActive = async (ruleId: string, currentlyActive: boolean) => {
    setActionBusy(true);
    setActionError(null);
    try {
      if (currentlyActive) {
        await (workshopsApi.deactivateRule
          ? workshopsApi.deactivateRule(ruleId)
          : apiClient.post(`/api/workshops/rules/${ruleId}/deactivate`, {}));
      } else {
        await (workshopsApi.activateRule
          ? workshopsApi.activateRule(ruleId)
          : apiClient.post(`/api/workshops/rules/${ruleId}/activate`, {}));
      }
      setRuleActiveOverrides((prev) => ({ ...prev, [ruleId]: !currentlyActive }));
      await refreshMindData();
    } catch (err) {
      setActionError(
        err instanceof ApiError && err.detail
          ? err.detail
          : 'No se ha podido actualizar la regla. Vuelve a intentarlo.'
      );
    } finally {
      setActionBusy(false);
    }
  };

  const handleDismissLesson = async (insightId: string) => {
    setActionBusy(true);
    setActionError(null);
    try {
      await (workshopsApi.dismissPerformanceInsight
        ? workshopsApi.dismissPerformanceInsight(Number(insightId))
        : apiClient.post(`/api/agent/performance-insights/${insightId}/dismiss`, {}));
      setDismissedInsightIds((prev) => ({ ...prev, [insightId]: true }));
      setConfirmDismissKey(null);
      await refreshMindData();
    } catch (err) {
      setActionError(
        err instanceof ApiError && err.detail
          ? err.detail
          : 'No se ha podido descartar la lección. Vuelve a intentarlo.'
      );
    } finally {
      setActionBusy(false);
    }
  };

  const handleResolveConflict = async (
    ruleId: string | number,
    resolution: RuleConflictResolution,
    contradictedId?: number | string | null
  ): Promise<boolean> => {
    setActionBusy(true);
    setActionError(null);
    try {
      await (workshopsApi.resolveRule
        ? workshopsApi.resolveRule(ruleId, resolution)
        : apiClient.post(`/api/workshops/rules/${ruleId}/resolve`, { resolution }));
      const key = String(ruleId);
      setConfirmCancelConflict(null);
      setResolvingConflictKey(null);
      setResolvedConflictOverrides((prev) => ({
        ...prev,
        [key]: resolution === 'cancelled' ? 'replaced' : resolution,
      }));
      if (resolution === 'replaced') {
        setRuleActiveOverrides((prev) => ({
          ...prev,
          [key]: true,
          ...(contradictedId != null ? { [String(contradictedId)]: false } : {}),
        }));
      } else if (resolution === 'kept_both') {
        setRuleActiveOverrides((prev) => ({ ...prev, [key]: true }));
      } else if (resolution === 'cancelled') {
        setCancelledRuleIds((prev) => ({ ...prev, [key]: true }));
        setRules((prev) => prev.filter((r) => String(r.id) !== key));
        setContextStats((prev) =>
          prev.filter(
            (s) => !(s.group === 'correccion' && String(s.source_id ?? '') === key)
          )
        );
        setViewer((curr) => {
          if (!curr) return curr;
          const corrBlocks = curr.groups.correccion;
          if (!corrBlocks) return curr;
          const filtered = corrBlocks.filter((b) => {
            const bRuleId = resolveRuleId(b.source_id, b.title);
            return bRuleId !== key && String(b.source_id ?? '') !== key;
          });
          return { ...curr, groups: { ...curr.groups, correccion: filtered } };
        });
      }
      await refreshMindData();
      return true;
    } catch (err) {
      setConfirmCancelConflict(null);
      setActionError(
        err instanceof ApiError && err.detail
          ? err.detail
          : 'No se ha podido resolver el conflicto. Vuelve a intentarlo.'
      );
      return false;
    } finally {
      setActionBusy(false);
    }
  };

  const handleResolveOverrideConflict = async (resolution: RuleConflictResolution) => {
    if (!pendingOverrideConflict) return;
    const ruleId = pendingOverrideConflict.id ?? pendingOverrideConflict.rule_id;
    if (ruleId == null) {
      setPendingOverrideConflict(null);
      return;
    }
    const ruleText = pendingOverrideConflict.rule_text;
    const contradictedId =
      pendingOverrideConflict.conflicts_with?.id ?? pendingOverrideConflict.conflicts_with_id;
    const ok = await handleResolveConflict(ruleId, resolution, contradictedId);
    if (!ok) return;
    setPendingOverrideConflict(null);
    if (resolution === 'replaced' || resolution === 'kept_both') {
      setLearnedRule(ruleText || 'Corrección aplicada');
    }
  };

  const handleCorrect = async () => {
    if (!correctionDecision || !correctionText.trim()) return;
    setIsSubmitting(true);
    setActionError(null);
    setPendingOverrideConflict(null);
    try {
      const res = await workshopsApi.overrideDecision(correctionDecision.id, {
        user_message: correctionText,
        workshop_type: factory,
      });
      if (res?.conflict) {
        setPendingOverrideConflict(res.conflict);
        setLearnedRule(null);
      } else if (res?.learned_rule) {
        setLearnedRule(res.learned_rule);
      } else {
        setLearnedRule(correctionText);
      }
      setCorrectionText('');
      await refreshMindData();
    } catch (err) {
      setActionError(
        err instanceof ApiError && err.detail
          ? err.detail
          : 'No se ha podido guardar la corrección. Vuelve a intentarlo.'
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleRevert = async (decision: DecisionSummary) => {
    setIsSubmitting(true);
    setRevertError(null);
    try {
      await apiClient.post(`/api/agent/decisions/${decision.id}/revert-auto-tuning`, {});
      const revertedDecisionId = decision.id;
      setDecisions((curr) =>
        curr.map((d) => (d.id === revertedDecisionId ? { ...d, status: 'overridden' } : d))
      );
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.detail || err.message
          : err instanceof Error
            ? err.message
            : 'No se ha podido revertir el ajuste. Vuelve a intentarlo.';
      setRevertError({ id: decision.id, message });
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleOpenContextGroup = async (
    decision: DecisionSummary,
    group: ContextGroupKey,
    opener?: HTMLElement | null
  ) => {
    viewerOpenerRef.current =
      opener ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    setCorrectionOpen(false);
    setCopiedViewer(false);
    setOpenViewerItems({});
    setConfirmDismissKey(null);
    setResolvingConflictKey(null);
    setActionError(null);
    const summaryGroups = CONTEXT_GROUP_ORDER.filter(
      (k) => (decision.context?.groups?.[k]?.length ?? 0) > 0
    );
    const availableGroups = summaryGroups.includes(group) ? summaryGroups : [...summaryGroups, group];
    const title = `Lo que recibió «${verbFor(decision.decision_type)}»`;

    let detail = contextDetailCacheRef.current[decision.id];
    let errorMsg: string | null = null;

    if (!detail && accountId != null && workshopsApi.getDecisionContext) {
      try {
        detail = await workshopsApi.getDecisionContext(accountId, decision.id);
        contextDetailCacheRef.current[decision.id] = detail;
      } catch {
        errorMsg = 'No se ha podido cargar el texto exacto. Vuelve a intentarlo.';
      }
    }

    const detailGroups = detail?.groups ?? {};
    const orderedGroups = CONTEXT_GROUP_ORDER.filter(
      (k) => (detailGroups[k]?.length ?? 0) > 0 || availableGroups.includes(k)
    );
    const activeGroup = orderedGroups.includes(group) ? group : (orderedGroups[0] ?? group);

    setViewer({
      decisionId: decision.id,
      title,
      sentAt: detail?.sent_at ?? decision.created_at,
      availableGroups: orderedGroups,
      activeGroup,
      groups: detailGroups,
      error: errorMsg,
    });
  };

  const handleOpenStatViewer = async (stat: ContextBlockStat, opener?: HTMLElement | null) => {
    viewerOpenerRef.current =
      opener ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    setCopiedViewer(false);
    setOpenViewerItems({});
    setConfirmDismissKey(null);
    setResolvingConflictKey(null);
    setActionError(null);
    const groupKey = (CONTEXT_GROUP_ORDER.includes(stat.group as ContextGroupKey)
      ? stat.group
      : 'material') as ContextGroupKey;

    if (stat.text) {
      const block: DecisionContextBlock = {
        id: String(stat.block_id ?? stat.id ?? stat.title ?? 'bloque'),
        title: stat.title,
        text: stat.text,
        source_kind: stat.source_kind,
        source_id: stat.source_id,
        is_active: stat.is_active,
        status: stat.status,
        conflicts_with_id: stat.conflicts_with_id,
        conflicts_with: stat.conflicts_with,
        conflict_status: stat.conflict_status,
      };
      setViewer({
        decisionId: null,
        title: `Lo que recibió «${contextGroupLabel(groupKey)}»`,
        sentAt: null,
        availableGroups: [groupKey],
        activeGroup: groupKey,
        groups: { [groupKey]: [block] },
        error: null,
      });
      return;
    }

    const decisionId = stat.decision_ids?.[0];
    if (decisionId != null && accountId != null && workshopsApi.getDecisionContext) {
      try {
        const detail =
          contextDetailCacheRef.current[decisionId] ??
          (await workshopsApi.getDecisionContext(accountId, decisionId));
        contextDetailCacheRef.current[decisionId] = detail;
        const available = CONTEXT_GROUP_ORDER.filter((k) => (detail.groups?.[k]?.length ?? 0) > 0);
        setViewer({
          decisionId: null,
          title: `Lo que recibió «${contextGroupLabel(groupKey)}»`,
          sentAt: detail.sent_at,
          availableGroups: available.length > 0 ? available : [groupKey],
          activeGroup: available.includes(groupKey) ? groupKey : (available[0] ?? groupKey),
          groups: detail.groups ?? {},
          error: null,
        });
      } catch {
        setViewer({
          decisionId: null,
          title: `Lo que recibió «${contextGroupLabel(groupKey)}»`,
          sentAt: null,
          availableGroups: [groupKey],
          activeGroup: groupKey,
          groups: {},
          error: 'No se ha podido cargar el texto exacto. Vuelve a intentarlo.',
        });
      }
    }
  };

  const handleFilterByStat = (stat: ContextBlockStat) => {
    setContextFilter({
      blockId: String(stat.block_id ?? stat.id ?? ''),
      group: stat.group,
      title: stat.title?.trim() || contextGroupLabel(stat.group),
      decisionIds: stat.decision_ids ?? [],
    });
    setActiveView('decisions');
  };

  const handleCopyViewerText = async () => {
    if (!viewer) return;
    const blocks = viewer.groups[viewer.activeGroup] ?? [];
    const text = blocks.map((b) => b.text).join('\n\n');
    if (!text) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
        setCopiedViewer(true);
      }
    } catch {
      // Silencioso si el portapapeles no está disponible en el entorno
    }
  };

  const contextFilteredDecisions = useMemo(() => {
    if (!contextFilter) return decisions;
    return decisions.filter((d) => matchesContextFilter(d, contextFilter));
  }, [decisions, contextFilter]);

  const toneCounts = useMemo(() => {
    const counts: Partial<Record<DecisionTone, number>> = {};
    for (const d of contextFilteredDecisions) {
      const t = decisionTone(d);
      counts[t] = (counts[t] ?? 0) + 1;
    }
    return counts;
  }, [contextFilteredDecisions]);

  const groupedDecisions = useMemo(() => {
    const groups: { [key: string]: DecisionSummary[] } = {};
    const order: string[] = [];

    for (const d of contextFilteredDecisions) {
      if (toneFilter && decisionTone(d) !== toneFilter) continue;
      const key = d.proposal_week_start || weekStartOf(d.created_at);
      if (!groups[key]) {
        groups[key] = [];
        order.push(key);
      }
      groups[key].push(d);
    }

    return order.map((key) => {
      const items = [...groups[key]].sort((a, b) => {
        const aConf = a.confidence !== undefined ? a.confidence : a.confidence_score;
        const bConf = b.confidence !== undefined ? b.confidence : b.confidence_score;
        const aLow = aConf !== undefined && aConf !== null && aConf < 0.60 ? 0 : 1;
        const bLow = bConf !== undefined && bConf !== null && bConf < 0.60 ? 0 : 1;
        if (aLow !== bLow) return aLow - bLow;
        return 0;
      });

      const title = key ? formatWeekHeader(key) : null;
      return { key, title, items };
    });
  }, [contextFilteredDecisions, toneFilter]);

  const alwaysPresentByGroup = useMemo(() => {
    const byGroup: Partial<Record<'perfil' | 'campana' | 'limite', ContextBlockStat>> = {};
    for (const item of contextStats) {
      if (item.group === 'perfil' || item.group === 'campana' || item.group === 'limite') {
        if (!byGroup[item.group]) {
          byGroup[item.group] = item;
        }
      }
    }
    return byGroup;
  }, [contextStats]);

  const rawViewerBlocks = viewer ? (viewer.groups[viewer.activeGroup] ?? []) : [];
  const viewerBlocks =
    viewer?.activeGroup === 'correccion'
      ? rawViewerBlocks.filter((b) => {
          const bRuleId = resolveRuleId(b.source_id, b.title);
          return (
            (!bRuleId || !cancelledRuleIds[bRuleId]) &&
            !cancelledRuleIds[String(b.source_id ?? '')]
          );
        })
      : rawViewerBlocks;

  // Fuera del cajón (portal): en pantallas anchas la hoja mide lo mismo que el cajón; en móvil, todo el ancho
  const viewerWidth =
    viewer && typeof window !== 'undefined' && window.innerWidth >= 768
      ? document.querySelector('.factory-drawer--open')?.getBoundingClientRect().width
      : undefined;

  const renderConflictResolutionButtons = (
    onPick: (resolution: RuleConflictResolution) => void,
    cancelContext: ConfirmCancelConflictState,
  ) => (
    <div className="factory-mind__conflict-acts">
      {CONFLICT_RESOLUTION_OPTIONS.map((opt) => (
        <button
          key={opt.resolution}
          type="button"
          className={`factory-mind__cat-btn${opt.variant !== 'default' ? ` factory-mind__cat-btn--${opt.variant}` : ''}`}
          disabled={actionBusy}
          onClick={() => {
            if (opt.resolution === 'cancelled') {
              cancelTriggerRef.current = document.activeElement as HTMLElement | null;
              setActionError(null);
              setConfirmCancelConflict(cancelContext);
              return;
            }
            onPick(opt.resolution);
          }}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );

  const renderDismissConfirmBox = (insightId: string) => (
    <div
      className="factory-mind__confirm-box"
      role="alertdialog"
      aria-label="Confirmar descarte de lección"
    >
      <p className="factory-mind__confirm-text">
        ¿Descartar esta lección? Si los datos cambian de tendencia, volverá a aparecer.
      </p>
      <div className="factory-mind__confirm-acts">
        <button
          type="button"
          className="factory-mind__cat-btn"
          disabled={actionBusy}
          onClick={() => setConfirmDismissKey(null)}
        >
          Conservar
        </button>
        <button
          type="button"
          className="factory-mind__cat-btn factory-mind__cat-btn--danger"
          disabled={actionBusy}
          onClick={() => void handleDismissLesson(insightId)}
        >
          {actionBusy ? 'Descartando…' : 'Descartar lección'}
        </button>
      </div>
    </div>
  );

  return (
    <div className="factory-mind">
      {onBack && previousStationLabel && (
        <button
          type="button"
          className="btn btn-sm studio-btn-secondary align-self-start mb-2"
          onClick={onBack}
        >
          ← Volver a {previousStationLabel}
        </button>
      )}

      {failure && (
        <div className="alert alert-danger factory-mind__failure d-flex align-items-center justify-content-between mb-3" role="alert">
          <span>
            {failure.stepLabel && (
              <strong className="factory-mind__failure-title">
                Falló en «{failure.stepLabel}»{failure.when ? ` · ${failure.when}` : ''}
              </strong>
            )}
            {failure.message}
          </span>
          {onRetry && (
            <button
              type="button"
              className="btn btn-sm studio-btn-danger ms-3"
              onClick={onRetry}
            >
              Reintentar
            </button>
          )}
        </div>
      )}

      <div className="factory-mind__views" role="group" aria-label="Vista">
        <button
          type="button"
          className="factory-mind__view-btn"
          aria-pressed={activeView === 'decisions'}
          onClick={() => setActiveView('decisions')}
        >
          Decisiones
        </button>
        <button
          type="button"
          className="factory-mind__view-btn"
          aria-pressed={activeView === 'context'}
          onClick={() => setActiveView('context')}
        >
          Contexto
        </button>
      </div>

      {activeView === 'decisions' ? (
        <section className="factory-mind__section">
          {contextFilter && (
            <div className="factory-mind__context-filter">
              <span>
                Solo decisiones que recibieron: <b>{contextFilter.title}</b>
              </span>
              <button
                type="button"
                className="factory-mind__context-filter-clear"
                aria-label="Quitar filtro"
                onClick={() => setContextFilter(null)}
              >
                ×
              </button>
            </div>
          )}

          <h3 className="factory-mind__section-title">Decisiones recientes</h3>
          {!loading && contextFilteredDecisions.length > 0 && (
            <div className="factory-mind__filters" role="group" aria-label="Filtrar decisiones por tipo">
              <button
                type="button"
                className="factory-mind__filter"
                aria-pressed={toneFilter === null}
                onClick={() => setToneFilter(null)}
              >
                Todas <em>{contextFilteredDecisions.length}</em>
              </button>
              {(Object.keys(TONE_LABEL) as DecisionTone[])
                .filter((t) => toneCounts[t])
                .map((t) => (
                  <button
                    key={t}
                    type="button"
                    className={`factory-mind__filter factory-mind__filter--${t}`}
                    aria-pressed={toneFilter === t}
                    onClick={() => setToneFilter(toneFilter === t ? null : t)}
                  >
                    <i aria-hidden="true" />
                    {TONE_LABEL[t]} <em>{toneCounts[t]}</em>
                  </button>
                ))}
            </div>
          )}
          <div className="factory-mind__decisions-list factory-mind__timeline">
            {loading ? (
              <div className="d-flex align-items-center gap-2 text-muted small py-2" role="status">
                <span className="spinner-border spinner-border-sm" aria-hidden="true" />
                <span>Cargando decisiones…</span>
              </div>
            ) : groupedDecisions.length === 0 ? (
              <p className="text-muted small mb-0">
                {contextFilter || toneFilter ? 'Ninguna decisión coincide con este filtro.' : 'Sin decisiones registradas.'}
              </p>
            ) : (
              groupedDecisions.map((group) => (
                <React.Fragment key={group.key || 'default'}>
                  {group.title && (
                    <h4 className="factory-mind__group-header">{group.title}</h4>
                  )}
                  {group.items.map((d) => (
                    <ExpedienteCard
                      key={d.id}
                      decision={d}
                      selected={d.id === selectedId}
                      activeViewerGroup={viewer?.decisionId === d.id ? viewer.activeGroup : null}
                      onCorrect={handleCorrectDecision}
                      onRevert={handleRevert}
                      revertError={revertError?.id === d.id ? revertError.message : null}
                      onOpenContextGroup={handleOpenContextGroup}
                    />
                  ))}
                </React.Fragment>
              ))
            )}
          </div>
        </section>
      ) : (
        <div className="factory-mind__catalog">
          {statsLoading ? (
            <div className="d-flex align-items-center gap-2 text-muted small py-2" role="status">
              <span className="spinner-border spinner-border-sm" aria-hidden="true" />
              <span>Cargando contexto…</span>
            </div>
          ) : (
            <>
              {actionError && !viewer && (
                <p className="factory-mind__action-error" role="alert">
                  {actionError}
                </p>
              )}
              {CONTEXT_CATALOG_GROUPS.map((grp) => {
                const statsItems = contextStats.filter((item) => {
                  if (item.group !== grp.key) return false;
                  if (grp.key === 'correccion') {
                    const id = resolveRuleId(item.source_id, item.title);
                    if (
                      (id && cancelledRuleIds[id]) ||
                      cancelledRuleIds[String(item.source_id ?? '')]
                    ) {
                      return false;
                    }
                  }
                  return true;
                });
                const items: ContextBlockStat[] =
                  grp.key === 'correccion'
                    ? [
                        ...statsItems,
                        ...rules
                          .filter((r) => {
                            const rId = String(r.id);
                            if (r.is_active === false || cancelledRuleIds[rId]) return false;
                            return !statsItems.some(
                              (s) =>
                                String(s.source_id ?? '') === rId ||
                                s.title === r.rule_text ||
                                s.text === r.rule_text
                            );
                          })
                          .map((r) => ({
                            id: `rule-${r.id}`,
                            block_id: `rule-${r.id}`,
                            group: 'correccion',
                            source_kind: 'brand_rule',
                            source_id: String(r.id),
                            title: r.rule_text,
                            text: r.rule_text,
                            uses: 0,
                            good: 0,
                            bad: 0,
                            decision_ids: [],
                            is_active: r.is_active !== false,
                            conflicts_with_id: r.conflicts_with_id ?? null,
                            conflicts_with: r.conflicts_with ?? null,
                            conflict_status: r.conflict_status ?? null,
                          })),
                      ]
                    : statsItems;
                return (
                  <section key={grp.key} className="factory-mind__cat-group">
                    <h3 className="factory-mind__section-title">{grp.heading}</h3>
                    {items.length === 0 ? (
                      <p className="text-muted small mb-0">{grp.emptyText}</p>
                    ) : (
                      items.map((item, idx) => {
                        const key = String(item.block_id ?? item.id ?? idx);
                        const itemTitle = formatBlockTitle(
                          item.title,
                          item.text,
                          contextGroupLabel(item.group)
                        );
                        const goodPct = item.uses > 0 ? Math.round((item.good / item.uses) * 100) : 0;
                        const badPct = item.uses > 0 ? Math.round((item.bad / item.uses) * 100) : 0;
                        const warnBad = item.uses > 0 && item.bad / item.uses > 0.5;
                        const lessonSourceId =
                          grp.key === 'leccion' && item.source_id ? String(item.source_id) : null;
                        const lessonDismissed = Boolean(
                          (lessonSourceId && dismissedInsightIds[lessonSourceId]) ||
                            item.status === 'discarded'
                        );
                        const catConfirmKey = `cat-dismiss-${key}`;
                        const corrRuleId =
                          grp.key === 'correccion'
                            ? resolveRuleId(item.source_id, item.title)
                            : null;
                        const corrActive = corrRuleId
                          ? isRuleActive(corrRuleId, item.is_active)
                          : true;
                        const conflictInfo =
                          grp.key === 'correccion'
                            ? getUnresolvedConflict(corrRuleId, item)
                            : null;
                        const catConflictKey = `cat-conflict-${key}`;

                        return (
                          <div key={key} className="item factory-mind__cat-item">
                            <span className="factory-mind__cat-info">
                              <b className="factory-mind__cat-title">{itemTitle}</b>
                              <small className="factory-mind__cat-meta">
                                Entró en {item.uses} {item.uses === 1 ? 'decisión' : 'decisiones'} · {item.good} bien · {item.bad} mal
                              </small>
                            </span>
                            <span className="factory-mind__cat-acts">
                              <button
                                type="button"
                                className="factory-mind__cat-btn"
                                onClick={(e) => void handleOpenStatViewer(item, e.currentTarget)}
                              >
                                Ver texto
                              </button>
                              <button
                                type="button"
                                className="factory-mind__cat-btn"
                                onClick={() => handleFilterByStat(item)}
                              >
                                Filtrar
                              </button>
                              {grp.key === 'invest' && (
                                <a
                                  href="/studio?workshop=radar_intelligence&station=destination"
                                  className="factory-mind__cat-btn"
                                >
                                  Abrir en el Radar
                                </a>
                              )}
                              {grp.key === 'leccion' && lessonSourceId && (
                                lessonDismissed ? (
                                  <span className="factory-mind__status-note">Lección descartada</span>
                                ) : confirmDismissKey !== catConfirmKey ? (
                                  <button
                                    type="button"
                                    className="factory-mind__cat-btn"
                                    disabled={actionBusy}
                                    onClick={() => {
                                      setActionError(null);
                                      setConfirmDismissKey(catConfirmKey);
                                    }}
                                  >
                                    Descartar
                                  </button>
                                ) : null
                              )}
                              {grp.key === 'correccion' && corrRuleId && (
                                <button
                                  type="button"
                                  className="factory-mind__cat-btn"
                                  disabled={actionBusy}
                                  onClick={() => void handleToggleRuleActive(corrRuleId, corrActive)}
                                >
                                  {corrActive ? 'Desactivar' : 'Reactivar'}
                                </button>
                              )}
                              {grp.key === 'correccion' && conflictInfo && resolvingConflictKey !== catConflictKey && (
                                <button
                                  type="button"
                                  className="factory-mind__cat-btn factory-mind__cat-btn--ask"
                                  disabled={actionBusy}
                                  onClick={() => {
                                    setActionError(null);
                                    setResolvingConflictKey(catConflictKey);
                                  }}
                                >
                                  Resolver
                                </button>
                              )}
                            </span>
                            <span className="factory-mind__cat-bar" aria-hidden="true">
                              <i className="is-good" style={{ width: `${goodPct}%` }} />
                              <i className="is-bad" style={{ width: `${badPct}%` }} />
                            </span>
                            {warnBad && (
                              <span className="factory-mind__cat-warn">
                                ▲ Acaba mal más de la mitad de las veces: revísala
                              </span>
                            )}
                            {grp.key === 'leccion' && lessonSourceId && !lessonDismissed && confirmDismissKey === catConfirmKey && (
                              renderDismissConfirmBox(lessonSourceId)
                            )}
                            {grp.key === 'correccion' && conflictInfo && (
                              <div className="factory-mind__cat-conflict">
                                <span className="factory-mind__conflict-notice">
                                  Contradice a «{conflictInfo.contradictedText}»
                                </span>
                                {resolvingConflictKey === catConflictKey &&
                                  renderConflictResolutionButtons(
                                    (resolution) => {
                                      void handleResolveConflict(
                                        conflictInfo.ruleId,
                                        resolution,
                                        conflictInfo.contradictedId
                                      );
                                    },
                                    {
                                      ruleId: conflictInfo.ruleId,
                                      contradictedId: conflictInfo.contradictedId,
                                    }
                                  )}
                              </div>
                            )}
                          </div>
                        );
                      })
                    )}
                  </section>
                );
              })}

              <section className="factory-mind__cat-group">
                <div className="factory-mind__cat-group-head">
                  <h3 className="factory-mind__section-title">Siempre presentes</h3>
                  <a href="/strategy" className="factory-mind__cat-btn">
                    Editar en Estrategia
                  </a>
                </div>
                <div className="factory-mind__always-chips">
                  {(['perfil', 'campana', 'limite'] as const).map((k) => {
                    const meta = CONTEXT_GROUP_META[k];
                    const block = alwaysPresentByGroup[k];
                    return block ? (
                      <button
                        key={k}
                        type="button"
                        className={`exp-cx exp-cx--${k}`}
                        onClick={(e) => void handleOpenStatViewer(block, e.currentTarget)}
                      >
                        <i aria-hidden="true">{meta.initial}</i>
                        {meta.singular}
                      </button>
                    ) : (
                      <span key={k} className={`exp-cx exp-cx--${k} exp-cx--static`}>
                        <i aria-hidden="true">{meta.initial}</i>
                        {meta.singular}
                      </span>
                    );
                  })}
                </div>
              </section>
            </>
          )}
        </div>
      )}

      {viewer && createPortal(
        <div className="factory-mind__viewer-layer">
          <div
            className="scrim context-viewer-scrim factory-mind__scrim"
            data-testid="context-viewer-scrim"
            onClick={() => setViewer(null)}
          />
          <aside
            ref={viewerAsideRef}
            tabIndex={-1}
            className="factory-mind__viewer"
            style={viewerWidth ? { width: viewerWidth } : undefined}
            role="dialog"
            aria-modal="true"
            aria-labelledby="factory-mind-viewer-title"
          >
            <header className="factory-mind__viewer-header">
              <h4 id="factory-mind-viewer-title">{viewer.title}</h4>
              <button
                type="button"
                className="factory-mind__cat-btn"
                onClick={() => setViewer(null)}
              >
                Cerrar
              </button>
            </header>
            <div className="factory-mind__viewer-meta">
              {viewer.sentAt
                ? `Texto exacto enviado · ${formatSentAt(viewer.sentAt)}`
                : 'Texto exacto enviado'}
            </div>
            <div className="factory-mind__viewer-tabs" role="tablist" aria-label="Grupos de contexto">
              {viewer.availableGroups.map((grp) => {
                const rawGrpBlocks = viewer.groups[grp] ?? [];
                const visibleGrpBlocks =
                  grp === 'correccion'
                    ? rawGrpBlocks.filter((b) => {
                        const bRuleId = resolveRuleId(b.source_id, b.title);
                        return (
                          (!bRuleId || !cancelledRuleIds[bRuleId]) &&
                          !cancelledRuleIds[String(b.source_id ?? '')]
                        );
                      })
                    : rawGrpBlocks;
                const count = viewer.groups[grp] ? visibleGrpBlocks.length : 1;
                return (
                  <button
                    key={grp}
                    type="button"
                    role="tab"
                    aria-selected={viewer.activeGroup === grp}
                    onClick={() => {
                      setCopiedViewer(false);
                      setOpenViewerItems({});
                      setConfirmDismissKey(null);
                      setResolvingConflictKey(null);
                      setActionError(null);
                      setViewer((curr) => (curr ? { ...curr, activeGroup: grp } : null));
                    }}
                  >
                    {contextGroupLabel(grp, count)}
                  </button>
                );
              })}
            </div>
            <div className="factory-mind__viewer-body">
              {viewer.error ? (
                <p className="text-danger small mb-0" role="alert">
                  {viewer.error}
                </p>
              ) : viewer.decisionId != null && viewer.availableGroups.length === 0 ? (
                <p className="text-muted small mb-0">
                  Contexto no registrado: esta decisión es anterior al registro de lo recibido y no se puede reconstruir.
                </p>
              ) : viewerBlocks.length === 0 ? (
                <p className="text-muted small mb-0">Sin texto registrado para este grupo.</p>
              ) : (
                viewerBlocks.map((block, idx) => {
                  const itemKey = `${viewer.activeGroup}-${block.id ?? idx}`;
                  const isOpen = openViewerItems[itemKey] ?? (idx === 0);
                  const corrRuleId =
                    viewer.activeGroup === 'correccion'
                      ? resolveRuleId(block.source_id, block.title)
                      : null;
                  const corrActive = corrRuleId
                    ? isRuleActive(corrRuleId, block.is_active)
                    : true;
                  const conflictInfo =
                    viewer.activeGroup === 'correccion'
                      ? getUnresolvedConflict(corrRuleId, block)
                      : null;
                  const viewerConflictKey = `viewer-conflict-${itemKey}`;
                  const lessonSourceId =
                    viewer.activeGroup === 'leccion' && block.source_id
                      ? String(block.source_id)
                      : null;
                  const lessonStat = lessonSourceId
                    ? contextStats.find(
                        (s) => s.group === 'leccion' && String(s.source_id ?? '') === lessonSourceId
                      )
                    : undefined;
                  const lessonDismissed = Boolean(
                    (lessonSourceId && dismissedInsightIds[lessonSourceId]) ||
                      block.status === 'discarded' ||
                      lessonStat?.status === 'discarded'
                  );
                  const viewerConfirmKey = `viewer-dismiss-${itemKey}`;

                  return (
                    <details
                      key={itemKey}
                      className="factory-mind__viewer-item"
                      open={isOpen}
                    >
                      <summary
                        onClick={(e) => {
                          e.preventDefault();
                          setOpenViewerItems((prev) => ({ ...prev, [itemKey]: !isOpen }));
                        }}
                      >
                        {formatBlockTitle(
                          block.title,
                          block.text,
                          contextGroupLabel(viewer.activeGroup)
                        )}
                      </summary>
                      <pre>{block.text}</pre>
                      {isOpen && viewer.activeGroup === 'correccion' && (corrRuleId || conflictInfo) && (
                        <div className="factory-mind__viewer-item-acts">
                          {conflictInfo && (
                            <div className="factory-mind__cat-conflict">
                              <span className="factory-mind__conflict-notice">
                                Contradice a «{conflictInfo.contradictedText}»
                              </span>
                              {resolvingConflictKey === viewerConflictKey &&
                                renderConflictResolutionButtons(
                                  (resolution) => {
                                    void handleResolveConflict(
                                      conflictInfo.ruleId,
                                      resolution,
                                      conflictInfo.contradictedId
                                    );
                                  },
                                  {
                                    ruleId: conflictInfo.ruleId,
                                    contradictedId: conflictInfo.contradictedId,
                                  }
                                )}
                            </div>
                          )}
                          {corrRuleId && (
                            <button
                              type="button"
                              className="factory-mind__cat-btn"
                              disabled={actionBusy}
                              onClick={() => void handleToggleRuleActive(corrRuleId, corrActive)}
                            >
                              {corrActive ? 'Desactivar' : 'Reactivar'}
                            </button>
                          )}
                          {conflictInfo && resolvingConflictKey !== viewerConflictKey && (
                            <button
                              type="button"
                              className="factory-mind__cat-btn factory-mind__cat-btn--ask"
                              disabled={actionBusy}
                              onClick={() => {
                                setActionError(null);
                                setResolvingConflictKey(viewerConflictKey);
                              }}
                            >
                              Resolver
                            </button>
                          )}
                        </div>
                      )}
                      {isOpen && viewer.activeGroup === 'leccion' && lessonSourceId && (
                        <div className="factory-mind__viewer-item-acts">
                          {lessonDismissed ? (
                            <span className="factory-mind__status-note">Lección descartada</span>
                          ) : confirmDismissKey !== viewerConfirmKey ? (
                            <button
                              type="button"
                              className="factory-mind__cat-btn"
                              disabled={actionBusy}
                              onClick={() => {
                                setActionError(null);
                                setConfirmDismissKey(viewerConfirmKey);
                              }}
                            >
                              Descartar
                            </button>
                          ) : (
                            renderDismissConfirmBox(lessonSourceId)
                          )}
                        </div>
                      )}
                    </details>
                  );
                })
              )}
            </div>
            {actionError && (
              <p className="factory-mind__action-error factory-mind__action-error--viewer" role="alert">
                {actionError}
              </p>
            )}
            <div className="factory-mind__viewer-acts">
              <button
                type="button"
                className="factory-mind__viewer-copy"
                onClick={() => void handleCopyViewerText()}
                disabled={viewerBlocks.length === 0}
                hidden={viewer.decisionId != null && viewer.availableGroups.length === 0}
              >
                {copiedViewer ? 'Copiado' : 'Copiar texto'}
              </button>
              {viewer.activeGroup === 'invest' && (
                <a
                  href="/studio?workshop=radar_intelligence&station=destination"
                  className="factory-mind__cat-btn"
                >
                  Abrir en el Radar
                </a>
              )}
              {viewer.availableGroups.length > 0 &&
                (viewer.activeGroup === 'perfil' ||
                  viewer.activeGroup === 'campana' ||
                  viewer.activeGroup === 'limite') && (
                <a href="/strategy" className="factory-mind__cat-btn">
                  Editar en Estrategia
                </a>
              )}
              {correctionDecision && !isSuggestion(correctionDecision) && correctionDecision.status !== 'auto_applied' && (
                <button
                  type="button"
                  className="factory-mind__cat-btn"
                  aria-expanded={correctionOpen}
                  onClick={() => setCorrectionOpen((open) => !open)}
                >
                  Corregir a Billy
                </button>
              )}
            </div>
            {correctionOpen && correctionDecision && (
              <div className="factory-mind__correction">
                <div className="factory-mind__correction-row">
                  <input
                    type="text"
                    className="form-control form-control-sm"
                    placeholder="Escribe qué corregir a Billy..."
                    value={correctionText}
                    onChange={(e) => setCorrectionText(e.target.value)}
                    disabled={isSubmitting}
                  />
                  <button
                    type="button"
                    className="factory-mind__cat-btn factory-mind__cat-btn--primary factory-mind__correction-submit"
                    onClick={handleCorrect}
                    disabled={isSubmitting || !correctionText.trim()}
                  >
                    Corregir a Billy
                  </button>
                </div>

                {pendingOverrideConflict && (
                  <div className="factory-mind__conflict-box" role="alert">
                    <p className="factory-mind__conflict-text">
                      Esta corrección contradice: «{pendingOverrideConflict.conflicts_with?.rule_text || 'otra regla activa'}»
                    </p>
                    {renderConflictResolutionButtons(
                      (resolution) => {
                        void handleResolveOverrideConflict(resolution);
                      },
                      {
                        ruleId: pendingOverrideConflict.id ?? pendingOverrideConflict.rule_id ?? '',
                        contradictedId:
                          pendingOverrideConflict.conflicts_with?.id ??
                          pendingOverrideConflict.conflicts_with_id,
                        fromOverride: true,
                      }
                    )}
                  </div>
                )}

                {learnedRule && (
                  <div className="factory-mind__learned">
                    <span className="small">
                      Regla aprendida: <strong>{learnedRule}</strong>
                    </span>
                    {onRegeneratePiece && (
                      <button
                        type="button"
                        className="btn btn-sm btn-success"
                        onClick={() => {
                          const toolArgs = correctionDecision.tool_args as { step_key?: string; slot_index?: number } | undefined;
                          const opts: DecisionRegenOptions = {
                            stepKey: toolArgs?.step_key,
                            slotIndex: toolArgs?.slot_index,
                            customInstructions: learnedRule || undefined,
                            decision: correctionDecision,
                          };
                          if (onRegeneratePiece.length > 1) {
                            onRegeneratePiece(correctionDecision.id, opts);
                          } else {
                            onRegeneratePiece(correctionDecision.id);
                          }
                        }}
                      >
                        Regenerar esta pieza
                      </button>
                    )}
                  </div>
                )}
              </div>
            )}
          </aside>
        </div>,
        document.body,
      )}

      {confirmCancelConflict && createPortal(
        <div className="factory-mind__modal-layer">
          <div
            className="factory-mind__modal-scrim"
            onClick={() => {
              if (actionBusy) return;
              setConfirmCancelConflict(null);
              setResolvingConflictKey(null);
              cancelTriggerRef.current?.focus?.();
            }}
          />
          <div
            className="factory-mind__modal"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="factory-mind-cancel-conflict-title"
          >
            <h5 id="factory-mind-cancel-conflict-title" className="factory-mind__modal-title">
              ¿Descartar esta corrección?
            </h5>
            <p className="factory-mind__modal-text">
              Se eliminará la corrección nueva y se mantendrá la regla activa.
            </p>
            <div className="factory-mind__modal-acts">
              <button
                ref={conservarBtnRef}
                type="button"
                className="factory-mind__cat-btn"
                disabled={actionBusy}
                onClick={() => {
                  setConfirmCancelConflict(null);
                  setResolvingConflictKey(null);
                  cancelTriggerRef.current?.focus?.();
                }}
              >
                Conservar
              </button>
              <button
                type="button"
                className="factory-mind__cat-btn factory-mind__cat-btn--danger"
                disabled={actionBusy}
                onClick={() => {
                  if (confirmCancelConflict.fromOverride) {
                    void handleResolveOverrideConflict('cancelled');
                  } else {
                    void handleResolveConflict(
                      confirmCancelConflict.ruleId,
                      'cancelled',
                      confirmCancelConflict.contradictedId
                    );
                  }
                }}
              >
                {actionBusy ? 'Descartando…' : 'Descartar corrección'}
              </button>
            </div>
          </div>
        </div>,
        document.body,
      )}
    </div>
  );
};
