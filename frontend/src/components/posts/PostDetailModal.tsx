import React, { useEffect, useRef, useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import { apiClient, ApiError } from '../../api/client';
import { postOriginalUrl, postThumbnailUrl } from '../../api/media';
import { storiesApi } from '../../api/stories';
import { AuthImage } from '../media/AuthImage';
import type { Post, StoryMetrics, SequenceFrameMetrics, PostMetrics, StrategyMode } from '../../types';
import { getFirstOfDayOfMonth } from '../../utils/campaign';
import type { MonthlyCampaign } from '../../types';
import CommentTriage from '../studio/CommentTriage';
import DmFunnel from '../studio/DmFunnel';
import ScheduleZoneHint from './ScheduleZoneHint';
import PostStatusGlyph, { BillyHelmet } from './PostStatusGlyph';
import { resolvePostStatus } from './postStatus';
import FormatIcon from '../calendar/FormatIcon';
import { formatBadgeInfo, formatTypeHeading, postGalleryImages, sequenceFrameCount, sequenceFrameImageUrl } from '../calendar/dayMosaicHelpers';
import { browserTimezone, fromDatetimeLocalValue, toWallClock, zoneLabel } from '../../utils/timezone';
import '../planner/PlannerKeys.css';
import './PostDetailModal.css';
import '../studio/CommunityFold.css';
import CloseIcon from '../common/CloseIcon';

interface PostDetailModalProps {
  show: boolean;
  onHide: () => void;
  post: Post | null;
  onEdit?: () => void;
  onActionSuccess?: () => void;
  onViewProposal?: () => void;
  onOpenStories?: (postId?: number, accountId?: number) => void;
  /** Zonas de la cuenta del post (AD-6); sin ellas, la del navegador */
  zones?: { primary?: string | null; secondary?: string | null };
}

const STORY_TYPES = new Set(['story', 'stories']);
// Una Story sigue activa (y se sincronizará) durante 24 h
const STORY_LIFETIME_MS = 24 * 60 * 60 * 1000;

const POST_METRICS: { key: keyof PostMetrics; label: string; suffix?: string }[] = [
  { key: 'impressions',     label: 'Visualizaciones' },
  { key: 'reach',           label: 'Alcance' },
  { key: 'likes',           label: 'Me gusta' },
  { key: 'comments',        label: 'Comentarios' },
  { key: 'saves',           label: 'Guardados' },
  { key: 'shares',          label: 'Veces compartida' },
  { key: 'reels_skip_rate', label: 'Tasa de salto', suffix: ' %' },
];

const STORY_METRICS: { label: string; value: (m: StoryMetrics) => number | null | undefined }[] = [
  { label: 'Vistas',             value: m => m.views },
  { label: 'Alcance',            value: m => m.reach },
  { label: 'Me gusta',           value: m => m.likes },
  { label: 'Respuestas',         value: m => m.replies },
  { label: 'Clics en enlace',    value: m => m.link_clicks },
  { label: 'Avances',            value: m => m.story_navigation?.tap_forward },
  { label: 'Retrocesos',         value: m => m.story_navigation?.tap_back },
  { label: 'Salidas',            value: m => m.story_navigation?.tap_exit },
  { label: 'Siguiente historia', value: m => m.story_navigation?.swipe_forward },
];

// Día de la semana de una fecha ISO con offset, leído en la hora local de la cuenta
const localWeekday = (iso: string) =>
  new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString('es-ES', { weekday: 'long', day: 'numeric', month: 'short' });

const MESES_CORTOS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

const DIAS_CORTOS = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];

const formatClockTime = (iso: string, tz: string) => {
  const d = toWallClock(iso, tz);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
};

const formatClockDay = (iso: string, tz: string) => {
  const d = toWallClock(iso, tz);
  return `${DIAS_CORTOS[d.getDay()]} ${d.getDate()} ${MESES_CORTOS[d.getMonth()]}`;
};

const formatMockupDate = (iso: string, tz: string) =>
  `${formatClockDay(iso, tz)}, ${formatClockTime(iso, tz)} (${zoneLabel(tz)})`;

function sequenceFrameStatusLabel(state?: string): string {
  if (state === 'published') return 'Publicada';
  if (state === 'sent') return 'Enviada a Telegram';
  if (state === 'publishing') return 'Sin confirmar';
  return 'Sin publicar';
}

function formatSequenceFrameMetrics(metric: SequenceFrameMetrics): string {
  const parts: string[] = [];
  if (metric.views != null) parts.push(`${metric.views.toLocaleString('es-ES')} vistas`);
  if (metric.reach != null) parts.push(`${metric.reach.toLocaleString('es-ES')} cuentas alcanzadas`);
  if (metric.replies != null) parts.push(`${metric.replies.toLocaleString('es-ES')} respuestas`);
  return parts.length > 0 ? parts.join(', ') : 'Métricas disponibles en la próxima sincronización';
}

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  'summary',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

function getFocusableElements(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter((el) => {
    const closedDetails = el.closest('details:not([open])');
    if (closedDetails && !(el.tagName === 'SUMMARY' && el.parentElement === closedDetails)) {
      return false;
    }
    return true;
  });
}

const PostDetailModal: React.FC<PostDetailModalProps> = ({
  show, onHide, post, onEdit, onActionSuccess, onViewProposal, onOpenStories, zones,
}) => {
  const tz = zones?.primary || browserTimezone();
  const { token } = useAuth();
  const panelRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const lastOpenerRef = useRef<HTMLElement | null>(null);
  const [actionStep, setActionStep]       = useState<'idle' | 'scheduling' | 'deleting'>('idle');
  const [scheduleDate, setScheduleDate]   = useState('');
  const [actionLoading, setActionLoading] = useState(false);
  const [actionError, setActionError]     = useState('');
  const [strategyMode, setStrategyMode]   = useState<StrategyMode | null>(null);
  // Vista inicial con la miniatura; el original solo al hacer clic en la imagen
  const [showOriginal, setShowOriginal]   = useState(false);
  const [carouselIndex, setCarouselIndex] = useState(0);
  useEffect(() => setShowOriginal(false), [post?.id, post?.media_url, post?.drive_file_id]);
  useEffect(() => setCarouselIndex(0), [post?.id]);
  // El vídeo del CDN caduca: si no carga se muestra la portada, y si esta falla, el marcador
  const [videoFailed, setVideoFailed]     = useState(false);
  const [coverFailed, setCoverFailed]     = useState(false);
  const [driveFailed, setDriveFailed]     = useState(false);
  useEffect(() => {
    setVideoFailed(false);
    setCoverFailed(false);
    setDriveFailed(false);
  }, [post?.id, post?.media_url, post?.drive_file_id]);

  useEffect(() => {
    setActionStep('idle');
    setActionError('');
    setScheduleDate('');
  }, [post?.id, show]);

  const frameCount = post ? sequenceFrameCount(post) : null;
  const isSequence = frameCount !== null;
  const isStory = !!post && STORY_TYPES.has((post.content_format ?? post.post_type ?? '').toLowerCase());

  // Rendimiento: de la Story (o de cada pantalla de una secuencia) o de la publicación
  const [storyMetrics, setStoryMetrics] = useState<StoryMetrics | null | undefined>(undefined);
  const [seqMetrics, setSeqMetrics] = useState<(SequenceFrameMetrics | null)[] | undefined>(undefined);
  const [postMetrics, setPostMetrics] = useState<PostMetrics | null | undefined>(undefined);
  const needsMetrics = show && !!post
    && (post.status === 'published' || (isStory && post.status === 'sequence_done'));
  const [retry, setRetry] = useState(0);
  const metricsKey = `${post?.id}:${post?.status}:${retry}`;
  const [metricsResult, setMetricsResult] = useState<{ key: string; failed: boolean } | null>(null);
  const metricsPending = needsMetrics && metricsResult?.key !== metricsKey;
  const metricsFailed = needsMetrics && metricsResult?.key === metricsKey && metricsResult.failed;

  useEffect(() => {
    setStoryMetrics(undefined);
    setSeqMetrics(post?.sequence_metrics ?? undefined);
    setPostMetrics(undefined);
    setMetricsResult(null);
    if (!needsMetrics) return;
    let active = true;
    apiClient
      .get<Post>(`/api/posts/${post?.id}`)
      .then((detail) => {
        if (!active) return;
        if (isStory) {
          setStoryMetrics(detail?.story_metrics ?? null);
          if (detail?.sequence_metrics) setSeqMetrics(detail.sequence_metrics);
        } else {
          setPostMetrics(detail?.post_metrics);
        }
        setMetricsResult({ key: metricsKey, failed: false });
      })
      .catch(() => {
        if (active) setMetricsResult({ key: metricsKey, failed: true });
      });
    return () => { active = false; };
  }, [needsMetrics, isStory, post?.id, post?.sequence_metrics, metricsKey]);

  // Estrategia de la campaña del mes; sin campaña → personal (AD-2)
  const accountId = post?.instagram_account_id;
  useEffect(() => {
    setStrategyMode(null);
    if (!show || !accountId) return;
    let active = true;
    const monthDate = getFirstOfDayOfMonth(new Date());
    apiClient
      .get<MonthlyCampaign | null>(`/api/agent/campaign?account_id=${accountId}&month_date=${monthDate}`)
      .then((campaign) => { if (active) setStrategyMode(campaign?.strategy_mode ?? 'personal_storyline'); })
      .catch(() => { if (active) setStrategyMode('personal_storyline'); });
    return () => { active = false; };
  }, [accountId, show]);

  useEffect(() => {
    if (show) return;
    const onCaptureClick = (e: Event) => {
      if (!(e.target instanceof Element)) return;
      lastOpenerRef.current = e.target.closest<HTMLElement>(
        'button, a[href], [role="button"], [tabindex]:not([tabindex="-1"])',
      );
    };
    document.addEventListener('click', onCaptureClick, true);
    return () => document.removeEventListener('click', onCaptureClick, true);
  }, [show]);

  useEffect(() => {
    if (!show) return;
    const activeEl =
      document.activeElement instanceof HTMLElement && document.activeElement !== document.body
        ? document.activeElement
        : null;
    previousFocusRef.current = activeEl ?? lastOpenerRef.current;
    const panel = panelRef.current;
    if (panel && !panel.contains(document.activeElement)) {
      const first = getFocusableElements(panel)[0];
      (first ?? panel).focus();
    }
    return () => {
      const prev = previousFocusRef.current;
      previousFocusRef.current = null;
      lastOpenerRef.current = null;
      if (prev?.isConnected) prev.focus();
    };
  }, [show]);

  useEffect(() => {
    if (!show) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onHide();
        return;
      }
      if (e.key !== 'Tab') return;
      const panel = panelRef.current;
      if (!panel) return;
      const focusables = getFocusableElements(panel);
      if (focusables.length === 0) {
        e.preventDefault();
        panel.focus();
        return;
      }
      const active = document.activeElement;
      const idx = active instanceof HTMLElement ? focusables.indexOf(active) : -1;
      e.preventDefault();
      if (e.shiftKey) {
        const nextIdx = idx <= 0 ? focusables.length - 1 : idx - 1;
        focusables[nextIdx].focus();
      } else {
        const nextIdx = idx < 0 || idx >= focusables.length - 1 ? 0 : idx + 1;
        focusables[nextIdx].focus();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [show, onHide]);

  useEffect(() => {
    document.body.style.overflow = show ? 'hidden' : '';
    return () => { document.body.style.overflow = ''; };
  }, [show]);

  const changeStatus = async (newStatus: string, scheduledAt?: string) => {
    if (!post || !token) return;
    setActionLoading(true);
    setActionError('');
    try {
      const formData = new FormData();
      formData.append('content', post.content);
      formData.append('post_type', post.post_type);
      formData.append('status', newStatus);
      if (scheduledAt) {
        formData.append('scheduled_at', scheduledAt);
      } else if (post.scheduled_at && newStatus === 'scheduled') {
        formData.append('scheduled_at', post.scheduled_at);
      }

      await apiClient.putForm(`/api/posts/${post.id}`, formData);
      onActionSuccess?.();
      onHide();
    } catch (error) {
      setActionError(
        error instanceof ApiError
          ? error.detail
          : 'No se ha actualizado la pieza. Vuelve a intentarlo.',
      );
    } finally {
      setActionLoading(false);
    }
  };

  const unscheduleSequence = async () => {
    if (!post || !token) return;
    setActionLoading(true);
    setActionError('');
    try {
      await storiesApi.unschedule(post.id);
      onActionSuccess?.();
      onHide();
    } catch (error) {
      setActionError(
        error instanceof ApiError
          ? error.detail
          : 'No se ha pasado a borrador la secuencia. Vuelve a intentarlo.',
      );
    } finally {
      setActionLoading(false);
    }
  };

  const deletePost = async () => {
    if (!post || !token) return;
    setActionLoading(true);
    setActionError('');
    try {
      await apiClient.delete(`/api/posts/${post.id}`);
      onActionSuccess?.();
      onHide();
    } catch (error) {
      setActionError(
        error instanceof ApiError
          ? error.detail
          : 'No se ha eliminado la pieza. Vuelve a intentarlo.',
      );
      setActionStep('idle');
    } finally {
      setActionLoading(false);
    }
  };

  const confirmSchedule = () => {
    if (!scheduleDate) {
      setActionError('Elige una fecha y hora para programar la pieza.');
      return;
    }
    setActionError('');
    void changeStatus('scheduled', fromDatetimeLocalValue(scheduleDate, tz));
  };

  const resolveUncertain = async (published: boolean) => {
    if (!post || !token) return;
    setActionLoading(true);
    setActionError('');
    try {
      await apiClient.post(`/api/posts/${post.id}/resolve-uncertain`, { published });
      onActionSuccess?.();
      onHide();
    } catch (error) {
      setActionError(
        error instanceof ApiError
          ? error.detail
          : 'No se ha confirmado el estado. Vuelve a intentarlo.',
      );
    } finally {
      setActionLoading(false);
    }
  };

  if (!show || !post) return null;

  const rawFormat = (post.content_format ?? post.post_type ?? 'post').toLowerCase();
  const formatInfo = formatBadgeInfo(post);
  const formatChipLabel = isSequence
    ? `Secuencia de ${frameCount} Stories`
    : formatTypeHeading(formatInfo);
  const carouselImages = !isSequence ? postGalleryImages(post, 640) : [];
  const hasCarouselGallery = carouselImages.length > 1;
  const safeCarouselIndex = hasCarouselGallery
    ? Math.min(carouselImages.length - 1, Math.max(0, carouselIndex))
    : 0;
  // Los vídeos sincronizados llegan como `VIDEO`, sin formato: también traen tasa de salto
  const isReel = rawFormat === 'reel' || /^(video|reels?)$/i.test(post.post_type ?? '');
  const isProposal = resolvePostStatus(post.status, post.is_ai_generated) === 'proposal';
  const isImage = post.media_url?.match(/\.(jpeg|jpg|gif|png|webp|svg)(\?.*)?$/i);
  const isVideo = post.post_type === 'reel' ||
    !!post.media_url?.match(/\.(mp4|webm|ogg|mov)(\?.*)?$/i);
  // La media de una Story en el CDN de Instagram caduca: se muestra su miniatura guardada
  const storyThumbnail = isStory ? postThumbnailUrl(post, 640) : null;
  const cover = postThumbnailUrl(post, 640);
  // Vídeo caducado, o sin vídeo por audio con copyright: queda la portada
  const showCover = !!cover && (videoFailed || (!post.media_url && !post.drive_file_id));
  const storyIsLive = !!post.publication_date &&
    Date.now() - new Date(post.publication_date).getTime() < STORY_LIFETIME_MS;

  const editBtn = !isSequence && onEdit ? (
    <button
      type="button"
      className="sl-key"
      onClick={() => { onHide(); onEdit(); }}
      disabled={actionLoading}
    >
      Editar pieza
    </button>
  ) : null;

  const deleteBtn = (
    <button
      type="button"
      className="sl-key sl-key--no pdm-push"
      onClick={() => setActionStep('deleting')}
      disabled={actionLoading}
    >
      Eliminar
    </button>
  );

  const renderFooter = () => {
    if (actionStep === 'deleting') {
      return (
        <div className="pdm-footer">
          <p className="pdm-confirm-q">¿Eliminar esta pieza?</p>
          <p className="pdm-confirm-sub">Se elimina de forma permanente.</p>
          <div className="pdm-footer-row">
            <button
              type="button"
              className="sl-key"
              onClick={() => setActionStep('idle')}
              disabled={actionLoading}
              autoFocus
            >
              Conservar
            </button>
            <button
              type="button"
              className="sl-key sl-key--kill"
              onClick={deletePost}
              disabled={actionLoading}
            >
              {actionLoading ? 'Eliminando...' : 'Eliminar pieza'}
            </button>
          </div>
        </div>
      );
    }

    if (actionStep === 'scheduling') {
      return (
        <div className="pdm-footer">
          <div className="pdm-footer-row pdm-footer-row--end">
            <div className="pdm-field">
              <label htmlFor="pdm-new-date" className="pdm-field-label">
                Nueva fecha y hora
              </label>
              <input
                id="pdm-new-date"
                type="datetime-local"
                className="pdm-schedule-input"
                value={scheduleDate}
                onChange={e => {
                  setScheduleDate(e.target.value);
                  if (actionError) setActionError('');
                }}
                autoFocus
              />
            </div>
            <button
              type="button"
              className="sl-key sl-key--pri"
              onClick={confirmSchedule}
              disabled={actionLoading}
            >
              {actionLoading ? 'Programando...' : 'Programar pieza'}
            </button>
            <button
              type="button"
              className="sl-key"
              onClick={() => { setActionStep('idle'); setActionError(''); }}
              disabled={actionLoading}
            >
              Volver
            </button>
          </div>
          <ScheduleZoneHint value={scheduleDate} timezone={tz} secondaryTimezone={zones?.secondary} />
        </div>
      );
    }

    if (post.status === 'publish_uncertain') {
      return (
        <div className="pdm-footer">
          <p className="pdm-confirm-q">¿Llegó a publicarse en Instagram?</p>
          <p className="pdm-confirm-sub">
            No se ha podido confirmar. Compruébalo en tu perfil antes de responder.
          </p>
          <div className="pdm-footer-row">
            <button
              type="button"
              className="sl-key"
              onClick={() => resolveUncertain(true)}
              disabled={actionLoading}
            >
              Se publicó
            </button>
            <button
              type="button"
              className="sl-key"
              onClick={() => resolveUncertain(false)}
              disabled={actionLoading}
            >
              No se publicó
            </button>
            {deleteBtn}
          </div>
        </div>
      );
    }

    if (isSequence) {
      const storiesLabel =
        post.status === 'published' || post.status === 'sequence_done'
          ? 'Ver en Stories'
          : 'Abrir en Stories';
      return (
        <div className="pdm-footer">
          <div className="pdm-footer-row">
            <button
              type="button"
              className="sl-key sl-key--pri"
              onClick={() => {
                onHide();
                onOpenStories?.(post.id, post.instagram_account_id ?? undefined);
              }}
            >
              {storiesLabel}
            </button>
            {post.status === 'scheduled' && (
              <button
                type="button"
                className="sl-key"
                onClick={unscheduleSequence}
                disabled={actionLoading}
              >
                {actionLoading ? 'Guardando...' : 'Pasar a borrador'}
              </button>
            )}
            {deleteBtn}
          </div>
        </div>
      );
    }

    if (isProposal) {
      return (
        <div className="pdm-footer">
          <div className="pdm-footer-row">
            {onViewProposal && (
              <button
                type="button"
                className="sl-key sl-key--pri"
                onClick={() => { onHide(); onViewProposal(); }}
              >
                Ver en la propuesta
              </button>
            )}
            {deleteBtn}
          </div>
        </div>
      );
    }

    switch (post.status) {
      case 'draft':
        return (
          <div className="pdm-footer">
            <div className="pdm-footer-row">
              <button
                type="button"
                className="sl-key sl-key--pri"
                onClick={() => { setScheduleDate(''); setActionStep('scheduling'); }}
                disabled={actionLoading}
              >
                Programar pieza
              </button>
              {editBtn}
              {deleteBtn}
            </div>
          </div>
        );

      case 'scheduled':
        return (
          <div className="pdm-footer">
            <div className="pdm-footer-row">
              <button
                type="button"
                className="sl-key sl-key--pri"
                onClick={() => { setScheduleDate(''); setActionStep('scheduling'); }}
                disabled={actionLoading}
              >
                Cambiar fecha
              </button>
              <button
                type="button"
                className="sl-key"
                onClick={() => changeStatus('draft')}
                disabled={actionLoading}
              >
                {actionLoading ? 'Guardando...' : 'Pasar a borrador'}
              </button>
              {editBtn}
              {deleteBtn}
            </div>
          </div>
        );

      case 'published':
      case 'sequence_done':
        return (
          <div className="pdm-footer">
            <div className="pdm-footer-row">
              {editBtn}
              {deleteBtn}
            </div>
          </div>
        );

      case 'failed':
        return (
          <div className="pdm-footer">
            <div className="pdm-footer-row">
              <button
                type="button"
                className="sl-key sl-key--pri"
                onClick={() => changeStatus('scheduled')}
                disabled={actionLoading}
              >
                {actionLoading ? 'Reintentando...' : 'Reintentar publicación'}
              </button>
              <button
                type="button"
                className="sl-key"
                onClick={() => { setScheduleDate(''); setActionStep('scheduling'); }}
                disabled={actionLoading}
              >
                Cambiar fecha
              </button>
              {editBtn}
              {deleteBtn}
            </div>
          </div>
        );

      default:
        return (
          <div className="pdm-footer">
            <div className="pdm-footer-row">
              {editBtn}
              {deleteBtn}
            </div>
          </div>
        );
    }
  };

  const frames = post.content_structure?.frames ?? [];
  const isSeqPublished = post.status === 'published' || post.status === 'sequence_done';

  const clockIso = isSeqPublished
    ? (post.publication_date ?? post.scheduled_at)
    : (post.scheduled_at ?? post.publication_date);
  const isPublishedClock = !!(post.publication_date && (isSeqPublished || !post.scheduled_at));
  const hasTwoZones = !!(zones?.secondary && zones.secondary !== tz && clockIso);
  const hasMeta =
    post.is_ai_generated ||
    (!!post.scheduled_at && !hasTwoZones) ||
    (!!post.publication_date && !hasTwoZones) ||
    (!post.scheduled_at && !post.publication_date) ||
    (!isSequence && !!post.collaborators && post.collaborators.length > 0);

  return (
    <div className="pdm-backdrop" onClick={onHide}>
      <div
        ref={panelRef}
        className="pdm-panel"
        role="dialog"
        aria-modal="true"
        aria-label="Detalle de la pieza"
        tabIndex={-1}
        onClick={e => e.stopPropagation()}
      >
        <div className="pdm-grid">
          {/* ── Media column ─────────────────────── */}
          <div className="pdm-media">
            {hasCarouselGallery ? (
              <>
                <AuthImage
                  placeholderArt
                  key={carouselImages[safeCarouselIndex]}
                  src={carouselImages[safeCarouselIndex]}
                  alt={`Imagen ${safeCarouselIndex + 1} de ${carouselImages.length}`}
                  className="pdm-media-img"
                  loading="lazy"
                />
                <button
                  type="button"
                  className="pdm-carousel-nav pdm-carousel-prev"
                  aria-label="Anterior"
                  disabled={safeCarouselIndex === 0}
                  onClick={() => setCarouselIndex(i => Math.max(0, i - 1))}
                >
                  <i className="bi bi-chevron-left" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  className="pdm-carousel-nav pdm-carousel-next"
                  aria-label="Siguiente"
                  disabled={safeCarouselIndex === carouselImages.length - 1}
                  onClick={() => setCarouselIndex(i => Math.min(carouselImages.length - 1, i + 1))}
                >
                  <i className="bi bi-chevron-right" aria-hidden="true" />
                </button>
                <span className="pdm-carousel-count">
                  {safeCarouselIndex + 1}/{carouselImages.length}
                </span>
              </>
            ) : storyThumbnail ? (
              <AuthImage placeholderArt src={storyThumbnail} alt="story" className="pdm-media-img" loading="lazy" />
            ) : showCover && !coverFailed ? (
              <AuthImage placeholderArt
                src={cover}
                alt="publicación"
                className="pdm-media-img"
                loading="lazy"
                onError={() => setCoverFailed(true)}
              />
            ) : videoFailed ? (
              <div className="pdm-media-none">
                <i className="bi bi-image"></i>
              </div>
            ) : post.media_url && !showCover ? (
              isImage ? (
                <AuthImage placeholderArt
                  src={showOriginal ? post.media_url : postThumbnailUrl(post, 640) ?? post.media_url}
                  alt="publicación"
                  className={`pdm-media-img${showOriginal ? '' : ' pdm-media-zoomable'}`}
                  loading="lazy"
                  onClick={() => setShowOriginal(true)}
                />
              ) : isVideo ? (
                <video
                  src={post.media_url}
                  className="pdm-media-video"
                  controls
                  playsInline
                  preload="auto"
                  onError={() => setVideoFailed(true)}
                  onLoadedMetadata={e => { (e.target as HTMLVideoElement).currentTime = 0.001; }}
                />
              ) : null
            ) : post.drive_file_id && !driveFailed ? (
              <AuthImage placeholderArt
                src={(showOriginal ? postOriginalUrl(post) : postThumbnailUrl(post, 640)) ?? undefined}
                alt="publicación"
                className={`pdm-media-img${showOriginal ? '' : ' pdm-media-zoomable'}`}
                loading="lazy"
                onClick={() => setShowOriginal(true)}
                onError={() => setDriveFailed(true)}
              />
            ) : (
              <div className="pdm-media-none">
                <i className="bi bi-image"></i>
              </div>
            )}
          </div>

          {/* ── Content column ───────────────────── */}
          <div className="pdm-bd">
            <div className="pdm-body">
              <div className="pdm-topbar-row">
                <div className="pdm-topbar-chips">
                  <span className="pdm-chip">
                    <PostStatusGlyph status={post.status} isAiGenerated={post.is_ai_generated} showLabel />
                  </span>
                  <span className="pdm-chip">
                    <FormatIcon icon={formatInfo.icon} />
                    <span>{formatChipLabel}</span>
                  </span>
                </div>
                <button type="button" className="pdm-close-btn" onClick={onHide} aria-label="Cerrar">
                  {/* Dibujado: el «×» de la fuente queda por debajo del centro */}
                  <CloseIcon />
                </button>
              </div>

              {isSequence ? (
                <ul className="pdm-seq-list">
                  {frames.map((frame, i) => {
                    const thumb = sequenceFrameImageUrl(frame);
                    const metric = seqMetrics?.[i] ?? null;
                    return (
                      <li key={frame.index ?? i} className="pdm-seq-item">
                        {thumb ? (
                          <AuthImage placeholderArt src={thumb} alt="" className="pdm-seq-thumb" />
                        ) : (
                          <span className="pdm-seq-thumb pdm-seq-thumb--empty" aria-hidden="true">
                            <FormatIcon icon={frame.media_type === 'video' ? 'reel' : 'story'} />
                          </span>
                        )}
                        <div>
                          <strong>{frame.index ?? i + 1}. {frame.text}</strong>
                          <small className="pdm-seq-sub">
                            {!isSeqPublished
                              ? sequenceFrameStatusLabel(frame.state)
                              : !metric && !seqMetrics && metricsPending
                                ? <span className="pdm-gh" aria-hidden="true" />
                              : !metric && !seqMetrics && metricsFailed
                                ? 'No se han cargado las métricas'
                              : metric
                                ? formatSequenceFrameMetrics(metric)
                                : 'Métricas disponibles en la próxima sincronización'}
                          </small>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="pdm-caption">{post.content}</p>
              )}

              {hasTwoZones && clockIso && zones?.secondary && (
                <div className="pdm-clocks" data-testid="detail-clocks">
                  <div>
                    <small>{zoneLabel(tz)}, {isPublishedClock ? 'publicada' : 'publica'}</small>
                    <strong>{formatClockTime(clockIso, tz)}</strong>
                    <span>{formatClockDay(clockIso, tz)}</span>
                  </div>
                  <div>
                    <small>{zoneLabel(zones.secondary)}, tú</small>
                    <strong>{formatClockTime(clockIso, zones.secondary)}</strong>
                    <span>{formatClockDay(clockIso, zones.secondary)}</span>
                  </div>
                </div>
              )}

              {hasMeta && (
                <dl className="pdm-meta">
                  {post.is_ai_generated && (
                    <>
                      <dt>Origen</dt>
                      <dd className="pdm-meta-origin">
                        <BillyHelmet decorative />
                        <span>Propuesta por Billy</span>
                      </dd>
                    </>
                  )}
                  {post.scheduled_at && !hasTwoZones && (
                    <>
                      <dt>Programada</dt>
                      <dd>{formatMockupDate(post.scheduled_at, tz)}</dd>
                    </>
                  )}
                  {post.publication_date && !hasTwoZones && (
                    <>
                      <dt>Publicada</dt>
                      <dd>{formatMockupDate(post.publication_date, tz)}</dd>
                    </>
                  )}
                  {!post.scheduled_at && !post.publication_date && (
                    <>
                      <dt>Programada</dt>
                      <dd>Sin fecha</dd>
                    </>
                  )}
                  {!isSequence && post.collaborators && post.collaborators.length > 0 && (
                    <>
                      <dt>Colaboradores</dt>
                      <dd data-testid="post-collaborators">
                        {post.collaborators.map(c => `@${c}`).join(', ')}
                      </dd>
                    </>
                  )}
                </dl>
              )}

              {post.quality_report?.schedule_adjustment && (
                <div className="pdm-schedule-adjusted" data-testid="schedule-adjustment">
                  <i className="bi bi-arrow-left-right" aria-hidden="true"></i>
                  <span>
                    Billy lo movió del {localWeekday(post.quality_report.schedule_adjustment.from)} al{' '}
                    {localWeekday(post.quality_report.schedule_adjustment.to)} para respetar tus días de publicación.
                  </span>
                </div>
              )}

              {!isSequence && isStory && storyMetrics && (
                <div className="pdm-story-performance" data-testid="story-performance">
                  <h6 className="pdm-story-title">Rendimiento de la Story</h6>
                  <div className="pdm-story-grid">
                    {STORY_METRICS.map(({ label, value }) => {
                      const metricValue = value(storyMetrics);
                      return metricValue == null ? null : (
                        <div key={label} className="pdm-story-metric">
                          <span className="pdm-story-value">{metricValue.toLocaleString('es-ES')}</span>
                          <span className="pdm-story-label">{label}</span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
              {!isSequence && isStory && storyMetrics === null && storyIsLive && (
                <p className="pdm-story-pending">
                  <i className="bi bi-hourglass-split" aria-hidden="true"></i>
                  Métricas disponibles en la próxima sincronización
                </p>
              )}

              {post.status === 'published' && !isStory && postMetrics && (
                <div className="pdm-story-performance pdm-post-performance" data-testid="post-performance">
                  <h6 className="pdm-story-title">Rendimiento</h6>
                  <div className="pdm-story-grid">
                    {POST_METRICS.map(({ key, label, suffix }) => {
                      const value = postMetrics[key];
                      return value == null ? null : (
                        <div key={key} className="pdm-story-metric">
                          <span className="pdm-story-value">{value.toLocaleString('es-ES')}{suffix}</span>
                          <span className="pdm-story-label">{label}</span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
              {post.status === 'published' && !isStory && postMetrics === null && (
                <p className="pdm-story-pending">
                  <i className="bi bi-hourglass-split" aria-hidden="true"></i>
                  Métricas disponibles en la próxima sincronización
                </p>
              )}

              {/* Los nombres se ven al momento; las cifras, al llegar */}
              {!isSequence && metricsPending && (
                <div
                  className={`pdm-story-performance${isStory ? '' : ' pdm-post-performance'}`}
                  data-testid="performance-loading"
                >
                  <h6 className="pdm-story-title">{isStory ? 'Rendimiento de la Story' : 'Rendimiento'}</h6>
                  <p className="visually-hidden" role="status">Cargando las métricas</p>
                  <div className="pdm-story-grid">
                    {(isStory
                      ? STORY_METRICS
                      : POST_METRICS.filter(m => m.key !== 'reels_skip_rate' || isReel)
                    ).map(({ label }) => (
                      <div key={label} className="pdm-story-metric">
                        <span className="pdm-story-value"><span className="pdm-gh pdm-gh--short" aria-hidden="true" /></span>
                        <span className="pdm-story-label">{label}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {metricsFailed && (
                <div className="pdm-load-error" role="alert">
                  <span>No se han cargado las métricas.</span>
                  <button type="button" className="sl-key sl-key--sm" onClick={() => setRetry(r => r + 1)}>
                    Reintentar
                  </button>
                </div>
              )}

              {/* ── Comunidad (Fase F): solo sugerencias para copiar ── */}
              {(post.status === 'published' || (strategyMode === 'commercial_campaign' && accountId)) && (
                <div>
                  {post.status === 'published' && (
                    <CommentTriage postId={post.id} strategyMode={strategyMode ?? undefined} />
                  )}
                  {strategyMode === 'commercial_campaign' && accountId && (
                    <DmFunnel strategyMode={strategyMode} accountId={accountId} />
                  )}
                </div>
              )}
            </div>

            {actionError && (
              <div className="pdm-error-strip" role="alert">
                <i className="bi bi-exclamation-circle" aria-hidden="true"></i>
                {actionError}
              </div>
            )}

            {renderFooter()}
          </div>
        </div>
      </div>
    </div>
  );
};

export default PostDetailModal;
