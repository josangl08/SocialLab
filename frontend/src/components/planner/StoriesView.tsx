import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { format } from 'date-fns';
import { es } from 'date-fns/locale';
import { ApiError } from '../../api/client';
import { isStorageVideo } from '../../api/media';
import { storiesApi, type ActiveStory, type StoriesOverview, type StoriesWeekDay } from '../../api/stories';
import { workshopsApi } from '../../api/workshops';
import type { InstagramAccount, Post } from '../../types';
import { accountZones, toWallClock } from '../../utils/timezone';
import { apiClient } from '../../api/client';
import PostDetailModal from '../posts/PostDetailModal';
import PostPreview, { type PreviewTarget } from '../calendar/PostPreview';
import FormatIcon from '../calendar/FormatIcon';
import { AuthImage } from '../media/AuthImage';
import BillyAvatar, { type BillyState } from '../studio/BillyAvatar';
import StorySequenceEditor from './StorySequenceEditor';
import { PhotoPlaceholder } from './PhotoPlaceholder';
import { missingCount, ordinalFeminine, sequenceFrames, sequenceName, hasPhotos } from './storySequence';
import './PlannerKeys.css';
import './StoriesView.css';

interface StoriesViewProps {
  accountId: number | null;
  accounts?: InstagramAccount[];
  timezone?: string;
  /** Las cuentas aún se están leyendo */
  accountsPending?: boolean;
  /** Secuencia concreta que debe mostrarse al abrir Stories desde el detalle */
  initialSequenceId?: number | null;
}

type Phase =
  | { kind: 'idle' }
  | { kind: 'topic'; value: string }
  | { kind: 'confirm' }
  | { kind: 'working' }
  | { kind: 'review'; sessionId: string }
  | { kind: 'error'; message: string };

const DAY_MS = 86_400_000;
const POLL_MS = 2500;
const POLL_LIMIT = 120;
const DONE_STATUSES = ['ready', 'completed'];
const SAVED_STATUSES = ['stored', 'dispatched'];
const REVIEW_STATUSES = ['review', 'needs_review', 'failed', 'discarded'];

const MISSING_INPUT_MESSAGE =
  'Falta el tema y no hay publicaciones recientes con texto. Escribe un tema y pulsa «Preparar con este tema».';

const sleep = (ms: number) => new Promise<void>(resolve => setTimeout(resolve, ms));

function dayLabel(date: string): string {
  const [y, m, d] = date.split('-').map(Number);
  return format(new Date(y, m - 1, d), 'EEE d', { locale: es }).replace(/\./g, '').toLowerCase();
}

function weekText(day: StoriesWeekDay, ready: number): string {
  const parts: string[] = [];
  if (day.published > 0) parts.push(`${day.published} ${day.published === 1 ? 'publicada' : 'publicadas'}`);
  if (day.scheduled > 0) parts.push(`${day.scheduled} ${day.scheduled === 1 ? 'programada' : 'programadas'}`);
  if (day.missing > 0) parts.push(day.missing === 1 ? 'Falta 1 foto' : `Faltan ${day.missing} fotos`);
  if (ready > 0) parts.push(`${ready} sin programar`);
  return parts.length > 0 ? parts.join(', ') : 'Sin secuencia';
}

function remaining(story: ActiveStory): string {
  const diff = new Date(story.expires_at).getTime() - Date.now();
  if (diff <= 0) return 'Caduca ahora';
  if (diff < 3_600_000) return `Quedan ${Math.ceil(diff / 60_000)} min`;
  return `Quedan ${Math.round(diff / 3_600_000)} h`;
}

function remainingShare(story: ActiveStory): number {
  const left = new Date(story.expires_at).getTime() - Date.now();
  return Math.min(1, Math.max(0, left / DAY_MS));
}

/** Lo que la vista previa necesita de una Story activa */
const storyAsPost = (story: ActiveStory): Post => ({
  id: story.id,
  content: story.text,
  post_type: 'STORIES',
  content_format: 'story',
  status: 'published',
  publication_date: story.published_at,
  created_at: story.published_at,
}) as Post;

/**
 * La anterior solo se borra si, leída ahora, sigue siendo un borrador sin nada entregado:
 * pudo programarse o enviarse mientras Billy generaba. Si no se puede leer, se conserva.
 */
const stillReplaceable = async (accountId: number, id: number): Promise<boolean> => {
  try {
    const post = (await storiesApi.list(accountId)).sequences.find(s => s.id === id);
    return post?.status === 'draft'
      && !sequenceFrames(post).some(f => f.state === 'published' || f.state === 'sent');
  } catch {
    return false;
  }
};

const RING_RADIUS = 24;
const RING_LENGTH = 2 * Math.PI * RING_RADIUS;

const StoriesView: React.FC<StoriesViewProps> = ({
  accountId,
  accounts,
  timezone = 'UTC',
  accountsPending = false,
  initialSequenceId = null,
}) => {
  const [data, setData] = useState<StoriesOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [selectedId, setSelectedId] = useState<number | null>(initialSequenceId);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [fetchedSequence, setFetchedSequence] = useState<{
    accountId: number | null;
    id: number;
    status: 'loading' | 'loaded' | 'error';
    post: Post | null;
  } | null>(null);
  const [selectedRetry, setSelectedRetry] = useState(0);
  const [phase, setPhase] = useState<Phase>({ kind: 'idle' });
  const [emptyTopic, setEmptyTopic] = useState('');
  const [preview, setPreview] = useState<(PreviewTarget & { src: string | null }) | null>(null);
  const [detail, setDetail] = useState<Post | null>(null);
  const requestRef = useRef(0);
  const fetchSequenceRef = useRef(0);
  const regenerating = useRef(new Set<number>());
  const accountRef = useRef(accountId);
  const prevAccountIdRef = useRef(accountId);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const load = useCallback(async (silent: boolean) => {
    // Una acción empezada en otra cuenta no puede volver a traer sus Stories
    if (accountId !== accountRef.current) return;
    const request = ++requestRef.current;
    if (accountId === null) return;
    if (!silent) {
      setLoading(true);
      setFailed(false);
    }
    try {
      const overview = await storiesApi.list(accountId);
      if (request !== requestRef.current) return;
      setData(overview);
      setFailed(false);
    } catch {
      if (request !== requestRef.current) return;
      if (!silent) setFailed(true);
    } finally {
      if (request === requestRef.current) setLoading(false);
    }
  }, [accountId]);

  useEffect(() => {
    accountRef.current = accountId;
    const accountChanged = prevAccountIdRef.current !== accountId;
    prevAccountIdRef.current = accountId;
    setData(null);
    if (accountChanged) {
      setSelectedId(null);
      setFetchedSequence(null);
    }
    setDeletingId(null);
    setDeleteError(null);
    // Al volver a una cuenta que aún está regenerando se sigue viendo el trabajo en curso
    setPhase({ kind: accountId !== null && regenerating.current.has(accountId) ? 'working' : 'idle' });
    setEmptyTopic('');
    void load(false);
    return () => { requestRef.current += 1; };
  }, [load, accountId]);

  useEffect(() => {
    if (initialSequenceId !== null) setSelectedId(initialSequenceId);
  }, [initialSequenceId, accountId]);

  const sequences = data?.sequences ?? [];
  const inSequences = selectedId !== null ? sequences.find(s => s.id === selectedId) : undefined;
  const needsSelectedFetch = data !== null && selectedId !== null && !inSequences && accountId !== null;

  useEffect(() => {
    if (!needsSelectedFetch || selectedId === null || accountId === null) {
      fetchSequenceRef.current += 1;
      return;
    }
    const req = ++fetchSequenceRef.current;
    setFetchedSequence({ accountId, id: selectedId, status: 'loading', post: null });
    apiClient
      .get<Post>(`/api/posts/${selectedId}`)
      .then(post => {
        if (req !== fetchSequenceRef.current || accountRef.current !== accountId) return;
        setFetchedSequence({ accountId, id: selectedId, status: 'loaded', post });
      })
      .catch(() => {
        if (req !== fetchSequenceRef.current || accountRef.current !== accountId) return;
        setFetchedSequence({ accountId, id: selectedId, status: 'error', post: null });
      });
  }, [needsSelectedFetch, selectedId, accountId, selectedRetry]);

  const fetchedMatch =
    needsSelectedFetch &&
    fetchedSequence?.accountId === accountId &&
    fetchedSequence?.id === selectedId
      ? fetchedSequence
      : null;
  const fetchingSelected = needsSelectedFetch && (!fetchedMatch || fetchedMatch.status === 'loading');
  const selectedFetchError = needsSelectedFetch && fetchedMatch?.status === 'error';
  const current = selectedId !== null
    ? (inSequences ?? (fetchedMatch?.status === 'loaded' ? fetchedMatch.post : null))
    : (sequences[0] ?? null);
  const others = sequences.filter(s => s.id !== current?.id);
  const account = accounts?.find(a => a.id === accountId);

  const onUpdated = (post?: Post) => {
    if (post) {
      setData(prev => (prev ? { ...prev, sequences: prev.sequences.map(s => (s.id === post.id ? post : s)) } : prev));
    } else {
      void load(true);
    }
  };

  const regenerate = async (topic?: string) => {
    if (accountId === null || regenerating.current.has(accountId)) return;
    regenerating.current.add(accountId);
    // Con otra cuenta en pantalla el trabajo termina igual, pero sin tocar la interfaz
    const stale = () => !mounted.current || accountRef.current !== accountId;
    setPhase({ kind: 'working' });
    try {
      const input = topic ? { topic } : {};
      let session = await workshopsApi.startWorkshop({ account_id: accountId, workshop_type: 'daily_stories', input });
      for (let i = 0; i < POLL_LIMIT && !DONE_STATUSES.includes(session.status)
        && !SAVED_STATUSES.includes(session.status) && !REVIEW_STATUSES.includes(session.status); i += 1) {
        if (i > 0) await sleep(POLL_MS);
        if (!mounted.current) return;
        session = await workshopsApi.getSession(session.id);
      }
      if (!mounted.current) return;
      const failure = (session.metadata as { failure?: { code?: string; message?: string } } | undefined)?.failure;
      if (session.status === 'failed' && failure?.code === 'missing_input') {
        if (!stale()) setPhase({ kind: 'error', message: MISSING_INPUT_MESSAGE });
        return;
      }
      if (REVIEW_STATUSES.includes(session.status) || !(DONE_STATUSES.includes(session.status) || SAVED_STATUSES.includes(session.status))) {
        if (!stale()) setPhase({ kind: 'review', sessionId: session.id });
        return;
      }
      if (DONE_STATUSES.includes(session.status)) {
        await workshopsApi.dispatchWorkshop(session.id, { dispatch_action: 'save_draft' });
      }
      if (current && await stillReplaceable(accountId, current.id)) await storiesApi.deleteSequence(current.id);
      if (stale()) return;
      setSelectedId(null);
      setEmptyTopic('');
      setPhase({ kind: 'idle' });
      await load(true);
    } catch (err) {
      if (stale()) return;
      if (err instanceof ApiError && err.code === 'missing_input') {
        setPhase({ kind: 'error', message: MISSING_INPUT_MESSAGE });
        return;
      }
      setPhase({
        kind: 'error',
        message: err instanceof ApiError && err.detail
          ? err.detail
          : 'No se ha podido preparar la secuencia. La anterior sigue como estaba.',
      });
    } finally {
      regenerating.current.delete(accountId);
    }
  };

  const askRegenerate = () => {
    if (current && hasPhotos(current)) setPhase({ kind: 'confirm' });
    else void regenerate(current?.content_structure?.topic ?? undefined);
  };

  const removeSequence = async (id: number) => {
    setDeleteError(null);
    let deleted = false;
    try {
      await storiesApi.deleteSequence(id);
      deleted = true;
    } catch (err) {
      // La lista se vuelve a leer: si no se borró, sigue ahí
      if (accountRef.current === accountId) {
        const message = err instanceof ApiError && err.status === 409 && err.detail
          ? err.detail
          : 'No se ha eliminado la secuencia. Vuelve a intentarlo.';
        setDeleteError(message);
      }
    }
    setDeletingId(null);
    if (deleted && selectedId === id) setSelectedId(null);
    await load(true);
  };

  const openStory = async (story: ActiveStory) => {
    setPreview(null);
    try {
      setDetail(await apiClient.get<Post>(`/api/posts/${story.id}`));
    } catch {
      // La Story ya no existe: la lista se vuelve a leer
      void load(true);
    }
  };

  if (accountId === null && !accountsPending) return null;

  if (accountId === null || (loading && !data) || fetchingSelected) {
    return (
      <div className="sv">
        <section className="sv-seq" role="status">
          <h2 className="sv-ld">Cargando tus Stories</h2>
          <div className="sv-skeleton">
            {Array.from({ length: 4 }, (_, i) => (
              <PhotoPlaceholder key={i} index={i} variant="story" />
            ))}
          </div>
        </section>
      </div>
    );
  }

  if (failed && !data) {
    return (
      <div className="sv">
        <div className="sv-note sl-dark">
          <div>
            <b>No se han cargado tus Stories</b>
            <p>Comprueba la conexión y vuelve a intentarlo.</p>
          </div>
          <button type="button" className="sl-key sl-key--pri" onClick={() => void load(false)}>Volver a cargar</button>
        </div>
      </div>
    );
  }

  if (selectedFetchError) {
    return (
      <div className="sv">
        <div className="sv-note sl-dark" role="alert">
          <div>
            <b>No se ha cargado la secuencia</b>
            <p>Comprueba la conexión y vuelve a intentarlo.</p>
          </div>
          <button type="button" className="sl-key sl-key--pri" onClick={() => setSelectedRetry(n => n + 1)}>
            Volver a cargar
          </button>
        </div>
      </div>
    );
  }

  const today = toWallClock(new Date(), timezone);
  const dateText = (iso: string | null | undefined) => {
    if (!iso) return '';
    const d = toWallClock(new Date(iso), timezone);
    return format(d, 'yyyy-MM-dd') === format(today, 'yyyy-MM-dd') ? 'hoy' : `el ${format(d, 'd MMM', { locale: es })}`;
  };

  // Las fotos pendientes salen de las secuencias en pantalla (no de `week`), para que la tira
  // diga lo mismo que la cabecera y cambie al elegir una foto
  const week = (data?.week ?? []).map(day => {
    const ofDay = sequences.filter(
      s => format(toWallClock(new Date(s.created_at), timezone), 'yyyy-MM-dd') === day.date,
    );
    return {
      ...day,
      missing: ofDay.reduce((total, s) => total + missingCount(s), 0),
      ready: ofDay.filter(s => s.status === 'draft' && missingCount(s) === 0).length,
    };
  });

  interface Head { billy: BillyState; title: string; text: string }
  let head: Head;
  let actions: React.ReactNode = null;

  if (phase.kind === 'working') {
    head = {
      billy: 'working',
      title: 'Estoy preparando la nueva secuencia',
      text: 'Tarda un minuto. La anterior se conserva hasta que la nueva esté lista.',
    };
  } else if (!current) {
    head = {
      billy: 'idle',
      title: 'Todavía no hay ninguna secuencia',
      text: 'Dime un tema o la preparo a partir de tu última publicación.',
    };
    const trimmedTopic = emptyTopic.trim();
    actions = (
      <div className="sv-empty-actions">
        <div className="sv-topic">
          <label htmlFor="sv-empty-topic">Tema</label>
          <input
            id="sv-empty-topic"
            className="sv-in"
            value={emptyTopic}
            onChange={e => setEmptyTopic(e.target.value)}
            placeholder="Ej.: El mercado de Satok"
          />
        </div>
        <button
          type="button"
          className="sl-key sl-key--pri"
          disabled={!trimmedTopic}
          onClick={() => {
            const topicToUse = emptyTopic.trim();
            if (!topicToUse) return;
            void regenerate(topicToUse);
          }}
        >
          Preparar con este tema
        </button>
        <button type="button" className="sl-key" onClick={() => void regenerate()}>
          Preparar secuencia
        </button>
      </div>
    );
  } else {
    const frames = sequenceFrames(current);
    const published = frames.filter(f => f.state === 'published').length;
    const sent = frames.filter(f => f.state === 'sent').length;
    const isTelegram = current.content_structure?.delivery === 'telegram';
    const missing = missingCount(current);
    const topic = current.content_structure?.topic;
    if (current.status === 'scheduled') {
      const when = current.scheduled_at ? toWallClock(new Date(current.scheduled_at), timezone) : null;
      head = {
        billy: 'idle',
        title: `La secuencia sale ${dateText(current.scheduled_at)} a las ${when ? format(when, 'HH:mm') : ''}`,
        text: isTelegram
          ? 'Te las envío por Telegram a esa hora. Las subes tú, con el sticker que te indico.'
          : 'Las publico yo desde SocialLab, una detrás de otra y sin stickers.',
      };
    } else if (current.status === 'failed' && isTelegram && sent > 0) {
      const next = frames.find(f => f.state !== 'sent');
      head = {
        billy: 'failed',
        title: `Han llegado ${sent} de ${frames.length} Stories a Telegram`,
        text: `No se ha podido enviar la ${ordinalFeminine(next?.index ?? sent + 1)} por Telegram. Las que ya han llegado no se repiten.`,
      };
    } else if (current.status === 'draft' && published + sent > 0) {
      head = {
        billy: 'waiting',
        title: sent > 0
          ? `Han llegado ${sent} de ${frames.length} Stories a Telegram`
          : `Han salido ${published} de ${frames.length} Stories`,
        text: sent > 0
          ? 'Las que ya han llegado no se repiten.'
          : 'Las que ya han salido no se repiten.',
      };
    } else if (current.status === 'failed' && published > 0) {
      const next = frames.find(f => f.state !== 'published');
      head = {
        billy: 'failed',
        title: `Han salido ${published} de ${frames.length} Stories`,
        text: `Instagram no ha aceptado la ${ordinalFeminine(next?.index ?? published + 1)}. Las que ya han salido no se repiten.`,
      };
    } else if (current.status === 'failed') {
      head = {
        billy: 'failed',
        title: 'No se ha podido publicar la secuencia',
        text: 'Revisa las fotos y vuelve a programarla.',
      };
    } else if (current.status === 'publish_uncertain') {
      const doubtful = frames.find(f => f.state === 'publishing') ?? frames.find(f => f.state !== 'published');
      head = {
        billy: 'waiting',
        title: `¿Ha salido la ${ordinalFeminine(doubtful?.index ?? 1)} Story?`,
        text: 'Instagram no me lo ha confirmado. Compruébalo en tu perfil antes de responder.',
      };
    } else if (current.status === 'sent_to_telegram') {
      head = {
        billy: 'waiting',
        title: `Tienes ${frames.length} Stories en Telegram`,
        text: 'Súbelas en orden, con el sticker que te indico en cada una.',
      };
    } else if (current.status === 'sequence_done' || current.status === 'published') {
      const whenText = dateText(current.publication_date ?? current.scheduled_at);
      head = {
        billy: 'idle',
        title: whenText ? `Esta secuencia ya salió ${whenText}` : 'Esta secuencia ya salió',
        text: `${topic ? `Tema: ${topic}. ` : ''}Fueron ${frames.length} Stories seguidas.`,
      };
    } else {
      const de = dateText(current.created_at) === 'hoy' ? 'de hoy' : `del ${format(toWallClock(new Date(current.created_at), timezone), 'd MMM', { locale: es })}`;
      head = {
        billy: 'waiting',
        title: missing > 0
          ? `Me ${missing === 1 ? 'falta 1 foto' : `faltan ${missing} fotos`} para la secuencia ${de}`
          : `Tengo lista la secuencia ${de}`,
        text: `${topic ? `Tema: ${topic}. ` : ''}Son ${frames.length} Stories seguidas.`,
      };
      if (phase.kind === 'confirm') {
        actions = (
          <>
            <p className="sv-confirm">Se perderán las fotos elegidas y la secuencia nueva empieza sin ellas.</p>
            <button type="button" className="sl-key" onClick={() => setPhase({ kind: 'idle' })}>Conservar</button>
            <button type="button" className="sl-key sl-key--no" onClick={() => void regenerate(topic ?? undefined)}>
              Sí, regenerar
            </button>
          </>
        );
      } else if (phase.kind === 'topic') {
        actions = (
          <>
            <div className="sv-topic">
              <label htmlFor="sv-topic-input">Tema</label>
              <input
                id="sv-topic-input"
                className="sv-in"
                value={phase.value}
                onChange={e => setPhase({ kind: 'topic', value: e.target.value })}
              />
            </div>
            <button type="button" className="sl-key" onClick={() => setPhase({ kind: 'idle' })}>Cancelar</button>
            <button
              type="button"
              className="sl-key sl-key--pri"
              disabled={!phase.value.trim()}
              onClick={() => void regenerate(phase.value.trim())}
            >
              Preparar con este tema
            </button>
          </>
        );
      } else {
        actions = (
          <>
            <button type="button" className="sl-key" onClick={() => setPhase({ kind: 'topic', value: topic ?? '' })}>Cambiar tema</button>
            <button type="button" className="sl-key" onClick={askRegenerate}>Regenerar secuencia</button>
          </>
        );
      }
    }
  }

  return (
    <div className="sv">
      <section className="sv-live">
        <h2>
          Ahora en tu perfil
          <small>{(data?.active.length ?? 0) > 0 ? 'Cada Story dura 24 horas.' : 'No tienes ninguna Story activa.'}</small>
        </h2>
        {(data?.active ?? []).map(story => {
          const mediaUrl = story.media_url && !isStorageVideo(story.media_url) ? story.media_url : null;
          const show = (el: HTMLElement) =>
            setPreview({ post: storyAsPost(story), rect: el.getBoundingClientRect(), src: mediaUrl });
          return (
            <button
              key={`${story.id}-${story.published_at}`}
              type="button"
              className="sv-lv"
              onPointerEnter={e => { if (e.pointerType === 'mouse') show(e.currentTarget); }}
              onPointerLeave={() => setPreview(null)}
              onFocus={e => { if (e.currentTarget.matches(':focus-visible')) show(e.currentTarget); }}
              onBlur={() => setPreview(null)}
              onClick={() => void openStory(story)}
            >
              <span className="sv-ring">
                <svg viewBox="0 0 56 56" aria-hidden="true">
                  <circle cx="28" cy="28" r={RING_RADIUS} className="sv-ring-track" />
                  <circle
                    cx="28"
                    cy="28"
                    r={RING_RADIUS}
                    className="sv-ring-bar"
                    strokeDasharray={`${RING_LENGTH * remainingShare(story)} ${RING_LENGTH}`}
                  />
                </svg>
                {mediaUrl ? (
                  <AuthImage placeholderArt src={mediaUrl} alt="" className="sv-ring-img" />
                ) : (
                  <span className="sv-ring-img sv-ring-fallback" aria-hidden="true">
                    <FormatIcon icon="story" />
                  </span>
                )}
              </span>
              <span>
                {story.text}
                <small>
                  {remaining(story)}
                  {story.views !== null && story.views !== undefined
                    ? `, ${story.views} ${story.views === 1 ? 'vista' : 'vistas'}`
                    : ''}
                </small>
              </span>
            </button>
          );
        })}
      </section>

      {preview && !detail && <PostPreview {...preview} zones={accountZones(accounts ?? [], accountId)} />}
      <PostDetailModal
        show={detail !== null}
        onHide={() => setDetail(null)}
        post={detail}
        zones={accountZones(accounts ?? [], accountId)}
        onActionSuccess={() => void load(true)}
        onOpenStories={(id) => {
          setDetail(null);
          if (typeof id === 'number') setSelectedId(id);
        }}
      />

      <section className="sv-seq">
        <div className="sv-top sl-dark">
          <BillyAvatar size={56} state={head.billy} />
          <div className="sv-head">
            <h2>{head.title}</h2>
            <p>{head.text}</p>
          </div>
          {actions}
        </div>

        {phase.kind === 'review' && (
          <div className="sv-notice sl-dark" role="status">
            <p>La nueva secuencia necesita tu revisión. La anterior se conserva.</p>
            <Link to={`/studio?session=${phase.sessionId}`} className="sl-key sl-key--sm sl-key--pri">Revisarla en el Studio</Link>
          </div>
        )}
        {phase.kind === 'error' && <p className="sv-error" role="alert">{phase.message}</p>}
        {deleteError && <p className="sv-error" role="alert">{deleteError}</p>}

        {others.length > 0 && (
          <details className="sv-others sl-dark">
            <summary>Otras secuencias ({others.length})</summary>
            <ul>
              {others.map(seq => {
                const missing = missingCount(seq);
                const count = sequenceFrames(seq).length;
                return (
                  <li key={seq.id}>
                    {deletingId === seq.id ? (
                      <>
                        <p><b>¿Eliminar esta secuencia?</b><small>Se elimina de forma permanente.</small></p>
                        <button type="button" className="sl-key sl-key--sm" onClick={() => setDeletingId(null)}>Conservar</button>
                        <button type="button" className="sl-key sl-key--sm sl-key--no" onClick={() => void removeSequence(seq.id)}>
                          Eliminar secuencia
                        </button>
                      </>
                    ) : (
                      <>
                        <p>
                          <b>{sequenceName(seq)}</b>
                          <small>
                            Guardada {dateText(seq.created_at)}. {count} Stories,{' '}
                            {missing === 0 ? 'con todas sus fotos' : missing === 1 ? 'falta 1 foto' : `faltan ${missing} fotos`}
                          </small>
                        </p>
                        <button type="button" className="sl-key sl-key--sm" onClick={() => setSelectedId(seq.id)}>Abrir</button>
                        <button type="button" className="sl-key sl-key--sm sl-key--no" onClick={() => setDeletingId(seq.id)}>Eliminar</button>
                      </>
                    )}
                  </li>
                );
              })}
            </ul>
          </details>
        )}

        {current && (
          <StorySequenceEditor
            key={current.id}
            sequence={current}
            account={account}
            timezone={timezone}
            onUpdated={onUpdated}
          />
        )}
      </section>

      <section className="sv-week" aria-label="Stories de la semana">
        {week.map(day => (
          <div key={day.date} className={day.is_today ? 'sv-day sv-day--now' : 'sv-day'}>
            <small>{dayLabel(day.date)}</small>
            {weekText(day, day.ready)}
          </div>
        ))}
      </section>
    </div>
  );
};

export default StoriesView;
