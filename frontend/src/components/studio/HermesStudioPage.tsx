import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createSearchParams, useSearchParams } from 'react-router-dom';
import { apiClient } from '../../api/client';
import { workshopsApi } from '../../api/workshops';
import { strategyApi } from '../../api/strategy';
import type { FactoryMindSummary, FactoryType, InstagramAccount, PerformanceInsight, RadarRecommendation, WorkshopHubItem, WorkshopStage, WorkshopType } from '../../types';
import { accountZones } from '../../utils/timezone';
import { WorkshopsHub } from './WorkshopsHub';
import { FactoryDrawer } from './FactoryDrawer';
import { TelegramPanel } from './TelegramPanel';
import type { TelegramSettings } from '../../api/telegram';
import ContentStudio from './ContentStudio';
import './HermesStudioPage.css';

export const HUB_POLL_MS = 15000;

const safeListRadarRecommendations = async (targetId: number): Promise<RadarRecommendation[]> => {
  if (!workshopsApi.listRadarRecommendations) return [];
  try {
    const res = await Promise.resolve(workshopsApi.listRadarRecommendations(targetId, 'pending'));
    if (Array.isArray(res)) return res;
    if (res && typeof res === 'object' && 'data' in res && Array.isArray((res as { data: unknown }).data)) {
      return (res as { data: RadarRecommendation[] }).data;
    }
    return [];
  } catch {
    return [];
  }
};

export interface HermesStudioPageProps {
  /** Cuenta fija (tests); por defecto, la primera cuenta del usuario */
  accountId?: number;
  initialWorkshop?: WorkshopType | null;
  initialSessionId?: string | null;
  initialMode?: 'piece' | 'hub' | 'line';
}

type SearchParamsTuple = ReturnType<typeof useSearchParams>;

const useSafeSearchParams = (): SearchParamsTuple => {
  const [fallback, setFallback] = useState(() => new URLSearchParams());
  const setFallbackParams = useCallback<SearchParamsTuple[1]>((nextInit) => {
    setFallback((prev) => createSearchParams(typeof nextInit === 'function' ? nextInit(prev) : nextInit));
  }, []);
  try {
    // eslint-disable-next-line react-hooks/rules-of-hooks
    return useSearchParams();
  } catch {
    return [fallback, setFallbackParams];
  }
};

export const HermesStudioPage: React.FC<HermesStudioPageProps> = ({
  accountId: accountIdProp,
  initialWorkshop = null,
  initialSessionId = null,
  initialMode = 'hub',
}) => {
  const [searchParams, setSearchParams] = useSafeSearchParams();
  const [accounts, setAccounts] = useState<InstagramAccount[]>([]);
  const [accountsLoaded, setAccountsLoaded] = useState(accountIdProp != null);
  const [accountId, setAccountId] = useState<number | null>(accountIdProp ?? null);
  const [hubItems, setHubItems] = useState<WorkshopHubItem[]>([]);
  const [insights, setInsights] = useState<PerformanceInsight[]>([]);
  const [mindData, setMindData] = useState<Record<string, FactoryMindSummary>>({});
  const [radarPendingCount, setRadarPendingCount] = useState(0);
  const [autoTuningEnabled, setAutoTuningEnabled] = useState(false);
  const [hubError, setHubError] = useState<string | null>(null);
  const [hubUpdatedAt, setHubUpdatedAt] = useState<Date | null>(null);
  const [hubLoading, setHubLoading] = useState(false);
  const lastLoadedAccountIdRef = useRef<number | null>(null);

  const workshopParam = searchParams.get('workshop') as WorkshopType | null;
  const stationParam = searchParams.get('station') as (WorkshopStage | 'mind') | null;
  const sessionParam = searchParams.get('session');
  const modeParam = searchParams.get('mode');
  const influenceParam = searchParams.get('influence');

  const [mode, setMode] = useState<'piece' | 'hub'>(
    modeParam === 'piece' || initialMode === 'piece' ? 'piece' : 'hub'
  );

  useEffect(() => {
    if (modeParam === 'piece') {
      setMode('piece');
    } else {
      setMode('hub');
    }
  }, [modeParam]);

  const loadHub = useCallback(async () => {
    if (accountId == null) return;
    try {
      const [items, active, mind, radarPending] = await Promise.all([
        workshopsApi.listWorkshops(accountId),
        workshopsApi.getPerformanceInsights(accountId).catch(() => [] as PerformanceInsight[]),
        workshopsApi.getMind
          ? workshopsApi.getMind(accountId).catch(() => ({} as Record<string, FactoryMindSummary>))
          : Promise.resolve({} as Record<string, FactoryMindSummary>),
        safeListRadarRecommendations(accountId),
      ]);
      setHubItems(items);
      setInsights(active);
      setMindData(mind ?? {});
      setRadarPendingCount(radarPending.length);
      setHubUpdatedAt(new Date());
      setHubError(null);
    } catch {
      setHubError('No se pudo cargar el estado de la planta.');
    } finally {
      setHubLoading(false);
    }
  }, [accountId]);

  useEffect(() => {
    Promise.resolve(apiClient.get<InstagramAccount[]>('/instagram/accounts'))
      .then(async (data) => {
        const accs = Array.isArray(data) ? data : [];
        setAccounts(accs);
        const targetId = accountIdProp ?? accs[0]?.id;
        if (targetId != null) {
          setAccountId((curr) => curr ?? targetId);
          lastLoadedAccountIdRef.current = targetId;
          try {
            const [items, active, mind, radarPending] = await Promise.all([
              workshopsApi.listWorkshops(targetId),
              workshopsApi.getPerformanceInsights(targetId).catch(() => [] as PerformanceInsight[]),
              workshopsApi.getMind
                ? workshopsApi.getMind(targetId).catch(() => ({} as Record<string, FactoryMindSummary>))
                : Promise.resolve({} as Record<string, FactoryMindSummary>),
              safeListRadarRecommendations(targetId),
            ]);
            setHubItems(items);
            setInsights(active);
            setMindData(mind ?? {});
            setRadarPendingCount(radarPending.length);
            setHubUpdatedAt(new Date());
          } catch {
            setHubError('No se pudo cargar el estado de la planta.');
          }
        }
      })
      .catch(() => setAccounts([]))
      .finally(() => setAccountsLoaded(true));
  }, [accountIdProp]);

  useEffect(() => {
    if (mode !== 'hub') return;
    if (accountId == null) return;
    if (lastLoadedAccountIdRef.current === accountId) return;
    lastLoadedAccountIdRef.current = accountId;
    void loadHub();
  }, [mode, loadHub, accountId]);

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

  const handleToggleAutoTuning = async (enabled: boolean) => {
    if (accountId == null) return;
    setAutoTuningEnabled(enabled);
    try {
      await strategyApi.patchConfig(accountId, { auto_tuning_enabled: enabled });
    } catch {
      setAutoTuningEnabled(!enabled);
      setHubError('No se pudo cambiar el estado de auto-tuning.');
    }
  };

  const handleDismissInsight = async (insightId: number) => {
    try {
      await workshopsApi.withdrawRadarRecommendation(insightId);
      setInsights((current) => current.filter((i) => i.id !== insightId));
    } catch {
      setHubError('No se pudo retirar la directiva.');
    }
  };

  const activeWorkshop = workshopParam ?? initialWorkshop;
  const activeSessionId = sessionParam ?? initialSessionId;

  const openStation = useCallback(
    (workshopType: FactoryType | WorkshopType, station: WorkshopStage | 'mind', customSessionId?: string | null) => {
      const item = hubItems.find((i) => (i.workshop_type as string) === workshopType);
      const sess = customSessionId !== undefined ? customSessionId : item?.session_id ?? null;
      setSearchParams(
        (current) => {
          const next = new URLSearchParams(current);
          next.set('workshop', workshopType);
          next.set('station', station);
          if (sess) next.set('session', sess);
          else next.delete('session');
          return next;
        },
        { replace: true }
      );
    },
    [hubItems, setSearchParams]
  );

  const openFactory = useCallback(
    (workshopType: FactoryType | WorkshopType) => {
      const item = hubItems.find((i) => (i.workshop_type as string) === workshopType);
      const station: WorkshopStage = item?.session_id
        ? (item.stage ?? (item.state === 'needs_review' ? 'review' : item.state === 'ready' ? 'destination' : 'input'))
        : 'input';
      openStation(workshopType, station, item?.session_id ?? null);
    },
    [hubItems, openStation]
  );

  const handleOpenMind = useCallback(
    (factory: FactoryType, decisionId?: number, influenceFilter?: string) => {
      setSearchParams(
        (current) => {
          const next = new URLSearchParams(current);
          next.set('workshop', factory as WorkshopType);
          next.set('station', 'mind');
          if (decisionId) next.set('decision', String(decisionId));
          else next.delete('decision');
          if (influenceFilter) next.set('influence', influenceFilter);
          else next.delete('influence');
          return next;
        },
        { replace: true }
      );
    },
    [setSearchParams]
  );

  const closeFactory = useCallback(() => {
    setSearchParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.delete('workshop');
        next.delete('station');
        next.delete('session');
        next.delete('decision');
        next.delete('influence');
        return next;
      },
      { replace: true }
    );
  }, [setSearchParams]);

  const handleStationChange = useCallback(
    (newStation: WorkshopStage | 'mind') => {
      setSearchParams(
        (current) => {
          const next = new URLSearchParams(current);
          next.set('station', newStation);
          return next;
        },
        { replace: true }
      );
    },
    [setSearchParams]
  );

  const handleSessionChange = useCallback(
    (newSessionId: string | null, newWorkshopType: WorkshopType) => {
      setSearchParams(
        (current) => {
          const next = new URLSearchParams(current);
          next.set('workshop', newWorkshopType);
          if (newSessionId) {
            next.set('session', newSessionId);
          } else {
            next.delete('session');
          }
          return next;
        },
        { replace: true }
      );
    },
    [setSearchParams]
  );

  const timezone = accountId != null && Array.isArray(accounts) ? accountZones(accounts, accountId).primary : undefined;
  const selectedAccount = Array.isArray(accounts) ? accounts.find((a) => a.id === accountId) : undefined;
  const isTelegramLinked = Boolean(selectedAccount?.telegram_chat_id);

  const factoryItem: WorkshopHubItem | null = activeWorkshop
    ? hubItems.find((i) => i.workshop_type === activeWorkshop) ?? {
        workshop_type: activeWorkshop,
        state: 'idle',
        session_id: activeSessionId,
        queue_count: 0,
        stored_count: 0,
        autorun: false,
      }
    : null;

  const accountSelector =
    Array.isArray(accounts) && accounts.length > 1 ? (
      <select
        className="form-select form-select-sm hermes-studio-page__account"
        aria-label="Cuenta de Instagram"
        value={accountId ?? ''}
        onChange={(e) => {
          setAccountId(Number(e.target.value));
          closeFactory();
        }}
      >
        {accounts.map((acc) => (
          <option key={acc.id} value={acc.id}>
            @{acc.username ?? acc.account_name}
          </option>
        ))}
      </select>
    ) : null;

  const [isConnectOpen, setIsConnectOpen] = useState(false);
  const [telegramSettings, setTelegramSettings] = useState<TelegramSettings | null>(null);

  useEffect(() => {
    const accId = accountId ?? (Array.isArray(accounts) ? accounts[0]?.id : undefined) ?? 1;
    try {
      const p = typeof fetch === 'function' ? fetch(`/api/telegram/settings/${accId}`) : null;
      if (p && typeof p.then === 'function') {
        p.then((res) => (res && typeof res.json === 'function' ? res.json() : null))
          .then((data) => {
            if (data) setTelegramSettings(data);
          })
          .catch(() => {});
      }
    } catch {
      // safe fallback in test environments
    }
  }, [accountId, accounts]);

  return (
    <div className="hermes-studio-page">
      <header className="hermes-studio-page__header d-flex justify-content-between align-items-center p-3 border-bottom bg-white">
        <div className="d-flex align-items-center gap-3">
          <h1 className="h5 mb-0 fw-bold">Hermes Studio</h1>
        </div>
        <div className="d-flex align-items-center gap-2">
          <button
            type="button"
            className="btn btn-outline-primary btn-sm d-flex align-items-center gap-2 connect-dock-btn"
            aria-label="Hermes Móvil Connect"
            onClick={() => setIsConnectOpen(true)}
          >
            <span className="pulse-dot" style={{ width: 8, height: 8, backgroundColor: '#10b981', borderRadius: '50%' }}></span>
            <span>Hermes Móvil</span>
          </button>
        </div>
      </header>
      <div className="hermes-studio-page__main-layout">
        <main className="hermes-studio-page__content">
          {mode === 'piece' ? (
            <div>
              <div className="mb-3">
                <button
                  type="button"
                  className="btn btn-sm btn-outline-secondary"
                  onClick={() => {
                    setSearchParams(
                      (current) => {
                        const next = new URLSearchParams(current);
                        next.delete('mode');
                        return next;
                      },
                      { replace: true }
                    );
                    setMode('hub');
                  }}
                >
                  ← Volver a la Planta
                </button>
              </div>
              <ContentStudio />
            </div>
          ) : accountId == null && accounts.length === 0 ? (
            accountsLoaded && (
              <div className="p-5 text-center text-muted">Conecta una cuenta de Instagram para usar el Studio.</div>
            )
          ) : (
            <>
              {hubError && <div className="alert alert-danger py-2">{hubError}</div>}
              <WorkshopsHub
                items={hubItems}
                mindData={mindData}
                onOpenMind={handleOpenMind}
                isLoading={hubLoading && hubItems.length === 0}
                updatedAt={hubUpdatedAt}
                accountSelector={accountSelector}
                selectedWorkshop={factoryItem?.workshop_type ?? null}
                onOpenFactory={openFactory}
                onOpenStation={openStation}
                onToggleAutorun={(type, enabled) => void handleToggleAutorun(type, enabled)}
                onOpenPieceMode={() => {
                  setSearchParams(
                    (current) => {
                      const next = new URLSearchParams(current);
                      next.set('mode', 'piece');
                      return next;
                    },
                    { replace: true }
                  );
                  setMode('piece');
                }}
                insights={insights}
                onDismissInsight={(id) => void handleDismissInsight(id)}
                activeAccountId={accountId}
                autoTuningEnabled={autoTuningEnabled}
                onToggleAutoTuning={(enabled) => void handleToggleAutoTuning(enabled)}
                isTelegramLinked={isTelegramLinked}
                radarPendingCount={radarPendingCount}
                telegramSettings={telegramSettings}
              />
            </>
          )}
        </main>

        <FactoryDrawer
          item={factoryItem}
          station={stationParam ?? undefined}
          onClose={closeFactory}
          onStationChange={handleStationChange}
          accountId={accountId ?? undefined}
          timezone={timezone}
          onSessionChange={handleSessionChange}
          onReloadHub={() => void loadHub()}
          isTelegramLinked={isTelegramLinked}
          mindData={mindData}
          radarPendingCount={radarPendingCount}
          influence={influenceParam ?? undefined}
        />

        {isConnectOpen && (
          <div className="modal fade show d-block" tabIndex={-1} style={{ backgroundColor: 'rgba(0,0,0,0.5)' }}>
            <div className="modal-dialog modal-lg modal-dialog-scrollable">
              <div className="modal-content">
                <div className="modal-body p-4">
                  <TelegramPanel
                    accountId={accountId ?? accounts[0]?.id ?? 1}
                    isLinked={isTelegramLinked}
                    onClose={() => setIsConnectOpen(false)}
                  />
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default HermesStudioPage;
