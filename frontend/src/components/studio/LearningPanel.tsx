import React, { useCallback, useEffect, useState } from 'react';
import { ApiError } from '../../api/client';
import { strategyApi } from '../../api/strategy';
import { workshopsApi } from '../../api/workshops';
import type { PerformanceInsight } from '../../types';
import './LearningPanel.css';

export interface PerformanceInsightItem {
  id: number;
  account_id: number;
  insight_type: string;
  insight_key: string;
  title: string;
  summary: string;
  confidence_score: number;
  sample_size?: number;
  metrics_payload?: Record<string, unknown>;
  generated_at: string;
  expires_at?: string | null;
}

export interface SuggestionItem {
  id: number;
  decision_type: string;
  confidence_score?: number;
  rationale: string | null;
  status: string;
  tool_args?: Record<string, unknown> | null;
}

export interface DecisionItem {
  id: number;
  decision_type: string;
  confidence_score: number;
  rationale: string;
  status: string;
  factory?: string;
  previous_value?: unknown;
  applied_rule_ids?: string[];
  created_at: string;
  tool_args?: Record<string, unknown>;
}

export interface LearningPanelProps {
  accountId?: number;
  station?: 'input' | 'fabrication' | 'review' | 'destination';
  onRefresh?: () => void;
}

export const LearningPanel: React.FC<LearningPanelProps> = ({
  accountId,
  station = 'input',
  onRefresh,
}) => {
  const [insights, setInsights] = useState<PerformanceInsightItem[]>([]);
  const [suggestions, setSuggestions] = useState<SuggestionItem[]>([]);
  const [decisions, setDecisions] = useState<DecisionItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    if (accountId == null) return;
    setLoading(true);
    setError(null);
    try {
      if (station === 'input' || station === 'fabrication') {
        const list = await workshopsApi.getPerformanceInsights(accountId);
        setInsights(list.filter((i) => i.insight_type !== 'algorithm_directive'));
      } else if (station === 'review') {
        const list = await strategyApi.listPendingSuggestions(accountId);
        setSuggestions(list as SuggestionItem[]);
      } else if (station === 'destination') {
        const [insightsRes, decisionsRes] = await Promise.all([
          workshopsApi.getPerformanceInsights(accountId).catch(() => [] as PerformanceInsight[]),
          workshopsApi.listMindDecisions(accountId, { factory: 'learning', limit: 20 }).catch(() => ({ data: [] as DecisionItem[], meta: { total: 0, limit: 20 } })),
        ]);
        setInsights(insightsRes.filter((i) => i.insight_type !== 'algorithm_directive'));

        const decList = (decisionsRes.data ?? []) as DecisionItem[];
        setDecisions(decList.filter((d) => d.factory === 'learning' && d.status === 'auto_applied'));
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError('No se han podido cargar los datos de Aprendizaje. Vuelve a intentarlo.');
      }
    } finally {
      setLoading(false);
    }
  }, [accountId, station]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleDismissInsight = async (id: number) => {
    setError(null);
    try {
      await workshopsApi.dismissPerformanceInsight(id);
      setInsights((prev) => prev.filter((i) => i.id !== id));
      onRefresh?.();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError('No se ha podido descartar la lección. Vuelve a intentarlo.');
      }
    }
  };

  const handleAcceptSuggestion = async (id: number) => {
    setError(null);
    try {
      await strategyApi.acceptSuggestion(id);
      setSuggestions((prev) => prev.filter((s) => s.id !== id));
      onRefresh?.();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError('No se ha podido aceptar la sugerencia. Vuelve a intentarlo.');
      }
    }
  };

  const handleDismissSuggestion = async (id: number) => {
    setError(null);
    try {
      await strategyApi.dismissSuggestion(id);
      setSuggestions((prev) => prev.filter((s) => s.id !== id));
      onRefresh?.();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else {
        setError('No se ha podido descartar la sugerencia. Vuelve a intentarlo.');
      }
    }
  };

  const handleRevertDecision = async (id: number) => {
    setError(null);
    try {
      await workshopsApi.revertAutoTuning(id);
      setDecisions((prev) => prev.filter((d) => d.id !== id));
      onRefresh?.();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.detail);
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError('No se ha podido revertir el ajuste. Vuelve a intentarlo.');
      }
    }
  };

  // Cálculos para la estación Entrada
  const sampleSizes = insights.map((i) => {
    const mp = i.metrics_payload as { sample_size?: number } | undefined;
    return mp?.sample_size ?? i.sample_size ?? 0;
  });
  const totalAnalyzed = sampleSizes.length > 0 ? Math.max(...sampleSizes) : 0;
  const timestamps = insights
    .map((i) => (i.generated_at ? new Date(i.generated_at).getTime() : NaN))
    .filter((t) => !Number.isNaN(t));
  const latestTimestamp = timestamps.length > 0 ? Math.max(...timestamps) : null;
  const formattedLatestDate = latestTimestamp
    ? new Date(latestTimestamp).toLocaleDateString('es-ES', {
        day: '2-digit',
        month: '2-digit',
        year: 'numeric',
      })
    : null;

  return (
    <div className="learning-panel" data-testid="learning-panel">
      {error && (
        <div className="alert alert-danger py-2 px-3 small mb-3" role="alert">
          {error}
        </div>
      )}

      {loading && <p className="text-muted small">Cargando datos de Aprendizaje...</p>}

      {/* ESTACIÓN ENTRADA */}
      {station === 'input' && (
        <div className="learning-section learning-section--input">
          <div className="learning-header mb-3">
            <h4 className="learning-title">Métricas de tus publicaciones</h4>
            <p className="learning-subtitle text-muted small">
              Publicaciones analizadas (publicadas entre 72 h y 90 d con métricas consolidadas)
            </p>
          </div>
          <div className="card p-3 mb-3 learning-panel__stat-card border-0">
            <div className="d-flex align-items-center gap-3">
              <div className="learning-stat-icon">
                <i className="bi bi-bar-chart-line fs-3 text-primary" />
              </div>
              <div>
                <div className="fs-5 fw-bold">{totalAnalyzed} publicaciones analizadas</div>
                <div className="text-muted small">
                  Último cálculo: {formattedLatestDate ?? 'Pendiente'}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ESTACIÓN FÁBRICA */}
      {station === 'fabrication' && (
        <div className="learning-section learning-section--fabrication">
          <div className="learning-header mb-3">
            <h4 className="learning-title">Lecciones vigentes</h4>
            <p className="learning-subtitle text-muted small">
              Patrones aprendidos con evidencia estadística de tu cuenta
            </p>
          </div>
          {insights.length === 0 && !loading && (
            <p className="text-muted small">No hay lecciones vigentes por el momento.</p>
          )}
          <div className="d-flex flex-column gap-3">
            {insights.map((insight) => {
              const confidencePercent = Math.round((insight.confidence_score ?? 0) * 100);
              const sampleSize =
                (insight.metrics_payload as { sample_size?: number } | undefined)?.sample_size ??
                insight.sample_size;
              const expiryDate =
                insight.expires_at && !isNaN(new Date(insight.expires_at).getTime())
                  ? new Date(insight.expires_at).toLocaleDateString('es-ES', {
                      day: '2-digit',
                      month: '2-digit',
                      year: 'numeric',
                    })
                  : null;
              return (
                <div key={insight.id} className="card p-3 border">
                  <div className="d-flex justify-content-between align-items-start gap-2 mb-2">
                    <h5 className="fs-6 fw-semibold mb-0">{insight.title}</h5>
                    <span className="badge bg-primary-subtle text-primary border border-primary-subtle">
                      {confidencePercent}% confianza
                    </span>
                  </div>
                  {insight.summary && <p className="small text-muted mb-2">{insight.summary}</p>}
                  <div className="d-flex justify-content-between align-items-center small text-muted">
                    <span>{sampleSize ? `${sampleSize} posts analizados` : ''}</span>
                    <span>{expiryDate ? `Caduca el ${expiryDate}` : ''}</span>
                  </div>
                  <div className="d-flex justify-content-end mt-2">
                    <button
                      type="button"
                      className="btn btn-sm studio-btn-secondary"
                      onClick={() => void handleDismissInsight(insight.id)}
                    >
                      Descartar
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* ESTACIÓN REVISIÓN */}
      {station === 'review' && (
        <div className="learning-section learning-section--review">
          <div className="learning-header mb-3">
            <h4 className="learning-title">Sugerencias pendientes</h4>
            <p className="learning-subtitle text-muted small">
              Cambios sugeridos en horarios y mezcla de formatos según lo aprendido
            </p>
          </div>
          {suggestions.length === 0 && !loading && (
            <p className="text-muted small">No hay sugerencias pendientes de revisión.</p>
          )}
          <div className="d-flex flex-column gap-3">
            {suggestions.map((suggestion) => (
              <div key={suggestion.id} className="card p-3 border">
                <div className="d-flex justify-content-between align-items-start gap-2 mb-2">
                  <p className="mb-0 fw-medium small">{suggestion.rationale}</p>
                  <span className="badge bg-secondary-subtle text-secondary small">
                    {Math.round(((suggestion.confidence_score ?? 0) * 100))}%
                  </span>
                </div>
                <div className="d-flex justify-content-end gap-2 mt-2">
                  <button
                    type="button"
                    className="btn btn-sm studio-btn-secondary"
                    onClick={() => void handleDismissSuggestion(suggestion.id)}
                  >
                    Descartar
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    onClick={() => void handleAcceptSuggestion(suggestion.id)}
                  >
                    Aceptar
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ESTACIÓN DESTINO */}
      {station === 'destination' && (
        <div className="learning-section learning-section--destination">
          <div className="learning-header mb-3">
            <h4 className="learning-title">Ajustes aplicados</h4>
            <p className="learning-subtitle text-muted small">
              Ajustes automáticos aplicados en tu estrategia por auto-tuning
            </p>
          </div>
          {decisions.length === 0 && !loading && (
            <p className="text-muted small">No hay ajustes aplicados recientemente.</p>
          )}
          <div className="d-flex flex-column gap-3 mb-4">
            {decisions.map((decision) => (
              <div key={decision.id} className="card p-3 border">
                <div className="d-flex justify-content-between align-items-start gap-2 mb-2">
                  <p className="mb-0 fw-medium small">{decision.rationale}</p>
                  <span className="badge bg-success-subtle text-success small">
                    Auto-aplicado ({Math.round((decision.confidence_score ?? 0) * 100)}%)
                  </span>
                </div>
                <div className="d-flex justify-content-end mt-2">
                  <button
                    type="button"
                    className="btn btn-sm btn-outline-warning"
                    onClick={() => void handleRevertDecision(decision.id)}
                  >
                    Revertir
                  </button>
                </div>
              </div>
            ))}
          </div>

          {insights.length > 0 && (
            <div className="learning-active-lessons mt-4">
              <h5 className="fs-6 fw-bold mb-2">Lecciones en uso por las fábricas</h5>
              <div className="d-flex flex-wrap gap-2">
                {insights.map((ins) => (
                  <span key={ins.id} className="badge learning-panel__lesson-chip p-2 small">
                    <i className="bi bi-check2 text-success me-1" />
                    {ins.title}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
