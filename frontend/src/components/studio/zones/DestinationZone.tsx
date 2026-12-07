import React from 'react';
import type {
  CalendarSlot,
  LatePostDecision,
  LatePostInfo,
  WorkshopDispatchRequest,
  WorkshopSession,
  WorkshopType,
} from '../../../types';
import { browserTimezone } from '../../../utils/timezone';
import { LatePostsDecision, type LatePostsDecisionItem } from '../../planner/LatePostsDecision';
import { WORKSHOP_LABELS } from '../studioLabels';
import './DestinationZone.css';

export interface DestinationZoneProps {
  session: WorkshopSession;
  onDispatch?: (
    action: WorkshopDispatchRequest['dispatch_action'],
    decisions?: LatePostDecision[]
  ) => void;
  onChain?: (targetType: string, index?: number) => void;
  onDiscard?: () => void;
  isProcessing?: boolean;
  latePosts?: LatePostInfo[] | null;
  onClearLatePosts?: () => void;
  timezone?: string;
}

export const DestinationZone: React.FC<DestinationZoneProps> = ({
  session,
  onDispatch,
  onChain,
  onDiscard,
  isProcessing = false,
  latePosts = null,
  onClearLatePosts,
  timezone,
}) => {
  const [confirmDiscard, setConfirmDiscard] = React.useState(false);
  const [radarIndex, setRadarIndex] = React.useState(0);
  const allowedActions: Record<WorkshopType, WorkshopDispatchRequest['dispatch_action'][]> = {
    editorial_planner: ['calendar', 'save_draft'],
    rapid_reaction: ['calendar', 'publish_now', 'in_2h', 'save_draft'],
    daily_stories: ['calendar', 'save_draft'],
    repurposing_evergreen: ['calendar', 'publish_now', 'save_draft'],
    radar_intelligence: ['save_draft'],
  };
  const chainMatrix: Record<WorkshopType, string[]> = {
    radar_intelligence: ['rapid_reaction', 'editorial_planner'],
    rapid_reaction: ['daily_stories'],
    editorial_planner: ['daily_stories', 'repurposing_evergreen'],
    repurposing_evergreen: ['editorial_planner'],
    daily_stories: [],
  };
  const actionLabels: Record<WorkshopDispatchRequest['dispatch_action'], string> = {
    calendar: 'Programar en calendario',
    in_2h: 'Publicar en 2 h',
    publish_now: 'Publicar ahora',
    save_draft: 'Guardar en almacén',
  };
  const directives = session.substeps
    ?.filter((substep) => substep.step_key === 'synthesis')
    .flatMap((substep) => (substep.payload?.directives as { title?: string }[] | undefined) ?? []) ?? [];
  const targets = chainMatrix[session.workshop_type] ?? [];
  const actions = allowedActions[session.workshop_type] ?? [];
  const produceSubstep = session.substeps?.find((s) => s.step_key === 'produce');
  const produceSlots = Array.isArray(produceSubstep?.payload?.slots)
    ? (produceSubstep.payload.slots as CalendarSlot[])
    : [];
  const lateItems: LatePostsDecisionItem[] = (latePosts ?? []).map((lp) => {
    const slot = produceSlots.find((s) => s.post_id === lp.post_id);
    return {
      ...lp,
      title: slot?.theme,
      post_type: slot?.post_type,
    };
  });
  const totalSlotsCount =
    produceSlots.filter((s) => s.post_id != null).length ||
    produceSlots.length ||
    lateItems.length;

  return (
    <section className="studio-destination-zone p-3" aria-label="Zona de Destino">
      <div className="studio-destination-zone__header d-flex justify-content-between align-items-center">
        <div>
          <h3 className="h5 mb-1 text-dark">Destino</h3>
          <p className="text-muted small mb-0">Elige qué hacer con el contenido finalizado.</p>
        </div>
        {onDiscard && (
          <button
            type="button"
            className="btn studio-btn-danger btn-sm studio-destination-zone__discard"
            onClick={() => setConfirmDiscard(true)}
            disabled={isProcessing}
          >
            Descartar sesión
          </button>
        )}
      </div>

      {confirmDiscard && (
        <div className="alert alert-warning py-2 px-3 d-flex justify-content-between align-items-center mt-2 mb-3">
          <span className="small">¿Seguro que deseas descartar esta sesión?</span>
          <div className="d-flex gap-2">
            <button
              type="button"
              className="btn btn-sm btn-danger"
              onClick={() => {
                setConfirmDiscard(false);
                onDiscard?.();
              }}
              disabled={isProcessing}
            >
              Sí, descartar
            </button>
            <button
              type="button"
              className="btn btn-sm studio-btn-secondary"
              onClick={() => setConfirmDiscard(false)}
            >
              Cancelar
            </button>
          </div>
        </div>
      )}

      <div className="studio-destination-zone__actions">
        {onDispatch && (
          <>
            {actions.map((action) => (
              <button
                key={action}
                type="button"
                className={`btn ${action === 'calendar' ? 'btn-dark' : action === 'publish_now' ? 'btn-outline-success' : 'studio-btn-secondary'}`}
                onClick={() => onDispatch(action)}
                disabled={isProcessing}
              >
                {actionLabels[action]}
              </button>
            ))}
          </>
        )}
      </div>

      {lateItems.length > 0 && (
        <LatePostsDecision
          posts={lateItems}
          totalCount={totalSlotsCount}
          timezone={timezone ?? browserTimezone()}
          isSubmitting={isProcessing}
          onConfirm={(decisions) => onDispatch?.('calendar', decisions)}
          onClose={() => onClearLatePosts?.()}
        />
      )}

      <div className="studio-destination-zone__chaining">
        <h4 className="h6 mb-2 text-dark">Encadenar a otra fábrica</h4>
          {targets.length === 0 ? (
            <p className="text-muted small mb-0">Esta fábrica no encadena a otras.</p>
          ) : (
            <>
              <p className="text-muted small mb-2">Transforma esta salida como entrada para otra fábrica.</p>
              {session.workshop_type === 'radar_intelligence' && targets.length > 0 && (
                <label className="form-label small mb-1">
                  Investigación elegida
                  <select
                    className="form-select form-select-sm"
                    value={radarIndex}
                    onChange={(e) => setRadarIndex(Number(e.target.value))}
                  >
                    {directives.map((directive, index) => (
                      <option key={index} value={index}>{directive.title ?? `Investigación ${index + 1}`}</option>
                    ))}
                  </select>
                </label>
              )}
              <div className="btn-group">
                {onChain && targets.map((target) => (
                  <button
                    key={target}
                    type="button"
                    className="btn btn-sm btn-outline-dark"
                    onClick={() => onChain(target, session.workshop_type === 'radar_intelligence' ? radarIndex : 0)}
                    disabled={isProcessing}
                  >
                    Encadenar a {WORKSHOP_LABELS[target as keyof typeof WORKSHOP_LABELS] ?? target}
                  </button>
                ))}
                {onChain && targets.length > 0 && (
                  <button
                    type="button"
                    className="visually-hidden"
                    onClick={() => onChain(targets[0], session.workshop_type === 'radar_intelligence' ? radarIndex : 0)}
                    disabled={isProcessing}
                  >
                    Encadenar
                  </button>
                )}
              </div>
            </>
          )}
      </div>
    </section>
  );
};
