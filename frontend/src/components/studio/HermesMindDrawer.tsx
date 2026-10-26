import React, { useEffect, useState } from 'react';
import { apiClient, ApiError } from '../../api/client';
import { workshopsApi } from '../../api/workshops';
import { useAuth } from '../../context/AuthContext';
import { ExpedienteCard } from '../hermes-mind/expedientes/ExpedienteCard';
import type { BrandRule, DecisionDetail, Source } from '../hermes-mind/shared/types';
import type { WorkshopType } from '../../types';
import { WORKSHOP_LABELS } from './studioLabels';
import './HermesMindDrawer.css';

/** Qué abre el Drawer: las decisiones de un subpaso o pieza y, si las hay, sus acciones */
export interface DrawerTarget {
  decisionIds: number[];
  /** Taller de la línea: las correcciones quedan como regla de ese taller (AD-11) */
  workshopType?: WorkshopType | null;
  substepId?: number | null;
  panelOpinion?: string | null;
  failure?: { message: string; stepLabel: string } | null;
  onRetry?: () => void;
  /** "Regenerar esta pieza" tras corregir a Hermes; recibe la corrección como indicación */
  onRegenerate?: (instructions: string) => void;
}

export interface HermesMindDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  target: DrawerTarget | null;
}

interface Influence {
  id?: number;
  title?: string;
}

const MAX_DECISIONS = 10;

const humanizeRuleType = (t: string): string =>
  t.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());

const ruleScope = (rule: BrandRule): string =>
  rule.workshop_type
    ? WORKSHOP_LABELS[rule.workshop_type as WorkshopType] ?? rule.workshop_type
    : 'Global';

const sourcesFor = (detail: DecisionDetail): Source[] => [
  { key: 'strategy', label: 'Estrategia', kind: 'strategy', count: 0 },
  ...(detail.decision.campaign_label
    ? [{ key: 'campaign', label: 'Campaña', kind: 'campaign' as const, count: 0 }]
    : []),
  ...detail.applied_rules.map((r) => ({
    key: `rule:${r.id}`,
    label: `${humanizeRuleType(r.rule_type)} · ${ruleScope(r)}`,
    kind: 'rule' as const,
    count: 0,
  })),
];

const influencesOf = (detail: DecisionDetail, key: 'lessons' | 'directives'): Influence[] => {
  const influences = detail.decision.tool_args?.influences as Record<string, Influence[]> | undefined;
  return Array.isArray(influences?.[key]) ? influences[key] : [];
};

export const HermesMindDrawer: React.FC<HermesMindDrawerProps> = ({
  isOpen,
  onClose,
  target,
}) => {
  const { token } = useAuth();
  const [details, setDetails] = useState<DecisionDetail[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [correction, setCorrection] = useState('');
  const [overriding, setOverriding] = useState(false);
  const [overriddenText, setOverriddenText] = useState<string | null>(null);

  const decisionKey = (target?.decisionIds ?? []).join(',');

  useEffect(() => {
    setDetails([]);
    setSelectedId(null);
    setError(null);
    setCorrection('');
    setOverriddenText(null);
    if (!isOpen || !decisionKey) return;
    const ids = decisionKey.split(',').map(Number).slice(0, MAX_DECISIONS);
    const controller = new AbortController();
    setLoading(true);
    Promise.all(
      ids.map((id) => apiClient.get<DecisionDetail>(`/api/agent/decisions/${id}`, { signal: controller.signal }))
    )
      .then((loaded) => {
        setDetails(loaded);
        setSelectedId(loaded[0]?.decision.id ?? null);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError('No se pudieron cargar las decisiones de Hermes.');
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [isOpen, decisionKey]);

  if (!isOpen || !target) return null;

  const workshopType = target.workshopType ?? null;
  const selected = details.find((d) => d.decision.id === selectedId) ?? null;
  const globalRules = selected?.applied_rules.filter((r) => !r.workshop_type) ?? [];
  const workshopRules = selected?.applied_rules.filter((r) => r.workshop_type) ?? [];
  const lessons = selected ? influencesOf(selected, 'lessons') : [];
  const directives = selected ? influencesOf(selected, 'directives') : [];

  const handleOverride = async () => {
    if (!selected || !correction.trim()) return;
    setOverriding(true);
    setError(null);
    try {
      await workshopsApi.overrideDecision(selected.decision.id, correction.trim(), workshopType ?? undefined);
      setOverriddenText(correction.trim());
      setDetails((current) =>
        current.map((d) =>
          d.decision.id === selected.decision.id ? { ...d, decision: { ...d.decision, status: 'overridden' } } : d
        )
      );
      setCorrection('');
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'No se pudo registrar la corrección.');
    } finally {
      setOverriding(false);
    }
  };

  return (
    <>
      <div className="hermes-mind-drawer__backdrop d-block d-xl-none" onClick={onClose} aria-hidden="true" />
      <aside className="hermes-mind-drawer hermes-mind-drawer--open" aria-label="Hermes Mind Drawer">
        <button
          type="button"
          className="hermes-mind-drawer__handle d-md-none"
          aria-label="Cerrar panel"
          onClick={onClose}
        />
        <div className="hermes-mind-drawer__header">
          <div>
            <h3 className="h6 mb-0 text-dark">Hermes Mind</h3>
            <span className="text-muted small">
              {workshopType ? `Taller: ${WORKSHOP_LABELS[workshopType]}` : 'Razonamiento y lecciones'}
            </span>
          </div>
          <button type="button" className="btn-close" aria-label="Cerrar" onClick={onClose} />
        </div>

        <div className="hermes-mind-drawer__body">
          {target.failure && (
            <div className="alert alert-danger" role="alert">
              <h4 className="h6 alert-heading mb-1">Qué falló en «{target.failure.stepLabel}»</h4>
              <p className="small mb-2">{target.failure.message}</p>
              {target.onRetry && (
                <button
                  type="button"
                  className="btn btn-sm btn-danger"
                  onClick={() => {
                    target.onRetry?.();
                    onClose();
                  }}
                >
                  Reintentar
                </button>
              )}
            </div>
          )}

          {error && <div className="alert alert-danger py-2 small">{error}</div>}
          {loading && <p className="text-muted small">Cargando decisiones…</p>}
          {!loading && !error && target.decisionIds.length === 0 && !target.failure && (
            <p className="text-muted small">Este paso no registró decisiones de Hermes.</p>
          )}

          {details.length > 1 && (
            <div className="hermes-mind-drawer__list mb-3" aria-label="Decisiones del paso">
              {details.map((d) => (
                <div
                  key={d.decision.id}
                  className={`hermes-mind-drawer__item${d.decision.id === selectedId ? ' hermes-mind-drawer__item--selected' : ''}`}
                >
                  <ExpedienteCard
                    decision={d.decision}
                    sources={sourcesFor(d)}
                    token={token}
                    selected={false}
                    onSelect={setSelectedId}
                  />
                </div>
              ))}
            </div>
          )}

          {selected && (
            <div className="hermes-mind-drawer__detail">
              {details.length === 1 && (
                <ExpedienteCard
                  decision={selected.decision}
                  sources={sourcesFor(selected)}
                  token={token}
                  selected={false}
                  onSelect={setSelectedId}
                />
              )}

              <section className="hermes-mind-drawer__section">
                <h4 className="small fw-bold text-dark mb-1">
                  Confianza: {Math.round(selected.decision.confidence_score * 100)} %
                </h4>
                <p className="small mb-0">{selected.decision.rationale}</p>
              </section>

              {target.panelOpinion && (
                <section className="hermes-mind-drawer__section">
                  <h4 className="small fw-bold text-dark mb-1">Opinión del panel de audiencia</h4>
                  <p className="small mb-0">{target.panelOpinion}</p>
                </section>
              )}

              <section className="hermes-mind-drawer__section">
                <h4 className="small fw-bold text-dark mb-1">Reglas aplicadas</h4>
                {selected.applied_rules.length === 0 ? (
                  <p className="small text-muted mb-0">Sin reglas de marca.</p>
                ) : (
                  <ul className="small mb-0">
                    {globalRules.map((r) => (
                      <li key={r.id}>
                        <span className="badge bg-light text-dark border me-1">Global</span>
                        {r.rule_text}
                      </li>
                    ))}
                    {workshopRules.map((r) => (
                      <li key={r.id}>
                        <span className="badge bg-info-subtle text-info-emphasis me-1">{ruleScope(r)}</span>
                        {r.rule_text}
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              {(lessons.length > 0 || directives.length > 0) && (
                <section className="hermes-mind-drawer__section">
                  <h4 className="small fw-bold text-dark mb-1">Influencias</h4>
                  <ul className="small mb-0">
                    {lessons.map((l) => (
                      <li key={`lesson-${l.id}`}>
                        <span className="badge bg-light text-dark border me-1">Lección</span>
                        {l.title}
                      </li>
                    ))}
                    {directives.map((d) => (
                      <li key={`directive-${d.id}`}>
                        <span className="badge bg-light text-dark border me-1">Directiva</span>
                        {d.title}
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <section className="hermes-mind-drawer__section">
                <h4 className="small fw-bold text-dark mb-1">Corregir a Hermes</h4>
                {overriddenText ? (
                  <div className="alert alert-success py-2 small mb-0" role="status">
                    Corrección registrada
                    {workshopType ? ` como regla del taller ${WORKSHOP_LABELS[workshopType]}` : ''}.
                    {target.onRegenerate && (
                      <button
                        type="button"
                        className="btn btn-sm btn-outline-primary w-100 mt-2"
                        onClick={() => {
                          target.onRegenerate?.(overriddenText);
                          onClose();
                        }}
                      >
                        Regenerar esta pieza
                      </button>
                    )}
                  </div>
                ) : selected.decision.status === 'overridden' ? (
                  <p className="small text-muted mb-0">Esta decisión ya fue corregida.</p>
                ) : (
                  <>
                    <textarea
                      className="form-control form-control-sm mb-2"
                      rows={3}
                      maxLength={500}
                      placeholder="¿Qué debería haber hecho Hermes?"
                      aria-label="Corrección para Hermes"
                      value={correction}
                      onChange={(e) => setCorrection(e.target.value)}
                    />
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      onClick={() => void handleOverride()}
                      disabled={overriding || !correction.trim()}
                    >
                      Corregir a Hermes
                    </button>
                  </>
                )}
              </section>
            </div>
          )}
        </div>
      </aside>
    </>
  );
};
