import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { format } from 'date-fns';
import { ApiError } from '../../api/client';
import { driveDisconnected } from '../../api/driveStatus';
import { driveThumbnailUrl } from '../../api/media';
import { storiesApi, type DriveMedia, type StoryDelivery } from '../../api/stories';
import type { InstagramAccount, Post, StoryFrame, StoryLayout } from '../../types';
import { fromDatetimeLocalValue, toWallClock } from '../../utils/timezone';
import { AuthImage } from '../media/AuthImage';
import FormatIcon from '../calendar/FormatIcon';
import PostStatusGlyph from '../posts/PostStatusGlyph';
import type { CanonicalPostStatus } from '../posts/postStatus';
import { PhotoPlaceholder } from './PhotoPlaceholder';
import {
  VIDEO_MAX_SECONDS,
  VIDEO_MIN_SECONDS,
  clock,
  durationSeconds,
  missingCount,
  sequenceFrames,
} from './storySequence';
import './PlannerKeys.css';
import './StorySequenceEditor.css';
import CloseIcon from '../common/CloseIcon';

interface StorySequenceEditorProps {
  sequence: Post;
  account?: InstagramAccount;
  timezone: string;
  /** Sin argumento: hay que volver a leer las Stories. Con un post: sustituye al anterior. */
  onUpdated: (post?: Post) => void;
}

type DriveState =
  | { index: number; status: 'loading' }
  | { index: number; status: 'ok'; files: DriveMedia[] }
  | { index: number; status: 'empty' | 'off' | 'err' };

const EDITABLE_POST_STATUSES = ['draft', 'scheduled', 'failed'];
const LOCKED_FRAME_STATES = ['published', 'sent', 'publishing'];

type AppliedLayout = Exclude<StoryLayout, 'auto'>;

const LAYOUT_OPTIONS: AppliedLayout[] = ['title', 'labels', 'framed'];
const LAYOUT_NAMES: Record<StoryLayout, string> = {
  auto: 'Automático',
  title: 'Titular',
  labels: 'Etiquetas',
  framed: 'Enmarcada',
};

function splitStoryText(text: string): { title: string; subtitle: string } {
  const cleaned = (text || '').trim();
  if (!cleaned) return { title: '', subtitle: '' };
  const match = cleaned.match(/\r?\n|(?<=[.!?])\s+/);
  if (!match || match.index === undefined) return { title: cleaned, subtitle: '' };
  return {
    title: cleaned.slice(0, match.index).trim(),
    subtitle: cleaned.slice(match.index + match[0].length).trim(),
  };
}

interface LayoutSheetState {
  index: number;
  pick: StoryLayout;
  saving: boolean;
  error: string | null;
}

const STICKERS: Record<string, string> = {
  poll: 'Encuesta',
  question: 'Caja de preguntas',
  link: 'Enlace',
  dm_cta: 'Mensaje directo',
};

const VIDEO_TIMEOUT_MS = 4000;

function stickerDetail(frame: StoryFrame): string | null {
  const payload = frame.sticker_payload;
  if (!payload) return null;
  const first = Object.values(payload).find(v => typeof v === 'string' && v);
  return typeof first === 'string' ? first : null;
}

function cityOf(timezone: string): string {
  return (timezone.split('/').pop() ?? timezone).replace(/_/g, ' ');
}

function localValue(date: Date, timezone: string): string {
  return format(toWallClock(date, timezone), "yyyy-MM-dd'T'HH:mm");
}

/** Hoy a las 18:00 de la cuenta, o mañana si ya ha pasado. */
function defaultWhen(post: Post, timezone: string): string {
  if (post.scheduled_at) return localValue(new Date(post.scheduled_at), timezone);
  const now = new Date();
  const today = localValue(now, timezone).slice(0, 10);
  const candidate = `${today}T18:00`;
  if (new Date(fromDatetimeLocalValue(candidate, timezone)) > now) return candidate;
  return localValue(new Date(now.getTime() + 86_400_000), timezone).slice(0, 10) + 'T18:00';
}

function frameTag(frame: StoryFrame, post: Post): { status: CanonicalPostStatus; label: string } | null {
  if (frame.state === 'published') return { status: 'published', label: 'Publicada' };
  if (frame.state === 'sent') return { status: 'sent_to_telegram', label: 'Enviada' };
  if (frame.state === 'publishing') return { status: 'publish_uncertain', label: 'Sin confirmar' };
  const frames = sequenceFrames(post);
  const partial = frames.some(f => f.state === 'published' || f.state === 'sent');
  if (post.status === 'failed' && partial) {
    const firstPending = frames.find(f => !f.state || f.state === 'pending');
    return frame === firstPending
      ? { status: 'failed', label: 'No publicada' }
      : { status: 'draft', label: 'Pendiente' };
  }
  if (post.status === 'scheduled') return { status: 'scheduled', label: 'Programada' };
  return null;
}

/** Error con un texto ya redactado para la persona. */
class UserMessage extends Error {}

function errorMessage(err: unknown, fallback: string): string {
  if (err instanceof UserMessage) return err.message;
  if (err instanceof ApiError) {
    if (err.code === 'TELEGRAM_NOT_LINKED') return 'Vincula Telegram en el Studio para recibirlas en el móvil.';
    if (err.code === 'PUBLISH_IN_PROGRESS') return 'Se está publicando ahora. Espera a que termine.';
    if (err.code === 'MEDIA_REQUIRED') return 'Faltan fotos en alguna pantalla.';
    if (err.status === 413) return 'El archivo es demasiado grande. Las fotos admiten hasta 20 MB y los vídeos hasta 100 MB.';
    if (err.status === 502) return 'Drive no ha devuelto el archivo. La pantalla sigue como estaba.';
    return err.detail || fallback;
  }
  return fallback;
}

/** Lee la duración de un vídeo y captura un fotograma como portada (AD-7). */
function inspectVideo(file: File): Promise<{ duration: number; cover: Blob | null }> {
  return new Promise(resolve => {
    const url = URL.createObjectURL(file);
    const video = document.createElement('video');
    let settled = false;
    let duration = Number.NaN;
    const finish = (cover: Blob | null) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      URL.revokeObjectURL(url);
      resolve({ duration, cover });
    };
    const timer = setTimeout(() => finish(null), VIDEO_TIMEOUT_MS);

    video.preload = 'metadata';
    video.muted = true;
    video.onerror = () => finish(null);
    video.onloadedmetadata = () => {
      duration = video.duration;
      if (Number.isFinite(duration) && (duration < VIDEO_MIN_SECONDS || duration > VIDEO_MAX_SECONDS)) {
        finish(null);
        return;
      }
      video.onseeked = () => {
        const canvas = document.createElement('canvas');
        const scale = Math.min(1, 540 / (video.videoWidth || 540));
        canvas.width = Math.round((video.videoWidth || 540) * scale);
        canvas.height = Math.round((video.videoHeight || 960) * scale);
        const ctx = canvas.getContext('2d');
        if (!ctx) {
          finish(null);
          return;
        }
        ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
        canvas.toBlob(blob => finish(blob), 'image/jpeg', 0.8);
      };
      video.currentTime = Number.isFinite(duration) ? Math.min(1, duration / 2) : 0;
    };
    video.src = url;
  });
}

const StorySequenceEditor: React.FC<StorySequenceEditorProps> = ({ sequence, account, timezone, onUpdated }) => {
  const [post, setPost] = useState<Post>(sequence);
  const [editing, setEditing] = useState<number | null>(null);
  const [draftText, setDraftText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [drive, setDrive] = useState<DriveState | null>(null);
  const [failedDriveThumbs, setFailedDriveThumbs] = useState<Set<string>>(() => new Set());
  const [layoutSheet, setLayoutSheet] = useState<LayoutSheetState | null>(null);
  const sheetDialogRef = useRef<HTMLDialogElement>(null);
  const styleBtnRefs = useRef<Record<number, HTMLButtonElement | null>>({});
  const telegramLinked = !!account?.telegram_chat_id;
  const frames = sequenceFrames(post);
  const [delivery, setDelivery] = useState<StoryDelivery>(() => {
    const stored = sequence.content_structure?.delivery;
    const hasSticker = sequenceFrames(sequence).some(f => f.sticker && f.sticker !== 'none');
    if (!account?.telegram_chat_id) return 'instagram';
    return stored ?? (hasSticker ? 'telegram' : 'instagram');
  });
  const [when, setWhen] = useState(() => defaultWhen(sequence, timezone));
  const fileInput = useRef<HTMLInputElement>(null);
  const uploadTarget = useRef<number | null>(null);
  const driveRequest = useRef(0);
  const driveTriggerRef = useRef<HTMLButtonElement | null>(null);
  const restoreDriveFocusRef = useRef(false);

  const postRef = useRef<Post>(sequence);
  postRef.current = post;

  useEffect(() => { setPost(sequence); }, [sequence]);

  const driveOpen = drive !== null;
  useEffect(() => {
    if (driveOpen) {
      const onKeyDown = (e: KeyboardEvent) => {
        if (e.key === 'Escape' && !e.defaultPrevented) {
          e.preventDefault();
          driveRequest.current += 1;
          restoreDriveFocusRef.current = true;
          setDrive(null);
        }
      };
      window.addEventListener('keydown', onKeyDown);
      return () => window.removeEventListener('keydown', onKeyDown);
    }
    if (restoreDriveFocusRef.current) {
      restoreDriveFocusRef.current = false;
      const trigger = driveTriggerRef.current;
      driveTriggerRef.current = null;
      if (trigger?.isConnected) trigger.focus();
    }
  }, [driveOpen]);

  useEffect(() => {
    const dialog = sheetDialogRef.current;
    if (!layoutSheet || !dialog) return;
    if (!dialog.open && typeof dialog.showModal === 'function') {
      dialog.showModal();
    }
  }, [layoutSheet !== null]); // eslint-disable-line react-hooks/exhaustive-deps

  const openLayoutSheet = (frame: StoryFrame) => {
    setLayoutSheet({
      index: frame.index,
      pick: frame.layout ?? 'auto',
      saving: false,
      error: null,
    });
  };

  const closeLayoutSheet = (restoreFocus = false) => {
    const targetIndex = layoutSheet?.index;
    const dialog = sheetDialogRef.current;
    if (dialog?.open && typeof dialog.close === 'function') dialog.close();
    setLayoutSheet(null);
    if (restoreFocus && targetIndex !== undefined) {
      requestAnimationFrame(() => styleBtnRefs.current[targetIndex]?.focus());
    }
  };

  const saveLayout = async () => {
    if (!layoutSheet || layoutSheet.saving) return;
    const { index, pick } = layoutSheet;
    setLayoutSheet(curr => (curr ? { ...curr, saving: true, error: null } : curr));
    try {
      const updated = await storiesApi.patchFrame(post.id, index, { layout: pick });
      applyFrame(updated, index);
      closeLayoutSheet(true);
    } catch {
      setLayoutSheet(curr => (curr ? {
        ...curr,
        saving: false,
        error: 'No se ha podido pintar la imagen. La pantalla se queda como estaba.',
      } : curr));
    }
  };

  const canEditPost = EDITABLE_POST_STATUSES.includes(post.status);
  const editable = (frame: StoryFrame) => canEditPost && !LOCKED_FRAME_STATES.includes(frame.state ?? 'pending');
  const missing = missingCount(post);
  const partial = frames.some(f => f.state === 'published' || f.state === 'sent');
  const isTelegramPartial = post.content_structure?.delivery === 'telegram' || frames.some(f => f.state === 'sent');
  const city = cityOf(timezone);

  const applyFrame = (updated: StoryFrame, fallbackIndex: number) => {
    const index = updated.index ?? fallbackIndex;
    const current = postRef.current;
    const next: Post = {
      ...current,
      content_structure: {
        ...current.content_structure,
        frames: sequenceFrames(current).map(f => (f.index === index ? { ...f, ...updated, index } : f)),
      },
    };
    postRef.current = next;
    setPost(next);
    onUpdated(next);
  };

  const run = async (action: () => Promise<void>, fallback: string) => {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(errorMessage(err, fallback));
    } finally {
      setBusy(false);
    }
  };

  const startEdit = (frame: StoryFrame) => {
    setEditing(frame.index);
    setDraftText(frame.text);
  };

  const saveText = (frame: StoryFrame) => run(async () => {
    const updated = await storiesApi.patchFrame(post.id, frame.index, { text: draftText });
    applyFrame(updated, frame.index);
    setEditing(current => (current === frame.index ? null : current));
  }, 'No se ha guardado el texto. Vuelve a intentarlo.');

  const openDrive = async (frame: StoryFrame, trigger?: HTMLButtonElement | null) => {
    if (trigger !== undefined) driveTriggerRef.current = trigger;
    const request = ++driveRequest.current;
    setFailedDriveThumbs(new Set());
    setDrive({ index: frame.index, status: 'loading' });
    const accountId = post.instagram_account_id ?? account?.id;
    if (!accountId) return;
    try {
      const files = await storiesApi.driveMedia(accountId);
      if (request !== driveRequest.current) return;
      setDrive(files.length === 0
        ? { index: frame.index, status: 'empty' }
        : { index: frame.index, status: 'ok', files });
    } catch (err) {
      if (request !== driveRequest.current) return;
      setDrive({ index: frame.index, status: driveDisconnected(err) ? 'off' : 'err' });
    }
  };

  const closeDrive = (restoreFocus = false) => {
    driveRequest.current += 1;
    if (restoreFocus) {
      restoreDriveFocusRef.current = true;
    } else {
      restoreDriveFocusRef.current = false;
      driveTriggerRef.current = null;
    }
    setDrive(null);
  };

  const pickDrive = (index: number, file: DriveMedia) => run(async () => {
    const updated = await storiesApi.patchFrame(post.id, index, { drive_file_id: file.id });
    applyFrame(updated, index);
    closeDrive();
  }, 'No se ha podido usar ese archivo de Drive.');

  const askUpload = (index: number) => {
    uploadTarget.current = index;
    closeDrive();
    fileInput.current?.click();
  };

  const onFileChosen = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    const index = uploadTarget.current ?? frames.find(f => !f.rendered_url)?.index ?? frames[0]?.index;
    if (index === undefined) return;
    uploadTarget.current = index;
    await run(async () => {
      let cover: Blob | null = null;
      if (file.type.startsWith('video/')) {
        const info = await inspectVideo(file);
        if (Number.isFinite(info.duration) && (info.duration < VIDEO_MIN_SECONDS || info.duration > VIDEO_MAX_SECONDS)) {
          throw new UserMessage(`Las Stories admiten vídeos de ${VIDEO_MIN_SECONDS} a ${VIDEO_MAX_SECONDS} segundos.`);
        }
        cover = info.cover;
      }
      const updated = await storiesApi.uploadMedia(post.id, index, file, cover);
      applyFrame(updated, index);
    }, 'No se ha podido subir el archivo.');
  };

  const schedule = (scheduledAt: string | null, chosen: StoryDelivery = delivery) => run(async () => {
    await storiesApi.schedule(post.id, chosen, scheduledAt);
    onUpdated();
  }, 'No se ha podido programar la secuencia.');

  const unschedule = () => run(async () => {
    await storiesApi.unschedule(post.id);
    onUpdated();
  }, 'No se ha podido pasar a borrador.');

  const confirmManual = () => run(async () => {
    await storiesApi.confirmManual(post.id);
    onUpdated();
  }, 'No se ha podido registrar la secuencia.');

  const resolveUncertain = (published: boolean) => run(async () => {
    await storiesApi.resolveUncertain(post.id, published);
    onUpdated();
  }, 'No se ha podido guardar tu respuesta.');

  const whenText = (() => {
    if (!post.scheduled_at) return '';
    const date = toWallClock(new Date(post.scheduled_at), timezone);
    const today = toWallClock(new Date(), timezone);
    const same = format(date, 'yyyy-MM-dd') === format(today, 'yyyy-MM-dd');
    return `${same ? 'Hoy' : format(date, 'd/M')}, ${format(date, 'HH:mm')}`;
  })();

  const renderFrame = (frame: StoryFrame) => {
    const tag = frameTag(frame, post);
    const canEdit = editable(frame);
    const isVideo = frame.media_type === 'video';
    const hasMedia = !!frame.rendered_url;
    const sticker = frame.sticker && frame.sticker !== 'none' ? STICKERS[frame.sticker] ?? null : null;
    const detail = stickerDetail(frame);
    const tagNode = tag && (
      <span className="sse-tag">
        <PostStatusGlyph status={tag.status} decorative />
        {tag.label}
      </span>
    );
    const changeButton = canEdit && hasMedia && (
      <button type="button" className="sl-key sl-key--sm sse-change" onClick={e => void openDrive(frame, e.currentTarget)}>
        Cambiar
      </button>
    );

    let media: React.ReactNode;
    if (!hasMedia) {
      media = (
        <div className="sse-ph sse-ph--none">
          <p>{frame.text}</p>
          {canEdit && (
            <>
              <button type="button" className="sl-key sl-key--sm" onClick={e => void openDrive(frame, e.currentTarget)}>
                Elegir de Drive
              </button>
              <button type="button" className="sl-key sl-key--sm" onClick={() => askUpload(frame.index)}>
                Subir del dispositivo
              </button>
            </>
          )}
        </div>
      );
    } else if (isVideo) {
      media = (
        <>
          <div className="sse-media-wrap">
            <div className="sse-ph sse-ph--video">
              {frame.cover_url && <AuthImage placeholderArt src={frame.cover_url} alt="" className="sse-img" />}
              {tagNode}
              <span className="sse-vtag">
                Vídeo{frame.duration_seconds ? `, ${Math.round(frame.duration_seconds)} s` : ''}
              </span>
            </div>
            {changeButton}
          </div>
          <p className="sse-guide">
            {frame.text}
            <small>El texto no se pinta en los vídeos. Añádelo tú si los recibes en el móvil.</small>
          </p>
        </>
      );
    } else {
      media = (
        <div className="sse-media-wrap">
          <div className="sse-ph">
            <AuthImage placeholderArt src={frame.rendered_url} alt="" className="sse-img" />
            {tagNode}
          </div>
          {changeButton}
        </div>
      );
    }

    return (
      <div key={frame.index} className="sse-fr">
        {media}
        <p className="sse-nt">
          {sticker ? (
            <>
              {sticker}
              {detail && <small>{detail}</small>}
            </>
          ) : isVideo ? 'Sin sticker' : (
            <>
              Sin sticker
              <small>Solo foto y texto</small>
            </>
          )}
        </p>
        {canEdit && (editing === frame.index ? (
          <>
            <div className="sse-fld">
              <label htmlFor={`sse-tx-${frame.index}`}>Texto de la Story {frame.index}</label>
              <textarea
                id={`sse-tx-${frame.index}`}
                className="sse-in"
                value={draftText}
                onChange={e => setDraftText(e.target.value)}
              />
              <p className="sse-hint">Los emojis no se pintan en la imagen.</p>
            </div>
            <div className="sse-row">
              <button type="button" className="sl-key sl-key--sm" onClick={() => setEditing(null)}>
                Cancelar
              </button>
              <button
                type="button"
                className="sl-key sl-key--sm sl-key--pri"
                disabled={busy}
                onClick={() => void saveText(frame)}
              >
                Guardar texto
              </button>
            </div>
          </>
        ) : (
          <div className="sse-row">
            <button type="button" className="sl-key sl-key--sm sse-self" onClick={() => startEdit(frame)}>
              Cambiar texto
            </button>
            {!isVideo && hasMedia && (
              <button
                ref={el => { styleBtnRefs.current[frame.index] = el; }}
                type="button"
                className="sl-key sl-key--sm"
                aria-haspopup="dialog"
                aria-label={`Estilo de la Story ${frame.index}: ${LAYOUT_NAMES[frame.layout ?? 'auto']}`}
                onClick={() => openLayoutSheet(frame)}
              >
                Estilo
              </button>
            )}
          </div>
        ))}
      </div>
    );
  };

  const renderDrive = () => {
    if (!drive) return null;
    const retry = () => {
      const frame = frames.find(f => f.index === drive.index);
      if (frame) void openDrive(frame);
    };
    let body: React.ReactNode;
    if (drive.status === 'loading') {
      body = (
        <>
          <p className="sse-ld" role="status">Cargando tus archivos de Drive</p>
          <div className="sse-dg" aria-hidden="true">
            {Array.from({ length: 10 }, (_, i) => <PhotoPlaceholder key={i} index={i} surface="light" variant="square" />)}
          </div>
        </>
      );
    } else if (drive.status === 'ok') {
      body = (
        <div className="sse-dg">
          {drive.files.map((file, i) => {
            const isVideo = (file.mime_type ?? '').startsWith('video/');
            const seconds = isVideo ? durationSeconds(file) : null;
            const tooLong = seconds !== null && seconds > VIDEO_MAX_SECONDS;
            const tooShort = seconds !== null && seconds < VIDEO_MIN_SECONDS;
            const blocked = tooLong || tooShort;
            const label = isVideo
              ? `Vídeo${seconds !== null ? ` de ${clock(seconds)}` : ''}${tooLong ? ', demasiado largo' : tooShort ? ', demasiado corto' : ''}`
              : `Foto ${i + 1}`;
            return (
              <button
                key={file.id}
                type="button"
                className="sse-dfile"
                disabled={blocked || busy}
                title={blocked ? 'Las Stories admiten vídeos de 3 a 60 segundos' : file.name}
                aria-label={label}
                onClick={() => void pickDrive(drive.index, file)}
              >
                {failedDriveThumbs.has(file.id) ? (
                  <span className="sse-dfile-fallback" aria-hidden="true">
                    <FormatIcon icon={isVideo ? 'reel' : 'post'} />
                  </span>
                ) : (
                  <AuthImage
                    placeholderArt
                    src={driveThumbnailUrl(file.id, 160)}
                    alt=""
                    className="sse-img"
                    onError={() => {
                      setFailedDriveThumbs(prev => {
                        if (prev.has(file.id)) return prev;
                        const next = new Set(prev);
                        next.add(file.id);
                        return next;
                      });
                    }}
                  />
                )}
                {isVideo && seconds !== null && (
                  <span className="sse-du">{clock(seconds)}{tooLong ? ', muy largo' : ''}</span>
                )}
              </button>
            );
          })}
        </div>
      );
    } else if (drive.status === 'empty') {
      body = (
        <div className="sse-note">
          <div>
            <b>No quedan fotos ni vídeos sin usar</b>
            <p>Sube más a tu carpeta de Drive, o elige un archivo de tu dispositivo.</p>
          </div>
          <button type="button" className="sl-key" onClick={() => askUpload(drive.index)}>Subir del dispositivo</button>
        </div>
      );
    } else if (drive.status === 'off') {
      body = (
        <div className="sse-note">
          <div>
            <b>Drive no está conectado</b>
            <p>Conéctalo para elegir tus fotos, o sube un archivo de tu dispositivo.</p>
          </div>
          <button type="button" className="sl-key" onClick={() => askUpload(drive.index)}>Subir del dispositivo</button>
          <Link to="/settings" className="sl-key sl-key--pri">Conectar Drive</Link>
        </div>
      );
    } else {
      body = (
        <div className="sse-note">
          <div>
            <b>No se han cargado tus archivos de Drive</b>
            <p>Vuelve a intentarlo. La pantalla sigue como estaba.</p>
          </div>
          <button type="button" className="sl-key sl-key--pri" onClick={retry}>Volver a cargar</button>
        </div>
      );
    }
    return (
      <div className="sse-backdrop">
        <div
          className="sse-dialog"
          role="dialog"
          aria-modal="true"
          aria-labelledby="sse-drive-title"
          onKeyDown={e => {
            if (e.key === 'Escape') {
              e.preventDefault();
              e.stopPropagation();
              closeDrive(true);
            }
          }}
        >
          <div className="sse-dh">
            <h2 id="sse-drive-title">Foto o vídeo de la Story {drive.index}</h2>
            <button type="button" className="sse-x" aria-label="Cerrar" onClick={() => closeDrive(true)}><CloseIcon /></button>
          </div>
          {body}
        </div>
      </div>
    );
  };

  const renderOutput = () => {
    if (post.status === 'sequence_done' || post.status === 'published') {
      return null;
    }
    if (post.status === 'scheduled') {
      return (
        <>
          <p className="sse-when2">{whenText}<small>Hora de {city}.</small></p>
          <button type="button" className="sl-key" disabled={busy} onClick={() => void unschedule()}>Pasar a borrador</button>
        </>
      );
    }
    // En borrador a medias (tras confirmar una duda) solo queda publicar el resto
    if ((post.status === 'failed' || post.status === 'draft') && partial) {
      const pending = frames.filter(f => f.state !== 'published' && f.state !== 'sent').length;
      const resumeDelivery: StoryDelivery = isTelegramPartial ? 'telegram' : 'instagram';
      return (
        <>
          <p className="sse-when2">
            Faltan {pending} Stories
            <small>
              {isTelegramPartial
                ? 'Puedes cambiar su foto o su texto antes de recibirlas.'
                : 'Puedes cambiar su foto o su texto antes de publicarlas.'}
            </small>
          </p>
          <button
            type="button"
            className="sl-key sl-key--pri"
            disabled={busy}
            onClick={() => void schedule(null, resumeDelivery)}
          >
            {isTelegramPartial ? 'Enviarme las que faltan' : 'Publicar las que faltan'}
          </button>
        </>
      );
    }
    if (post.status === 'publish_uncertain') {
      return (
        <>
          <p className="sse-when2">Si no salió, podrás publicarla con las que faltan.</p>
          <button type="button" className="sl-key" disabled={busy} onClick={() => void resolveUncertain(false)}>No se publicó</button>
          <button type="button" className="sl-key" disabled={busy} onClick={() => void resolveUncertain(true)}>Se publicó</button>
        </>
      );
    }
    if (post.status === 'sent_to_telegram') {
      return (
        <>
          <p className="sse-when2">Cuando las hayas subido, avísame.</p>
          <button type="button" className="sl-key sl-key--pri" disabled={busy} onClick={() => void confirmManual()}>
            Ya las he subido
          </button>
        </>
      );
    }
    return (
      <>
        <div className="sse-ways">
          <button
            type="button"
            className="sse-way"
            aria-pressed={delivery === 'instagram'}
            onClick={() => setDelivery('instagram')}
          >
            Publicar desde SocialLab
            <small>Salen solas a su hora, sin encuesta ni preguntas: Instagram no permite añadirlas desde fuera.</small>
          </button>
          <button
            type="button"
            className="sse-way"
            aria-pressed={delivery === 'telegram'}
            disabled={!telegramLinked}
            onClick={() => setDelivery('telegram')}
          >
            Recibirlas en el móvil
            <small>
              {telegramLinked
                ? 'A su hora te llegan por Telegram las imágenes y qué sticker poner. Las subes tú.'
                : 'Vincula Telegram en el Studio para poder elegirlo.'}
            </small>
          </button>
        </div>
        <div className="sse-fld">
          <label htmlFor="sse-when">Día y hora</label>
          <input
            id="sse-when"
            className="sse-in"
            type="datetime-local"
            value={when}
            onChange={e => setWhen(e.target.value)}
          />
          <p className="sse-hint">Hora de {city}.</p>
        </div>
        <button
          type="button"
          className="sl-key sl-key--pri"
          disabled={missing > 0 || busy || !when}
          onClick={() => void schedule(fromDatetimeLocalValue(when, timezone))}
        >
          Programar secuencia
        </button>
      </>
    );
  };

  const renderLayoutSheet = () => {
    if (!layoutSheet) return null;
    const frame = frames.find(f => f.index === layoutSheet.index);
    if (!frame) return null;
    const fallbackApplied: AppliedLayout = frame.applied_layout ?? 'framed';
    const shown: AppliedLayout = layoutSheet.pick === 'auto' ? fallbackApplied : layoutSheet.pick;
    const previewSrc = frame.source_url ?? frame.rendered_url ?? undefined;
    const { title, subtitle } = splitStoryText(frame.text);

    return (
      <dialog
        ref={sheetDialogRef}
        className="sse-sheet"
        aria-labelledby="sse-sheet-title"
        onCancel={e => {
          e.preventDefault();
          closeLayoutSheet(true);
        }}
        onKeyDown={e => {
          if (e.key === 'Escape') {
            e.preventDefault();
            closeLayoutSheet(true);
          }
        }}
      >
        <h2 id="sse-sheet-title">Estilo de la Story {layoutSheet.index}</h2>
        <fieldset className="sse-thumbs" disabled={layoutSheet.saving}>
          <legend className="visually-hidden">Estilos</legend>
          {LAYOUT_OPTIONS.map(opt => (
            <label key={opt} className="sse-thumb-opt">
              <input
                type="radio"
                name="sse-layout"
                value={opt}
                checked={shown === opt}
                onChange={() => setLayoutSheet(curr => (curr ? { ...curr, pick: opt, error: null } : curr))}
              />
              <span className={`sse-mini sse-mini--${opt}`} aria-hidden="true">
                {opt === 'framed' ? (
                  <>
                    {previewSrc && <img src={previewSrc} alt="" className="sse-mini-bg" />}
                    <span className="sse-mini-card">
                      {previewSrc && <img src={previewSrc} alt="" className="sse-mini-pic" />}
                    </span>
                  </>
                ) : (
                  <>
                    {previewSrc && <img src={previewSrc} alt="" className="sse-mini-pic" />}
                    {opt === 'title' && <span className="sse-mini-shade" />}
                  </>
                )}
                {(title || subtitle) && (
                  <span className="sse-mini-txt">
                    {title && <b>{title}</b>}
                    {subtitle && <span>{subtitle}</span>}
                  </span>
                )}
              </span>
              <span>{LAYOUT_NAMES[opt]}</span>
            </label>
          ))}
        </fieldset>
        <label className="sse-auto">
          <input
            type="checkbox"
            checked={layoutSheet.pick === 'auto'}
            disabled={layoutSheet.saving}
            onChange={e => {
              const nextPick: StoryLayout = e.target.checked ? 'auto' : fallbackApplied;
              setLayoutSheet(curr => (curr ? { ...curr, pick: nextPick, error: null } : curr));
            }}
          />
          <span>
            Elegir automáticamente
            <small>Titular si la foto es vertical; Enmarcada si no.</small>
          </span>
        </label>
        {layoutSheet.error && <p className="sse-sheet-err" role="alert">{layoutSheet.error}</p>}
        <div className="sse-sheet-act">
          <button type="button" className="sl-key" onClick={() => closeLayoutSheet(true)}>
            Cancelar
          </button>
          <button
            type="button"
            className="sl-key sl-key--pri"
            disabled={layoutSheet.saving}
            onClick={() => void saveLayout()}
          >
            {layoutSheet.saving ? 'Pintando' : 'Usar este estilo'}
          </button>
        </div>
      </dialog>
    );
  };

  const output = renderOutput();

  return (
    <div className="sse">
      <input
        ref={fileInput}
        type="file"
        hidden
        accept="image/*,video/mp4,video/quicktime"
        onChange={e => void onFileChosen(e)}
      />
      <div className="sse-film sl-dark">{frames.map(renderFrame)}</div>
      {error && <p className="sse-error" role="alert">{error}</p>}
      {output && <div className="sse-out sl-dark">{output}</div>}
      {renderDrive()}
      {renderLayoutSheet()}
    </div>
  );
};

export default StorySequenceEditor;
