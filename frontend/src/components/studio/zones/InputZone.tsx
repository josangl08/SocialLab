import React, { useEffect, useState } from 'react';
import { workshopsApi } from '../../../api/workshops';
import { SwipeFile } from '../SwipeFile';
import type { SwipeFileItem, WorkshopSession, WorkshopType } from '../../../types';
import type { WorkshopQueueItem } from '../../../api/workshops';
import { WORKSHOP_LABELS, sessionStatusLabel } from '../studioLabels';
import './InputZone.css';

export interface InputZoneProps {
  workshopType: WorkshopType;
  session?: WorkshopSession | null;
  onStart?: (input: Record<string, unknown>) => void;
  isLoading?: boolean;
  accountId?: number | null;
  onContinueQueued?: (sessionId: string) => void;
}

export const InputZone: React.FC<InputZoneProps> = ({
  workshopType,
  session,
  onStart,
  isLoading = false,
  accountId,
  onContinueQueued,
}) => {
  const [selectedInput, setSelectedInput] = useState<Record<string, unknown>>({});
  const [inputTopic, setInputTopic] = useState('');
  const handlePickSwipeItem = (item: SwipeFileItem) => {
    setSelectedInput({ source_post: item.hook_text, original_post_type: item.post_type ?? 'post' });
  };
  const topicLabel = workshopType === 'rapid_reaction' ? 'Enlace, texto o transcripción' : 'Idea para la secuencia';
  const needsTopic = workshopType === 'rapid_reaction' || workshopType === 'daily_stories';
  const [queueError, setQueueError] = useState<string | null>(null);
  const [queueBusy, setQueueBusy] = useState(false);
  const [queue, setQueue] = useState<WorkshopQueueItem[]>([]);
  useEffect(() => {
    if (workshopType !== 'repurposing_evergreen' || !accountId || typeof workshopsApi?.getQueue !== 'function') return;
    let cancelled = false;
    const res = workshopsApi.getQueue(accountId);
    if (res && typeof res.then === 'function') {
      res
        .then((items) => { if (!cancelled) setQueue(items.slice(0, 5)); })
        .catch(() => { if (!cancelled) setQueue([]); });
    }
    return () => { cancelled = true; };
  }, [accountId, workshopType]);
  const moveQueued = async (sessionId: string, direction: -1 | 1) => {
    setQueueBusy(true);
    setQueueError(null);
    try {
      const currentIndex = queue.findIndex((s) => s.id === sessionId);
      const target = currentIndex + direction;
      if (target < 0 || target >= queue.length || !accountId) return;
      await workshopsApi.patchQueue(sessionId, { position: target + 1 });
      setQueue(await workshopsApi.getQueue(accountId));
    } catch {
      setQueueError('No se pudo reordenar la cola.');
    } finally {
      setQueueBusy(false);
    }
  };
  const removeQueued = async (sessionId: string) => {
    setQueueBusy(true);
    setQueueError(null);
    try {
      await workshopsApi.patchQueue(sessionId, { remove: true });
      if (accountId) setQueue(await workshopsApi.getQueue(accountId));
    } catch {
      setQueueError('No se pudo quitar el candidato.');
    } finally {
      setQueueBusy(false);
    }
  };
  const handleStart = () => onStart?.(needsTopic ? { topic: inputTopic.trim() } : selectedInput);
  return (
    <section className="studio-input-zone p-3 bg-white rounded shadow-sm" aria-label="Zona de Entrada">
      <div className="studio-input-zone__header d-flex justify-content-between align-items-center">
        <div>
          <h3 className="h5 mb-1 text-dark">Entrada — {WORKSHOP_LABELS[workshopType]}</h3>
          <p className="text-muted small mb-0">Configura o revisa el material de partida del taller.</p>
        </div>
        {session && (
          <span className="badge bg-secondary" data-testid="input-zone-status">
            Estado: {sessionStatusLabel(session.status)}
          </span>
        )}
      </div>

      <div className="studio-input-zone__body">
        <div className="alert alert-light border text-muted">
          {workshopType === 'repurposing_evergreen' && session && (
            <>
              {session.trigger === 'queue' && (
                <p className="small text-muted mb-2">Candidato preseleccionado por la cola de Reciclaje.</p>
              )}
              <pre className="mb-0 small">{JSON.stringify(session.input, null, 2)}</pre>
            </>
          )}
          {workshopType === 'rapid_reaction' && !session && (
            <label className="d-block">
              <span className="form-label small mb-1 text-dark">{topicLabel}</span>
              <textarea
                className="form-control form-control-sm"
                rows={5}
                value={inputTopic}
                onChange={(e) => setInputTopic(e.target.value)}
                placeholder="Pega un enlace, texto o transcripción..."
              />
            </label>
          )}
          {workshopType === 'daily_stories' && !session && (
            <label className="d-block">
              <span className="form-label small mb-1 text-dark">{topicLabel}</span>
              <input
                className="form-control form-control-sm"
                value={inputTopic}
                onChange={(e) => setInputTopic(e.target.value)}
                placeholder="Vacío: usa el último post publicado"
              />
            </label>
          )}
          {workshopType === 'repurposing_evergreen' && accountId && !session && (
            <SwipeFile accountId={accountId} onPick={handlePickSwipeItem} />
          )}
          {workshopType !== 'repurposing_evergreen' && (
            session ? (
              <div>
                <p className="small text-muted mb-1">
                  <strong>Material de entrada:</strong>
                </p>
                {typeof session.input?.topic === 'string' && session.input.topic.trim() ? (
                  <p className="small text-dark mb-0 font-monospace bg-white p-2 border rounded">
                    {session.input.topic}
                  </p>
                ) : typeof session.input?.source_post === 'string' && session.input.source_post.trim() ? (
                  <p className="small text-dark mb-0 font-monospace bg-white p-2 border rounded">
                    {session.input.source_post}
                  </p>
                ) : session.input && Object.keys(session.input).length > 0 ? (
                  <pre className="mb-0 small bg-white p-2 border rounded">{JSON.stringify(session.input, null, 2)}</pre>
                ) : (
                  <p className="small text-muted mb-0">Material de partida del taller (sin parámetros adicionales).</p>
                )}
              </div>
            ) : (
              <p className="small text-muted mb-0">
                Este taller se inicia con su material programado o manual.
              </p>
            )
          )}
        </div>
      </div>

      {workshopType === 'repurposing_evergreen' && queue.length > 0 && onContinueQueued && (
        <div className="studio-input-zone__queue d-flex flex-column gap-2">
          <h4 className="h6 mb-0 text-dark">Cola de Reciclaje</h4>
          {queue.map((queued) => (
            <div key={queued.id} className="d-flex justify-content-between align-items-center gap-2 border rounded p-2">
              <span className="small text-muted text-truncate">
                {queued.input?.source_post ? String(queued.input.source_post) : 'Candidato'}
              </span>
              <div className="btn-group">
                <button type="button" className="btn btn-sm btn-outline-secondary" disabled={queueBusy} onClick={() => { void moveQueued(queued.id, -1); }} aria-label="Subir">↑</button>
                <button type="button" className="btn btn-sm btn-outline-secondary" disabled={queueBusy} onClick={() => { void moveQueued(queued.id, 1); }} aria-label="Bajar">↓</button>
                <button type="button" className="btn btn-sm btn-outline-danger" disabled={queueBusy} onClick={() => { void removeQueued(queued.id); }} aria-label="Quitar">×</button>
                <button type="button" className="btn btn-sm btn-outline-primary" disabled={queueBusy} onClick={() => onContinueQueued(queued.id)}>Continuar</button>
              </div>
            </div>
          ))}
          {queueError && <span className="text-danger small">{queueError}</span>}
        </div>
      )}

      {!session && onStart && (
        <div className="studio-input-zone__actions d-flex justify-content-end">
          <button
            type="button"
            className="btn btn-primary"
            onClick={handleStart}
            disabled={isLoading}
          >
            {isLoading ? 'Iniciando...' : 'Comenzar Fabricación'}
          </button>
          <button
            type="button"
            className="visually-hidden"
            onClick={handleStart}
            disabled={isLoading}
          >
            Comenzar
          </button>
        </div>
      )}
    </section>
  );
};
