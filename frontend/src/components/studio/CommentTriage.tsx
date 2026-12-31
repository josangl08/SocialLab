import React, { useState, useEffect } from 'react';
import { contentApi } from '../../api/content';
import type {
  CommentTriageItem,
  CommentTriageSource,
  CommentTriageUnavailableReason,
  StrategyMode,
} from '../../types';
import '../planner/PlannerKeys.css';
import './CommunityFold.css';
import './CommentTriage.css';

interface CommentTriageProps {
  postId: number;
  strategyMode?: StrategyMode;
}

const UNAVAILABLE_MESSAGES: Record<CommentTriageUnavailableReason, string> = {
  not_published: 'Este post aún no está publicado en Instagram, así que no tiene comentarios que leer.',
  story: 'Las Stories no tienen comentarios en Instagram: las respuestas llegan como mensajes directos.',
  collaboration: 'Este post es una colaboración publicada desde otra cuenta: Instagram solo deja leer los comentarios de los posts propios.',
  api_error: 'No se pudieron leer los comentarios de Instagram. Si vuelve a pasar, reconecta la cuenta desde Cuentas.',
};

const LABELS: Record<string, string> = {
  lead: 'Lead',
  question: 'Pregunta',
  objection: 'Objeción',
  support: 'Soporte',
  noise: 'Ruido',
};

export const CommentTriage: React.FC<CommentTriageProps> = ({ postId, strategyMode }) => {
  const [source, setSource] = useState<CommentTriageSource | null>(null);
  const [unavailableReason, setUnavailableReason] = useState<CommentTriageUnavailableReason>('api_error');
  const [comments, setComments] = useState<CommentTriageItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [retry, setRetry] = useState(0);

  // Manual paste state
  const [showManualPaste, setShowManualPaste] = useState<boolean>(false);
  const [manualInput, setManualInput] = useState<string>('');
  const [manualLoading, setManualLoading] = useState<boolean>(false);

  // Copy feedback tracking
  const [copiedId, setCopiedId] = useState<string | number | null>(null);

  useEffect(() => {
    let mounted = true;
    setLoading(true);
    setError(null);
    setLoadFailed(false);

    contentApi
      .getCommentsTriage(postId)
      .then((res) => {
        if (!mounted) return;
        setSource(res.source);
        setComments(res.comments || []);
        setUnavailableReason(res.unavailable_reason ?? 'api_error');
        if (res.source === 'unavailable') {
          setShowManualPaste(true);
        }
      })
      .catch(() => {
        if (!mounted) return;
        setLoadFailed(true);
        setSource(null);
      })
      .finally(() => {
        if (mounted) setLoading(false);
      });

    return () => {
      mounted = false;
    };
  }, [postId, retry]);

  const handleCopy = async (item: CommentTriageItem) => {
    try {
      await navigator.clipboard.writeText(item.suggested_reply);
      setCopiedId(item.id);
      setTimeout(() => {
        setCopiedId(null);
      }, 2000);
    } catch {
      // Fallback si falla el portapapeles
    }
  };

  const handleManualSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const lines = manualInput
      .split('\n')
      .map((l) => l.trim())
      .filter(Boolean);

    if (lines.length === 0) return;

    setManualLoading(true);
    setError(null);
    try {
      const res = await contentApi.triageManualComments({
        comments: lines,
        strategy_mode: strategyMode,
      });
      setSource(res.source);
      setComments(res.comments);
      setShowManualPaste(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se han podido analizar los comentarios pegados. Vuelve a intentarlo.');
    } finally {
      setManualLoading(false);
    }
  };

  const count = loading
    ? <span className="pdm-gh pdm-gh--short" aria-hidden="true" />
    : loadFailed
      ? 'No se han cargado'
      : source === 'unavailable'
        ? 'No disponibles'
        : comments.length === 0
          ? 'Sin comentarios'
          : `${comments.length} con respuesta sugerida`;

  return (
    <details className="cf" data-testid="comment-triage-panel">
      <summary>
        <h3>Comentarios</h3>
        <span className="cf-count">{count}</span>
      </summary>
      <div className="cf-body">
        <p className="cf-note">Las respuestas son sugerencias. Nada se publica solo en Instagram.</p>

        {loading && (
          <>
            <p className="visually-hidden" role="status">Consultando comentarios</p>
            {[0, 1].map(i => (
              <div key={i} className="cf-item" aria-hidden="true">
                <span className="pdm-gh pdm-gh--short" />
                <span className="pdm-gh" />
                <div className="cf-reply"><p><span className="pdm-gh" /></p></div>
              </div>
            ))}
          </>
        )}

        {loadFailed && (
          <div className="cf-error" role="alert">
            <span>No se han cargado los comentarios.</span>
            <button type="button" className="sl-key sl-key--sm" onClick={() => setRetry(r => r + 1)}>
              Reintentar
            </button>
          </div>
        )}

        {error && <div className="cf-error" role="alert">{error}</div>}

        {!loading && source === 'unavailable' && (
          <p data-testid="unavailable-notice">
            {UNAVAILABLE_MESSAGES[unavailableReason]} Puedes pegar los comentarios manualmente para
            analizarlos.
          </p>
        )}

        {!loading && !showManualPaste && source !== null && source !== 'unavailable' && comments.length === 0 && (
          <p>No se han encontrado comentarios en esta publicación.</p>
        )}

        {!loading && !showManualPaste && comments.length > 0 && (
          <div>
            {comments.map((item) => (
              <div key={item.id} className="cf-item" data-testid="triage-item">
                <span className="cf-who">
                  {item.username && <span>@{item.username}</span>}
                  <span className={`cf-tag${item.label === 'lead' ? ' cf-tag--lead' : ''}`}>
                    {LABELS[item.label] ?? item.label}
                  </span>
                </span>
                <p>{item.text}</p>
                <div className="cf-reply">
                  <p>{item.suggested_reply}</p>
                  <button
                    type="button"
                    className="sl-key sl-key--sm"
                    onClick={() => handleCopy(item)}
                    aria-label="Copiar respuesta sugerida"
                  >
                    {copiedId === item.id ? 'Copiado' : 'Copiar'}
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        {!loading && (showManualPaste || source === 'unavailable') && (
          <form onSubmit={handleManualSubmit} className="cf-body">
            <label className="cf-field">
              Pegar comentarios para analizar (uno por línea):
              <textarea
                className="cf-input"
                rows={4}
                placeholder="¿Cuánto cuesta el servicio?&#10;Excelente publicación, muy útil&#10;Me interesa contratarlo..."
                value={manualInput}
                onChange={(e) => setManualInput(e.target.value)}
              />
            </label>
            <button type="submit" className="sl-key sl-key--sm" disabled={manualLoading || !manualInput.trim()}>
              {manualLoading ? 'Analizando...' : 'Analizar comentarios'}
            </button>
          </form>
        )}

        {!loading && source !== 'unavailable' && (
          <button type="button" className="cf-link" onClick={() => setShowManualPaste(!showManualPaste)}>
            {showManualPaste ? 'Ver los comentarios de Instagram' : 'Pegar comentarios a mano'}
          </button>
        )}
      </div>
    </details>
  );
};

export default CommentTriage;
