import React, { useCallback, useEffect, useState } from 'react';
import { workshopsApi } from '../../api/workshops';
import type { WorkshopSession, WorkshopStage } from '../../types';
import './RadarTray.css';

export interface RadarRecommendation {
  id: number;
  account_id: number;
  insight_type: string;
  insight_key: string;
  title: string;
  summary: string;
  status: 'pending' | 'approved' | 'discarded' | 'superseded';
  category?: 'horarios' | 'formatos' | 'estilo' | 'temas' | 'descripciones';
  fit?: 'encaja' | 'neutral' | 'choca';
  fit_reason?: string;
  action?: {
    type: 'context' | 'strategy' | 'idea';
    workshops?: string[];
    patch?: Record<string, unknown>;
  };
  relation?: 'sustituye' | 'suma' | null;
  related_insight_id?: number | null;
  related_title?: string | null;
  sources?: Array<{ title?: string; domain?: string; url?: string }>;
  decision_id?: number | null;
  created_at?: string;
}

export interface RadarTrayProps {
  accountId?: number;
  station?: WorkshopStage | 'review' | 'destination';
  mode?: 'review' | 'destination';
  onChain?: (target: string, recommendationId?: number) => void;
  onRefresh?: () => void;
  referencesStatus?: 'none' | 'ok' | 'partial' | 'unavailable' | string;
  referencesNote?: string | null;
  session?: WorkshopSession | null;
}

const FIT_LABELS: Record<string, { label: string; badgeClass: string }> = {
  encaja: { label: 'Encaja', badgeClass: 'radar-rec__fit--ok' },
  neutral: { label: 'Neutral', badgeClass: 'radar-rec__fit--neutral' },
  choca: { label: 'Conflicto', badgeClass: 'radar-rec__fit--conflict' },
};

function isSafeHttpUrl(raw?: string): raw is string {
  if (!raw) return false;
  const trimmed = raw.trim();
  if (!/^https?:\/\//i.test(trimmed)) return false;
  try {
    new URL(trimmed);
    return true;
  } catch {
    return false;
  }
}

export const RadarTray: React.FC<RadarTrayProps> = ({
  accountId,
  station = 'review',
  mode,
  onChain,
  onRefresh,
  referencesStatus,
  referencesNote,
  session,
}) => {
  const [recommendations, setRecommendations] = useState<RadarRecommendation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [activeActionId, setActiveActionId] = useState<number | null>(null);

  const searchSubstep = session?.substeps?.find(
    (s) => s.step_key === 'search'
  );
  const searchPayload = (searchSubstep?.payload ?? {}) as Record<string, unknown>;
  const effectiveStatus = (referencesStatus ?? (searchPayload.references_status as string | undefined))?.toLowerCase().trim();
  const effectiveNote = referencesNote ?? (searchPayload.references_note as string | undefined | null) ?? null;

  const activeStation = mode ?? (station === 'destination' ? 'destination' : 'review');
  const isDestination = activeStation === 'destination';

  const loadRecommendations = useCallback(async () => {
    if (accountId == null) return;
    setLoading(true);
    setError(null);
    try {
      const data = await workshopsApi.listRadarRecommendations(
        accountId,
        isDestination ? 'approved' : 'pending'
      );
      setRecommendations(data);
    } catch {
      setError('No se han podido cargar las recomendaciones del Radar. Vuelve a intentarlo.');
    } finally {
      setLoading(false);
    }
  }, [accountId, isDestination]);

  useEffect(() => {
    void loadRecommendations();
  }, [loadRecommendations]);

  const handleApprove = async (id: number) => {
    setActiveActionId(id);
    setError(null);
    try {
      await workshopsApi.approveRadarRecommendation(id);
      setNotice('Recomendación aprobada.');
      setRecommendations((prev) => prev.filter((r) => r.id !== id));
      onRefresh?.();
    } catch {
      setError('No se ha podido aprobar la recomendación. Vuelve a intentarlo.');
    } finally {
      setActiveActionId(null);
    }
  };

  const handleDiscard = async (id: number) => {
    setActiveActionId(id);
    setError(null);
    try {
      await workshopsApi.discardRadarRecommendation(id);
      setNotice('Recomendación descartada.');
      setRecommendations((prev) => prev.filter((r) => r.id !== id));
      onRefresh?.();
    } catch {
      setError('No se ha podido descartar la recomendación. Vuelve a intentarlo.');
    } finally {
      setActiveActionId(null);
    }
  };

  const handleWithdraw = async (id: number) => {
    setActiveActionId(id);
    setError(null);
    try {
      await workshopsApi.withdrawRadarRecommendation(id);
      setNotice('Recomendación retirada.');
      setRecommendations((prev) => prev.filter((r) => r.id !== id));
      onRefresh?.();
    } catch {
      setError('No se ha podido retirar la recomendación. Vuelve a intentarlo.');
    } finally {
      setActiveActionId(null);
    }
  };

  const handleRevert = async (id: number, decisionId: number) => {
    setActiveActionId(id);
    setError(null);
    try {
      await workshopsApi.revertAutoTuning(decisionId);
      setNotice('Ajuste revertido.');
      setRecommendations((prev) => prev.filter((r) => r.id !== id));
      onRefresh?.();
    } catch (err: unknown) {
      if ((err as { status?: number })?.status === 409) {
        setError('La configuración cambió después de aplicar este ajuste. Revisa la estrategia actual.');
      } else {
        setError('No se ha podido revertir el ajuste. Vuelve a intentarlo.');
      }
    } finally {
      setActiveActionId(null);
    }
  };

  const handleFabricate = (id: number) => {
    onChain?.('rapid_reaction', id);
  };

  return (
    <div className="radar-tray" data-testid="radar-tray">
      {notice && (
        <div className="alert alert-success alert-dismissible fade show py-2 px-3 small" role="status">
          {notice}
          <button type="button" className="btn-close py-2" onClick={() => setNotice(null)} aria-label="Cerrar" />
        </div>
      )}

      {error && (
        <div className="alert alert-danger alert-dismissible fade show py-2 px-3 small" role="alert">
          {error}
          <button type="button" className="btn-close py-2" onClick={() => setError(null)} aria-label="Cerrar" />
        </div>
      )}

      {effectiveStatus === 'none' && (
        <div className="alert alert-info py-2 px-3 small d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3" role="status">
          <div>
            <i className="bi bi-info-circle me-2" />
            <span>Sin referentes configurados: el Radar sintetiza únicamente la investigación de tu nicho.</span>
          </div>
          <a
            href={`/strategy?account=${accountId}&tab=referentes`}
            className="alert-link text-nowrap ms-auto"
          >
            Estrategia → Referentes
          </a>
        </div>
      )}

      {effectiveStatus === 'unavailable' && (
        <div className="alert alert-warning py-2 px-3 small d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3" role="status">
          <div>
            <i className="bi bi-exclamation-triangle me-2" />
            <span>{effectiveNote || 'Business Discovery necesita la cuenta conectada con Facebook Login.'}</span>
          </div>
          <a
            href={`/strategy?account=${accountId}&tab=referentes`}
            className="alert-link text-nowrap ms-auto"
          >
            Estrategia → Referentes
          </a>
        </div>
      )}

      {effectiveStatus === 'partial' && (
        <div className="alert alert-warning py-2 px-3 small d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3" role="status">
          <div>
            <i className="bi bi-exclamation-circle me-2" />
            <span>{effectiveNote || 'Algunos referentes no pudieron consultarse.'}</span>
          </div>
          <a
            href={`/strategy?account=${accountId}&tab=referentes`}
            className="alert-link text-nowrap ms-auto"
          >
            Estrategia → Referentes
          </a>
        </div>
      )}

      {loading && (
        <div className="p-4 text-center text-muted">
          <span className="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true" />
          Cargando recomendaciones...
        </div>
      )}

      {!loading && recommendations.length === 0 && (
        <div className="radar-tray__empty p-4 text-center">
          <i className="bi bi-broadcast fs-3 d-block mb-2 text-secondary" />
          {isDestination
            ? 'No hay recomendaciones aprobadas en el Radar.'
            : 'No hay recomendaciones pendientes en la bandeja del Radar.'}
        </div>
      )}

      {!loading && recommendations.length > 0 && (
        <div className="radar-tray__list d-flex flex-column gap-3">
          {recommendations.map((rec) => {
            const fitInfo = rec.fit ? FIT_LABELS[rec.fit] : null;
            const isActing = activeActionId === rec.id;

            return (
              <article key={rec.id} className="radar-rec card p-3" data-testid={`radar-rec-${rec.id}`}>
                <div className="d-flex align-items-start justify-content-between gap-2 mb-2">
                  <div>
                    <div className="d-flex flex-wrap align-items-center gap-2 mb-1">
                      {rec.category && (
                        <span className="radar-rec__cat">
                          {rec.category.charAt(0).toUpperCase() + rec.category.slice(1)}
                        </span>
                      )}
                      {fitInfo && (
                        <span className={`radar-rec__fit ${fitInfo.badgeClass}`}>
                          {fitInfo.label}
                        </span>
                      )}
                    </div>
                    <h4 className="radar-rec__title fs-6 fw-bold mb-1">{rec.title}</h4>
                  </div>
                </div>

                <p className="radar-rec__summary text-muted small mb-2">{rec.summary}</p>

                {rec.fit_reason && (
                  <p className="radar-rec__fit-reason small text-secondary fst-italic mb-2">
                    {rec.fit_reason}
                  </p>
                )}

                {rec.relation && rec.related_title && (
                  <div className="radar-rec__relation small text-primary mb-2">
                    <i className="bi bi-arrow-return-right me-1" />
                    <strong>
                      {rec.relation === 'sustituye' ? 'Sustituye a: ' : 'Se suma a: '}
                    </strong>
                    <span>{rec.related_title}</span>
                  </div>
                )}

                {rec.sources && rec.sources.length > 0 && (
                  <div className="radar-rec__sources small mb-3">
                    <span className="text-muted me-1">Fuentes:</span>
                    {rec.sources.map((src, i) =>
                      isSafeHttpUrl(src.url) ? (
                        <a
                          key={src.url ?? i}
                          href={src.url.trim()}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="radar-rec__source text-decoration-none me-2"
                        >
                          <i className="bi bi-box-arrow-up-right me-1" style={{ fontSize: '0.75rem' }} />
                          {src.domain || src.title || src.url}
                        </a>
                      ) : (
                        <span key={src.url ?? i} className="radar-rec__source me-2">
                          {src.title || src.domain || src.url}
                        </span>
                      ),
                    )}
                  </div>
                )}

                <div className="radar-rec__actions d-flex flex-wrap align-items-center gap-2 mt-auto pt-2 border-top">
                  {!isDestination ? (
                    <>
                      <button
                        type="button"
                        className="btn btn-sm btn-dark px-3"
                        aria-label="Aprobar"
                        onClick={() => handleApprove(rec.id)}
                        disabled={isActing}
                      >
                        {isActing ? 'Aprobando...' : 'Aprobar'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm studio-btn-secondary px-3"
                        aria-label="Descartar"
                        onClick={() => handleDiscard(rec.id)}
                        disabled={isActing}
                      >
                        {isActing ? 'Descartando...' : 'Descartar'}
                      </button>
                    </>
                  ) : (
                    <>
                      {rec.action?.type === 'idea' && (
                        <button
                          type="button"
                          className="btn btn-sm btn-dark px-3"
                          aria-label="Fabricar"
                          onClick={() => handleFabricate(rec.id)}
                          disabled={isActing}
                        >
                          Fabricar
                        </button>
                      )}

                      {rec.action?.type === 'strategy' && rec.decision_id && (
                        <button
                          type="button"
                          className="btn btn-sm btn-outline-warning px-3"
                          aria-label="Revertir"
                          onClick={() => handleRevert(rec.id, rec.decision_id!)}
                          disabled={isActing}
                        >
                          {isActing ? 'Revirtiendo...' : 'Revertir'}
                        </button>
                      )}

                      {rec.action?.type !== 'strategy' && (
                        <button
                          type="button"
                          className="btn btn-sm studio-btn-danger px-3"
                          aria-label="Retirar"
                          onClick={() => handleWithdraw(rec.id)}
                          disabled={isActing}
                        >
                          {isActing ? 'Retirando...' : 'Retirar'}
                        </button>
                      )}
                    </>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
};
