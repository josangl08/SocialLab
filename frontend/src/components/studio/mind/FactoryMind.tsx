import React, { useEffect, useRef, useState } from 'react';
import { apiClient, ApiError } from '../../../api/client';
import { workshopsApi } from '../../../api/workshops';
import { DecisionOrbit } from './DecisionOrbit';
import { ExpedienteCard } from './ExpedienteCard';
import { WORKSHOP_LABELS } from '../studioLabels';
import { type BrandRule, type DecisionSummary, isSuggestion } from './types';
import type { FactoryMindSummary, FactoryType } from '../../../types';
import './FactoryMind.css';

type InfluenceItem = { id: number | string; title?: string | null } | number | string;

function formatWeekHeader(dateStr: string): string {
  const parts = dateStr.split('-');
  if (parts.length === 3) {
    const d = parseInt(parts[2], 10);
    const m = parseInt(parts[1], 10);
    const months = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
    if (m >= 1 && m <= 12) {
      return `Semana del ${d} ${months[m - 1]}`;
    }
  }
  return `Semana del ${dateStr}`;
}

interface Influences {
  directives?: InfluenceItem[];
  lessons?: InfluenceItem[];
}

const influenceKey = (item: InfluenceItem): number | string =>
  typeof item === 'object' ? item.id : item;
const influenceLabel = (item: InfluenceItem): number | string =>
  typeof item === 'object' ? (item.title?.trim() || item.id) : item;

export interface DecisionRegenOptions {
  stepKey?: string;
  slotIndex?: number;
  customInstructions?: string;
  decision?: DecisionSummary;
}

export interface FactoryMindProps {
  accountId?: number;
  factory: FactoryType | string;
  decisions?: DecisionSummary[];
  rules?: BrandRule[];
  influences?: Influences;
  influence?: string;
  summary?: FactoryMindSummary | null;
  mindSummary?: FactoryMindSummary | null;
  selectedDecisionId?: number | null;
  onWidthChange?: (width: 'normal' | 'wide') => void;
  onRegeneratePiece?: (decisionId: number, options?: DecisionRegenOptions) => void;
  failure?: { message: string; step?: string; stepLabel?: string } | null;
  onBack?: () => void;
  previousStationLabel?: string;
  onRetry?: () => void;
  onRefresh?: () => void;
}

export const FactoryMind: React.FC<FactoryMindProps> = ({
  accountId,
  factory,
  decisions: propDecisions,
  rules: propRules,
  influences: propInfluences,
  influence,
  summary: propSummaryParam,
  mindSummary: propMindSummaryParam,
  selectedDecisionId: propSelectedDecisionId,
  onWidthChange,
  onRegeneratePiece,
  failure,
  onBack,
  previousStationLabel,
  onRetry,
}) => {
  const propSummary = propSummaryParam ?? propMindSummaryParam;
  const hasSummaryProp = propSummaryParam !== undefined || propMindSummaryParam !== undefined;

  const [decisions, setDecisions] = useState<DecisionSummary[]>(propDecisions ?? []);
  const [loading, setLoading] = useState<boolean>(!propDecisions && accountId != null);
  const [rules, setRules] = useState<BrandRule[]>(propRules ?? []);
  const [influences, setInfluences] = useState<Influences>(
    propInfluences ?? { directives: [], lessons: [] }
  );
  const [selectedId, setSelectedId] = useState<number | null>(propSelectedDecisionId ?? null);
  const [correctionText, setCorrectionText] = useState('');
  const [learnedRule, setLearnedRule] = useState<string | null>(null);
  const [revertError, setRevertError] = useState<string | null>(null);
  const [revertedId, setRevertedId] = useState<number | null>(null);
  const [deactivateError, setDeactivateError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const onWidthChangeRef = useRef(onWidthChange);

  useEffect(() => {
    onWidthChangeRef.current = onWidthChange;
  }, [onWidthChange]);

  useEffect(() => {
    if (propDecisions) {
      setDecisions(propDecisions);
      setLoading(false);
    }
  }, [propDecisions]);

  useEffect(() => {
    if (propRules) setRules(propRules);
  }, [propRules]);

  useEffect(() => {
    if (propInfluences) setInfluences(propInfluences);
    else if (propSummary?.influences) setInfluences(propSummary.influences);
  }, [propInfluences, propSummary]);

  useEffect(() => {
    if (propSelectedDecisionId !== undefined) {
      setSelectedId(propSelectedDecisionId);
      if (propSelectedDecisionId != null) {
        onWidthChangeRef.current?.('wide');
      }
    }
  }, [propSelectedDecisionId]);

  // Si no se pasaron como props, cargar datos reales de la API
  useEffect(() => {
    if (propDecisions && propRules && (propInfluences || hasSummaryProp)) {
      setLoading(false);
      return;
    }
    if (accountId == null) {
      setLoading(false);
      return;
    }
    if (!propDecisions) {
      setLoading(true);
    }
    let isCancelled = false;

    const decPromise = workshopsApi.listMindDecisions
      ? workshopsApi.listMindDecisions(accountId, { factory, ...(influence ? { influence } : {}) }).catch(() => null)
      : Promise.resolve(null);
    const mindPromise: Promise<Record<string, FactoryMindSummary>> = hasSummaryProp
      ? Promise.resolve(propSummary ? { [factory]: propSummary } : {})
      : workshopsApi.getMind
      ? workshopsApi.getMind(accountId).catch(() => ({}))
      : Promise.resolve({});
    const rulesPromise =
      !propRules && workshopsApi.listRules
        ? workshopsApi.listRules(accountId, factory).catch(() => null)
        : Promise.resolve(null);

    Promise.all([decPromise, mindPromise, rulesPromise])
      .then(([decRes, mindRes, rulesRes]) => {
        if (isCancelled) return;
        if (!propDecisions && decRes?.data) {
          setDecisions(decRes.data as DecisionSummary[]);
        }
        const mindSummary = propSummary ?? mindRes[factory];
        if (!propInfluences && mindSummary?.influences) {
          setInfluences(mindSummary.influences);
        }
        if (!propRules && rulesRes) {
          const rulesList = Array.isArray(rulesRes) ? rulesRes : (rulesRes as { data?: BrandRule[] })?.data ?? [];
          setRules(rulesList);
        }
      })
      .catch(() => {})
      .finally(() => {
        if (!isCancelled) {
          setLoading(false);
        }
      });

    return () => {
      isCancelled = true;
    };
  }, [accountId, factory, influence, propDecisions, propRules, propInfluences, propSummary, hasSummaryProp]);

  const currentIndex = decisions.findIndex((d) => d.id === selectedId);
  const selectedDecision = currentIndex >= 0 ? decisions[currentIndex] : null;

  const handleSelectDecision = (d: DecisionSummary) => {
    setSelectedId(d.id);
    setLearnedRule(null);
    setRevertError(null);
    onWidthChangeRef.current?.('wide');
  };

  const handleCloseDetail = () => {
    setSelectedId(null);
    setLearnedRule(null);
    setRevertError(null);
    onWidthChangeRef.current?.('normal');
  };

  const handlePrev = () => {
    if (currentIndex > 0) {
      const prev = decisions[currentIndex - 1];
      setSelectedId(prev.id);
      setLearnedRule(null);
      setRevertError(null);
    }
  };

  const handleNext = () => {
    if (currentIndex < decisions.length - 1) {
      const next = decisions[currentIndex + 1];
      setSelectedId(next.id);
      setLearnedRule(null);
      setRevertError(null);
    }
  };

  const handleDeactivateRule = async (ruleId: string | number) => {
    setDeactivateError(null);
    try {
      if (workshopsApi.deactivateRule) {
        await workshopsApi.deactivateRule(ruleId as number);
      } else {
        await apiClient.patch(`/api/agent/rules/${ruleId}`, { is_active: false });
      }
      setRules((curr) => curr.map((r) => (r.id === ruleId ? { ...r, is_active: false } : r)));
    } catch (err: unknown) {
      const msg =
        err instanceof ApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : 'Fallo al desactivar la regla';
      setDeactivateError(msg);
    }
  };

  const handleCorrect = async () => {
    if (!selectedDecision || !correctionText.trim()) return;
    setIsSubmitting(true);
    try {
      const res = await workshopsApi.overrideDecision(selectedDecision.id, {
        user_message: correctionText,
        workshop_type: factory,
      });
      if (res?.learned_rule) {
        setLearnedRule(res.learned_rule);
      } else {
        setLearnedRule(correctionText);
      }
      setCorrectionText('');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleRevert = async () => {
    if (!selectedDecision) return;
    setIsSubmitting(true);
    setRevertError(null);
    try {
      await apiClient.post(`/api/agent/decisions/${selectedDecision.id}/revert-auto-tuning`, {});
      const revertedDecisionId = selectedDecision.id;
      setDecisions((curr) =>
        curr.map((d) => (d.id === revertedDecisionId ? { ...d, status: 'overridden' } : d))
      );
      setRevertedId(revertedDecisionId);
    } catch (err) {
      if (err instanceof ApiError) {
        setRevertError(err.detail || err.message);
      } else if (err instanceof Error) {
        setRevertError(err.message);
      } else {
        setRevertError('No se pudo revertir el ajuste');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const groupedDecisions = React.useMemo(() => {
    const groups: { [key: string]: DecisionSummary[] } = {};
    const order: string[] = [];

    for (const d of decisions) {
      const key = d.proposal_week_start || '';
      if (!groups[key]) {
        groups[key] = [];
        order.push(key);
      }
      groups[key].push(d);
    }

    return order.map((key) => {
      const items = [...groups[key]].sort((a, b) => {
        const aLow =
          a.confidence_score !== undefined && a.confidence_score !== null && a.confidence_score < 0.60
            ? 0
            : 1;
        const bLow =
          b.confidence_score !== undefined && b.confidence_score !== null && b.confidence_score < 0.60
            ? 0
            : 1;
        if (aLow !== bLow) return aLow - bLow;
        return 0;
      });

      const title = key ? formatWeekHeader(key) : null;
      return { key, title, items };
    });
  }, [decisions]);

  return (
    <div className="factory-mind">
      {onBack && previousStationLabel && (
        <button
          type="button"
          className="btn btn-sm btn-outline-secondary align-self-start mb-2"
          onClick={onBack}
        >
          ← Volver a {previousStationLabel}
        </button>
      )}

      {failure && (
        <div className="alert alert-danger d-flex align-items-center justify-content-between mb-3" role="alert">
          <span>{failure.message}</span>
          {onRetry && (
            <button
              type="button"
              className="btn btn-sm btn-outline-danger ms-3"
              onClick={onRetry}
            >
              Reintentar
            </button>
          )}
        </div>
      )}

      {selectedDecision && (
        <div className="factory-mind__detail">
          <div className="factory-mind__nav mb-3">
            <button
              type="button"
              className="btn btn-sm btn-outline-light"
              onClick={handleCloseDetail}
            >
              Volver a lista
            </button>
            <div className="btn-group">
              <button
                type="button"
                className="btn btn-sm btn-outline-light"
                aria-label="Anterior"
                onClick={handlePrev}
                disabled={currentIndex <= 0}
              >
                ←
              </button>
              <button
                type="button"
                className="btn btn-sm btn-outline-light"
                aria-label="Siguiente"
                onClick={handleNext}
                disabled={currentIndex >= decisions.length - 1}
              >
                →
              </button>
            </div>
          </div>

          <DecisionOrbit decision={selectedDecision} accountId={accountId} />

          <div className="factory-mind__actions mt-3">
            {selectedDecision.status === 'auto_applied' ? (
              <div>
                <button
                  type="button"
                  className="btn btn-outline-warning btn-sm"
                  onClick={handleRevert}
                  disabled={isSubmitting}
                >
                  Revertir
                </button>
                {revertError && (
                  <div className="alert alert-warning py-2 mt-2 mb-0 small" role="alert">
                    {revertError}
                  </div>
                )}
              </div>
            ) : isSuggestion(selectedDecision) ? (
              revertedId === selectedDecision.id && (
                <p className="small text-success mb-0" role="status">
                  Ajuste revertido.
                </p>
              )
            ) : (
              <div>
                <div className="input-group input-group-sm mb-2">
                  <input
                    type="text"
                    className="form-control"
                    placeholder="Escribe qué corregir a Hermes..."
                    value={correctionText}
                    onChange={(e) => setCorrectionText(e.target.value)}
                    disabled={isSubmitting}
                  />
                  <button
                    type="button"
                    className="btn btn-dark"
                    onClick={handleCorrect}
                    disabled={isSubmitting || !correctionText.trim()}
                  >
                    Corregir a Hermes
                  </button>
                </div>

                {learnedRule && (
                  <div className="d-flex align-items-center justify-content-between p-2 rounded bg-success bg-opacity-10 border border-success border-opacity-25 mt-2">
                    <span className="small text-success">
                      Regla aprendida: <strong>{learnedRule}</strong>
                    </span>
                    {onRegeneratePiece && (
                      <button
                        type="button"
                        className="btn btn-sm btn-success"
                        onClick={() => {
                          const toolArgs = selectedDecision.tool_args as { step_key?: string; slot_index?: number } | undefined;
                          const opts: DecisionRegenOptions = {
                            stepKey: toolArgs?.step_key,
                            slotIndex: toolArgs?.slot_index,
                            customInstructions: learnedRule || undefined,
                            decision: selectedDecision,
                          };
                          if (onRegeneratePiece.length > 1) {
                            onRegeneratePiece(selectedDecision.id, opts);
                          } else {
                            onRegeneratePiece(selectedDecision.id);
                          }
                        }}
                      >
                        Regenerar esta pieza
                      </button>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      <section className="factory-mind__section">
        <h3 className="factory-mind__section-title">Decisiones recientes</h3>
        <div className="factory-mind__decisions-list">
          {loading ? (
            <div className="d-flex align-items-center gap-2 text-muted small py-2" role="status">
              <span className="spinner-border spinner-border-sm" aria-hidden="true" />
              <span>Cargando decisiones…</span>
            </div>
          ) : decisions.length === 0 ? (
            <p className="text-muted small mb-0">Sin decisiones registradas.</p>
          ) : (
            groupedDecisions.map((group) => (
              <React.Fragment key={group.key || 'default'}>
                {group.title && (
                  <h4 className="factory-mind__group-header">{group.title}</h4>
                )}
                {group.items.map((d) => (
                  <ExpedienteCard
                    key={d.id}
                    decision={d}
                    selected={d.id === selectedId}
                    onSelect={() => handleSelectDecision(d)}
                  />
                ))}
              </React.Fragment>
            ))
          )}
        </div>
      </section>

      <section className="factory-mind__section">
        <h3 className="factory-mind__section-title">Reglas aprendidas aquí</h3>
        {deactivateError && (
          <div className="alert alert-danger py-1 px-2 mb-2 small" role="alert">
            {deactivateError}
          </div>
        )}
        <div className="factory-mind__rules-list">
          {rules.length === 0 ? (
            <p className="text-muted small mb-0">No hay reglas específicas todavía.</p>
          ) : (
            rules.map((r) => {
              const workshopLabel = r.workshop_type
                ? (WORKSHOP_LABELS[r.workshop_type as keyof typeof WORKSHOP_LABELS] ?? r.workshop_type)
                : 'Global';
              return (
                <div key={r.id} className="factory-mind__rule-item">
                  <div className="d-flex align-items-center gap-2">
                    <span className="badge bg-secondary-subtle text-secondary border border-secondary-subtle small">
                      {workshopLabel}
                    </span>
                    <span>{r.rule_text}</span>
                  </div>
                  {r.is_active !== false && (
                    <button
                      type="button"
                      className="btn btn-sm btn-outline-danger py-0 px-2 small"
                      onClick={() => handleDeactivateRule(r.id)}
                    >
                      Desactivar
                    </button>
                  )}
                </div>
              );
            })
          )}
        </div>
      </section>

      <section className="factory-mind__section">
        <h3 className="factory-mind__section-title">Lo que la influye</h3>
        <div className="factory-mind__influences-list">
          {(influences.directives ?? []).map((dir) => (
            <div key={influenceKey(dir)} className="factory-mind__influence-item">
              <span>{influenceLabel(dir)}</span>
            </div>
          ))}
          {(influences.lessons ?? []).map((les) => (
            <div key={influenceKey(les)} className="factory-mind__influence-item">
              <span>{influenceLabel(les)}</span>
            </div>
          ))}
          {(!influences.directives || influences.directives.length === 0) &&
            (!influences.lessons || influences.lessons.length === 0) && (
              <p className="text-muted small mb-0">Sin influencias activas.</p>
            )}
        </div>
      </section>
    </div>
  );
};
