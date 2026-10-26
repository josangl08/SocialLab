import React from 'react';
import type { PerformanceInsight, WorkshopHubItem, WorkshopType } from '../../types';
import { WORKSHOP_LABELS } from './studioLabels';
import './WorkshopsHub.css';

export interface WorkshopsHubProps {
  items?: WorkshopHubItem[];
  isLoading?: boolean;
  onSelectWorkshop?: (workshopType: WorkshopType) => void;
  onSelectSession?: (sessionId: string) => void;
  onToggleAutorun?: (workshopType: WorkshopType, enabled: boolean) => void;
  onOpenPieceMode?: () => void;
  insights?: PerformanceInsight[];
  onDismissInsight?: (insightId: number) => void;
  activeAccountId?: number | null;
}

export const WorkshopsHub: React.FC<WorkshopsHubProps> = ({
  items = [],
  isLoading = false,
  onSelectWorkshop,
  onSelectSession,
  onToggleAutorun,
  onOpenPieceMode,
  insights = [],
  onDismissInsight,
  activeAccountId,
}) => {
  const stateConfig: Record<string, { label: string; className: string }> = {
    idle: { label: 'En espera', className: 'bg-light text-dark border' },
    working: { label: 'Trabajando', className: 'bg-info text-dark' },
    needs_review: { label: 'Requiere revisión', className: 'bg-warning text-dark' },
    failed: { label: 'Fallo', className: 'bg-danger' },
    ready: { label: 'Listo para destino', className: 'bg-success' },
    stored: { label: 'En almacén', className: 'bg-secondary' },
  };
  const hubInsights = activeAccountId
    ? insights.filter((insight) => insight.account_id === activeAccountId && insight.insight_type === 'algorithm_directive')
    : insights.filter((insight) => insight.insight_type === 'algorithm_directive');
  return (
    <div className="workshops-hub" aria-label="Planta de Talleres">
      <div className="d-flex justify-content-between align-items-center mb-3">
        <div>
          <h2 className="h4 mb-1 text-dark">Planta de Fabricación</h2>
          <p className="text-muted small mb-0">Gestiona los 5 talleres de contenido y su cadencia de automatización.</p>
        </div>
        {onOpenPieceMode && (
          <button
            type="button"
            className="btn btn-outline-secondary"
            onClick={onOpenPieceMode}
          >
            + Pieza suelta
          </button>
        )}
      </div>

      {isLoading ? (
        <div className="p-5 text-center text-muted">Cargando estado de la planta...</div>
      ) : (
        <div className="workshops-hub__grid">
          {items.map((item) => {
            const isWorking = item.state === 'working';
            return (
              <div
                key={item.workshop_type}
                className={`workshops-hub__card card p-3 ${isWorking ? 'workshops-hub__card--working' : ''}`}
                onClick={() => {
                  if (item.session_id && onSelectSession) {
                    onSelectSession(item.session_id);
                  } else if (onSelectWorkshop) {
                    onSelectWorkshop(item.workshop_type);
                  }
                }}
                role="button"
                tabIndex={0}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    if (item.session_id && onSelectSession) {
                      onSelectSession(item.session_id);
                    } else if (onSelectWorkshop) {
                      onSelectWorkshop(item.workshop_type);
                    }
                  }
                }}
              >
                {isWorking && <div className="workshops-hub__smoke" aria-hidden="true" />}
                <div className="d-flex justify-content-between align-items-start mb-2">
                  <h3 className="h6 mb-0 text-dark">{WORKSHOP_LABELS[item.workshop_type] ?? item.workshop_type}</h3>
                  <span className={`badge ${stateConfig[item.state]?.className ?? 'bg-light text-dark border'}`}>
                    {stateConfig[item.state]?.label ?? item.state}
                  </span>
                </div>
                <p className="small text-muted mb-3">
                  {item.substep_progress ?? item.summary ?? 'Sin ejecuciones activas.'}
                </p>
                {item.queue_count > 0 && (
                  <p className="small text-muted mb-2">
                    <i className="bi bi-stack me-1" aria-hidden="true" />
                    En cola: {item.queue_count}
                  </p>
                )}
                <div className="d-flex justify-content-between align-items-center mt-auto pt-2 border-top">
                  <div className="form-check form-switch mb-0" onClick={(e) => e.stopPropagation()}>
                    <input
                      className="form-check-input"
                      type="checkbox"
                      role="switch"
                      id={`autorun-${item.workshop_type}`}
                      checked={item.autorun}
                      onChange={(e) => onToggleAutorun?.(item.workshop_type, e.target.checked)}
                    />
                    <label className="form-check-label small text-muted" htmlFor={`autorun-${item.workshop_type}`}>
                      Automático
                    </label>
                  </div>
                  {item.stored_count > 0 && (
                    <span className="badge bg-secondary">
                      Almacén: {item.stored_count}
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {onDismissInsight && hubInsights.length > 0 && (
        <section className="workshops-hub__directives" aria-label="Directivas vigentes">
          <h3 className="h6 mb-2 text-dark">Directivas vigentes</h3>
          <div className="d-flex flex-column gap-2">
            {hubInsights.map((insight) => (
              <div key={insight.id} className="card p-3">
                <div className="d-flex justify-content-between align-items-start gap-2">
                  <div>
                    <h4 className="small fw-bold mb-1 text-dark">{insight.title}</h4>
                    <p className="small text-muted mb-0">{insight.summary}</p>
                  </div>
                  <button
                    type="button"
                    className="btn btn-sm btn-outline-secondary"
                    onClick={() => onDismissInsight(insight.id)}
                  >
                    Descartar
                  </button>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
};
