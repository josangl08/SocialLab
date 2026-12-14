import React, { useEffect, useState } from 'react';
import { apiClient } from '../../../api/client';
import { workshopsApi } from '../../../api/workshops';
import { SwipeFile } from '../SwipeFile';
import type { ContentFormat, ShotItem, SwipeFileItem, WorkshopSession, WorkshopType } from '../../../types';
import type { WorkshopQueueItem } from '../../../api/workshops';
import { WORKSHOP_LABELS, sessionStatusLabel } from '../studioLabels';
import './InputZone.css';

interface EditorialCoverage {
  pieces: Record<string, number>;
  photos_needed: number;
  videos_needed: number;
  photos_available: number | null;
  videos_available: number | null;
  missing_photos: number | null;
  missing_videos: number | null;
}

interface EditorialInputPreview {
  week_start: string;
  week_end: string;
  pieces_per_week: number | null;
  mix: string;
  days: string[];
  free_slots: number;
  drive_candidates: number | null;
  schedule_conflict?: string | null;
  coverage?: EditorialCoverage | null;
  campaign_week?: number | null;
  shot_list?: ShotItem[];
}

const COVERAGE_FORMATS: {
  key: ContentFormat;
  label: string;
  unit: { one: string; many: string };
}[] = [
  { key: 'post', label: 'Post', unit: { one: 'foto', many: 'fotos' } },
  { key: 'carousel', label: 'Carrusel', unit: { one: 'foto', many: 'fotos' } },
  { key: 'story', label: 'Story', unit: { one: 'foto', many: 'fotos' } },
  { key: 'reel', label: 'Reel', unit: { one: 'vídeo', many: 'vídeos' } },
];

const SHOT_FORMAT_LABELS: Record<string, string> = {
  post: 'post',
  carousel: 'carrusel',
  story: 'story',
  reel: 'reel',
};

function addDays(isoDate: string, days: number): string {
  const [y, m, d] = isoDate.split('-').map((v) => parseInt(v, 10));
  if (isNaN(y) || isNaN(m) || isNaN(d)) return '';
  const dt = new Date(Date.UTC(y, m - 1, d));
  dt.setUTCDate(dt.getUTCDate() + days);
  const ry = dt.getUTCFullYear();
  const rm = String(dt.getUTCMonth() + 1).padStart(2, '0');
  const rd = String(dt.getUTCDate()).padStart(2, '0');
  return `${ry}-${rm}-${rd}`;
}

function formatWeekRange(startStr?: string, endStr?: string): string {
  if (!startStr) return '';
  const months = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
  const [, m1Str, d1Str] = startStr.split('-');
  const m1 = parseInt(m1Str, 10);
  const d1 = parseInt(d1Str, 10);
  const effectiveEnd = endStr || addDays(startStr, 6);
  if (!effectiveEnd) {
    if (m1 && d1) return `${d1} ${months[m1 - 1]}`;
    return startStr;
  }
  const [, m2Str, d2Str] = effectiveEnd.split('-');
  const m2 = parseInt(m2Str, 10);
  const d2 = parseInt(d2Str, 10);
  if (m1 === m2) {
    return `${d1}–${d2} ${months[m1 - 1]}`;
  }
  return `${d1} ${months[m1 - 1]} – ${d2} ${months[m2 - 1]}`;
}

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
  const [editorialPreview, setEditorialPreview] = useState<EditorialInputPreview | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);

  const contextStep = session?.substeps?.find((s) => s.step_key === 'context');
  const planStep = session?.substeps?.find((s) => s.step_key === 'plan');
  const contextPayload = contextStep?.payload as
    | {
        lessons?: Array<{ id?: number | string; title?: string }>;
        directives?: Array<{ id?: number | string; title?: string }>;
        rules?: Array<{ id?: number | string; rule_text?: string }>;
      }
    | undefined;
  const planPayload = planStep?.payload as
    | {
        week_start?: string;
        week_end?: string;
      }
    | undefined;

  useEffect(() => {
    if (workshopType !== 'editorial_planner' || session || !accountId) return;
    let cancelled = false;
    setLoadingPreview(true);
    const req = apiClient?.get<EditorialInputPreview>(
      `/api/workshops/editorial_planner/input-preview?account_id=${accountId}`
    );
    if (req && typeof req.then === 'function') {
      req
        .then((data) => {
          if (!cancelled) {
            setEditorialPreview(data);
            setLoadingPreview(false);
          }
        })
        .catch(() => {
          if (!cancelled) {
            setEditorialPreview(null);
            setLoadingPreview(false);
          }
        });
    } else {
      setLoadingPreview(false);
    }
    return () => {
      cancelled = true;
    };
  }, [workshopType, session, accountId]);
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
      setQueueError('No se ha podido reordenar la cola. Vuelve a intentarlo.');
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
      setQueueError('No se ha podido quitar el candidato. Vuelve a intentarlo.');
    } finally {
      setQueueBusy(false);
    }
  };
  const handleStart = () => onStart?.(needsTopic ? { topic: inputTopic.trim() } : selectedInput);
  return (
    <section className="studio-input-zone p-3 rounded" aria-label="Zona de Entrada">
      <div className="studio-input-zone__header d-flex justify-content-between align-items-center">
        <div>
          <h3 className="h5 mb-1 text-dark">Entrada — {WORKSHOP_LABELS[workshopType]}</h3>
          <p className="text-muted small mb-0">Configura o revisa el material de partida de la fábrica.</p>
        </div>
        {session && (
          <span className="badge bg-secondary" data-testid="input-zone-status">
            Estado: {sessionStatusLabel(session.status)}
          </span>
        )}
      </div>

      <div className="studio-input-zone__body">
        <div className="studio-input-zone__panel">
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
          {workshopType === 'editorial_planner' && !session && (
            <div className="editorial-input-preview d-flex flex-column gap-2">
              {loadingPreview && !editorialPreview ? (
                <div className="text-muted small">Cargando datos de la próxima semana…</div>
              ) : editorialPreview ? (
                <>
                  <div className="d-flex align-items-center justify-content-between">
                    <span className="fw-semibold text-dark">
                      Semana {formatWeekRange(editorialPreview.week_start, editorialPreview.week_end)}
                    </span>
                    {editorialPreview.pieces_per_week != null && (
                      <span className="badge studio-input-zone__pieces-badge">
                        {editorialPreview.pieces_per_week === 1 ? '1 pieza' : `${editorialPreview.pieces_per_week} piezas`}
                      </span>
                    )}
                  </div>
                  {editorialPreview.mix && (
                    <div className="small text-muted">
                      <strong>Mezcla:</strong> {editorialPreview.mix}
                    </div>
                  )}
                  {editorialPreview.days && editorialPreview.days.length > 0 && (
                    <div className="small text-muted">
                      <strong>Días preferidos:</strong> {editorialPreview.days.join(', ')}
                    </div>
                  )}
                  <div className="d-flex gap-3 small text-muted">
                    {editorialPreview.free_slots != null && (
                      <span>{editorialPreview.free_slots === 1 ? '1 hueco libre' : `${editorialPreview.free_slots} huecos libres`}</span>
                    )}
                    <span>
                      {editorialPreview.drive_candidates !== null && editorialPreview.drive_candidates !== undefined
                        ? (editorialPreview.drive_candidates === 1 ? '1 foto' : `${editorialPreview.drive_candidates} fotos`)
                        : 'Drive sin conectar'}
                    </span>
                  </div>
                  {editorialPreview.schedule_conflict && (
                    <div className="alert alert-warning py-1 px-2 small mb-0">
                      {editorialPreview.schedule_conflict}
                    </div>
                  )}
                  {(editorialPreview.coverage != null ||
                    (editorialPreview.shot_list && editorialPreview.shot_list.length > 0)) && (
                    <div className="studio-input-zone__coverage" aria-live="polite">
                      {editorialPreview.coverage && (() => {
                        const cov = editorialPreview.coverage;
                        const hasDrive = cov.photos_available != null && cov.videos_available != null;
                        const missP = cov.missing_photos ?? 0;
                        const missV = cov.missing_videos ?? 0;
                        const parts = [
                          missP > 0 ? `${missP} ${missP === 1 ? 'foto' : 'fotos'}` : '',
                          missV > 0 ? `${missV} ${missV === 1 ? 'vídeo' : 'vídeos'}` : '',
                        ].filter(Boolean);
                        const photosPct =
                          cov.photos_needed > 0 && cov.photos_available != null
                            ? Math.min(100, Math.round((cov.photos_available / cov.photos_needed) * 100))
                            : 0;
                        const videosPct =
                          cov.videos_needed > 0 && cov.videos_available != null
                            ? Math.min(100, Math.round((cov.videos_available / cov.videos_needed) * 100))
                            : 0;
                        return (
                          <>
                            <p className="studio-input-zone__cov-label">Cobertura de la semana</p>
                            <table
                              className="studio-input-zone__cov-table"
                              aria-label="Necesidad de la semana por formato"
                            >
                              <thead>
                                <tr>
                                  <th>Formato</th>
                                  <th>Piezas</th>
                                  <th>Material</th>
                                </tr>
                              </thead>
                              <tbody>
                                {COVERAGE_FORMATS.filter(({ key }) => (cov.pieces?.[key] ?? 0) > 0).map(
                                  ({ key, label, unit }) => {
                                    const count = cov.pieces[key];
                                    const materialText =
                                      key === 'carousel'
                                        ? `~${count * 3} fotos`
                                        : `${count} ${count === 1 ? unit.one : unit.many}`;
                                    return (
                                      <tr key={key}>
                                        <td>{label}</td>
                                        <td>{count}</td>
                                        <td>{materialText}</td>
                                      </tr>
                                    );
                                  }
                                )}
                              </tbody>
                            </table>
                            {hasDrive && (
                              <div className="studio-input-zone__meters">
                                {cov.photos_needed > 0 && (
                                  <div className="studio-input-zone__meter">
                                    <span>Fotos</span>
                                    <div
                                      className={`studio-input-zone__bar ${
                                        missP > 0 ? 'studio-input-zone__bar--short' : ''
                                      }`}
                                      role="img"
                                      aria-label={`${cov.photos_available} de ${cov.photos_needed} fotos`}
                                    >
                                      <span
                                        className="studio-input-zone__bar-fill"
                                        style={{ width: `${photosPct}%` }}
                                      />
                                    </div>
                                    <strong className="studio-input-zone__meter-count">
                                      {cov.photos_available} de {cov.photos_needed}
                                    </strong>
                                  </div>
                                )}
                                {cov.videos_needed > 0 && (
                                  <div className="studio-input-zone__meter">
                                    <span>Vídeos</span>
                                    <div
                                      className={`studio-input-zone__bar ${
                                        missV > 0 ? 'studio-input-zone__bar--short' : ''
                                      }`}
                                      role="img"
                                      aria-label={`${cov.videos_available} de ${cov.videos_needed} vídeos`}
                                    >
                                      <span
                                        className="studio-input-zone__bar-fill"
                                        style={{ width: `${videosPct}%` }}
                                      />
                                    </div>
                                    <strong className="studio-input-zone__meter-count">
                                      {cov.videos_available} de {cov.videos_needed}
                                    </strong>
                                  </div>
                                )}
                              </div>
                            )}
                            {!hasDrive ? (
                              <p className="small text-muted mb-0">
                                Conecta Drive en Ajustes para ver qué material cubre la semana.
                              </p>
                            ) : parts.length > 0 ? (
                              <div className="studio-input-zone__verdict studio-input-zone__verdict--attn">
                                <span
                                  className="studio-input-zone__glyph studio-input-zone__glyph--attn"
                                  aria-hidden="true"
                                />
                                <span>
                                  {missP + missV === 1 ? 'Falta' : 'Faltan'} {parts.join(' y ')}: Billy planificará lo que cubras y dejará el resto
                                  como hueco.
                                </span>
                              </div>
                            ) : (
                              <div className="studio-input-zone__verdict studio-input-zone__verdict--ok">
                                <span
                                  className="studio-input-zone__glyph studio-input-zone__glyph--ok"
                                  aria-hidden="true"
                                />
                                <span>Hay material para toda la semana.</span>
                              </div>
                            )}
                          </>
                        );
                      })()}
                      {editorialPreview.shot_list && editorialPreview.shot_list.length > 0 && (
                        <>
                          {editorialPreview.coverage != null && (
                            <hr className="studio-input-zone__cov-hr" />
                          )}
                          <p className="studio-input-zone__cov-label">
                            {editorialPreview.campaign_week != null
                              ? `Fotos que pide la campaña · semana ${editorialPreview.campaign_week}`
                              : 'Fotos que pide la campaña'}
                          </p>
                          <ul className="studio-input-zone__shots">
                            {editorialPreview.shot_list.map((shot, idx) => (
                              <li key={`${shot.format}-${idx}`} className="studio-input-zone__shot-item">
                                <span className="studio-input-zone__shot-fmt">
                                  {SHOT_FORMAT_LABELS[shot.format] ?? shot.format}
                                </span>
                                <span>{shot.brief}</span>
                              </li>
                            ))}
                          </ul>
                        </>
                      )}
                    </div>
                  )}
                </>
              ) : (
                <p className="small text-muted mb-0">
                  Esta fábrica se inicia con su material programado o manual.
                </p>
              )}
            </div>
          )}
          {workshopType === 'editorial_planner' && session && (
            <div className="editorial-input-session d-flex flex-column gap-2">
              {Boolean(planPayload?.week_start || session.input?.week_start) && (
                <div className="fw-semibold text-dark">
                  Semana {formatWeekRange(
                    planPayload?.week_start || (session.input?.week_start as string),
                    planPayload?.week_end || (session.input?.week_end as string)
                  )}
                </div>
              )}
              {contextPayload?.directives && contextPayload.directives.length > 0 && (
                <div>
                  <div className="small fw-semibold text-muted mb-1">Investigaciones:</div>
                  <ul className="list-unstyled mb-0 ps-2">
                    {contextPayload.directives.map((d, i) => (
                      <li key={d.id ?? i} className="small text-dark mb-1">
                        • {d.title}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {contextPayload?.lessons && contextPayload.lessons.length > 0 && (
                <div>
                  <div className="small fw-semibold text-muted mb-1">Lecciones:</div>
                  <ul className="list-unstyled mb-0 ps-2">
                    {contextPayload.lessons.map((l, i) => (
                      <li key={l.id ?? i} className="small text-dark mb-1">
                        • {l.title}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {contextPayload?.rules && contextPayload.rules.length > 0 && (
                <div>
                  <div className="small fw-semibold text-muted mb-1">Reglas aplicadas:</div>
                  <ul className="list-unstyled mb-0 ps-2">
                    {contextPayload.rules.map((r, i) => (
                      <li key={r.id ?? i} className="small text-dark mb-1">
                        • {r.rule_text}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
          {workshopType !== 'repurposing_evergreen' && workshopType !== 'editorial_planner' && (
            session ? (
              <div>
                <p className="small text-muted mb-1">
                  <strong>Material de entrada:</strong>
                </p>
                {typeof session.input?.topic === 'string' && session.input.topic.trim() ? (
                  <p className="small text-dark mb-0 font-monospace studio-input-zone__material-cell p-2 rounded">
                    {session.input.topic}
                  </p>
                ) : typeof session.input?.source_post === 'string' && session.input.source_post.trim() ? (
                  <p className="small text-dark mb-0 font-monospace studio-input-zone__material-cell p-2 rounded">
                    {session.input.source_post}
                  </p>
                ) : session.input && Object.keys(session.input).length > 0 ? (
                  <pre className="mb-0 small studio-input-zone__material-cell p-2 rounded">{JSON.stringify(session.input, null, 2)}</pre>
                ) : (
                  <p className="small text-muted mb-0">Material de partida de la fábrica (sin parámetros adicionales).</p>
                )}
              </div>
            ) : (
              <p className="small text-muted mb-0">
                Esta fábrica se inicia con su material programado o manual.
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
                <button type="button" className="btn btn-sm studio-btn-secondary" disabled={queueBusy} onClick={() => { void moveQueued(queued.id, -1); }} aria-label="Subir">↑</button>
                <button type="button" className="btn btn-sm studio-btn-secondary" disabled={queueBusy} onClick={() => { void moveQueued(queued.id, 1); }} aria-label="Bajar">↓</button>
                <button type="button" className="btn btn-sm studio-btn-danger" disabled={queueBusy} onClick={() => { void removeQueued(queued.id); }} aria-label="Quitar">×</button>
                <button type="button" className="btn btn-sm studio-input-zone__btn-secondary" disabled={queueBusy} onClick={() => onContinueQueued(queued.id)}>Continuar</button>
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
            className="btn studio-input-zone__btn-primary"
            onClick={handleStart}
            disabled={isLoading}
          >
            {isLoading ? 'Iniciando...' : 'Comenzar Fabricación'}
          </button>
        </div>
      )}
    </section>
  );
};
