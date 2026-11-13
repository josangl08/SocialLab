import React, { useEffect, useRef, useState } from 'react';
import type {
  ReviewPieceTarget,
} from './zones/ReviewRoom';
import { InputZone } from './zones/InputZone';
import { FabricationZone } from './zones/FabricationZone';
import { ReviewRoom } from './zones/ReviewRoom';
import { DestinationZone } from './zones/DestinationZone';
import { RadarTray } from './RadarTray';
import { FactoryMind, type DecisionRegenOptions } from './mind/FactoryMind';
import { useWorkshopSession } from './useWorkshopSession';
import { workshopsApi } from '../../api/workshops';
import type { FactoryMindSummary, WorkshopHubItem, WorkshopStage, WorkshopSubstep, WorkshopType } from '../../types';
import { WORKSHOP_LABELS, stepLabel, sessionStatusLabel } from './studioLabels';
import { FACTORY_CONFIG, LEARNING_FACTORY_CONFIG, TELEGRAM_FACTORY_CONFIG, type FactoryConfig } from './factoryConfig';
import { LearningPanel } from './LearningPanel';
import { TelegramPanel } from './TelegramPanel';
import { telegramApi, type TelegramReviewMode } from '../../api/telegram';
import './FactoryDrawer.css';

const DRIVE_DISCONNECTED_PREFIX = 'Drive está desconectado';

export interface FactoryDrawerProps {
  item: WorkshopHubItem | null;
  station?: WorkshopStage | 'mind';
  onClose: () => void;
  onOpenLine?: (workshopType: WorkshopType, sessionId: string | null) => void;
  onStationChange?: (station: WorkshopStage | 'mind') => void;
  accountId?: number;
  timezone?: string;
  onSessionChange?: (sessionId: string | null, workshopType: WorkshopType) => void;
  onOpenDrawer?: (target: unknown) => void;
  onReloadHub?: () => void;
  isMindDrawerOpen?: boolean;
  isTelegramLinked?: boolean;
  mindData?: Record<string, FactoryMindSummary>;
  radarPendingCount?: number;
  influence?: string;
}

interface StepView {
  key: string;
  label: string;
  status: string;
}

interface Now {
  title: string;
  detail: string;
  tone: 'blue' | 'green' | 'amber' | 'red' | 'grey';
}

const CLOSED_STATUSES = new Set(['dispatched', 'stored', 'discarded']);

const nowOf = (item: WorkshopHubItem): Now => {
  if ((item.workshop_type as string) === 'telegram') {
    return { title: 'Hermes en el chat', detail: item.summary ?? 'Tus mensajes y botones', tone: 'blue' };
  }
  const { schedule, nextRun } = (FACTORY_CONFIG as Record<string, FactoryConfig>)[item.workshop_type] ?? LEARNING_FACTORY_CONFIG;
  const detail = item.summary ?? '';
  switch (item.state) {
    case 'working':
      return { title: `Trabajando${item.substep_progress ? ` · ${item.substep_progress}` : ''}`, detail, tone: 'green' };
    case 'needs_review':
      return { title: 'Parada · esperando tu revisión', detail, tone: 'amber' };
    case 'ready':
      return { title: 'Terminada · falta el destino', detail, tone: 'amber' };
    case 'failed':
      return { title: 'Parada por un fallo', detail, tone: 'red' };
    default: {
      const n = item.stored_count;
      const stored = n > 0 ? `${n} ${n === 1 ? 'pieza' : 'piezas'} en el almacén` : '';
      if (schedule && nextRun && item.autorun) {
        const when = schedule.replace(/^Sola, /, '');
        return {
          title: `En espera · la próxima ${nextRun}`,
          detail: [when.charAt(0).toUpperCase() + when.slice(1), stored].filter(Boolean).join(' · '),
          tone: 'blue',
        };
      }
      return { title: 'En espera · la lanzas tú', detail: stored, tone: 'grey' };
    }
  }
};

function formatTimeAgo(dateStr?: string | null): string {
  if (!dateStr) return '';
  const d = new Date(dateStr);
  const now = new Date();
  const diffMs = now.getTime() - d.getTime();
  const diffMin = Math.max(0, Math.floor(diffMs / 60000));
  if (diffMin < 1) return 'hace un momento';
  if (diffMin < 60) return `hace ${diffMin} min`;
  const diffH = Math.floor(diffMin / 60);
  if (diffH < 24) return `hace ${diffH} h`;
  const diffD = Math.floor(diffH / 24);
  return `hace ${diffD} d`;
}

function formatEditorialWeekName(weekStartStr?: string | null, weekEndStr?: string | null): string | null {
  if (!weekStartStr) return null;
  const start = new Date(weekStartStr.includes('T') ? weekStartStr : `${weekStartStr}T12:00:00Z`);
  const end = weekEndStr
    ? new Date(weekEndStr.includes('T') ? weekEndStr : `${weekEndStr}T12:00:00Z`)
    : new Date(start.getTime() + 6 * 86400000);
  const startDay = start.getUTCDate();
  const endDay = end.getUTCDate();
  const startMonth = new Intl.DateTimeFormat('es-ES', { month: 'short', timeZone: 'UTC' }).format(start).replace('.', '');
  const endMonth = new Intl.DateTimeFormat('es-ES', { month: 'short', timeZone: 'UTC' }).format(end).replace('.', '');
  if (startMonth === endMonth) {
    return `Semana del ${startDay} al ${endDay} ${startMonth}`;
  }
  return `Semana del ${startDay} ${startMonth} al ${endDay} ${endMonth}`;
}

const stationNameMap: Record<string, string> = {
  input: 'entrada',
  fabrication: 'fabricación',
  review: 'revisión',
  destination: 'destino',
  mind: 'mente',
};

export const FactoryDrawer: React.FC<FactoryDrawerProps> = ({
  item,
  station: controlledStation,
  onClose,
  onStationChange,
  accountId,
  timezone = 'Europe/Madrid',
  onSessionChange,
  onReloadHub,
  isMindDrawerOpen = false,
  isTelegramLinked = false,
  mindData,
  radarPendingCount = 0,
  influence,
}) => {
  const [internalStation, setInternalStation] = useState<WorkshopStage | 'mind'>('input');
  const [mindWidth, setMindWidth] = useState<'normal' | 'wide'>('normal');
  const [mindBackStation, setMindBackStation] = useState<WorkshopStage | null>(null);
  const [selectedMindDecisionId, setSelectedMindDecisionId] = useState<number | null>(null);
  const [mindFailure, setMindFailure] = useState<{ message: string; step?: string } | null>(null);
  const [expandedMore, setExpandedMore] = useState(false);
  const [loadingTelegramSettings, setLoadingTelegramSettings] = useState(false);
  const [telegramReviewMode, setTelegramReviewMode] = useState<TelegramReviewMode>('none');
  const [telegramReviewError, setTelegramReviewError] = useState<string | null>(null);
  const [isMobile, setIsMobile] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth < 768 : false
  );

  useEffect(() => {
    const handleResize = () => {
      setIsMobile(window.innerWidth < 768);
    };
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, []);

  const sessionId = item?.session_id ?? null;
  const workshopType = item?.workshop_type ?? null;

  const {
    session,
    loading,
    processing,
    error,
    notice,
    missingMedia,
    gate,
    failure,
    staleSteps,
    loadSession,
    start,
    continueSession,
    retry,
    discard,
    dispatch,
    chain,
    addComment,
    savePiece,
    regenerate,
  } = useWorkshopSession(accountId, workshopType, sessionId);

  const effectiveAccountId = accountId ?? session?.account_id;

  const userSelectedRef = useRef(false);
  const prevItemIdRef = useRef<string | null | undefined>(item?.session_id);

  useEffect(() => {
    if (item?.session_id !== prevItemIdRef.current) {
      prevItemIdRef.current = item?.session_id;
      userSelectedRef.current = false;
    }
  }, [item?.session_id]);

  useEffect(() => {
    if (controlledStation) {
      setInternalStation(controlledStation);
      return;
    }
    if (userSelectedRef.current) {
      return;
    }
    if (session?.stage) {
      setInternalStation(session.stage);
    } else if (item?.state === 'needs_review') {
      setInternalStation('review');
    } else if (item?.state === 'ready') {
      setInternalStation('destination');
    } else {
      setInternalStation('input');
    }
  }, [controlledStation, session?.stage, item?.state]);

  useEffect(() => {
    if (item?.session_id) {
      loadSession();
    }
  }, [item?.state, item?.session_id, loadSession]);

  useEffect(() => {
    if (!item) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        if (isMindDrawerOpen) return;
        onClose();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [item, onClose, isMindDrawerOpen]);

  useEffect(() => {
    if (!expandedMore || !accountId || !isTelegramLinked || !item) return;
    let cancelled = false;
    setLoadingTelegramSettings(true);
    setTelegramReviewError(null);
    telegramApi
      .getSettings(accountId)
      .then((settings) => {
        if (cancelled) return;
        const current = settings.review_mode?.[item.workshop_type] ?? 'none';
        setTelegramReviewMode(current);
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setLoadingTelegramSettings(false);
      });
    return () => {
      cancelled = true;
    };
  }, [expandedMore, accountId, isTelegramLinked, item]);

  if (!item) return null;

  const activeStation = controlledStation ?? internalStation;
  const config =
    (item.workshop_type as string) === 'learning'
      ? LEARNING_FACTORY_CONFIG
      : (item.workshop_type as string) === 'telegram'
      ? TELEGRAM_FACTORY_CONFIG
      : (FACTORY_CONFIG as Record<string, FactoryConfig>)[item.workshop_type] ?? LEARNING_FACTORY_CONFIG;
  const label = WORKSHOP_LABELS[item.workshop_type] ?? item.workshop_type;
  const now = nowOf(item);
  const isOpen = true;
  const isWide = activeStation === 'review' || (activeStation === 'mind' && mindWidth === 'wide');

  const handleReviewModeChange = async (mode: TelegramReviewMode) => {
    const previousMode = telegramReviewMode;
    setTelegramReviewMode(mode);
    setTelegramReviewError(null);
    if (!accountId || !item) return;
    try {
      await telegramApi.patchSettings(accountId, {
        review_mode: { [item.workshop_type]: mode },
      });
    } catch {
      setTelegramReviewMode(previousMode);
      setTelegramReviewError('No se pudo cambiar el modo de revisión.');
    }
  };

  const currentSession = session;
  const isClosed = (item && CLOSED_STATUSES.has(item.state)) || (currentSession ? CLOSED_STATUSES.has(currentSession.status) : false);

  const substeps: WorkshopSubstep[] = currentSession?.substeps ?? [];
  const rawSteps: StepView[] =
    substeps.length > 0
      ? [...substeps]
          .sort((a, b) => a.position - b.position)
          .map((s) => ({ key: s.step_key, label: stepLabel(s.step_key), status: s.status }))
      : (config?.steps ?? []).map((key: string) => ({ key, label: stepLabel(key), status: 'pending' }));
  const steps: StepView[] =
    activeStation === 'review' && !rawSteps.some((s) => s.key === 'review')
      ? [...rawSteps, { key: 'review', label: 'Revisión', status: 'running' }]
      : rawSteps;

  const weekStart = (session?.metadata?.week_start as string | undefined) ??
    (session?.substeps?.find((s) => s.step_key === 'plan')?.payload?.week_start as string | undefined);
  const weekEnd = (session?.metadata?.week_end as string | undefined) ??
    (session?.substeps?.find((s) => s.step_key === 'plan')?.payload?.week_end as string | undefined);
  const editorialWeekName = item?.workshop_type === 'editorial_planner'
    ? formatEditorialWeekName(weekStart, weekEnd)
    : null;

  const handleStationSelect = (st: WorkshopStage | 'mind') => {
    userSelectedRef.current = true;
    setInternalStation(st);
    onStationChange?.(st);
    if (st !== 'mind') {
      setMindWidth('normal');
      setSelectedMindDecisionId(null);
    }
  };

  const getTodoAction = () => {
    if (failure) {
      return {
        title: 'Sí: un fallo que reintentar',
        station: 'fabrication' as const,
      };
    }
    if (gate) {
      return {
        title: `Sí: decide en «${stepLabel(gate.step_key)}»`,
        station: 'fabrication' as const,
      };
    }
    if (item.state === 'needs_review' || session?.status === 'review' || session?.stage === 'review') {
      if (item.workshop_type === 'editorial_planner') {
        const produceSubstep = session?.substeps?.find((s) => s.step_key === 'produce');
        const count = Array.isArray(produceSubstep?.payload?.slots)
          ? produceSubstep.payload.slots.length
          : (typeof item.stored_count === 'number' && item.stored_count > 0 ? item.stored_count : 1);
        return {
          title: `Sí: revisar la semana (${count} ${count === 1 ? 'pieza' : 'piezas'})`,
          station: 'review' as const,
        };
      }
      return {
        title: 'Sí: 1 pieza para revisar',
        station: 'review' as const,
      };
    }
    if (item.state === 'ready' || session?.status === 'ready' || session?.stage === 'destination') {
      return {
        title: 'Sí: elige el destino',
        station: 'destination' as const,
      };
    }
    if (item.workshop_type === 'radar_intelligence' && radarPendingCount > 0) {
      return {
        title: `Sí: ${radarPendingCount} ${radarPendingCount === 1 ? 'recomendación para revisar' : 'recomendaciones para revisar'}`,
        station: 'review' as const,
      };
    }
    return null;
  };

  const todoAction = getTodoAction();
  const driveDisconnected = Boolean(failure?.message?.startsWith(DRIVE_DISCONNECTED_PREFIX));

  const handleStart = async (input: Record<string, unknown>) => {
    const created = await start(input);
    if (created) {
      onSessionChange?.(created.id, created.workshop_type);
      onReloadHub?.();
    }
  };

  const handleContinue = async (payload?: Record<string, unknown>) => {
    await continueSession(payload);
    onReloadHub?.();
  };

  const handleDiscard = async () => {
    await discard();
    if (session) {
      onSessionChange?.(null, session.workshop_type);
    }
    onReloadHub?.();
  };

  const handleDispatch = async (action: Parameters<typeof dispatch>[0]) => {
    await dispatch(action);
    onReloadHub?.();
  };

  const handleChain = async (target: string, index?: number) => {
    const chained = await chain(target, index);
    if (chained) {
      onSessionChange?.(chained.id, chained.workshop_type);
      onReloadHub?.();
    }
  };

  const handleSubstepDrawer = (substepId?: number, decisionId?: number) => {
    const prev = activeStation === 'mind' ? 'fabrication' : (activeStation as WorkshopStage);
    setMindBackStation(prev);
    setMindFailure(null);
    if (decisionId) {
      setSelectedMindDecisionId(decisionId);
    } else if (substepId) {
      const sub = substeps.find((s) => s.id === substepId);
      if (sub?.decision_ids?.[0]) {
        setSelectedMindDecisionId(sub.decision_ids[0]);
      }
    }
    handleStationSelect('mind');
  };

  const handleReviewDrawer = (target: ReviewPieceTarget) => {
    const prev = activeStation === 'mind' ? 'review' : (activeStation as WorkshopStage);
    setMindBackStation(prev);
    setMindFailure(null);
    if (target.decisionIds?.[0]) {
      setSelectedMindDecisionId(target.decisionIds[0]);
    }
    handleStationSelect('mind');
  };

  const failedStep =
    (failure?.step_key ? substeps.find((s) => s.step_key === failure.step_key) : undefined) ??
    substeps.find((s) => s.status === 'error' || s.status === 'failed');

  const derivedFailure = (() => {
    if (!currentSession) return null;
    const metaFailure = (currentSession.metadata?.failure as {
      message?: string;
      step_key?: string;
      step?: string;
    } | undefined) ?? failure ?? undefined;
    const metaStepKey =
      metaFailure && 'step_key' in metaFailure && metaFailure.step_key
        ? metaFailure.step_key
        : metaFailure && 'step' in metaFailure && typeof (metaFailure as { step?: unknown }).step === 'string'
        ? (metaFailure as { step: string }).step
        : undefined;
    const errorStep =
      (metaStepKey ? substeps.find((s) => s.step_key === metaStepKey) : undefined) ??
      substeps.find((s) => s.status === 'error' || s.status === 'failed');

    if (!errorStep && !metaFailure) {
      return null;
    }

    const stepKey = errorStep?.step_key ?? metaStepKey;
    const stepPayload = errorStep?.payload;
    const payloadMsg =
      typeof stepPayload?.error === 'string' && stepPayload.error.trim()
        ? stepPayload.error
        : typeof stepPayload?.message === 'string' && stepPayload.message.trim()
        ? stepPayload.message
        : undefined;

    const message = metaFailure?.message || payloadMsg || 'Error al fabricar este paso';

    return {
      message,
      step: stepKey,
    };
  })();

  const effectiveMindFailure = mindFailure ?? derivedFailure;

  const handleShowFailure = async () => {
    const prev = activeStation === 'mind' ? 'fabrication' : (activeStation as WorkshopStage);
    setMindBackStation(prev);
    let failMsg = failure?.message;
    let failStepKey = failure?.step_key;
    let errorStep = failedStep;
    const currentId = currentSession?.id ?? sessionId;
    let metaFailure: { message?: string; step_key?: string; step?: string } | undefined =
      (currentSession?.metadata?.failure as { message?: string; step_key?: string; step?: string } | undefined) ??
      (failure ? { message: failure.message, step_key: failure.step_key } : undefined);

    if (currentId) {
      try {
        const latest = await workshopsApi.getSession(currentId);
        const latestMeta = latest?.metadata?.failure as { message?: string; step_key?: string; step?: string } | undefined;
        if (latestMeta) {
          metaFailure = latestMeta;
        }
        if (latestMeta?.message) {
          failMsg = latestMeta.message;
        }
        if (latestMeta?.step_key || latestMeta?.step) {
          failStepKey = latestMeta.step_key ?? latestMeta.step;
        }
        const latestSubsteps = latest?.substeps ?? substeps;
        errorStep =
          (failStepKey ? latestSubsteps.find((s) => s.step_key === failStepKey) : undefined) ??
          latestSubsteps.find((s) => s.status === 'error' || s.status === 'failed') ??
          failedStep;
      } catch {
        // Silently fallback to default failMsg
      }
    }

    if (!errorStep && !failMsg && !failStepKey && !failure && !metaFailure) {
      setMindFailure(null);
      handleStationSelect('mind');
      return;
    }

    if (errorStep) {
      if (!failStepKey) {
        failStepKey = errorStep.step_key;
      }
      if (!failMsg) {
        const stepPayload = errorStep.payload;
        const payloadMsg =
          typeof stepPayload?.error === 'string' && stepPayload.error.trim()
            ? stepPayload.error
            : typeof stepPayload?.message === 'string' && stepPayload.message.trim()
            ? stepPayload.message
            : undefined;
        if (payloadMsg) {
          failMsg = payloadMsg;
        }
      }
    }

    const finalMsg = failMsg || 'Error al fabricar este paso';
    setMindFailure({ message: finalMsg, step: failStepKey });
    handleStationSelect('mind');
  };

  const handleRetryFailure = async () => {
    const stepToRetry =
      effectiveMindFailure?.step ??
      failure?.step_key ??
      mindFailure?.step ??
      failedStep?.step_key;
    const id = session?.id ?? sessionId;
    if (id && stepToRetry) {
      await workshopsApi.runSubstep(id, stepToRetry, {
        slot_index: null,
        custom_instructions: null,
      });
      await loadSession();
    } else {
      await retry();
    }
  };

  const handleRegeneratePiece = async (
    decisionId: number,
    options?: DecisionRegenOptions
  ) => {
    if (draftCount > 0) {
      const ok = window.confirm(
        `Esta fábrica ya tiene ${draftCount} borrador${draftCount > 1 ? 'es' : ''} creado${draftCount > 1 ? 's' : ''}. Si regeneras, se borrarán. ¿Continuar?`
      );
      if (!ok) return;
    }

    let stepKey = options?.stepKey;
    const slotIndex = options?.slotIndex;
    const instructions = options?.customInstructions;

    if (!stepKey) {
      const matchingSubstep = substeps.find(
        (s) => s.decision_ids?.includes(decisionId) || (options?.decision?.substep_id && s.id === options.decision.substep_id)
      );
      if (matchingSubstep) {
        stepKey = matchingSubstep.step_key;
      }
    }

    if (stepKey) {
      await regenerate(stepKey, slotIndex, instructions);
    }
  };

  const draftPostIds = (session?.metadata?.post_ids as number[] | undefined) ?? [];
  const draftCount = draftPostIds.length;
  const failureDate = session?.updated_at ?? session?.created_at;

  return (
    <aside
      className={`factory-drawer ${isOpen ? 'factory-drawer--open' : ''} ${isWide ? 'factory-drawer--wide' : ''}`}
      aria-label={`Fábrica ${label}`}
      aria-hidden={!isOpen}
    >
      {isMobile && (
        <button
          type="button"
          className="factory-drawer__handle"
          aria-label="Tirador"
          onClick={onClose}
        >
          <span className="factory-drawer__handle-bar" aria-hidden="true" />
        </button>
      )}
      <header className="factory-drawer__header">
        <div className={`factory-drawer__icon factory-drawer__icon--${item.workshop_type}`} aria-hidden="true">
          <i className={`bi ${config.icon}`} />
        </div>
        <h2 className="factory-drawer__title">{label}</h2>
        <button type="button" className="factory-drawer__close" aria-label="Cerrar fábrica" onClick={onClose}>
          <i className="bi bi-x-lg" aria-hidden="true" />
        </button>
      </header>
      <p className="factory-drawer__subtitle">
        {config.description.charAt(0).toUpperCase() + config.description.slice(1)}
      </p>

      <nav className="factory-drawer__tabs" role="tablist" aria-label="Fases del taller">
        <button
          type="button"
          role="tab"
          aria-selected={activeStation === 'input'}
          className={`factory-drawer__tab ${activeStation === 'input' ? 'factory-drawer__tab--active' : ''}`}
          onClick={() => handleStationSelect('input')}
        >
          Entrada
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeStation === 'fabrication'}
          className={`factory-drawer__tab ${activeStation === 'fabrication' ? 'factory-drawer__tab--active' : ''}`}
          onClick={() => handleStationSelect('fabrication')}
        >
          Fábrica
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeStation === 'review'}
          className={`factory-drawer__tab ${activeStation === 'review' ? 'factory-drawer__tab--active' : ''}`}
          onClick={() => handleStationSelect('review')}
        >
          Revisión
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeStation === 'destination'}
          className={`factory-drawer__tab ${activeStation === 'destination' ? 'factory-drawer__tab--active' : ''}`}
          onClick={() => handleStationSelect('destination')}
        >
          Destino
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeStation === 'mind'}
          className={`factory-drawer__tab ${activeStation === 'mind' ? 'factory-drawer__tab--active' : ''}`}
          onClick={() => handleStationSelect('mind')}
        >
          Mente
        </button>
      </nav>

      <section
        className={`factory-drawer__now factory-drawer__now--${now.tone} ${
          activeStation === 'review' ? 'factory-drawer__now--compact' : ''
        }`}
        aria-label="Ahora"
      >
        {activeStation !== 'review' && (
          <>
            <p className="factory-drawer__eyebrow">Ahora</p>
            <p className="factory-drawer__now-title">
              <span className={`factory-drawer__dot factory-drawer__dot--${now.tone}`} />
              {now.title}
            </p>
            {now.detail && <p className="factory-drawer__now-detail">{now.detail}</p>}
            {Boolean(
              failure ||
              currentSession?.status === 'failed' ||
              currentSession?.metadata?.failure ||
              (currentSession?.status === 'paused' && !gate)
            ) && (
              <div className="d-flex align-items-center justify-content-between mt-2">
                <p
                  className="factory-drawer__now-alert text-danger mb-0 font-weight-bold"
                  role="button"
                  tabIndex={0}
                  onClick={handleShowFailure}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      handleShowFailure();
                    }
                  }}
                >
                  Ojo: algo falló {formatTimeAgo(failureDate)}
                </p>
                <button
                  type="button"
                  className="btn btn-sm btn-outline-danger"
                  onClick={handleShowFailure}
                >
                  Ver qué falló
                </button>
              </div>
            )}
          </>
        )}
        <ol className="factory-drawer__stepper">
          {steps.map((step) => (
            <li key={step.key} className={`factory-drawer__step factory-drawer__step--${step.status}`}>
              <span className="factory-drawer__step-bar" />
              <span className="factory-drawer__step-label" title={step.label}>
                {step.label}
              </span>
            </li>
          ))}
        </ol>
      </section>

      {activeStation !== 'review' && (
        <section className="factory-drawer__todo" aria-label="¿Tienes algo que hacer?">
          <p className="factory-drawer__eyebrow">¿Tienes algo que hacer?</p>
          {todoAction ? (
            <div className="factory-drawer__todo-box">
              <p className="factory-drawer__todo-title text-primary font-weight-bold mb-2">
                {todoAction.title}
              </p>
              <div className="factory-drawer__todo-card d-flex align-items-center justify-content-between p-2 rounded bg-white border">
                <div>
                  <span className="d-block font-weight-bold small text-dark">
                    {editorialWeekName || (session?.input?.topic as string) || item.summary || label}
                  </span>
                  {failureDate && (
                    <span className="text-muted small">{formatTimeAgo(failureDate)}</span>
                  )}
                </div>
                <button
                  type="button"
                  className="btn btn-sm btn-dark rounded-pill px-3"
                  aria-label={driveDisconnected ? 'Conectar Drive' : 'Ver'}
                  onClick={() =>
                    driveDisconnected
                      ? window.location.assign('/settings')
                      : handleStationSelect(todoAction.station)
                  }
                >
                  {driveDisconnected ? 'Conectar Drive' : 'Ver'}
                </button>
              </div>
            </div>
          ) : (
            <div className="factory-drawer__todo-row">
              <span className="factory-drawer__todo-icon" aria-hidden="true">
                <i className="bi bi-check" />
              </span>
              <span className="factory-drawer__todo-text">
                {(item.workshop_type as string) === 'telegram'
                  ? 'Nada pendiente'
                  : item.state === 'working' || (config.schedule && item.autorun)
                  ? 'Nada pendiente · avanza sola'
                  : 'Nada pendiente · lánzala cuando quieras'}
              </span>
            </div>
          )}
        </section>
      )}

      {loading && (
        <div className="alert alert-info py-2 mb-0 d-flex align-items-center gap-2" role="status">
          <span className="spinner-border spinner-border-sm" aria-hidden="true" />
          <span>Cargando sesión…</span>
        </div>
      )}
      {error && <div className="alert alert-danger py-2 mb-0" role="alert">{error}</div>}
      {notice && <div className="alert alert-success py-2 mb-0" role="status">{notice}</div>}
      {missingMedia && (
        <div className="alert alert-warning py-2 mb-0" role="alert">
          <strong>No se ha enviado nada: estas publicaciones necesitan imagen.</strong>
          <ul className="mb-1">
            {missingMedia.map((postId) => (
              <li key={postId}>Publicación #{postId}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="factory-drawer__zone-container my-2">
        {(item.workshop_type as string) === 'learning' ? (
          activeStation === 'mind' ? (
            <FactoryMind
              accountId={effectiveAccountId}
              factory="learning"
              influence={influence}
              summary={mindData ? (mindData['learning'] ?? null) : undefined}
              selectedDecisionId={selectedMindDecisionId}
              onWidthChange={(w) => setMindWidth(w)}
              failure={effectiveMindFailure}
            />
          ) : (
            <LearningPanel
              accountId={effectiveAccountId}
              station={activeStation as 'input' | 'fabrication' | 'review' | 'destination'}
              onRefresh={onReloadHub}
            />
          )
        ) : (item.workshop_type as string) === 'telegram' ? (
          activeStation === 'mind' ? (
            <FactoryMind
              accountId={effectiveAccountId}
              factory="telegram"
              influence={influence}
              summary={mindData ? (mindData['telegram'] ?? null) : undefined}
              selectedDecisionId={selectedMindDecisionId}
              onWidthChange={(w) => setMindWidth(w)}
              failure={effectiveMindFailure}
            />
          ) : (
            <TelegramPanel
              accountId={effectiveAccountId}
              isLinked={isTelegramLinked}
              station={activeStation as 'input' | 'fabrication' | 'review' | 'destination'}
              onClose={onClose}
            />
          )
        ) : (
          <>
            {activeStation === 'input' && (
              <InputZone
                workshopType={item.workshop_type}
                session={currentSession}
                accountId={effectiveAccountId}
                onStart={sessionId ? undefined : handleStart}
                isLoading={processing}
                onContinueQueued={(queuedId) => onSessionChange?.(queuedId, item.workshop_type)}
              />
            )}

            {activeStation === 'fabrication' && (
              currentSession ? (
                <>
                  {gate && (
                    <div className="alert alert-warning mb-2" role="status">
                      <strong>Requiere tu decisión en «{stepLabel(gate.step_key)}»:</strong> {gate.reason}
                    </div>
                  )}
                  {!gate && staleSteps.length > 0 && (
                    <div className="alert alert-warning mb-2" role="status">
                      El concepto ha cambiado; pulsa refrescar para sincronizar ({staleSteps.map((s) => stepLabel(s.step_key)).join(', ')}).
                    </div>
                  )}
                  <FabricationZone
                    session={currentSession}
                    onContinue={handleContinue}
                    onRegenerateSubstep={regenerate}
                    onOpenDrawer={handleSubstepDrawer}
                    isProcessing={processing}
                    onDiscard={!isClosed ? handleDiscard : undefined}
                  />
                </>
              ) : (
                <div className="p-4 text-center text-muted">
                  Aún no hay nada aquí · {sessionStatusLabel(CLOSED_STATUSES.has(item.state) ? 'idle' : item.state)}
                </div>
              )
            )}

            {activeStation === 'review' && (
              item.workshop_type === 'radar_intelligence' ? (
                <RadarTray
                  accountId={effectiveAccountId}
                  station="review"
                  onRefresh={onReloadHub}
                  session={currentSession}
                />
              ) : currentSession ? (
                <ReviewRoom
                  session={currentSession}
                  accountId={effectiveAccountId}
                  timezone={timezone}
                  onApprove={currentSession.status === 'review' ? () => void handleContinue() : undefined}
                  onAddComment={addComment}
                  onSavePiece={savePiece}
                  onOpenDrawer={handleReviewDrawer}
                  draftCount={draftCount}
                  isProcessing={processing}
                  onReloadSession={async () => {
                    await loadSession();
                    onReloadHub?.();
                  }}
                  onDiscard={handleDiscard}
                />
              ) : (
                <div className="p-4 text-center text-muted">
                  Aún no hay nada aquí · {sessionStatusLabel(CLOSED_STATUSES.has(item.state) ? 'idle' : item.state)}
                </div>
              )
            )}

            {activeStation === 'destination' && (
              item.workshop_type === 'radar_intelligence' ? (
                <RadarTray
                  accountId={effectiveAccountId}
                  station="destination"
                  onChain={handleChain}
                  onRefresh={onReloadHub}
                  session={currentSession}
                />
              ) : currentSession ? (
                <DestinationZone
                  session={currentSession}
                  onDispatch={currentSession.status === 'ready' ? handleDispatch : undefined}
                  onChain={handleChain}
                  onDiscard={!isClosed ? handleDiscard : undefined}
                  isProcessing={processing}
                />
              ) : item.stored_count > 0 ? (
                <div className="p-4 text-center text-muted">
                  {item.stored_count} {item.stored_count === 1 ? 'pieza en el almacén' : 'piezas en el almacén'}
                </div>
              ) : (
                <div className="p-4 text-center text-muted">Aún no hay nada aquí · {sessionStatusLabel(item.state)}</div>
              )
            )}

            {activeStation === 'mind' && (
              <div className="factory-drawer__mind-container">
                {mindBackStation && (
                  <button
                    type="button"
                    className="btn btn-sm btn-outline-secondary mb-3"
                    onClick={() => handleStationSelect(mindBackStation)}
                  >
                    ← Volver a {stationNameMap[mindBackStation] ?? mindBackStation}
                  </button>
                )}
                <FactoryMind
                  accountId={effectiveAccountId}
                  factory={item.workshop_type}
                  influence={influence}
                  summary={mindData ? (mindData[item.workshop_type] ?? null) : undefined}
                  selectedDecisionId={selectedMindDecisionId}
                  onWidthChange={(w) => setMindWidth(w)}
                  failure={effectiveMindFailure}
                  onRetry={handleRetryFailure}
                  onRegeneratePiece={handleRegeneratePiece}
                />
              </div>
            )}
          </>
        )}
      </div>

      <button
        type="button"
        className="factory-drawer__more"
        onClick={() => setExpandedMore(!expandedMore)}
      >
        Ver más <i className={`bi bi-chevron-${expandedMore ? 'up' : 'down'}`} aria-hidden="true" />
      </button>

      {expandedMore && (
        <div className="factory-drawer__more-content p-3 border rounded bg-light mb-3">
          <div className="factory-drawer__entra-sale mb-3">
            <div className="p-2 mb-2 bg-white rounded border">
              <span className="badge bg-secondary me-2">ENTRA</span>
              <span className="small text-muted">{config.input}</span>
            </div>
            <div className="p-2 bg-white rounded border">
              <span className="badge bg-dark me-2">SALE</span>
              <span className="small text-muted">
                Pasa a {config.destination.title}: {config.destination.subtitle} · {item.stored_count} en almacén
              </span>
            </div>
          </div>
          <div className="factory-drawer__detalle">
            <h4 className="h6 font-weight-bold text-dark mb-2">DETALLE</h4>
            <dl className="row small mb-0">
              <dt className="col-5 text-muted">Cómo arranca</dt>
              <dd className="col-7 text-dark">{config.schedule ?? 'La lanzas tú'}</dd>
              <dt className="col-5 text-muted">Última actividad</dt>
              <dd className="col-7 text-dark">{formatTimeAgo(session?.updated_at ?? session?.created_at) || 'Sin actividad'}</dd>
              {config.nextRun && (
                <>
                  <dt className="col-5 text-muted">Próxima</dt>
                  <dd className="col-7 text-dark">{config.nextRun}</dd>
                </>
              )}
              {failure && (
                <>
                  <dt className="col-5 text-muted">Último aviso</dt>
                  <dd className="col-7 text-danger">{failure.message}</dd>
                </>
              )}
            </dl>
          </div>

          <div className="factory-drawer__telegram-review mt-3 pt-3 border-top">
            <label htmlFor="telegram-review-mode-select" className="form-label small fw-bold text-dark d-block">
              Cuando necesite revisión
            </label>
            {telegramReviewError && (
              <div className="alert alert-danger py-1 px-2 small mb-2" role="alert">
                {telegramReviewError}
              </div>
            )}
            {isTelegramLinked ? (
              <select
                id="telegram-review-mode-select"
                aria-label="Cuando necesite revisión"
                className="form-select form-select-sm"
                value={telegramReviewMode}
                disabled={loadingTelegramSettings}
                onChange={(e) => void handleReviewModeChange(e.target.value as TelegramReviewMode)}
              >
                <option value="none">No avisar</option>
                <option value="notify">Avisarme por Telegram</option>
                <option value="review">Avisarme y revisar en Telegram</option>
              </select>
            ) : (
              <div>
                <select
                  id="telegram-review-mode-select"
                  aria-label="Cuando necesite revisión"
                  className="form-select form-select-sm mb-1"
                  disabled
                  value="none"
                >
                  <option value="none">No avisar</option>
                  <option value="notify">Avisarme por Telegram</option>
                  <option value="review">Avisarme y revisar en Telegram</option>
                </select>
                <p className="small text-muted mb-0">
                  <a href="#vincular-telegram" className="text-decoration-none">
                    Vincular Telegram
                  </a>{' '}
                  para revisar desde el chat
                </p>
              </div>
            )}
          </div>
        </div>
      )}
    </aside>
  );
};
