import React, { useState, useEffect, useCallback, useRef } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import CalendarView from '../calendar/CalendarView';
import PostList from '../posts/PostList';
import EditPostForm from '../posts/EditPostForm';
import WeeklyProposalPanel from './WeeklyProposalPanel';
import FeedView from './FeedView';
import StoriesView from './StoriesView';
import { MonthlyCampaignBlock } from './MonthlyCampaignBlock';
import { PlannerMonthBar, type PlannerView } from './PlannerMonthBar';
import { BillyAvatar } from '../studio/BillyAvatar';
import { useAuth } from '../../context/AuthContext';
import { apiClient, ApiError } from '../../api/client';
import type { Post, InstagramAccount, ContentProposal, AgentLog } from '../../types';
import { accountZones, browserTimezone, effectiveTimezone, toWallClock } from '../../utils/timezone';
import './PlannerKeys.css';
import './PlannerPage.css';
import CloseIcon from '../common/CloseIcon';

type BillyNotice =
  | { kind: 'drive' }
  | { kind: 'empty' }
  | { kind: 'error'; message: string };

const DRIVE_DISCONNECTED_TEXT =
  'Drive está desconectado y no puedo ver tus fotos. Conéctalo y vuelve a pedirme la semana.';
const DRIVE_EMPTY_TEXT =
  'No hay fotos nuevas en la carpeta de Drive. Sube alguna y vuelve a pedirme la semana.';

function translateAgentError(raw?: string | null): BillyNotice {
  const msg = raw ?? '';
  if (/drive|invalid_grant|not connected|desconectado/i.test(msg)) {
    return { kind: 'drive' };
  }
  if (/no new images|no hay fotos|sin fotos/i.test(msg)) {
    return { kind: 'empty' };
  }
  if (/quota|rate limit|429|cuota/i.test(msg)) {
    return {
      kind: 'error',
      message: 'Billy no ha podido preparar la propuesta ahora porque se ha alcanzado el límite de Gemini. Vuelve a intentarlo en unos minutos.',
    };
  }
  if (/timeout|timed out|tiempo de espera/i.test(msg)) {
    return {
      kind: 'error',
      message: 'Billy ha tardado demasiado en preparar la propuesta. Vuelve a intentarlo.',
    };
  }
  return {
    kind: 'error',
    message: 'No he podido terminar la propuesta de la semana. Vuelve a intentarlo en unos minutos.',
  };
}

const TABS: { key: 'calendar' | 'feed' | 'stories' | 'list'; label: string }[] = [
  { key: 'calendar', label: 'Calendario' },
  { key: 'feed', label: 'Feed' },
  { key: 'stories', label: 'Stories' },
  { key: 'list', label: 'Piezas' },
];

const PlannerPage: React.FC = () => {
  const { token } = useAuth();
  const navigate = useNavigate();
  const [view, setView] = useState<'calendar' | 'feed' | 'stories' | 'list'>('calendar');
  // Fecha y vista del calendario viven aquí para conservarse al cambiar de pestaña (AD-1)
  const [visibleDate, setVisibleDate] = useState<Date>(() => toWallClock(new Date(), browserTimezone()));
  const [calView, setCalView] = useState<PlannerView>('month');
  const userNavigatedRef = useRef(false);
  const [showDrawer, setShowDrawer] = useState(false);
  const [editingPost, setEditingPost] = useState<Post | null>(null);
  const [calendarSignal, setCalendarSignal] = useState(0);
  const [aiTriggering, setAiTriggering] = useState(false);
  const [billyNotice, setBillyNotice] = useState<BillyNotice | null>(null);
  const [primaryAccountId, setPrimaryAccountId] = useState<number | null>(null);
  const [accounts, setAccounts] = useState<InstagramAccount[]>([]);
  const [accountsPending, setAccountsPending] = useState(true);
  const [isAgentRunning, setIsAgentRunning] = useState(false);
  const [agentStartedAt, setAgentStartedAt] = useState<number | null>(null);
  const [focusPostId, setFocusPostId] = useState<number | null>(null);
  const [storySequenceId, setStorySequenceId] = useState<number | null>(null);
  const [storyAccountId, setStoryAccountId] = useState<number | null>(null);
  // Rejilla del calendario y propuesta en la zona de la cuenta activa (AD-6)
  const plannerZones = accountZones(accounts, primaryAccountId);
  const proposalPanelRef = useRef<HTMLDivElement>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const proposalCountRef = useRef<number>(0);
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);

  const handleFocusProposalPost = useCallback((postId: number) => {
    setFocusPostId(postId);
    setTimeout(() => proposalPanelRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50);
  }, []);

  const stopPolling = useCallback(() => {
    if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
    setIsAgentRunning(false);
    setAgentStartedAt(null);
  }, []);

  // Passive 30s sync so bot changes appear in UI without manual reload
  useEffect(() => {
    const id = setInterval(() => setCalendarSignal(k => k + 1), 30_000);
    return () => clearInterval(id);
  }, []);

  const handleProposalsFound = useCallback(() => stopPolling(), [stopPolling]);

  const triggerAiPlan = useCallback(async () => {
    if (!token || aiTriggering || isAgentRunning || !primaryAccountId) return;
    setAiTriggering(true);
    setBillyNotice(null);

    try {
      const proposals = await apiClient.get<ContentProposal[]>(`/api/agent/proposals?account_id=${primaryAccountId}`);
      proposalCountRef.current = proposals.filter(p => p.status === 'pending_approval').length;
    } catch { /* proceed with trigger even if pre-fetch fails */ }

    try {
      await apiClient.post('/api/agent/trigger', { account_id: primaryAccountId });
      setIsAgentRunning(true);
      setAgentStartedAt(Date.now());
    } catch (error) {
      if (error instanceof ApiError && error.status === 503) {
        setBillyNotice({ kind: 'drive' });
      } else {
        setBillyNotice(translateAgentError(error instanceof ApiError ? error.detail : null));
      }
    } finally {
      setAiTriggering(false);
    }
  }, [token, aiTriggering, isAgentRunning, primaryAccountId]);

  const openNewPost = useCallback((date?: string) => {
    const query = date ? `&date=${encodeURIComponent(date)}` : '';
    navigate(`/studio?mode=piece${query}`);
  }, [navigate]);

  const openEditDrawer = useCallback((post: Post) => {
    setEditingPost(post);
    setShowDrawer(true);
  }, []);

  const openStories = useCallback((postId?: number, accountId?: number) => {
    setStorySequenceId(typeof postId === 'number' ? postId : null);
    setStoryAccountId(typeof accountId === 'number' ? accountId : null);
    setView('stories');
  }, []);

  const selectTab = useCallback((tabKey: 'calendar' | 'feed' | 'stories' | 'list') => {
    setStorySequenceId(null);
    setStoryAccountId(null);
    setView(tabKey);
  }, []);

  const closeDrawer = useCallback(() => {
    setShowDrawer(false);
    setEditingPost(null);
  }, []);

  useEffect(() => {
    if (!showDrawer) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') closeDrawer(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [showDrawer, closeDrawer]);

  useEffect(() => {
    document.body.style.overflow = showDrawer ? 'hidden' : '';
    return () => { document.body.style.overflow = ''; };
  }, [showDrawer]);

  useEffect(() => {
    if (!token) return;
    apiClient.get<InstagramAccount[]>('/instagram/accounts')
      .then(loaded => {
        setAccounts(loaded);
        if (loaded.length > 0) {
          setPrimaryAccountId(loaded[0].id);
          // La zona de la cuenta decide en qué mes se abre, salvo que el usuario ya haya navegado
          if (!userNavigatedRef.current) {
            setVisibleDate(toWallClock(new Date(), effectiveTimezone(loaded[0])));
          }
        }
        // Billy y Buzón (sin navegador) usan esta zona si la cuenta no tiene principal (AD-1)
        const browserTz = browserTimezone();
        loaded
          .filter(acc => acc.detected_timezone !== browserTz)
          .forEach(acc => {
            apiClient.put(`/instagram/accounts/${acc.id}/config`, { detected_timezone: browserTz }).catch(() => {});
          });
      })
      .catch(() => {})
      .finally(() => setAccountsPending(false));
  }, [token]);

  useEffect(() => {
    if (!isAgentRunning || !token || !primaryAccountId || !agentStartedAt) return;

    const poll = async () => {
      try {
        const proposals = await apiClient.get<ContentProposal[]>(
          `/api/agent/proposals?account_id=${primaryAccountId}`
        );
        const pendingCount = proposals.filter(p => p.status === 'pending_approval').length;
        if (pendingCount > proposalCountRef.current) {
          setCalendarSignal(k => k + 1);
          stopPolling();
          return;
        }

        const latestLog = await apiClient.get<AgentLog | null>(
          `/api/agent/logs/latest?account_id=${primaryAccountId}`
        );
        if (latestLog && new Date(latestLog.run_at).getTime() >= agentStartedAt) {
          setBillyNotice(
            latestLog.error
              ? translateAgentError(latestLog.error)
              : { kind: 'empty' }
          );
          stopPolling();
        }
      } catch { /* ignore transient errors */ }
    };

    pollRef.current = setInterval(poll, 15_000);
    return () => { if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; } };
  }, [isAgentRunning, token, primaryAccountId, agentStartedAt, stopPolling]);

  useEffect(() => {
    if (!agentStartedAt) return;
    const id = setTimeout(stopPolling, 3 * 60 * 1000);
    return () => clearTimeout(id);
  }, [agentStartedAt, stopPolling]);

  const changeDate = useCallback((next: Date) => {
    userNavigatedRef.current = true;
    setVisibleDate(next);
  }, []);
  const changeView = useCallback((next: PlannerView) => {
    userNavigatedRef.current = true;
    setCalView(next);
  }, []);

  const handleTabKeyDown = useCallback((index: number, e: React.KeyboardEvent<HTMLButtonElement>) => {
    let nextIndex: number | null = null;
    if (e.key === 'ArrowRight') nextIndex = (index + 1) % TABS.length;
    else if (e.key === 'ArrowLeft') nextIndex = (index - 1 + TABS.length) % TABS.length;
    else if (e.key === 'Home') nextIndex = 0;
    else if (e.key === 'End') nextIndex = TABS.length - 1;
    if (nextIndex === null) return;
    e.preventDefault();
    selectTab(TABS[nextIndex].key);
    tabRefs.current[nextIndex]?.focus();
  }, [selectTab]);

  const isPlanning = aiTriggering || isAgentRunning;

  return (
    <div className="planner-page sl-theme">
      {/* ── Cabecera opaca y pestañas ────────── */}
      <header className="planner-header sl-dark">
        <h1 className="planner-title">Planner</h1>
        <div className="planner-tabs" role="tablist" aria-label="Vista">
          {TABS.map((tab, index) => (
            <button
              key={tab.key}
              ref={el => { tabRefs.current[index] = el; }}
              type="button"
              role="tab"
              aria-selected={view === tab.key}
              tabIndex={view === tab.key ? 0 : -1}
              className="planner-tab"
              onClick={() => selectTab(tab.key)}
              onKeyDown={e => handleTabKeyDown(index, e)}
            >
              {tab.label}
            </button>
          ))}
        </div>
        <span className="planner-header-spacer" />
        <div className="planner-header-actions">
          <button
            type="button"
            className="sl-key"
            onClick={triggerAiPlan}
            disabled={isPlanning || !primaryAccountId}
          >
            {isPlanning ? 'Planificando semana' : 'Planificar semana'}
          </button>
          <button
            type="button"
            className="sl-key sl-key--pri"
            onClick={() => openNewPost()}
          >
            Nueva pieza
          </button>
        </div>
      </header>

      {/* ── Parte de Billy (solo cuando hay aviso) ── */}
      {isAgentRunning ? (
        <div className="planner-say" role="status">
          <BillyAvatar size={56} state="working" />
          <p>Estoy con la propuesta de la semana. En cuanto esté, la tienes debajo del calendario.</p>
        </div>
      ) : billyNotice ? (
        <div
          className={`planner-say${billyNotice.kind === 'empty' ? '' : ' planner-say--fail'}`}
          role="status"
        >
          <BillyAvatar size={56} state={billyNotice.kind === 'empty' ? 'waiting' : 'failed'} />
          <p>
            {billyNotice.kind === 'drive'
              ? DRIVE_DISCONNECTED_TEXT
              : billyNotice.kind === 'empty'
                ? DRIVE_EMPTY_TEXT
                : billyNotice.message}
          </p>
          {billyNotice.kind === 'drive' && (
            <Link to="/settings" className="sl-key sl-key--pri">
              Conectar Drive
            </Link>
          )}
        </div>
      ) : null}

      {/* ── Contenido ───────────────────────── */}
      <div className="planner-content">
        {view === 'calendar'
          ? (
            <>
              <div className="planner-month-head">
                <PlannerMonthBar
                  date={visibleDate}
                  view={calView}
                  today={toWallClock(new Date(), plannerZones.primary)}
                  onDateChange={changeDate}
                  onViewChange={changeView}
                />
                <MonthlyCampaignBlock
                  key={`${primaryAccountId}-${visibleDate.getFullYear()}-${visibleDate.getMonth()}`}
                  accountId={primaryAccountId}
                  currentDate={visibleDate}
                  timezone={plannerZones.primary}
                  pending={accountsPending}
                />
              </div>
              <CalendarView
                onNewPost={openNewPost}
                onEdit={openEditDrawer}
                onOpenStories={openStories}
                refreshSignal={calendarSignal}
                onFocusProposalPost={handleFocusProposalPost}
                onDragSuccess={() => setCalendarSignal(k => k + 1)}
                timezone={plannerZones.primary}
                secondaryTimezone={plannerZones.secondary ?? undefined}
                accounts={accounts}
                date={visibleDate}
                onDateChange={changeDate}
                view={calView}
                onViewChange={v => changeView(v as PlannerView)}
                hideToolbar
              />
              <div ref={proposalPanelRef}>
                <WeeklyProposalPanel
                  accountId={primaryAccountId}
                  refreshSignal={calendarSignal}
                  onProposalAction={() => setCalendarSignal(k => k + 1)}
                  onProposalsFound={isAgentRunning ? handleProposalsFound : undefined}
                  focusPostId={focusPostId}
                  onFocusHandled={() => setFocusPostId(null)}
                  timezone={plannerZones.primary}
                  secondaryTimezone={plannerZones.secondary ?? undefined}
                />
              </div>
            </>
          )
          : view === 'feed'
            ? (
              <FeedView
                accountId={primaryAccountId}
                accounts={accounts}
                timezone={plannerZones.primary}
                secondaryTimezone={plannerZones.secondary ?? undefined}
                refreshSignal={calendarSignal}
                onEdit={openEditDrawer}
                onActionSuccess={() => setCalendarSignal(k => k + 1)}
                onNewPost={() => openNewPost()}
              />
            )
            : view === 'stories'
              ? (
                <StoriesView
                  accountId={storyAccountId ?? primaryAccountId}
                  accounts={accounts}
                  accountsPending={accountsPending}
                  timezone={accountZones(accounts, storyAccountId ?? primaryAccountId).primary}
                  initialSequenceId={storySequenceId}
                />
              )
              : view === 'list'
                ? <PostList accounts={accounts} onOpenStories={openStories} />
                : null
        }
      </div>

      {/* ── Cajón lateral del editor (superficie clara) ── */}
      {showDrawer && editingPost && (
        <div className="planner-drawer-backdrop" onClick={closeDrawer}>
          <div
            className="planner-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby="planner-drawer-title"
            onClick={e => e.stopPropagation()}
          >
            <div className="planner-drawer-header">
              <h2 id="planner-drawer-title" className="planner-drawer-title">
                Editar pieza
              </h2>
              <button
                type="button"
                className="planner-drawer-close"
                onClick={closeDrawer}
                aria-label="Cerrar"
              >
                <CloseIcon />
              </button>
            </div>
            <div className="planner-drawer-body">
              <EditPostForm
                post={editingPost}
                onSave={() => { closeDrawer(); setCalendarSignal(k => k + 1); }}
                onCancel={closeDrawer}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default PlannerPage;
