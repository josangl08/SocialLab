import React, { useState, useMemo, useRef, useEffect } from 'react';
import type { FactoryMindSummary, FactoryType, PerformanceInsight, WorkshopHubItem, WorkshopStage, WorkshopType } from '../../types';
import { WORKSHOP_LABELS } from './studioLabels';
import { FACTORY_CONFIG, FACTORY_ORDER, LEARNING_FACTORY_CONFIG, TELEGRAM_FACTORY_CONFIG } from './factoryConfig';
import { FactoryCube } from './FactoryCube';
import { FactoryMindBubble } from './FactoryMindBubble';
import './WorkshopsHub.css';

export interface WorkshopsHubProps {
  items?: WorkshopHubItem[];
  mindData?: Record<string, FactoryMindSummary>;
  onOpenMind?: (factory: FactoryType, decisionId?: number, influenceFilter?: string) => void;
  isLoading?: boolean;
  /** Última carga correcta de la Planta ("Actualizado a las HH:MM") */
  updatedAt?: Date | null;
  /** Selector de cuenta, junto al título como en la referencia */
  accountSelector?: React.ReactNode;
  /** Fábrica abierta en el Drawer, se resalta su fila */
  selectedWorkshop?: FactoryType | null;
  onOpenFactory?: (workshopType: FactoryType) => void;
  onOpenStation?: (workshopType: FactoryType, station: WorkshopStage) => void;
  onOpenLine?: (workshopType: WorkshopType, sessionId: string | null) => void;
  onToggleAutorun?: (workshopType: WorkshopType, enabled: boolean) => void;
  onOpenPieceMode?: () => void;
  insights?: PerformanceInsight[];
  onDismissInsight?: (insightId: number) => void;
  activeAccountId?: number | null;
  autoTuningEnabled?: boolean;
  onToggleAutoTuning?: (enabled: boolean) => void;
  isTelegramLinked?: boolean;
  radarPendingCount?: number;
}

interface StatusLine {
  text: string;
  tone: 'blue' | 'green' | 'amber' | 'red' | 'grey';
}

const statusLine = (item: WorkshopHubItem): StatusLine => {
  const schedule = FACTORY_CONFIG[item.workshop_type].schedule;
  switch (item.state) {
    case 'working':
      return { text: `Trabajando${item.substep_progress ? ` · ${item.substep_progress}` : ''}`, tone: 'green' };
    case 'needs_review':
      return { text: 'Esperando tu revisión', tone: 'amber' };
    case 'failed':
      return { text: 'Fallo · ábrela para reintentar', tone: 'red' };
    case 'ready':
      return { text: 'Lista · elige el destino', tone: 'amber' };
    default:
      if (!schedule) return { text: 'Manual', tone: 'blue' };
      return item.autorun ? { text: 'Auto', tone: 'blue' } : { text: 'Manual', tone: 'grey' };
  }
};

const formatAutoTime = (schedule: string | null): string => {
  if (!schedule) return '';
  if (schedule.includes('lunes a las 06:00')) return 'lunes 06:00';
  if (schedule.includes('lunes a las 07:00')) return 'lunes 07:00';
  if (schedule.includes('07:00')) return '07:00';
  if (schedule.includes('06:00')) return '06:00';
  if (schedule.includes('05:00')) return '05:00';
  return schedule;
};

const updatedTime = (date: Date): string => date.toLocaleTimeString('es-ES', { hour: '2-digit', minute: '2-digit' });
const updatedDay = (date: Date): string => date.toLocaleDateString('es-ES', { day: '2-digit', month: '2-digit' });

const Arrow: React.FC<{ label: string }> = ({ label }) => (
  <div className="fab-arrow" aria-hidden="true" title={label}>
    <span className="fab-arrow__label">{label}</span>
    <span className="fab-arrow__line" />
  </div>
);

const ORIGIN_CONFIG = [
  { key: 'radar_intelligence', origin: 'radar', label: 'Radar', icon: 'bi-broadcast' },
  { key: 'learning', origin: 'learning', label: 'Aprendizaje', icon: 'bi-graph-up-arrow' },
  { key: 'telegram', origin: 'telegram', label: 'Telegram', icon: 'bi-telegram' },
];

const ALL_ROW_KEYS = [...FACTORY_ORDER, 'learning', 'telegram'];

export const WorkshopsHub: React.FC<WorkshopsHubProps> = ({
  items = [],
  mindData,
  onOpenMind,
  isLoading = false,
  updatedAt = null,
  accountSelector = null,
  selectedWorkshop = null,
  onOpenFactory,
  onOpenStation,
  onOpenLine,
  onToggleAutorun,
  onOpenPieceMode,
  insights = [],
  onDismissInsight,
  activeAccountId,
  autoTuningEnabled,
  onToggleAutoTuning,
  isTelegramLinked = false,
  radarPendingCount: radarPendingCountProp,
}) => {
  const [showAutoTuningWarning, setShowAutoTuningWarning] = useState(false);
  const [showConnections, setShowConnections] = useState(false);
  const [selectedOrigin, setSelectedOrigin] = useState<string | null>(null);
  const [highlightedOrigins, setHighlightedOrigins] = useState<Set<string>>(new Set());

  const containerRef = useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = useState<number | null>(null);

  useEffect(() => {
    if (!containerRef.current || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const width = entry.contentRect?.width ?? (entry.target as HTMLElement).clientWidth;
        if (width > 0) {
          setContainerWidth(width);
        }
      }
    });
    ro.observe(containerRef.current);
    return () => ro.disconnect();
  }, []);

  interface Connection {
    source: string;
    target: string;
    influence: string;
    count: number;
  }

  const connections = useMemo<Connection[]>(() => {
    if (!mindData) return [];
    const list: Connection[] = [];
    Object.entries(mindData).forEach(([targetFactory, summary]) => {
      if (summary?.influences?.directives?.length) {
        const d = summary.influences.directives[0];
        const dirId = typeof d === 'object' && d !== null ? (d as { id: number | string }).id : d;
        list.push({
          source: 'radar_intelligence',
          target: targetFactory,
          influence: `directive:${dirId}`,
          count: summary.influence_counts?.['directives'] ?? summary.influence_counts?.['directive'] ?? summary.influences.directives.length,
        });
      }
      if (summary?.influences?.lessons?.length && targetFactory !== 'learning') {
        const l = summary.influences.lessons[0];
        const lessonId = typeof l === 'object' && l !== null ? (l as { id: number | string }).id : l;
        list.push({
          source: 'learning',
          target: targetFactory,
          influence: `lesson:${lessonId}`,
          count: summary.influence_counts?.['lessons'] ?? summary.influence_counts?.['lesson'] ?? summary.influences.lessons.length,
        });
      }
      if (summary?.edited_posts_of?.length) {
        summary.edited_posts_of.forEach((f: string) => {
          list.push({
            source: 'telegram',
            target: f,
            influence: 'rule:telegram',
            count: summary.edited_counts?.[f] ?? 1,
          });
        });
      }
    });
    return list;
  }, [mindData]);

  const hasInfluences = connections.length > 0;
  const isNarrow =
    (containerWidth !== null ? containerWidth < 1000 : false) ||
    (typeof window !== 'undefined' && window.innerWidth < 768);

  const highlightIncomingOrigins = (factoryKey: string) => {
    const sources = connections.filter((c) => c.target === factoryKey).map((c) => c.source);
    setHighlightedOrigins(new Set(sources));
  };

  const clearIncomingOrigins = () => {
    setHighlightedOrigins(new Set());
  };

  const isRowConnected = (factoryKey: string) => {
    if (selectedOrigin === null) return true;
    if (factoryKey === selectedOrigin) return true;
    return connections.some((c) => c.source === selectedOrigin && c.target === factoryKey);
  };

  const renderRail = (targetFactory: string, incomingList: Connection[]) => {
    if (isNarrow) return null;
    if (!showConnections) {
      return <div className="fab-rail connections-rail" aria-hidden="true" />;
    }

    const currentRowIndex = ALL_ROW_KEYS.indexOf(targetFactory);

    return (
      <div className="fab-rail connections-rail" aria-hidden="true">
        {ORIGIN_CONFIG.map((orig) => {
          const isOriginRow = orig.key === targetFactory;
          const isTargetRow = incomingList.some((c) => c.source === orig.key);
          const hasPoint = isOriginRow || isTargetRow;
          const isActiveOrigin = selectedOrigin === orig.key || highlightedOrigins.has(orig.key);

          const originIndex = ALL_ROW_KEYS.indexOf(orig.key);
          const targetIndices = connections
            .filter((c) => c.source === orig.key)
            .map((c) => ALL_ROW_KEYS.indexOf(c.target))
            .filter((idx) => idx !== -1);

          const hasConnections = targetIndices.length > 0;
          const minRowIndex = hasConnections ? Math.min(originIndex, ...targetIndices) : -1;
          const maxRowIndex = hasConnections ? Math.max(originIndex, ...targetIndices) : -1;

          const inRange = hasConnections && currentRowIndex >= minRowIndex && currentRowIndex <= maxRowIndex;
          const hasTrack = inRange;
          const isFirstTrackRow = hasTrack && currentRowIndex === minRowIndex;
          const isLastTrackRow = hasTrack && currentRowIndex === maxRowIndex;

          const isDimmed =
            hasTrack &&
            ((selectedOrigin !== null && orig.key !== selectedOrigin) ||
              (selectedOrigin === null && highlightedOrigins.size > 0 && !highlightedOrigins.has(orig.key)));

          return (
            <div key={orig.key} className={`fab-rail__subrail fab-rail__subrail--${orig.origin}`}>
              <div
                className={`fab-rail__track ${
                  hasTrack ? 'fab-rail__track--active rail-segment--active' : ''
                } ${isDimmed ? 'fab-rail__track--dim' : ''} ${
                  isFirstTrackRow ? 'fab-rail__track--first' : ''
                } ${isLastTrackRow ? 'fab-rail__track--last' : ''}`}
              />
              {hasPoint && (
                <div
                  className={`fab-rail__point rail-point ${isOriginRow ? 'fab-rail__point--origin' : 'fab-rail__point--target'} ${isActiveOrigin ? 'fab-rail__point--active' : ''}`}
                />
              )}
            </div>
          );
        })}
      </div>
    );
  };

  const ordered = FACTORY_ORDER.map(
    (type) =>
      items.find((i) => i.workshop_type === type) ?? {
        workshop_type: type,
        state: 'idle',
        summary: null,
        session_id: null,
        queue_count: 0,
        stored_count: 0,
        autorun: false,
      }
  );
  const count = (state: string) => items.filter((i) => i.state === state).length;
  const working = count('working');
  const toReview = count('needs_review');
  const toDispatch = count('ready');
  const failed = count('failed');
  const waiting = items.length - working - toReview - toDispatch - failed;
  const stored = items.reduce((sum, i) => sum + i.stored_count, 0);
  const queued = items.find((i) => i.workshop_type === 'repurposing_evergreen')?.queue_count ?? 0;
  const firstReview = items.find((i) => i.state === 'needs_review' || i.state === 'ready');

  const isPaused = (item: WorkshopHubItem) => {
    const cfg = FACTORY_CONFIG[item.workshop_type];
    return Boolean(cfg?.schedule && !item.autorun);
  };
  const pausedCount = items.filter(isPaused).length;

  const pendingItems = ordered.filter((i) => i.state === 'needs_review' || i.state === 'ready');
  const pendingCount = pendingItems.length;

  const isDecision = (item: WorkshopHubItem) => item.state === 'needs_review' && item.stage === 'fabrication';
  const decisionCount = pendingItems.filter(isDecision).length;
  const pieceCount = pendingItems.filter((i) => !isDecision(i)).length;

  let bannerTitle = '';
  if (decisionCount > 0 && pieceCount > 0) {
    bannerTitle = `Tienes ${decisionCount} ${decisionCount === 1 ? 'decisión pendiente' : 'decisiones pendientes'} y ${pieceCount} ${pieceCount === 1 ? 'pieza para revisar' : 'piezas para revisar'}`;
  } else if (decisionCount > 0) {
    bannerTitle = `Tienes ${decisionCount} ${decisionCount === 1 ? 'decisión pendiente' : 'decisiones pendientes'}`;
  } else {
    bannerTitle = `Tienes ${pieceCount} ${pieceCount === 1 ? 'pieza' : 'piezas'} para revisar`;
  }

  const bannerAriaLabel =
    decisionCount > 0 && pieceCount > 0
      ? 'Decisiones y piezas para revisar'
      : decisionCount > 0
      ? decisionCount === 1 ? 'Decisión pendiente' : 'Decisiones pendientes'
      : 'Piezas para revisar';

  const forAccount = activeAccountId ? insights.filter((i) => i.account_id === activeAccountId) : insights;
  const directives = forAccount.filter(
    (i) => i.insight_type === 'algorithm_directive' && (i.status == null || i.status === 'approved')
  );

  return (
    <div ref={containerRef} className="workshops-hub" aria-label="Planta de Talleres">
      <header className="fab-header">
        <div className="d-flex flex-wrap align-items-center gap-3">
          <div className="fab-header__logo" aria-hidden="true">
            <i className="bi bi-boxes" />
          </div>
          <div>
            <h2 className="fab-header__title">Fábricas de Hermes</h2>
            <p className="fab-header__subtitle">
              {updatedAt ? <>Actualizado a las <strong>{updatedTime(updatedAt)}</strong> · {updatedDay(updatedAt)}</> : 'Planta de fabricación'}
            </p>
          </div>
          {accountSelector}
        </div>
        <div className="fab-header__badges">
          <span className="fab-badge"><span className="fab-dot fab-dot--green" /><strong>{working}</strong> en marcha</span>
          <span className="fab-badge"><span className="fab-dot fab-dot--blue" /><strong>{waiting}</strong> en espera</span>
          <span className="fab-badge"><span className="fab-dot fab-dot--amber" /><strong>{toReview}</strong> por revisar</span>
          {toDispatch > 0 && (
            <span className="fab-badge"><span className="fab-dot fab-dot--grey" /><strong>{toDispatch}</strong> por despachar</span>
          )}
          {pausedCount > 0 && (
            <span className="fab-badge">
              <span className="fab-dot fab-dot--grey" />
              <strong>{pausedCount}</strong> {pausedCount === 1 ? 'pausada' : 'pausadas'}
            </span>
          )}
          {failed > 0 && (
            <span className="fab-badge"><span className="fab-dot fab-dot--red" /><strong>{failed}</strong> con fallo</span>
          )}
          <span className="fab-badge"><strong>{stored}</strong> en almacén</span>
        </div>
        {mindData && (
          <div className="fab-header__connections d-flex align-items-center gap-2">
            <div className="form-check form-switch fab-header__connections-toggle d-flex align-items-center gap-2 mb-0">
              <input
                className="form-check-input"
                type="checkbox"
                role="switch"
                id="connections-switch"
                aria-label="Ver conexiones"
                checked={showConnections && hasInfluences}
                disabled={!hasInfluences}
                onChange={(e) => setShowConnections(e.target.checked)}
              />
              <label className="form-check-label small mb-0" htmlFor="connections-switch">
                Ver conexiones
              </label>
            </div>
            {!hasInfluences && (
              <span className="text-muted small">Aún no hay influencias</span>
            )}
          </div>
        )}
        {onOpenPieceMode && (
          <button type="button" className="fab-header__piece" onClick={onOpenPieceMode}>
            + Pieza suelta
          </button>
        )}
      </header>

      {showConnections && hasInfluences && (
        <div className="fab-origins-bar d-flex flex-wrap align-items-center gap-2" role="toolbar" aria-label="Orígenes de influencias">
          <span className="fab-origins-bar__label small text-muted">Orígenes:</span>
          {ORIGIN_CONFIG.filter((orig) => connections.some((c) => c.source === orig.key)).map((orig) => {
            const isPressed = selectedOrigin === orig.key;
            const isHighlighted = highlightedOrigins.has(orig.key);
            return (
              <button
                key={orig.key}
                type="button"
                className={`fab-origin-btn fab-origin-btn--${orig.origin} ${isHighlighted ? 'fab-origin-btn--highlighted' : ''} ${isPressed ? 'fab-origin-btn--active' : ''}`}
                aria-pressed={isPressed}
                onClick={() => setSelectedOrigin((prev) => (prev === orig.key ? null : orig.key))}
              >
                {isPressed ? (
                  <span className="me-1" aria-hidden="true">✕</span>
                ) : (
                  <i className={`bi ${orig.icon} me-1`} aria-hidden="true" />
                )}
                {orig.label}
              </button>
            );
          })}
        </div>
      )}

      {pendingCount > 0 && (
        <section className="fab-review-banner" role="region" aria-label={bannerAriaLabel}>
          <div className="fab-review-banner__content">
            <i className="bi bi-eye fab-review-banner__icon" aria-hidden="true" />
            <span className="fab-review-banner__title">{bannerTitle}</span>
            <span className="fab-review-banner__workshops">
              {pendingItems.map((item) => WORKSHOP_LABELS[item.workshop_type] ?? item.workshop_type).join(' · ')}
            </span>
          </div>
          <button
            type="button"
            className="fab-review-banner__btn"
            onClick={() => {
              const first = pendingItems[0];
              if (!first) return;
              const targetStage: WorkshopStage = isDecision(first)
                ? 'fabrication'
                : first.state === 'ready' || first.stage === 'destination'
                ? 'destination'
                : 'review';
              onOpenStation?.(first.workshop_type, targetStage);
            }}
          >
            Ver lista
          </button>
        </section>
      )}

      <div className="fab-legend">
        <span className="fab-legend__label">Cómo leer el mapa:</span> color = una fábrica · humo = trabajando · atenuado = pausada · chip blanco = quién revisa · flecha = siguiente paso, dentro de su fila
      </div>

      <div className="fab-columns-header" aria-hidden="true">
        <div className="fab-col-head fab-col-head--input">1 MATERIA PRIMA</div>
        <div className="fab-col-spacer" />
        <div className="fab-col-head fab-col-head--factory">2 FÁBRICA</div>
        <div className="fab-col-spacer" />
        <div className="fab-col-head fab-col-head--review">3 REVISIÓN</div>
        <div className="fab-col-spacer" />
        <div className="fab-col-head fab-col-head--destination">4 DESTINO</div>
      </div>

      {isLoading ? (
        <div className="fab-empty">Cargando estado de la planta...</div>
      ) : (
        <div className="fab-rows" style={{ position: 'relative' }}>
          {ordered.map((item) => {
            const config = FACTORY_CONFIG[item.workshop_type];
            const label = WORKSHOP_LABELS[item.workshop_type] ?? item.workshop_type;
            const status = statusLine(item);
            const statusText = status.text;
            const open = () => onOpenFactory?.(item.workshop_type);
            const paused = isPaused(item);
            const mind = mindData?.[item.workshop_type];
            const latest = mind?.latest;
            const infCount = mind?.influence_counts
              ? Object.values(mind.influence_counts).reduce((sum, n) => sum + (Number(n) || 0), 0)
              : (mind?.influences?.directives?.length || 0) +
                (mind?.influences?.lessons?.length || 0) +
                (mind?.influences?.rules?.length || 0);

            const isRadar = item.workshop_type === 'radar_intelligence';
            const radarPendingCount = isRadar
              ? (radarPendingCountProp ??
                (forAccount.filter((i) => i.insight_type === 'algorithm_directive' && i.status === 'pending').length || item.queue_count || 0))
              : 0;

            const isDimmed = !isRowConnected(item.workshop_type);
            const incomingConns = connections.filter((c) => c.target === item.workshop_type);
            const totalInfluences = incomingConns.reduce((sum, c) => sum + c.count, 0);

            const reviewSub = isRadar
              ? `${radarPendingCount} ${radarPendingCount === 1 ? 'recomendación' : 'recomendaciones'}`
              : config.review.subtitle;

            return (
              <div key={item.workshop_type} className="fab-row-wrapper">
                <section
                  className={`fab-row row ${selectedWorkshop === item.workshop_type ? 'fab-row--selected' : ''} ${paused ? 'fab-row--paused' : ''} ${showConnections && incomingConns.length > 0 ? 'fab-row--linked' : ''}`}
                  aria-label={`Fábrica ${label}`}
                  role="button"
                  tabIndex={0}
                  onClick={open}
                  onMouseEnter={() => highlightIncomingOrigins(item.workshop_type)}
                  onMouseLeave={clearIncomingOrigins}
                  onFocus={() => highlightIncomingOrigins(item.workshop_type)}
                  onBlur={clearIncomingOrigins}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' || event.key === ' ') {
                      event.preventDefault();
                      open();
                    }
                  }}
                >
                  <div className="fab-row__header hd d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2">
                    <div className="d-flex flex-wrap align-items-center gap-2">
                      <p className="fab-row__eyebrow eyebrow mb-0">{label}</p>
                      {showConnections && (
                        isNarrow ? (
                          selectedOrigin ? (
                            incomingConns
                              .filter((c) => c.source === selectedOrigin)
                              .map((conn) => {
                                const origCfg = ORIGIN_CONFIG.find((o) => o.key === conn.source);
                                const origLabel = origCfg?.label ?? conn.source;
                                const countText = `${conn.count} ${conn.count === 1 ? 'decisión' : 'decisiones'}`;
                                const originName = conn.source === 'radar_intelligence' ? 'radar' : conn.source;
                                return (
                                  <button
                                    key={`${conn.source}-${conn.target}-${conn.influence}`}
                                    type="button"
                                    className={`fab-influence-chip chip fab-influence-chip--${originName}`}
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      onOpenMind?.(conn.target as FactoryType, undefined, conn.influence);
                                    }}
                                  >
                                    {`← ${origLabel} · `}
                                    <span>{countText}</span>
                                  </button>
                                );
                              })
                          ) : (
                            totalInfluences > 0 && (
                              <span className="fab-influence-summary small text-muted">
                                {totalInfluences} {totalInfluences === 1 ? 'influencia' : 'influencias'}
                              </span>
                            )
                          )
                        ) : (
                          incomingConns.map((conn) => {
                            const origCfg = ORIGIN_CONFIG.find((o) => o.key === conn.source);
                            const origLabel = origCfg?.label ?? conn.source;
                            const countText = `${conn.count} ${conn.count === 1 ? 'decisión' : 'decisiones'}`;
                            const originName = conn.source === 'radar_intelligence' ? 'radar' : conn.source;
                            return (
                              <button
                                key={`${conn.source}-${conn.target}-${conn.influence}`}
                                type="button"
                                className={`fab-influence-chip chip fab-influence-chip--${originName}`}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onOpenMind?.(conn.target as FactoryType, undefined, conn.influence);
                                }}
                              >
                                {`← ${origLabel} · `}
                                <span>{countText}</span>
                              </button>
                            );
                          })
                        )
                      )}
                      <FactoryMindBubble
                        workshopType={item.workshop_type as FactoryType}
                        factoryTitle={label}
                        verb={latest?.verb}
                        confidence={latest?.confidence ?? 1}
                        influenceCount={infCount}
                        decisionId={latest ? Number(latest.decision_id) : undefined}
                        onClick={onOpenMind}
                      />
                    </div>

                    <div className="d-flex align-items-center gap-2 ms-auto">
                      <span className="fab-row__state state">
                        <span className={`fab-dot dot fab-dot--${status.tone} ${item.state === 'working' ? 'fab-dot--pulse' : ''}`} />
                        <span>{statusText}</span>
                      </span>
                      {config.schedule && onToggleAutorun && (
                        <span className="fab-row__auto auto d-inline-flex align-items-center gap-2" title={config.schedule}>
                          <span className="text-muted muted" title={config.schedule}>
                            {formatAutoTime(config.schedule)}
                          </span>
                          <span
                            className="form-check form-switch fab-switch sw"
                            title={config.schedule}
                            onClick={(e) => e.stopPropagation()}
                            onKeyDown={(e) => e.stopPropagation()}
                          >
                            <input
                              className="form-check-input"
                              type="checkbox"
                              role="switch"
                              aria-label={`Automático ${label}`}
                              checked={item.autorun}
                              onChange={(e) => onToggleAutorun(item.workshop_type, e.target.checked)}
                            />
                          </span>
                        </span>
                      )}
                      {showConnections && (mind?.rule_count ?? 0) > 0 && (
                        <span className="badge bg-secondary fab-rule-chip rules ms-auto flex-shrink-0">
                          {mind?.rule_count} {mind?.rule_count === 1 ? 'regla' : 'reglas'}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="fab-row__pipeline chain flex-grow-1">
                    <button
                      type="button"
                      className={`fab-station fab-station--input st in ${isDimmed ? 'fab-card--dimmed' : ''}`}
                      data-dimmed={isDimmed ? 'true' : undefined}
                      aria-label={`Estación Materia prima de ${label}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenStation?.(item.workshop_type, 'input');
                      }}
                    >
                      <div className="d" title={config.input}>{config.input}</div>
                    </button>
                    <Arrow label={config.inputTag} />
                    <div
                      className={`fab-station fab-station--factory st fa ${isDimmed ? 'fab-card--dimmed' : ''}`}
                      data-dimmed={isDimmed ? 'true' : undefined}
                      role="button"
                      tabIndex={0}
                      aria-label={`Estación Fábrica de ${label}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        if (onOpenStation) {
                          onOpenStation(item.workshop_type, 'fabrication');
                        } else {
                          onOpenFactory?.(item.workshop_type);
                        }
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.stopPropagation();
                          e.preventDefault();
                          if (onOpenStation) {
                            onOpenStation(item.workshop_type, 'fabrication');
                          } else {
                            onOpenFactory?.(item.workshop_type);
                          }
                        }
                      }}
                    >
                      <FactoryCube tone={item.workshop_type} icon={config.icon} working={item.state === 'working'} />
                      <div className="fab-station__body min-w-0">
                        <h3 className="fab-station__title t">{label}</h3>
                        <p className="fab-station__desc d" title={config.description}>{config.description}</p>
                        <div
                          className="fab-station__stored muted"
                          style={{ fontSize: '11px', whiteSpace: 'nowrap' }}
                          aria-label={item.stored_count > 0 ? `${item.stored_count} en almacén` : undefined}
                        >
                          {item.stored_count > 0 ? `${item.stored_count} en almacén` : '\u00A0'}
                        </div>
                      </div>
                    </div>
                    <Arrow label={config.outputTag} />
                    <button
                      type="button"
                      className={`fab-station fab-station--review st rv ${isDimmed ? 'fab-card--dimmed' : ''}`}
                      data-dimmed={isDimmed ? 'true' : undefined}
                      aria-label={`Estación Revisión de ${label}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenStation?.(item.workshop_type, 'review');
                      }}
                    >
                      <div className="ic" style={{ background: '#e0e7ff', color: '#4338ca' }} aria-hidden="true">
                        <i className={`bi ${config.review.icon} fab-station__review-icon`} />
                      </div>
                      <div className="min-w-0 flex-grow-1">
                        <p className="fab-station__review-title t">
                          {config.review.title}
                        </p>
                        <p className="fab-station__review-sub d" title={reviewSub}>
                          {reviewSub}
                        </p>
                      </div>
                    </button>
                    <Arrow label={config.reviewTag} />
                    <button
                      type="button"
                      className={`fab-station fab-station--destination st dest ${isDimmed ? 'fab-card--dimmed' : ''}`}
                      data-dimmed={isDimmed ? 'true' : undefined}
                      aria-label={`Estación Destino de ${label}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenStation?.(item.workshop_type, 'destination');
                      }}
                    >
                      <span
                        className="fab-station__dest-icon ic"
                        aria-hidden="true"
                        style={
                          config.destination.iconColor?.includes('gradient')
                            ? { background: config.destination.iconColor, color: '#ffffff' }
                            : { color: config.destination.iconColor, background: 'rgba(255, 255, 255, 0.12)' }
                        }
                      >
                        <i className={`bi ${config.destination.icon}`} />
                      </span>
                      <div className="min-w-0 flex-grow-1">
                        <div className="d-flex align-items-center gap-1">
                          <p className="fab-station__dest-title t mb-0">{config.destination.title}</p>
                          {showConnections && incomingConns.length > 0 && (
                            <span className="badge fab-station__origin-badge">
                              ← {ORIGIN_CONFIG.find((o) => o.key === incomingConns[0].source)?.label ?? 'Radar'}
                            </span>
                          )}
                        </div>
                        <p className="fab-station__dest-sub d" title={config.destination.subtitle}>{config.destination.subtitle}</p>
                      </div>
                    </button>
                  </div>
                </section>
                {renderRail(item.workshop_type, incomingConns)}
              </div>
            );
          })}

          {/* Fila de Aprendizaje (AD-19, AD-21) */}
          {(() => {
            const isLearningDimmed = !isRowConnected('learning');
            const incomingLearning = connections.filter((c) => c.target === 'learning');
            const totalInfluences = incomingLearning.reduce((sum, c) => sum + c.count, 0);
            const mind = mindData?.['learning'];
            const latest = mind?.latest;
            const infCount = mind?.influence_counts
              ? Object.values(mind.influence_counts).reduce((sum, n) => sum + (Number(n) || 0), 0)
              : (mind?.influences?.directives?.length || 0) +
                (mind?.influences?.lessons?.length || 0) +
                (mind?.influences?.rules?.length || 0);
            const reviewTitle = autoTuningEnabled ? 'Aplica sola si es muy seguro' : LEARNING_FACTORY_CONFIG.review.title;
            const reviewSub = autoTuningEnabled ? 'auto-tuning activado (≥ 0.8)' : LEARNING_FACTORY_CONFIG.review.subtitle;

            return (
              <div key="learning" className="fab-row-wrapper">
                <section
                  data-testid="factory-row-learning"
                  className={`fab-row row ${selectedWorkshop === 'learning' ? 'fab-row--selected' : ''} ${showConnections && incomingLearning.length > 0 ? 'fab-row--linked' : ''}`}
                  aria-label="Aprendizaje"
                  role="button"
                  tabIndex={0}
                  onClick={() => onOpenFactory?.('learning')}
                  onMouseEnter={() => highlightIncomingOrigins('learning')}
                  onMouseLeave={clearIncomingOrigins}
                  onFocus={() => highlightIncomingOrigins('learning')}
                  onBlur={clearIncomingOrigins}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      onOpenFactory?.('learning');
                    }
                  }}
                >
                  <div className="fab-row__header hd d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2">
                    <div className="d-flex flex-wrap align-items-center gap-2">
                      <p className="fab-row__eyebrow eyebrow mb-0">Aprendizaje</p>
                      {showConnections && (
                        isNarrow ? (
                          selectedOrigin ? (
                            incomingLearning
                              .filter((c) => c.source === selectedOrigin)
                              .map((conn) => {
                                const origCfg = ORIGIN_CONFIG.find((o) => o.key === conn.source);
                                const origLabel = origCfg?.label ?? conn.source;
                                const countText = `${conn.count} ${conn.count === 1 ? 'decisión' : 'decisiones'}`;
                                const originName = conn.source === 'radar_intelligence' ? 'radar' : conn.source;
                                return (
                                  <button
                                    key={`${conn.source}-${conn.target}-${conn.influence}`}
                                    type="button"
                                    className={`fab-influence-chip chip fab-influence-chip--${originName}`}
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      onOpenMind?.('learning', undefined, conn.influence);
                                    }}
                                  >
                                    {`← ${origLabel} · `}
                                    <span>{countText}</span>
                                  </button>
                                );
                              })
                          ) : (
                            totalInfluences > 0 && (
                              <span className="fab-influence-summary small text-muted">
                                {totalInfluences} {totalInfluences === 1 ? 'influencia' : 'influencias'}
                              </span>
                            )
                          )
                        ) : (
                          incomingLearning.map((conn) => {
                            const origCfg = ORIGIN_CONFIG.find((o) => o.key === conn.source);
                            const origLabel = origCfg?.label ?? conn.source;
                            const countText = `${conn.count} ${conn.count === 1 ? 'decisión' : 'decisiones'}`;
                            const originName = conn.source === 'radar_intelligence' ? 'radar' : conn.source;
                            return (
                              <button
                                key={`${conn.source}-${conn.target}-${conn.influence}`}
                                type="button"
                                className={`fab-influence-chip chip fab-influence-chip--${originName}`}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onOpenMind?.('learning', undefined, conn.influence);
                                }}
                              >
                                {`← ${origLabel} · `}
                                <span>{countText}</span>
                              </button>
                            );
                          })
                        )
                      )}
                      <FactoryMindBubble
                        workshopType="learning"
                        factoryTitle="Aprendizaje"
                        verb={latest?.verb}
                        confidence={latest?.confidence ?? 1}
                        influenceCount={infCount}
                        decisionId={latest ? Number(latest.decision_id) : undefined}
                        onClick={onOpenMind}
                      />
                    </div>

                    <div className="d-flex align-items-center gap-2 ms-auto">
                      <span className="fab-row__state state">
                        <span className="fab-dot dot fab-dot--blue" />
                        <span>{autoTuningEnabled ? 'Activo' : 'En espera'}</span>
                      </span>
                      {(autoTuningEnabled !== undefined || onToggleAutoTuning !== undefined) && (
                        <span className="fab-row__auto auto d-inline-flex align-items-center gap-2" title={LEARNING_FACTORY_CONFIG.schedule ?? undefined}>
                          <span className="text-muted muted" title={LEARNING_FACTORY_CONFIG.schedule ?? undefined}>
                            {formatAutoTime(LEARNING_FACTORY_CONFIG.schedule)}
                          </span>
                          <span
                            className="form-check form-switch fab-switch sw"
                            title={LEARNING_FACTORY_CONFIG.schedule ?? undefined}
                            onClick={(e) => e.stopPropagation()}
                            onKeyDown={(e) => e.stopPropagation()}
                          >
                            <input
                              className="form-check-input"
                              type="checkbox"
                              role="switch"
                              id="learning-auto-tuning-switch"
                              aria-label="Auto-tuning"
                              checked={Boolean(autoTuningEnabled)}
                              onChange={() => {
                                if (autoTuningEnabled) {
                                  setShowAutoTuningWarning(false);
                                  onToggleAutoTuning?.(false);
                                } else {
                                  setShowAutoTuningWarning(true);
                                }
                              }}
                            />
                          </span>
                        </span>
                      )}
                      {showConnections && (mind?.rule_count ?? 0) > 0 && (
                        <span className="badge bg-secondary fab-rule-chip rules ms-auto flex-shrink-0">
                          {mind?.rule_count} {mind?.rule_count === 1 ? 'regla' : 'reglas'}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="fab-row__pipeline chain flex-grow-1">
                    <button
                      type="button"
                      className={`fab-station fab-station--input st in ${isLearningDimmed ? 'fab-card--dimmed' : ''}`}
                      data-dimmed={isLearningDimmed ? 'true' : undefined}
                      aria-label={`Materia prima: ${LEARNING_FACTORY_CONFIG.input}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenStation?.('learning', 'input');
                      }}
                    >
                      <div className="d" title={LEARNING_FACTORY_CONFIG.input}>{LEARNING_FACTORY_CONFIG.input}</div>
                    </button>
                    <Arrow label={LEARNING_FACTORY_CONFIG.inputTag} />
                    <div
                      className={`fab-station fab-station--factory st fa ${isLearningDimmed ? 'fab-card--dimmed' : ''}`}
                      data-dimmed={isLearningDimmed ? 'true' : undefined}
                      role="button"
                      tabIndex={0}
                      aria-label="Aprendizaje"
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenFactory?.('learning');
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.stopPropagation();
                          e.preventDefault();
                          onOpenFactory?.('learning');
                        }
                      }}
                    >
                      <FactoryCube tone="lessons" icon={LEARNING_FACTORY_CONFIG.icon} />
                      <div className="fab-station__body min-w-0">
                        <h3 className="fab-station__title t">Aprendizaje</h3>
                        <p className="fab-station__desc d" title={LEARNING_FACTORY_CONFIG.description}>{LEARNING_FACTORY_CONFIG.description}</p>
                        <div
                          className="fab-station__stored muted"
                          style={{ fontSize: '11px', whiteSpace: 'nowrap' }}
                        >
                          {'\u00A0'}
                        </div>
                      </div>
                    </div>
                    <Arrow label={LEARNING_FACTORY_CONFIG.outputTag} />
                    <button
                      type="button"
                      className={`fab-station fab-station--review st rv ${isLearningDimmed ? 'fab-card--dimmed' : ''}`}
                      data-dimmed={isLearningDimmed ? 'true' : undefined}
                      aria-label={autoTuningEnabled ? 'Aplica sola si es muy seguro' : 'Revisas tú'}
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenStation?.('learning', 'review');
                      }}
                    >
                      <div className="ic" style={{ background: '#e0e7ff', color: '#4338ca' }} aria-hidden="true">
                        <i
                          className={`bi ${autoTuningEnabled ? 'bi-lightning-charge' : 'bi-eye'} fab-station__review-icon`}
                          aria-hidden="true"
                        />
                      </div>
                      <div className="min-w-0 flex-grow-1">
                        <p className="fab-station__review-title t">
                          {reviewTitle}
                        </p>
                        <p className="fab-station__review-sub d" title={reviewSub}>
                          {reviewSub}
                        </p>
                      </div>
                    </button>
                    <Arrow label={LEARNING_FACTORY_CONFIG.reviewTag} />
                    <button
                      type="button"
                      className={`fab-station fab-station--destination st dest ${isLearningDimmed ? 'fab-card--dimmed' : ''}`}
                      data-dimmed={isLearningDimmed ? 'true' : undefined}
                      aria-label="Estrategia y talleres"
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenStation?.('learning', 'destination');
                      }}
                    >
                      <span
                        className="fab-station__dest-icon ic"
                        aria-hidden="true"
                        style={{ background: 'rgba(16, 185, 129, 0.15)', color: '#10b981' }}
                      >
                        <i className={`bi ${LEARNING_FACTORY_CONFIG.destination.icon}`} />
                      </span>
                      <div className="min-w-0 flex-grow-1">
                        <div className="d-flex align-items-center gap-1">
                          <p className="fab-station__dest-title t mb-0">{LEARNING_FACTORY_CONFIG.destination.title}</p>
                          {showConnections && incomingLearning.length > 0 && (
                            <span className="badge fab-station__origin-badge">
                              ← {ORIGIN_CONFIG.find((o) => o.key === incomingLearning[0].source)?.label ?? 'Radar'}
                            </span>
                          )}
                        </div>
                        <p className="fab-station__dest-sub d" title={LEARNING_FACTORY_CONFIG.destination.subtitle}>{LEARNING_FACTORY_CONFIG.destination.subtitle}</p>
                      </div>
                    </button>
                  </div>

                  {showAutoTuningWarning && !autoTuningEnabled && (
                    <div className="alert alert-warning py-2 px-3 small mt-2" role="alert" data-testid="auto-tuning-warning">
                      Hermes puede cambiar horarios y la mezcla de formatos solo con lecciones de confianza 0.8 o más. Cada
                      cambio aparece en Hermes Mind y se puede revertir.
                      <div className="d-flex gap-2 mt-2">
                        <button
                          type="button"
                          className="btn btn-sm btn-outline-secondary"
                          onClick={(e) => {
                            e.stopPropagation();
                            setShowAutoTuningWarning(false);
                          }}
                        >
                          Cancelar
                        </button>
                        <button
                          type="button"
                          className="btn btn-sm btn-primary"
                          onClick={(e) => {
                            e.stopPropagation();
                            setShowAutoTuningWarning(false);
                            onToggleAutoTuning?.(true);
                          }}
                        >
                          Activar
                        </button>
                      </div>
                    </div>
                  )}
                </section>
                {renderRail('learning', incomingLearning)}
              </div>
            );
          })()}

          {/* Fila de Telegram (AD-20, AD-21) */}
          {(() => {
            const isTelegramDimmed = !isRowConnected('telegram');
            const incomingTelegram = connections.filter((c) => c.target === 'telegram');
            const totalInfluences = incomingTelegram.reduce((sum, c) => sum + c.count, 0);
            const mind = mindData?.['telegram'];
            const latest = mind?.latest;
            const infCount = mind?.influence_counts
              ? Object.values(mind.influence_counts).reduce((sum, n) => sum + (Number(n) || 0), 0)
              : (mind?.influences?.directives?.length || 0) +
                (mind?.influences?.lessons?.length || 0) +
                (mind?.influences?.rules?.length || 0);

            return (
              <div key="telegram" className="fab-row-wrapper">
                <section
                  data-testid="factory-row-telegram"
                  className={`fab-row row ${selectedWorkshop === 'telegram' ? 'fab-row--selected' : ''} ${showConnections && incomingTelegram.length > 0 ? 'fab-row--linked' : ''}`}
                  aria-label="Telegram"
                  role="button"
                  tabIndex={0}
                  onClick={() => onOpenFactory?.('telegram')}
                  onMouseEnter={() => highlightIncomingOrigins('telegram')}
                  onMouseLeave={clearIncomingOrigins}
                  onFocus={() => highlightIncomingOrigins('telegram')}
                  onBlur={clearIncomingOrigins}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      onOpenFactory?.('telegram');
                    }
                  }}
                >
                  <div className="fab-row__header hd d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2">
                    <div className="d-flex flex-wrap align-items-center gap-2">
                      <p className="fab-row__eyebrow eyebrow mb-0">Telegram</p>
                      {showConnections && (
                        isNarrow ? (
                          selectedOrigin ? (
                            incomingTelegram
                              .filter((c) => c.source === selectedOrigin)
                              .map((conn) => {
                                const origCfg = ORIGIN_CONFIG.find((o) => o.key === conn.source);
                                const origLabel = origCfg?.label ?? conn.source;
                                const countText = `${conn.count} ${conn.count === 1 ? 'decisión' : 'decisiones'}`;
                                const originName = conn.source === 'radar_intelligence' ? 'radar' : conn.source;
                                return (
                                  <button
                                    key={`${conn.source}-${conn.target}-${conn.influence}`}
                                    type="button"
                                    className={`fab-influence-chip chip fab-influence-chip--${originName}`}
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      onOpenMind?.('telegram', undefined, conn.influence);
                                    }}
                                  >
                                    {`← ${origLabel} · `}
                                    <span>{countText}</span>
                                  </button>
                                );
                              })
                          ) : (
                            totalInfluences > 0 && (
                              <span className="fab-influence-summary small text-muted">
                                {totalInfluences} {totalInfluences === 1 ? 'influencia' : 'influencias'}
                              </span>
                            )
                          )
                        ) : (
                          incomingTelegram.map((conn) => {
                            const origCfg = ORIGIN_CONFIG.find((o) => o.key === conn.source);
                            const origLabel = origCfg?.label ?? conn.source;
                            const countText = `${conn.count} ${conn.count === 1 ? 'decisión' : 'decisiones'}`;
                            const originName = conn.source === 'radar_intelligence' ? 'radar' : conn.source;
                            return (
                              <button
                                key={`${conn.source}-${conn.target}-${conn.influence}`}
                                type="button"
                                className={`fab-influence-chip chip fab-influence-chip--${originName}`}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onOpenMind?.('telegram', undefined, conn.influence);
                                }}
                              >
                                {`← ${origLabel} · `}
                                <span>{countText}</span>
                              </button>
                            );
                          })
                        )
                      )}
                      <FactoryMindBubble
                        workshopType="telegram"
                        factoryTitle="Telegram"
                        verb={latest?.verb}
                        confidence={latest?.confidence ?? 1}
                        influenceCount={infCount}
                        decisionId={latest ? Number(latest.decision_id) : undefined}
                        onClick={onOpenMind}
                      />
                    </div>

                    <div className="d-flex align-items-center gap-2 ms-auto">
                      <span className="fab-row__state state">
                        <span className={`fab-dot dot fab-dot--${isTelegramLinked ? 'green' : 'grey'}`} />
                        <span>{isTelegramLinked ? 'Vinculado' : 'Sin vincular'}</span>
                      </span>
                      {showConnections && (mind?.rule_count ?? 0) > 0 && (
                        <span className="badge bg-secondary fab-rule-chip rules ms-auto flex-shrink-0">
                          {mind?.rule_count} {mind?.rule_count === 1 ? 'regla' : 'reglas'}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="fab-row__pipeline chain flex-grow-1">
                    <button
                      type="button"
                      className={`fab-station fab-station--input st in ${isTelegramDimmed ? 'fab-card--dimmed' : ''}`}
                      data-dimmed={isTelegramDimmed ? 'true' : undefined}
                      aria-label={`Materia prima: ${TELEGRAM_FACTORY_CONFIG.input}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenStation?.('telegram', 'input');
                      }}
                    >
                      <div className="d" title={TELEGRAM_FACTORY_CONFIG.input}>{TELEGRAM_FACTORY_CONFIG.input}</div>
                    </button>
                    <Arrow label={TELEGRAM_FACTORY_CONFIG.inputTag} />
                    <div
                      className={`fab-station fab-station--factory st fa ${isTelegramDimmed ? 'fab-card--dimmed' : ''}`}
                      data-dimmed={isTelegramDimmed ? 'true' : undefined}
                      role="button"
                      tabIndex={0}
                      aria-label="Telegram"
                      onClick={(e) => {
                        e.stopPropagation();
                        if (onOpenStation) {
                          onOpenStation('telegram', 'fabrication');
                        } else {
                          onOpenFactory?.('telegram');
                        }
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.stopPropagation();
                          e.preventDefault();
                          if (onOpenStation) {
                            onOpenStation('telegram', 'fabrication');
                          } else {
                            onOpenFactory?.('telegram');
                          }
                        }
                      }}
                    >
                      <FactoryCube tone="telegram" icon={TELEGRAM_FACTORY_CONFIG.icon} />
                      <div className="fab-station__body min-w-0">
                        <h3 className="fab-station__title t">Telegram</h3>
                        <p className="fab-station__desc d" title={TELEGRAM_FACTORY_CONFIG.description}>{TELEGRAM_FACTORY_CONFIG.description}</p>
                        <div
                          className="fab-station__stored muted"
                          style={{ fontSize: '11px', whiteSpace: 'nowrap' }}
                        >
                          {'\u00A0'}
                        </div>
                      </div>
                    </div>
                    <Arrow label={TELEGRAM_FACTORY_CONFIG.outputTag} />
                    <button
                      type="button"
                      className={`fab-station fab-station--review st rv ${isTelegramDimmed ? 'fab-card--dimmed' : ''}`}
                      data-dimmed={isTelegramDimmed ? 'true' : undefined}
                      aria-label="Apruebas en el chat"
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenStation?.('telegram', 'review');
                      }}
                    >
                      <div className="ic" style={{ background: '#e0e7ff', color: '#4338ca' }} aria-hidden="true">
                        <i className={`bi ${TELEGRAM_FACTORY_CONFIG.review.icon} fab-station__review-icon`} />
                      </div>
                      <div className="min-w-0 flex-grow-1">
                        <p className="fab-station__review-title t">{TELEGRAM_FACTORY_CONFIG.review.title}</p>
                        <p className="fab-station__review-sub d" title={TELEGRAM_FACTORY_CONFIG.review.subtitle}>{TELEGRAM_FACTORY_CONFIG.review.subtitle}</p>
                      </div>
                    </button>
                    <Arrow label={TELEGRAM_FACTORY_CONFIG.reviewTag} />
                    <button
                      type="button"
                      className={`fab-station fab-station--destination st dest ${isTelegramDimmed ? 'fab-card--dimmed' : ''}`}
                      data-dimmed={isTelegramDimmed ? 'true' : undefined}
                      aria-label="Planner y avisos"
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenStation?.('telegram', 'destination');
                      }}
                    >
                      <span
                        className="fab-station__dest-icon ic"
                        aria-hidden="true"
                        style={{ background: 'rgba(0, 136, 204, 0.15)', color: '#0088cc' }}
                      >
                        <i className={`bi ${TELEGRAM_FACTORY_CONFIG.destination.icon}`} />
                      </span>
                      <div className="min-w-0 flex-grow-1">
                        <div className="d-flex align-items-center gap-1">
                          <p className="fab-station__dest-title t mb-0">{TELEGRAM_FACTORY_CONFIG.destination.title}</p>
                          {showConnections && incomingTelegram.length > 0 && (
                            <span className="badge fab-station__origin-badge">
                              ← {ORIGIN_CONFIG.find((o) => o.key === incomingTelegram[0].source)?.label ?? 'Radar'}
                            </span>
                          )}
                        </div>
                        <p className="fab-station__dest-sub d" title={TELEGRAM_FACTORY_CONFIG.destination.subtitle}>{TELEGRAM_FACTORY_CONFIG.destination.subtitle}</p>
                      </div>
                    </button>
                  </div>
                </section>
                {renderRail('telegram', incomingTelegram)}
              </div>
            );
          })()}
        </div>
      )}

      <section className="fab-services" aria-label="Servicios del Estudio">
        <p className="fab-row__eyebrow">Servicios del Estudio</p>
        <div className="fab-services__grid">
          <button
            type="button"
            className="fab-service"
            disabled={!firstReview}
            onClick={() => {
              const firstReview = items.find((i) => i.state === 'needs_review' || i.state === 'ready');
              if (!firstReview) return;
              if (onOpenStation) {
                onOpenStation(firstReview.workshop_type, firstReview.state === 'ready' ? 'destination' : 'review');
              } else {
                onOpenLine?.(firstReview.workshop_type, firstReview.session_id ?? null);
              }
            }}
          >
            <FactoryCube tone="review" icon="bi-eye" size="sm" />
            <span>
              <span className="fab-service__title">Sala de Revisión</span>
              <span className="fab-service__desc">ves y apruebas las piezas antes de salir</span>
              <span className="fab-service__meta">
                <span className={`fab-dot ${toReview + toDispatch > 0 ? 'fab-dot--amber' : 'fab-dot--green'}`} />
                {toReview + toDispatch > 0
                  ? `${toReview + toDispatch} ${toReview + toDispatch === 1 ? 'pendiente' : 'pendientes'}`
                  : 'Siempre encendida'}
              </span>
            </span>
          </button>
          <div className="fab-service">
            <FactoryCube tone="store" icon="bi-archive" size="sm" />
            <span>
              <span className="fab-service__title">Almacén</span>
              <span className="fab-service__desc">piezas listas para cubrir huecos</span>
              <span className="fab-service__meta"><span className="fab-dot fab-dot--grey" />{stored} guardadas</span>
            </span>
          </div>
          <button
            type="button"
            className="fab-service"
            disabled={!firstReview}
            onClick={() => {
              if (onOpenStation) {
                onOpenStation('repurposing_evergreen', 'input');
              } else {
                onOpenLine?.('repurposing_evergreen', null);
              }
            }}
          >
            <FactoryCube tone="queue" icon="bi-stack" size="sm" />
            <span>
              <span className="fab-service__title">Cola de Reciclaje</span>
              <span className="fab-service__desc">candidatos que esperan su turno</span>
              <span className="fab-service__meta"><span className="fab-dot fab-dot--blue" />{queued} en cola</span>
            </span>
          </button>
        </div>

        {directives.length > 0 && (
          <div className="fab-directives" aria-label="Directivas vigentes">
            <p className="fab-directives__title">
              Directivas vigentes <span>{directives.length} del Radar</span>
            </p>
            <div className="fab-directives__chips">
              {directives.map((insight) => (
                <span key={insight.id} className="fab-chip" title={insight.summary}>
                  <span className="fab-dot fab-dot--blue" />
                  <span className="fab-chip__text">{insight.title}</span>
                  {onDismissInsight && (
                    <button
                      type="button"
                      className="fab-chip__dismiss"
                      aria-label={`Descartar ${insight.title}`}
                      onClick={() => onDismissInsight(insight.id)}
                    >
                      ×
                    </button>
                  )}
                </span>
              ))}
            </div>
          </div>
        )}
      </section>
    </div>
  );
};
