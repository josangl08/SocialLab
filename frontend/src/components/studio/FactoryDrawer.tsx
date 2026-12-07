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
import type { FactoryMindSummary, LatePostDecision, WorkshopHubItem, WorkshopStage, WorkshopSubstep, WorkshopType } from '../../types';
import { WORKSHOP_LABELS, stepLabel, sessionStatusLabel } from './studioLabels';
import { FACTORY_CONFIG, LEARNING_FACTORY_CONFIG, TELEGRAM_FACTORY_CONFIG, describeSchedule, formatNextRun, type FactoryConfig } from './factoryConfig';
import { SchedulePopover } from './SchedulePopover';
import { LearningPanel } from './LearningPanel';
import { TelegramPanel } from './TelegramPanel';
import { BillyAvatar, type BillyState } from './BillyAvatar';
import { telegramApi, type TelegramReviewMode } from '../../api/telegram';
import './FactoryDrawer.css';
import './StudioButtons.css';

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

const REVIEW_MODES: { value: TelegramReviewMode; label: string; icon: string; hint: string }[] = [
  { value: 'none', label: 'No avisar', icon: 'bi-bell-slash', hint: 'No recibirás nada de esta fábrica por Telegram.' },
  { value: 'notify', label: 'Avisarme', icon: 'bi-bell', hint: 'Te aviso por Telegram cuando haya algo que revisar.' },
  { value: 'review', label: 'Avisarme y revisar', icon: 'bi-chat-dots', hint: 'Te aviso y apruebas o corriges desde el chat de Telegram.' },
];

const BILLY_STATE_OF: Record<string, BillyState> = {
  working: 'working',
  needs_review: 'waiting',
  ready: 'waiting',
  failed: 'failed',
};

const BILLY_STATE_TEXT: Record<BillyState, string> = {
  idle: 'en reposo',
  working: 'trabajando',
  waiting: 'esperándote',
  failed: 'fallo',
};

const STEP_GLYPHS: Record<string, React.ReactNode> = {
  done: <path d="m2.5 6.4 2.3 2.3 4.7-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />,
  running: <circle cx="6" cy="6" r="3" fill="currentColor" />,
  review: <rect x="2.6" y="2.6" width="6.8" height="6.8" rx="1" fill="currentColor" transform="rotate(45 6 6)" />,
  error: <path d="M6 1.5 11 10.5H1z" fill="currentColor" />,
};

/** Horario de la fábrica: el de la cuenta si es programable; el fijo si es Aprendizaje */
const scheduleTexts = (item: WorkshopHubItem): { programmable: boolean; schedule: string | null; nextRun: string | null } => {
  const cfg = (FACTORY_CONFIG as Record<string, FactoryConfig>)[item.workshop_type];
  if (cfg?.programmable) {
    return {
      programmable: true,
      schedule: item.schedule ? describeSchedule(item.schedule) : null,
      nextRun: item.next_run && item.schedule ? formatNextRun(item.next_run, item.schedule.timezone) : null,
    };
  }
  const fixed = cfg ?? ((item.workshop_type as string) === 'learning' ? LEARNING_FACTORY_CONFIG : undefined);
  return { programmable: false, schedule: fixed?.schedule ?? null, nextRun: fixed?.nextRun ?? null };
};

const nowOf = (item: WorkshopHubItem, isTelegramLinked: boolean): Now => {
  if ((item.workshop_type as string) === 'telegram') {
    if (isTelegramLinked) {
      return {
        title: 'Estoy conectado a tu Telegram.',
        detail: item.summary ?? 'Te aviso allí y apruebas las piezas con botones.',
        tone: 'blue',
      };
    }
    return {
      title: 'Aún no estoy conectado a tu Telegram.',
      detail: 'Vincúlalo para recibir avisos y aprobar desde el chat.',
      tone: 'grey',
    };
  }
  const { schedule } = scheduleTexts(item);
  const detail = item.summary ?? '';
  switch (item.state) {
    case 'working':
      return { title: `Trabajando${item.substep_progress ? ` · ${item.substep_progress}` : ''}`, detail, tone: 'green' };
    case 'needs_review':
      return { title: 'Por revisar', detail, tone: 'amber' };
    case 'ready':
      return { title: 'Terminada · falta el destino', detail, tone: 'amber' };
    case 'failed':
      return { title: 'Con fallo', detail, tone: 'red' };
    default: {
      const n = item.stored_count;
      const stored = n > 0 ? `${n} ${n === 1 ? 'pieza' : 'piezas'} en el almacén` : '';
      if (schedule && item.autorun) {
        const when = schedule.replace(/^Sola, /, '');
        return {
          title: 'En espera',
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

const STEPPER_SHORT_LABELS: Record<string, string> = {
  plan: 'Plan',
  panel: 'Panel',
  produce: 'Producir',
};

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

const getDrawerFocusableElements = (container: HTMLElement): HTMLElement[] =>
  Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (el) =>
      !el.hasAttribute('hidden') &&
      el.getAttribute('aria-hidden') !== 'true' &&
      !el.closest('[hidden], [aria-hidden="true"]')
  );

const sanitizeLegacyFailureMessage = (
  msg: string | undefined,
  metaCode: string | undefined,
  hubFailureCode: string | null | undefined,
  hubSummary: string | null | undefined
): string | undefined => {
  if (!msg) return msg;
  if (!metaCode && hubFailureCode === 'unexpected' && /^Error\b/i.test(msg.trim())) {
    return hubSummary?.trim() || 'Ha fallado algo que no esperaba.';
  }
  return msg;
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
  const [internalStation, setInternalStation] = useState<WorkshopStage | 'mind'>(controlledStation ?? 'input');
  const [scheduleOpen, setScheduleOpen] = useState(false);
  const [mindBackStation, setMindBackStation] = useState<WorkshopStage | null>(null);
  const [selectedMindDecisionId, setSelectedMindDecisionId] = useState<number | null>(null);
  const [mindFailure, setMindFailure] = useState<{ message: string; step?: string } | null>(null);
  const [expandedMore, setExpandedMore] = useState(false);
  const [mindStats, setMindStats] = useState<{ decisions: number; rules: number } | null>(null);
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
    latePosts,
    clearLatePosts,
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
  const drawerRef = useRef<HTMLElement | null>(null);
  const openerRef = useRef<HTMLElement | null>(null);
  const wasOpenRef = useRef(false);
  const prevItemIdRef = useRef<string | null | undefined>(item?.session_id);
  const prevControlledStationRef = useRef(controlledStation);
  const isDrawerOpen = Boolean(item);

  useEffect(() => {
    if (isDrawerOpen && !wasOpenRef.current) {
      wasOpenRef.current = true;
      openerRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      const drawer = drawerRef.current;
      if (drawer) {
        const focusables = getDrawerFocusableElements(drawer);
        const first = focusables[0] ?? drawer;
        first.focus();
      }
      return;
    }
    if (!isDrawerOpen && wasOpenRef.current) {
      wasOpenRef.current = false;
      const opener = openerRef.current;
      openerRef.current = null;
      if (opener && opener.isConnected) {
        opener.focus();
      }
    }
  }, [isDrawerOpen]);

  useEffect(() => {
    return () => {
      if (wasOpenRef.current) {
        wasOpenRef.current = false;
        const opener = openerRef.current;
        openerRef.current = null;
        if (opener && opener.isConnected) {
          opener.focus();
        }
      }
    };
  }, []);

  useEffect(() => {
    if (!isDrawerOpen) return;
    const handleTabTrap = (event: KeyboardEvent) => {
      if (event.key !== 'Tab') return;
      if (isMindDrawerOpen || document.querySelector('.factory-mind__viewer-layer, .factory-mind__modal-layer')) {
        return;
      }
      const drawer = drawerRef.current;
      if (!drawer) return;
      const focusables = getDrawerFocusableElements(drawer);
      if (focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement;
      if (event.shiftKey) {
        if (active === first || !drawer.contains(active)) {
          event.preventDefault();
          last.focus();
        }
      } else if (active === last || !drawer.contains(active)) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', handleTabTrap);
    return () => document.removeEventListener('keydown', handleTabTrap);
  }, [isDrawerOpen, isMindDrawerOpen]);

  useEffect(() => {
    if (item?.session_id !== prevItemIdRef.current) {
      prevItemIdRef.current = item?.session_id;
      userSelectedRef.current = false;
    }
  }, [item?.session_id]);

  useEffect(() => {
    if (controlledStation !== prevControlledStationRef.current) {
      prevControlledStationRef.current = controlledStation;
      if (controlledStation) {
        userSelectedRef.current = false;
        setInternalStation(controlledStation);
        return;
      }
    }
    if (userSelectedRef.current) {
      return;
    }
    if (controlledStation) {
      setInternalStation(controlledStation);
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

  // Un clic fuera del cajón lo cierra (igual que Escape)
  useEffect(() => {
    if (!item) return;
    const onPointerDown = (event: MouseEvent) => {
      if (isMindDrawerOpen) return;
      const target = event.target as Node | null;
      if (!target || !drawerRef.current || drawerRef.current.contains(target)) return;
      // El visor de la Mente va en un portal fuera del cajón: pulsar dentro no cierra el cajón
      if (target instanceof Element && target.closest('.factory-mind__viewer-layer')) return;
      onClose();
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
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

  const activeStation = onStationChange ? (controlledStation ?? internalStation) : internalStation;
  const config =
    (item.workshop_type as string) === 'learning'
      ? LEARNING_FACTORY_CONFIG
      : (item.workshop_type as string) === 'telegram'
      ? TELEGRAM_FACTORY_CONFIG
      : (FACTORY_CONFIG as Record<string, FactoryConfig>)[item.workshop_type] ?? LEARNING_FACTORY_CONFIG;
  const label = WORKSHOP_LABELS[item.workshop_type] ?? item.workshop_type;
  const now = nowOf(item, isTelegramLinked);
  const scheduleInfo = scheduleTexts(item);
  const billyState: BillyState = BILLY_STATE_OF[item.state] ?? 'idle';
  const mindMessage = (() => {
    const d = mindStats?.decisions ?? 0;
    const r = mindStats?.rules ?? 0;
    if (!mindStats) return { title: 'Repasando lo que sé de esta fábrica…', detail: '' };
    return {
      title: d === 0 ? 'Aún no he tomado decisiones aquí.' : `He tomado ${d} ${d === 1 ? 'decisión' : 'decisiones'} aquí.`,
      detail: r === 0 ? 'Todavía no me has enseñado correcciones.' : `Mantengo ${r} ${r === 1 ? 'corrección' : 'correcciones'} que me has enseñado.`,
    };
  })();
  const isOpen = true;
  const isWide = activeStation === 'review';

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
      setTelegramReviewError('No se ha podido cambiar el modo de revisión. Vuelve a intentarlo.');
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
  // «Revisión» es siempre la última fase de una fábrica (no del Buzón, que es un servicio) y solo se
  // marca «te toca a ti» si la sesión está de verdad esperando revisión
  const isTelegram = (item.workshop_type as string) === 'telegram';
  const steps: StepView[] =
    !isTelegram && rawSteps.length > 0 && !rawSteps.some((s) => s.key === 'review')
      ? [...rawSteps, { key: 'review', label: 'Revisión', status: item.state === 'needs_review' ? 'review' : 'pending' }]
      : isTelegram
      ? []
      : rawSteps;

  const currentStepIndex = steps.findIndex((st) => ['running', 'review', 'error'].includes(st.status));
  const stepPosition =
    currentStepIndex >= 0 ? currentStepIndex + 1 : steps.filter((st) => st.status === 'done').length;
  const stepNote =
    currentStepIndex < 0
      ? ''
      : steps[currentStepIndex].status === 'error'
      ? 'falló'
      : steps[currentStepIndex].status === 'review'
      ? 'te toca a ti'
      : 'en marcha';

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
  const driveDisconnected = failure?.code === 'drive_disconnected';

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

  const handleDispatch = async (
    action: Parameters<typeof dispatch>[0],
    decisions?: LatePostDecision[]
  ) => {
    await dispatch(action, decisions);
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
      code?: string;
      message?: string;
      step_key?: string;
      step?: string;
    } | undefined) ?? failure ?? undefined;
    const metaCode = metaFailure && 'code' in metaFailure ? metaFailure.code : failure?.code;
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

    const rawMsg = metaFailure?.message || payloadMsg;
    const message =
      sanitizeLegacyFailureMessage(rawMsg, metaCode, item.failure_code, item.summary) ||
      'No se ha podido completar este paso. Vuelve a intentarlo.';

    return {
      message,
      step: stepKey,
    };
  })();
  const failureWhen = formatTimeAgo(session?.updated_at ?? session?.created_at);

  const effectiveMindFailure = mindFailure ?? derivedFailure;

  const handleShowFailure = async () => {
    const prev = activeStation === 'mind' ? 'fabrication' : (activeStation as WorkshopStage);
    setMindBackStation(prev);
    let failMsg = failure?.message;
    let failCode = failure?.code;
    let failStepKey = failure?.step_key;
    let errorStep = failedStep;
    const currentId = currentSession?.id ?? sessionId;
    let metaFailure: { code?: string; message?: string; step_key?: string; step?: string } | undefined =
      (currentSession?.metadata?.failure as { code?: string; message?: string; step_key?: string; step?: string } | undefined) ??
      (failure ? { code: failure.code, message: failure.message, step_key: failure.step_key } : undefined);

    if (currentId) {
      try {
        const latest = await workshopsApi.getSession(currentId);
        const latestMeta = latest?.metadata?.failure as { code?: string; message?: string; step_key?: string; step?: string } | undefined;
        if (latestMeta) {
          metaFailure = latestMeta;
          if (latestMeta.code) {
            failCode = latestMeta.code;
          }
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

    const finalMsg =
      sanitizeLegacyFailureMessage(failMsg, failCode, item.failure_code, item.summary) ||
      'No se ha podido completar este paso. Vuelve a intentarlo.';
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
  const isLegacyUnexpected = Boolean(item.failure_code === 'unexpected' && !failure?.code);

  return (
    <aside
      ref={drawerRef}
      role="dialog"
      aria-modal="true"
      tabIndex={-1}
      className={`factory-drawer ${isOpen ? 'factory-drawer--open' : ''} ${isWide ? 'factory-drawer--wide' : ''}`}
      aria-label={isTelegram ? label : `Fábrica ${label}`}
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
      <div className={`factory-drawer__banner factory-drawer__banner--${item.workshop_type}`}>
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
        <span className="factory-drawer__billy-chip">
          <span aria-hidden="true">
            <BillyAvatar size={24} state={billyState} />
          </span>
          <span>Billy · {BILLY_STATE_TEXT[billyState]}</span>
        </span>
      </div>

      <nav className="factory-drawer__tabs" role="tablist" aria-label="Fases de la fábrica">
        <button
          type="button"
          role="tab"
          aria-selected={activeStation === 'input'}
          className={`factory-drawer__tab ${activeStation === 'input' ? 'factory-drawer__tab--active' : ''}`}
          onClick={() => handleStationSelect('input')}
        >
          {isTelegram ? 'Ajustes' : 'Entrada'}
        </button>
        {!isTelegram && (
        <>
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
        </>
        )}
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
        className={`factory-drawer__now factory-drawer__now--${activeStation === 'mind' ? 'grey' : now.tone} ${
          activeStation === 'review' ? 'factory-drawer__now--compact' : ''
        }`}
        aria-label="Ahora"
      >
        {activeStation !== 'review' && (
          <div className="factory-drawer__say factory-drawer__bubble">
            <span aria-hidden="true">
              <BillyAvatar size={56} state={billyState} />
            </span>
            <div className="factory-drawer__say-text">
            <p className="factory-drawer__eyebrow">Ahora</p>
            <p className="factory-drawer__now-title">
              {activeStation !== 'mind' && <span className={`factory-drawer__dot factory-drawer__dot--${now.tone}`} />}
              {activeStation === 'mind' ? mindMessage.title : now.title}
            </p>
            {activeStation === 'mind' ? (
              <p className="factory-drawer__now-detail">{mindMessage.detail}</p>
            ) : (
              now.detail && <p className="factory-drawer__now-detail">{now.detail}</p>
            )}
            {activeStation !== 'mind' && Boolean(
              failure ||
              currentSession?.status === 'failed' ||
              currentSession?.metadata?.failure ||
              (currentSession?.status === 'paused' && !gate)
            ) && (
              <div className="factory-drawer__now-failure d-flex align-items-center justify-content-between gap-2 mt-2">
                <p
                  className="factory-drawer__now-alert mb-0"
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
                  {failureDate ? `Falló ${formatTimeAgo(failureDate)}` : 'Algo falló'}
                </p>
                <button
                  type="button"
                  className="btn btn-sm studio-btn-danger factory-drawer__fail-btn"
                  onClick={handleShowFailure}
                >
                  Ver qué falló
                </button>
              </div>
            )}
            </div>
          </div>
        )}
        {!isTelegram && activeStation !== 'mind' && steps.length > 0 && (
          <p className="factory-drawer__steps-head">
            {stepPosition > 0 ? `Fase ${stepPosition} de ${steps.length}` : 'Sin empezar'}
            {stepNote ? ` · ${stepNote}` : ''}
          </p>
        )}
        {!isTelegram && activeStation !== 'mind' && (
        <ol className={`factory-drawer__stepper${steps.length === 4 ? ' factory-drawer__stepper--cols-4' : ''}`}>
          {steps.map((step) => (
            <li
              key={step.key}
              className={`factory-drawer__step factory-drawer__step--${step.status}`}
              aria-current={['running', 'review', 'error'].includes(step.status) ? 'step' : undefined}
            >
              <span className="factory-drawer__step-bar" />
              <span className="factory-drawer__step-meta">
                {STEP_GLYPHS[step.status] && (
                  <svg className="factory-drawer__step-glyph" viewBox="0 0 12 12" aria-hidden="true">
                    {STEP_GLYPHS[step.status]}
                  </svg>
                )}
                <span className="factory-drawer__step-label" title={step.label}>
                  {STEPPER_SHORT_LABELS[step.key] ?? step.label}
                </span>
              </span>
            </li>
          ))}
        </ol>
        )}
      </section>

      {activeStation !== 'review' && activeStation !== 'mind' && !isTelegram && (
        <section className="factory-drawer__todo" aria-label="¿Tienes algo que hacer?">
          <p className="factory-drawer__eyebrow">¿Tienes algo que hacer?</p>
          {todoAction ? (
            <div className="factory-drawer__todo-box">
              <p className="factory-drawer__todo-title mb-2">
                {todoAction.title}
              </p>
              <div className="factory-drawer__todo-card d-flex align-items-center justify-content-between p-2 rounded factory-drawer__surface-card border">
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
                  className="btn btn-sm btn-dark px-3"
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
                  : item.state === 'working' || (scheduleInfo.schedule && item.autorun)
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
              onStats={setMindStats}
              accountId={effectiveAccountId}
              factory="learning"
              influence={influence}
              summary={mindData ? (mindData['learning'] ?? null) : undefined}
              selectedDecisionId={selectedMindDecisionId}
              failure={effectiveMindFailure ? { ...effectiveMindFailure, stepLabel: effectiveMindFailure.step ? stepLabel(effectiveMindFailure.step) : undefined, when: failureWhen } : null}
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
              onStats={setMindStats}
              accountId={effectiveAccountId}
              factory="telegram"
              influence={influence}
              summary={mindData ? (mindData['telegram'] ?? null) : undefined}
              selectedDecisionId={selectedMindDecisionId}
              failure={effectiveMindFailure ? { ...effectiveMindFailure, stepLabel: effectiveMindFailure.step ? stepLabel(effectiveMindFailure.step) : undefined, when: failureWhen } : null}
            />
          ) : (
            <TelegramPanel
              accountId={effectiveAccountId}
              isLinked={isTelegramLinked}
              station={activeStation as 'input' | 'fabrication' | 'review' | 'destination'}
              embedded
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
                    isLegacyUnexpected={isLegacyUnexpected}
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
                  latePosts={latePosts}
                  onClearLatePosts={clearLatePosts}
                  timezone={timezone}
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
                    className="btn btn-sm studio-btn-secondary mb-3"
                    onClick={() => handleStationSelect(mindBackStation)}
                  >
                    ← Volver a {stationNameMap[mindBackStation] ?? mindBackStation}
                  </button>
                )}
                <FactoryMind
              onStats={setMindStats}
                  accountId={effectiveAccountId}
                  factory={item.workshop_type}
                  influence={influence}
                  summary={mindData ? (mindData[item.workshop_type] ?? null) : undefined}
                  selectedDecisionId={selectedMindDecisionId}
                  failure={effectiveMindFailure ? { ...effectiveMindFailure, stepLabel: effectiveMindFailure.step ? stepLabel(effectiveMindFailure.step) : undefined, when: failureWhen } : null}
                  onRetry={handleRetryFailure}
                  onRegeneratePiece={handleRegeneratePiece}
                />
              </div>
            )}
          </>
        )}
      </div>

      {!isTelegram && (
      <button
        type="button"
        className="factory-drawer__more"
        onClick={() => setExpandedMore(!expandedMore)}
      >
        Ver más <i className={`bi bi-chevron-${expandedMore ? 'up' : 'down'}`} aria-hidden="true" />
      </button>
      )}

      {expandedMore && !isTelegram && (
        <div className="factory-drawer__more-content">
          <div className="factory-drawer__entra-sale mb-3">
            <div className="factory-drawer__flow">
              <span className="factory-drawer__flow-tag">Entra</span>
              <span className="small text-muted">{config.input}</span>
            </div>
            <div className="factory-drawer__flow">
              <span className="factory-drawer__flow-tag factory-drawer__flow-tag--out">Sale</span>
              <span className="small text-muted">
                Pasa a {config.destination.title}: {config.destination.subtitle} · {item.stored_count} en almacén
              </span>
            </div>
          </div>
          <div className="factory-drawer__detalle">
            <h4 className="factory-drawer__more-title">Detalle</h4>
            <dl className="factory-drawer__kv">
              <dt>Cómo arranca</dt>
              <dd>
                {scheduleInfo.schedule ?? 'La lanzas tú'}
                {scheduleInfo.programmable && item.schedule && accountId != null && (
                  <>
                    {' '}
                    <button
                      type="button"
                      className="btn btn-link btn-sm p-0 align-baseline"
                      aria-haspopup="dialog"
                      onClick={() => setScheduleOpen((o) => !o)}
                    >
                      Cambiar horario
                    </button>
                    {scheduleOpen && (
                      <span className="factory-drawer__schedule-anchor">
                        <SchedulePopover
                          accountId={accountId}
                          workshopType={item.workshop_type}
                          schedule={item.schedule}
                          enabled={item.autorun}
                          hasPendingWork={item.state === 'needs_review' || item.state === 'ready'}
                          onSaved={() => onReloadHub?.()}
                          onClose={() => setScheduleOpen(false)}
                        />
                      </span>
                    )}
                  </>
                )}
              </dd>
              <dt>Última actividad</dt>
              <dd>{formatTimeAgo(session?.updated_at ?? session?.created_at) || 'Sin actividad'}</dd>
              {scheduleInfo.nextRun && (
                <>
                  <dt>Próxima</dt>
                  <dd>{scheduleInfo.nextRun}</dd>
                </>
              )}
              {failure && (
                <>
                  <dt>Último aviso</dt>
                  <dd className="factory-drawer__kv-fail">
                    {sanitizeLegacyFailureMessage(failure.message, failure.code, item.failure_code, item.summary)}
                  </dd>
                </>
              )}
            </dl>
          </div>

          <div className="factory-drawer__telegram-review">
            <label htmlFor="telegram-review-mode-select" className="factory-drawer__more-title">
              Cuando necesite revisión
            </label>
            {telegramReviewError && (
              <div className="alert alert-danger py-1 px-2 small mb-2" role="alert">
                {telegramReviewError}
              </div>
            )}
            <div
              className="factory-drawer__modes"
              role="radiogroup"
              aria-label="Cuando necesite revisión"
            >
              {REVIEW_MODES.map((m) => (
                <button
                  key={m.value}
                  type="button"
                  role="radio"
                  aria-checked={(isTelegramLinked ? telegramReviewMode : 'none') === m.value}
                  data-value={m.value}
                  className="factory-drawer__mode"
                  disabled={!isTelegramLinked || loadingTelegramSettings}
                  onClick={() => void handleReviewModeChange(m.value)}
                >
                  <i className={`bi ${m.icon}`} aria-hidden="true" />
                  <span>{m.label}</span>
                </button>
              ))}
            </div>
            <p className="factory-drawer__modes-hint">
              {isTelegramLinked ? (
                REVIEW_MODES.find((m) => m.value === telegramReviewMode)?.hint
              ) : (
                <>
                  <a href="#vincular-telegram">Vincular Telegram</a> para revisar desde el chat
                </>
              )}
            </p>
          </div>
        </div>
      )}
    </aside>
  );
};
