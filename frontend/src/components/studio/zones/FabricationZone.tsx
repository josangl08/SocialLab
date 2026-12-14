import React, { useEffect, useState } from 'react';
import { driveThumbnailUrl } from '../../../api/media';
import type { PlanGap, WorkshopSession } from '../../../types';
import { AuthImage } from '../../media/AuthImage';
import { formatLabel, PLAN_DAYS, PLAN_FORMATS, stepLabel, substepStatusLabel } from '../studioLabels';
import './FabricationZone.css';

const GAP_FORMAT_UNITS: Record<string, { one: string; many: string }> = {
  carousel: { one: 'carrusel', many: 'carruseles' },
  post: { one: 'post', many: 'posts' },
  story: { one: 'story', many: 'stories' },
  reel: { one: 'reel', many: 'reels' },
};

function formatPlanGapsLine(gaps: PlanGap[]): string | null {
  if (gaps.length === 0) return null;
  const counts: Record<string, number> = {};
  for (const gap of gaps) {
    const key = String(gap.content_type || '').toLowerCase();
    if (!key) continue;
    counts[key] = (counts[key] ?? 0) + 1;
  }
  const order = ['carousel', 'post', 'story', 'reel'];
  const keys = [
    ...order.filter((k) => counts[k] > 0),
    ...Object.keys(counts).filter((k) => !order.includes(k)),
  ];
  const parts = keys.map((key) => {
    const n = counts[key];
    const unit = GAP_FORMAT_UNITS[key] ?? { one: key, many: key };
    return `${n} ${n === 1 ? unit.one : unit.many}`;
  });
  if (parts.length === 0) return null;
  const listText =
    parts.length === 1
      ? parts[0]
      : `${parts.slice(0, -1).join(', ')} y ${parts[parts.length - 1]}`;
  return `Huecos sin foto: ${listText}`;
}

export interface FabricationZoneProps {
  session: WorkshopSession;
  onContinue?: (payload?: Record<string, unknown>) => void;
  onRegenerateSubstep?: (stepKey: string, slotIndex?: number, customInstructions?: string) => void;
  onOpenDrawer?: (substepId?: number, decisionId?: number) => void;
  isProcessing?: boolean;
  onDiscard?: () => void;
  isLegacyUnexpected?: boolean;
}

export const FabricationZone: React.FC<FabricationZoneProps> = ({
  session,
  onContinue,
  onRegenerateSubstep,
  onOpenDrawer,
  isProcessing = false,
  onDiscard,
  isLegacyUnexpected = false,
}) => {
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const substeps = session.substeps ?? [];
  const isEditorial = session.workshop_type === 'editorial_planner';
  const isRapid = session.workshop_type === 'rapid_reaction';
  const gateStep = substeps.find((s) => s.status === 'review') ?? null;
  const [editorialSlots, setEditorialSlots] = useState<Record<string, unknown>[]>([]);
  const [chosenAngle, setChosenAngle] = useState<number | null>(null);

  const moveSlot = (index: number, direction: -1 | 1) => {
    setEditorialSlots((current) => {
      const target = index + direction;
      if (target < 0 || target >= current.length) return current;
      const next = current.slice();
      const [moved] = next.splice(index, 1);
      next.splice(target, 0, moved);
      return next;
    });
  };
  const removeSlot = (index: number) => {
    setEditorialSlots((current) => current.filter((_, i) => i !== index));
  };

  useEffect(() => {
    const source = (gateStep?.payload ?? {}) as Record<string, unknown>;
    if (isEditorial) setEditorialSlots(((source.slots as Record<string, unknown>[]) ?? []).slice());
    if (isRapid) {
      const best = (source.best as { panel?: { score?: number } }[]) ?? [];
      const chosen = source.chosen;
      // Sin elección previa, la mejor puntuada por el panel, como hace `step_piece`
      const topIndex = best.reduce(
        (top, angle, i) => ((angle.panel?.score ?? -1) > (best[top].panel?.score ?? -1) ? i : top),
        0,
      );
      setChosenAngle(typeof chosen === 'number' ? chosen : best.length > 0 ? topIndex : null);
    }
  }, [gateStep?.payload, isEditorial, isRapid]);

  const doneCount = substeps.filter((s) => s.status === 'done' || s.status === 'skipped').length;
  const progress = `Paso ${Math.min(doneCount + 1, substeps.length || 1)} de ${substeps.length}`;

  return (
    <section className="studio-fabrication-zone" aria-label="Zona de Fabricación">
      <div className="studio-fabrication-zone__header d-flex justify-content-between align-items-center">
        <div>
          <h3 className="h5 mb-1 text-dark">Fabricación</h3>
          <p className="studio-fabrication-zone__progress text-muted small mb-0">{progress}</p>
        </div>
        <div className="d-flex align-items-center gap-2">
          {session.status === 'paused' && onContinue && (
            <button
              type="button"
              className="studio-fabrication-zone__continue"
              onClick={() => {
                if (isEditorial) {
                  onContinue({ slots: editorialSlots });
                } else if (isRapid) {
                  onContinue(chosenAngle === null ? undefined : { chosen: chosenAngle });
                } else {
                  onContinue();
                }
              }}
              disabled={isProcessing}
            >
              Continuar
            </button>
          )}
          {onDiscard && (
            <button
              type="button"
              className="btn studio-btn-danger btn-sm"
              onClick={() => setConfirmDiscard(true)}
              disabled={isProcessing}
            >
              Descartar sesión
            </button>
          )}
        </div>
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
              className="btn btn-sm studio-fabrication-zone__secondary"
              onClick={() => setConfirmDiscard(false)}
            >
              Cancelar
            </button>
          </div>
        </div>
      )}

      <div className="studio-fabrication-zone__substeps">
        {substeps.length === 0 ? (
          <div className="studio-fabrication-zone__empty">
            Esperando inicio de los subpasos de fabricación...
          </div>
        ) : (
          substeps.map((substep, index) => {
            const cardClass = `studio-fabrication-zone__substep-card studio-fabrication-zone__substep-card--${substep.status}`;
            return (
              <div key={substep.step_key ?? index} className={cardClass}>
                <div className="studio-fabrication-zone__substep-row d-flex justify-content-between align-items-center">
                  <div>
                    <h4 className="h6 mb-1 text-dark">
                      Paso {index + 1}: {stepLabel(substep.step_key)}
                    </h4>
                    <span className="studio-fabrication-zone__status">
                      {substepStatusLabel(substep.status)}
                    </span>
                  </div>
                  <div className="studio-fabrication-zone__substep-actions d-flex gap-2">
                    {onOpenDrawer && substep.id && (
                      <button
                        type="button"
                        className="btn btn-sm studio-fabrication-zone__secondary"
                        onClick={() => onOpenDrawer(substep.id)}
                      >
                        Ver razón
                      </button>
                    )}
                    {onRegenerateSubstep && (
                      <button
                        type="button"
                        className="btn btn-sm studio-fabrication-zone__regen"
                        onClick={() => onRegenerateSubstep(substep.step_key)}
                        disabled={isProcessing || substep.status === 'running'}
                      >
                        Regenerar
                      </button>
                    )}
                  </div>
                </div>
                {substep.status === 'review' && (
                  <p className="small text-warning-emphasis mb-0 mt-2">
                    Este subpaso quedó en revisión tras un cambio posterior o una incidencia.
                  </p>
                )}
                {substep.status === 'error' && (substep.payload?.error as string | undefined) && (
                  <p className="small text-danger mb-0 mt-2">
                    {isLegacyUnexpected && /^Error\b/i.test(String(substep.payload.error).trim())
                      ? 'No se ha podido completar este paso.'
                      : String(substep.payload.error)}
                  </p>
                )}
              </div>
            );
          })
        )}
      </div>

      {isEditorial && gateStep && editorialSlots.length > 0 && (() => {
        const planStep = substeps.find((s) => s.step_key === 'plan');
        const rawGaps = (planStep?.payload as { gaps?: unknown } | undefined)?.gaps;
        const gapsLine = Array.isArray(rawGaps) ? formatPlanGapsLine(rawGaps as PlanGap[]) : null;
        return (
        <div className="mt-3">
          <h4 className="h6 mb-2 text-dark">Plan Editorial</h4>
          {gapsLine && <p className="small text-muted mb-2">{gapsLine}</p>}
          <div className="d-flex flex-column gap-3">
            {editorialSlots.map((slot, index) => {
              const panel = (slot.panel ?? {}) as { score?: number | null; comment?: string | null };
              const update = (field: string, value: string) => {
                setEditorialSlots((current) => current.map((s, i) => (i === index ? { ...s, [field]: value } : s)));
              };
              return (
                <div key={index} className="border rounded p-3">
                  <div className="d-flex justify-content-between align-items-center mb-2">
                    <span className="fw-bold small text-dark">Pieza {index + 1}</span>
                    <div className="btn-group btn-group-sm">
                      <button type="button" className="btn studio-fabrication-zone__secondary" disabled={index === 0} onClick={() => moveSlot(index, -1)} aria-label="Subir pieza">↑</button>
                      <button type="button" className="btn studio-fabrication-zone__secondary" disabled={index === editorialSlots.length - 1} onClick={() => moveSlot(index, 1)} aria-label="Bajar pieza">↓</button>
                      <button type="button" className="btn studio-btn-danger" onClick={() => removeSlot(index)} aria-label="Quitar pieza">×</button>
                    </div>
                  </div>
                  {panel.score != null && (
                    <span className="badge studio-fabrication-zone__panel-badge mb-2">Panel: {panel.score}/10</span>
                  )}
                  {panel.comment && <p className="small text-muted mb-2">{String(panel.comment)}</p>}
                  {slot.drive_file_id != null && (
                    <div className="d-flex align-items-center gap-2 mb-2">
                      <AuthImage
                        src={driveThumbnailUrl(String(slot.drive_file_id), 160)}
                        alt={`Miniatura foto candidata ${String(slot.drive_file_id)}`}
                        className="studio-fabrication-zone__candidate-thumb rounded border"
                      />
                      <span className="small text-muted">
                        Foto candidata: {String(slot.drive_file_id)}
                      </span>
                    </div>
                  )}
                  <div className="row g-2">
                    <div className="col-md-4">
                      <label className="form-label small mb-1" htmlFor={`plan-day-${index}`}>Día</label>
                      <select id={`plan-day-${index}`} className="form-select form-select-sm" value={String(slot.day ?? '')} onChange={(e) => update('day', e.target.value)}>
                        {!PLAN_DAYS.some((d) => d.value === slot.day) && <option value={String(slot.day ?? '')}>{String(slot.day ?? '')}</option>}
                        {PLAN_DAYS.map((d) => (
                          <option key={d.value} value={d.value}>{d.label}</option>
                        ))}
                      </select>
                    </div>
                    <div className="col-md-4">
                      <label className="form-label small mb-1">Hora</label>
                      <input className="form-control form-control-sm" value={String(slot.time ?? '')} onChange={(e) => update('time', e.target.value)} />
                    </div>
                    <div className="col-md-4">
                      <label className="form-label small mb-1" htmlFor={`plan-format-${index}`}>Formato</label>
                      <select id={`plan-format-${index}`} className="form-select form-select-sm" value={String(slot.content_type ?? '')} onChange={(e) => update('content_type', e.target.value)}>
                        {!PLAN_FORMATS.includes(String(slot.content_type ?? '')) && <option value={String(slot.content_type ?? '')}>{formatLabel(String(slot.content_type ?? ''))}</option>}
                        {PLAN_FORMATS.map((f) => (
                          <option key={f} value={f}>{formatLabel(f)}</option>
                        ))}
                      </select>
                    </div>
                    <div className="col-md-6">
                      <label className="form-label small mb-1">Tema</label>
                      <input className="form-control form-control-sm" value={String(slot.topic ?? '')} onChange={(e) => update('topic', e.target.value)} />
                    </div>
                    <div className="col-md-6">
                      <label className="form-label small mb-1">Pilar</label>
                      <input className="form-control form-control-sm" value={String(slot.pillar ?? '')} onChange={(e) => update('pillar', e.target.value)} />
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
        );
      })()}

      {isRapid && gateStep && (
        <div className="mt-3">
          <h4 className="h6 mb-2 text-dark">Ángulo elegido</h4>
          {(((gateStep.payload?.best as Record<string, unknown>[]) ?? [])).length === 0 ? (
            <p className="small text-muted mb-0">El panel aún no ha generado candidatos.</p>
          ) : (
            <div className="d-flex flex-column gap-2">
              {((gateStep.payload?.best as Record<string, unknown>[]) ?? []).map((candidate, index) => {
                const panel = (candidate.panel ?? {}) as { score?: number | null; comment?: string | null };
                return (
                  <label key={index} className={`border rounded p-2 d-flex gap-2 ${chosenAngle === index ? 'studio-fabrication-zone__angle--selected' : ''}`}>
                    <input
                      type="radio"
                      name="rapid-angle"
                      className="form-check-input mt-0"
                      checked={chosenAngle === index}
                      onChange={() => setChosenAngle(index)}
                    />
                    <span className="small text-dark flex-grow-1">
                      <strong>{formatLabel(String(candidate.format ?? ''))}</strong>: {String(candidate.angle ?? '')}
                      {panel.score != null && ` · Panel: ${panel.score}/10`}
                    </span>
                    {panel.comment && <span className="small text-muted d-block">{String(panel.comment)}</span>}
                  </label>
                );
              })}
            </div>
          )}
        </div>
      )}
    </section>
  );
};
