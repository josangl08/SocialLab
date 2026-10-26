import React, { useCallback, useEffect, useState } from 'react';
import { useLocation, useSearchParams } from 'react-router-dom';
import { apiClient } from '../../api/client';
import { workshopsApi } from '../../api/workshops';
import type { InstagramAccount, PerformanceInsight, WorkshopHubItem, WorkshopType } from '../../types';
import { accountZones } from '../../utils/timezone';
import { WorkshopsHub } from './WorkshopsHub';
import { WorkshopLine } from './WorkshopLine';
import { HermesMindDrawer, type DrawerTarget } from './HermesMindDrawer';
import ContentStudio from './ContentStudio';
import './HermesStudioPage.css';

export const HUB_POLL_MS = 15000;

export interface HermesStudioPageProps {
  /** Cuenta fija (tests); por defecto, la primera cuenta del usuario */
  accountId?: number;
  initialWorkshop?: WorkshopType | null;
  initialSessionId?: string | null;
  initialMode?: 'piece' | 'hub' | 'line';
}

export const HermesStudioPage: React.FC<HermesStudioPageProps> = ({
  accountId: accountIdProp,
  initialWorkshop = null,
  initialSessionId = null,
  initialMode = 'hub',
}) => {
  const [, setSearchParams] = useSearchParams();
  const location = useLocation();
  const [accounts, setAccounts] = useState<InstagramAccount[]>([]);
  const [accountId, setAccountId] = useState<number | null>(accountIdProp ?? null);
  const [activeWorkshop, setActiveWorkshop] = useState<WorkshopType | null>(initialWorkshop);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(initialSessionId);
  const [mode, setMode] = useState<'piece' | 'hub' | 'line'>(
    initialMode === 'hub' && (initialWorkshop || initialSessionId) ? 'line' : initialMode
  );
  const [hubItems, setHubItems] = useState<WorkshopHubItem[]>([]);
  const [insights, setInsights] = useState<PerformanceInsight[]>([]);
  const [hubLoading, setHubLoading] = useState(false);
  const [hubError, setHubError] = useState<string | null>(null);
  const [drawerTarget, setDrawerTarget] = useState<DrawerTarget | null>(null);

  useEffect(() => {
    apiClient
      .get<InstagramAccount[]>('/instagram/accounts')
      .then((data) => {
        setAccounts(data ?? []);
        if (data && data.length > 0) setAccountId((curr) => curr ?? data[0].id);
      })
      .catch(() => setAccounts([]));
  }, []);

  // Volver a la Planta si /studio se abre sin query estando ya en una línea
  useEffect(() => {
    if (location.pathname === '/studio' && location.search === '' && mode === 'line') {
      setMode('hub');
      setActiveWorkshop(null);
      setActiveSessionId(null);
    }
  }, [location.pathname, location.search, mode]);

  // La URL refleja la vista (?workshop= / ?session= / ?mode=piece) para poder volver a ella
  const navigate = (next: { mode: 'piece' | 'hub' | 'line'; workshop?: WorkshopType | null; session?: string | null }) => {
    setMode(next.mode);
    setActiveWorkshop(next.workshop ?? null);
    setActiveSessionId(next.session ?? null);
    setDrawerTarget(null);
    setSearchParams((current) => {
      const params = new URLSearchParams();
      if (next.mode === 'piece') {
        params.set('mode', 'piece');
        const date = current.get('date');
        if (date) params.set('date', date);
      }
      if (next.mode === 'line' && next.workshop) params.set('workshop', next.workshop);
      if (next.mode === 'line' && next.session) params.set('session', next.session);
      return params;
    }, { replace: true });
  };

  const loadHub = useCallback(async () => {
    if (accountId == null) return;
    try {
      const [items, active] = await Promise.all([
        workshopsApi.listWorkshops(accountId),
        workshopsApi.getPerformanceInsights(accountId).catch(() => [] as PerformanceInsight[]),
      ]);
      setHubItems(items);
      setInsights(active);
      setHubError(null);
    } catch {
      setHubError('No se pudo cargar el estado de la planta.');
    }
  }, [accountId]);

  useEffect(() => {
    if (mode !== 'hub') return;
    setHubLoading(true);
    void loadHub().finally(() => setHubLoading(false));
  }, [mode, loadHub]);

  // La Planta se refresca cada 15 s solo mientras algún taller trabaja (AD-6)
  const anyWorking = hubItems.some((item) => item.state === 'working');
  useEffect(() => {
    if (mode !== 'hub' || !anyWorking) return;
    const timer = window.setInterval(() => {
      void loadHub();
    }, HUB_POLL_MS);
    return () => window.clearInterval(timer);
  }, [mode, anyWorking, loadHub]);

  const handleToggleAutorun = async (workshopType: WorkshopType, enabled: boolean) => {
    if (accountId == null) return;
    setHubItems((items) => items.map((i) => (i.workshop_type === workshopType ? { ...i, autorun: enabled } : i)));
    try {
      await workshopsApi.setAutorun({ account_id: accountId, workshop_type: workshopType, enabled });
    } catch {
      setHubItems((items) => items.map((i) => (i.workshop_type === workshopType ? { ...i, autorun: !enabled } : i)));
      setHubError('No se pudo cambiar el modo automático.');
    }
  };

  const handleDismissInsight = async (insightId: number) => {
    try {
      await workshopsApi.dismissPerformanceInsight(insightId);
      setInsights((current) => current.filter((i) => i.id !== insightId));
    } catch {
      setHubError('No se pudo descartar la directiva.');
    }
  };

  const timezone = accountId != null ? accountZones(accounts, accountId).primary : undefined;
  const drawerOpen = drawerTarget !== null;

  return (
    <div className="hermes-studio-page">
      <div className="hermes-studio-page__main-layout">
        <main
          className={`hermes-studio-page__content ${drawerOpen ? 'hermes-studio-page__content--drawer-open' : ''}`}
        >
          {accounts.length > 1 && mode !== 'piece' && (
            <div className="d-flex justify-content-end mb-3">
              <select
                className="form-select form-select-sm hermes-studio-page__account"
                aria-label="Cuenta de Instagram"
                value={accountId ?? ''}
                onChange={(e) => {
                  setAccountId(Number(e.target.value));
                  navigate({ mode: 'hub' });
                }}
              >
                {accounts.map((acc) => (
                  <option key={acc.id} value={acc.id}>
                    @{acc.username ?? acc.account_name}
                  </option>
                ))}
              </select>
            </div>
          )}

          {mode === 'piece' ? (
            <div>
              <div className="mb-3">
                <button type="button" className="btn btn-sm btn-outline-secondary" onClick={() => navigate({ mode: 'hub' })}>
                  ← Volver a la Planta
                </button>
              </div>
              <ContentStudio />
            </div>
          ) : accountId == null ? (
            <div className="p-5 text-center text-muted">Conecta una cuenta de Instagram para usar el Studio.</div>
          ) : mode === 'line' && (activeWorkshop || activeSessionId) ? (
            <WorkshopLine
              key={accountId}
              accountId={accountId}
              workshopType={activeWorkshop}
              sessionId={activeSessionId}
              timezone={timezone}
              onSessionChange={(sessionId, workshopType) => navigate({ mode: 'line', workshop: workshopType, session: sessionId })}
              onBackToHub={() => navigate({ mode: 'hub' })}
              onOpenDrawer={setDrawerTarget}
            />
          ) : (
            <>
              {hubError && <div className="alert alert-danger py-2">{hubError}</div>}
              <WorkshopsHub
                items={hubItems}
                isLoading={hubLoading && hubItems.length === 0}
                onSelectWorkshop={(type) => navigate({ mode: 'line', workshop: type })}
                onSelectSession={(id) => {
                  const item = hubItems.find((i) => i.session_id === id);
                  navigate({ mode: 'line', workshop: item?.workshop_type ?? null, session: id });
                }}
                onToggleAutorun={(type, enabled) => void handleToggleAutorun(type, enabled)}
                onOpenPieceMode={() => navigate({ mode: 'piece' })}
                insights={insights}
                onDismissInsight={(id) => void handleDismissInsight(id)}
                activeAccountId={accountId}
              />
            </>
          )}
        </main>

        <HermesMindDrawer isOpen={drawerOpen} onClose={() => setDrawerTarget(null)} target={drawerTarget} />
      </div>
    </div>
  );
};

export default HermesStudioPage;
