import React, { useState, useEffect } from 'react';
import type { FormEvent } from 'react';
import { useAuth } from '../../context/AuthContext';
import { apiClient, ApiError } from '../../api/client';
import { postThumbnailUrl } from '../../api/media';
import type { Post, InstagramAccount, CarouselSlide } from '../../types';
import CarouselEditor from '../studio/CarouselEditor';
import BeatSheet from '../studio/BeatSheet';
import ScheduleZoneHint from './ScheduleZoneHint';
import MediaSafeZonePreview from '../studio/MediaSafeZonePreview';
import type { SafeZoneKind } from '../studio/safeZones';
import { CENTERED_FRAMING, cropImageFile, type Framing } from '../../utils/imageCrop';
import { MAX_COLLABORATORS, normalizeCollaborators } from '../../utils/collaborators';
import { accountZones, fromDatetimeLocalValue, toDatetimeLocalValue } from '../../utils/timezone';
import '../planner/PlannerKeys.css';
import './CreatePost.css';
import './EditPostForm.css';
import CloseIcon from '../common/CloseIcon';

interface EditPostFormProps {
  post: Post;
  onSave: () => void;
  onCancel: () => void;
}

const POST_TYPES = [
  { value: 'post',     label: 'Post',     icon: 'bi-image' },
  { value: 'reel',     label: 'Reel',     icon: 'bi-camera-video' },
  { value: 'carousel', label: 'Carrusel', icon: 'bi-collection' },
  { value: 'story',    label: 'Story',    icon: 'bi-phone' },
];

const safeZoneKind = (postType: string): SafeZoneKind =>
  postType === 'reel' ? 'reel' : postType === 'story' ? 'story' : 'feed';

const isImageUrl = (url: string) => /\.(jpeg|jpg|gif|png|webp|svg)(\?.*)?$/i.test(url);

const EditPostForm: React.FC<EditPostFormProps> = ({ post, onSave, onCancel }) => {
  const { token } = useAuth();
  const [content, setContent]               = useState(post.content);
  const [mediaFile, setMediaFile]           = useState<File | null>(null);
  const [mediaPreview, setMediaPreview]     = useState<string | null>(null);
  const [currentMediaUrl]                   = useState<string | null>(post.media_url);
  const isPublished = post.status === 'published';
  const savedThumbnailUrl = isPublished && !currentMediaUrl ? postThumbnailUrl(post, 640) : null;
  const [postType, setPostType]             = useState(post.post_type);
  const [status, setStatus]                 = useState(post.status === 'failed' ? 'draft' : post.status);
  // Instante UTC; el input lo muestra y lo lee en la zona de la cuenta elegida (AD-9)
  const [scheduledAt, setScheduledAt]       = useState(post.scheduled_at ?? '');
  const [selectedAccountId, setSelectedAccountId] = useState(
    post.instagram_account_id ? String(post.instagram_account_id) : ''
  );
  const [instagramAccounts, setInstagramAccounts] = useState<InstagramAccount[]>([]);
  const [slides, setSlides] = useState<CarouselSlide[] | null>(post.content_structure?.slides ?? null);
  const reelBeats = post.content_structure?.beats;
  const zones = accountZones(instagramAccounts, selectedAccountId ? Number(selectedAccountId) : null);
  const displayedDateIso = isPublished ? (scheduledAt || post.publication_date || '') : scheduledAt;
  const scheduledLocal = displayedDateIso ? toDatetimeLocalValue(displayedDateIso, zones.primary) : '';
  const [collaborators, setCollaborators] = useState<string[]>(post.collaborators ?? []);
  const [collabInput, setCollabInput]     = useState('');
  const [collabError, setCollabError]     = useState('');
  const [framing, setFraming]             = useState<Framing>(CENTERED_FRAMING);
  const [framingEdited, setFramingEdited] = useState(false);
  const [loading, setLoading]   = useState(false);
  const [message, setMessage]   = useState('');
  const [isError, setIsError]   = useState(false);
  const isUncertain = post.status === 'publish_uncertain';

  useEffect(() => {
    if (!token) return;
    apiClient.get<InstagramAccount[]>('/instagram/accounts')
      .then(setInstagramAccounts)
      .catch(() => {});
  }, [token]);

  const commitCollaborators = (): string[] | null => {
    const tokens = collabInput.split(',').filter(t => t.trim());
    if (tokens.length === 0) {
      setCollabError('');
      return collaborators;
    }
    if (collaborators.length >= MAX_COLLABORATORS) {
      setCollabError(`Usernames de Instagram válidos (letras, números, punto y guion bajo), máximo ${MAX_COLLABORATORS}.`);
      return null;
    }
    const next = normalizeCollaborators([...collaborators, ...tokens]);
    if (!next) {
      setCollabError(`Usernames de Instagram válidos (letras, números, punto y guion bajo), máximo ${MAX_COLLABORATORS}.`);
      return null;
    }
    setCollaborators(next);
    setCollabInput('');
    setCollabError('');
    return next;
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] ?? null;
    setMediaFile(file);
    setFraming(CENTERED_FRAMING);
    setFramingEdited(false);
    if (!file) { setMediaPreview(null); return; }
    const reader = new FileReader();
    reader.onloadend = () => setMediaPreview(reader.result as string);
    reader.readAsDataURL(file);
  };

  const handleFramingChange = (next: Framing) => {
    setFraming(next);
    setFramingEdited(true);
  };

  // Displayed media: new file preview takes priority over current URL or saved thumbnail
  const displayPreview = mediaPreview ?? currentMediaUrl ?? savedThumbnailUrl;
  const displayIsImage = displayPreview
    ? (mediaPreview ? mediaPreview.startsWith('data:image') : isImageUrl(displayPreview))
    : false;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (isUncertain) return;
    setMessage(''); setIsError(false);

    const nextCollaborators = commitCollaborators();
    if (!nextCollaborators) return;

    setLoading(true);

    if (!token) {
      setMessage('No hay sesión activa.');
      setIsError(true); setLoading(false); return;
    }
    if (!currentMediaUrl && !savedThumbnailUrl && !mediaFile) {
      setMessage('Un archivo multimedia es obligatorio para Instagram.');
      setIsError(true); setLoading(false); return;
    }

    const kind = safeZoneKind(postType);
    let uploadFile: File | null = null;
    if (mediaFile) {
      try {
        uploadFile = await cropImageFile(mediaFile, kind, framing);
      } catch {
        setMessage('No se ha podido preparar la imagen recortada. Vuelve a intentarlo.');
        setIsError(true); setLoading(false); return;
      }
    } else if (framingEdited && currentMediaUrl && displayIsImage) {
      try {
        const res = await fetch(currentMediaUrl);
        if (!res.ok) {
          throw new Error('download failed');
        }
        const blob = await res.blob();
        const sourceFile = new File([blob], 'media.png', { type: blob.type || 'image/png' });
        uploadFile = await cropImageFile(sourceFile, kind, framing);
      } catch {
        setMessage('No se ha podido descargar la imagen para recortarla. Vuelve a intentarlo.');
        setIsError(true); setLoading(false); return;
      }
    }

    const formData = new FormData();
    formData.append('content', content);
    formData.append('post_type', postType);
    if (!isPublished) {
      formData.append('status', status);
      if (scheduledAt) formData.append('scheduled_at', scheduledAt);
    }
    if (uploadFile) formData.append('media_file', uploadFile, uploadFile.name);
    if (selectedAccountId) formData.append('instagram_account_id', selectedAccountId);
    // Solo se reenvía la estructura si sigue siendo un carrusel; si no, se conserva la guardada
    if (postType === 'carousel' && slides) {
      formData.append('content_format', 'carousel');
      formData.append('content_structure', JSON.stringify({ ...post.content_structure, slides }));
    }

    // Solo se envía si hay colaboradores o si había y se han quitado todos
    if (nextCollaborators.length > 0 || (post.collaborators?.length ?? 0) > 0) {
      formData.append('collaborators', JSON.stringify(nextCollaborators));
    }

    try {
      await apiClient.putForm(`/api/posts/${post.id}`, formData);
      setMessage('Publicación actualizada.');
      onSave();
    } catch (error) {
      if (error instanceof ApiError) {
        setMessage(
          error.code === 'STORY_SEQUENCE'
            ? 'Esta secuencia solo se edita desde Stories.'
            : error.detail || 'No se ha guardado la publicación. Vuelve a intentarlo.',
        );
      } else {
        setMessage('No se ha guardado la publicación. Vuelve a intentarlo.');
      }
      setIsError(true);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="cp-wrap epf-wrap">
      <form className="epf-form" onSubmit={handleSubmit}>
        <div className="epf-scroll">

        {isUncertain && (
          <div className="cp-alert cp-alert-warning" role="status">
            <i className="bi bi-exclamation-triangle" aria-hidden="true"></i>
            <span>
              Publicación incierta: no es editable hasta confirmar si salió en Instagram.
            </span>
          </div>
        )}

        {/* ── Media ─────────────────────────────────────── */}
        <div className="cp-field">
          <span className="cp-section-label">Imagen o vídeo</span>
          {displayPreview ? (
            <div className="cp-media-stage">
              <MediaSafeZonePreview
                src={displayPreview}
                isVideo={!displayIsImage}
                kind={safeZoneKind(postType)}
                framing={framing}
                onFramingChange={isUncertain || (!currentMediaUrl && !mediaFile) ? undefined : handleFramingChange}
              />
              <label className={`cp-change-file${loading || isUncertain ? ' disabled' : ''}`}>
                <input
                  type="file"
                  accept="image/*,video/*"
                  onChange={handleFileChange}
                  disabled={loading || isUncertain}
                />
                <i className="bi bi-arrow-repeat" aria-hidden="true"></i>
                <span>Cambiar archivo</span>
              </label>
            </div>
          ) : (
            <div className="cp-upload-zone">
              <input
                type="file"
                accept="image/*,video/*"
                onChange={handleFileChange}
                disabled={loading || isUncertain}
              />
              <i className="bi bi-cloud-arrow-up cp-upload-icon" aria-hidden="true"></i>
              <span className="cp-upload-text">Arrastra tu archivo aquí</span>
              <span className="cp-upload-hint">o haz clic para seleccionar</span>
            </div>
          )}
        </div>

        {/* ── Caption ───────────────────────────────────── */}
        <div className="cp-field">
          <label htmlFor="epf-content" className="cp-section-label">Texto</label>
          <textarea
            id="epf-content"
            className="cp-textarea"
            placeholder="Texto de la publicación..."
            value={content}
            onChange={e => setContent(e.target.value)}
            rows={5}
            required={postType !== 'story'}
            disabled={loading || isUncertain || postType === 'story'}
          />
          {postType === 'story' && (
            <p className="cp-story-notice">El caption no se publica en las Stories</p>
          )}
        </div>

        {/* ── Estructura guardada desde el Studio ─────────── */}
        {postType === 'carousel' && slides && (
          <div className="cp-field">
            <span className="cp-section-label">Diapositivas</span>
            <CarouselEditor slides={slides} onSlidesChange={setSlides} readOnly={loading || isUncertain} />
          </div>
        )}
        {postType === 'reel' && reelBeats && reelBeats.beats.length > 0 && (
          <div className="cp-field">
            <BeatSheet beats={reelBeats.beats} totalSeconds={reelBeats.total_s} loopsToHook={reelBeats.loops_to_hook} />
          </div>
        )}

        {/* ── Post type ─────────────────────────────────── */}
        <div className="cp-field">
          <span className="cp-section-label">Formato</span>
          <div className="cp-type-grid">
            {POST_TYPES.map(t => (
              <button
                type="button"
                key={t.value}
                className={`cp-type-card${postType === t.value ? ' active' : ''}`}
                aria-pressed={postType === t.value}
                onClick={() => setPostType(t.value)}
                disabled={loading || isUncertain}
              >
                <i className={`bi ${t.icon}`} aria-hidden="true"></i>
                <span>{t.label}</span>
              </button>
            ))}
          </div>
        </div>

        {/* ── Status ────────────────────────────────────── */}
        {!isPublished && (
          <div className="cp-field">
            <span className="cp-section-label">Estado</span>
            <div className="cp-status-toggle">
              <button
                type="button"
                className={`cp-status-btn${status === 'draft' ? ' active' : ''}`}
                aria-pressed={status === 'draft'}
                onClick={() => setStatus('draft')}
                disabled={loading || isUncertain}
              >
                Borrador
              </button>
              <button
                type="button"
                className={`cp-status-btn${status === 'scheduled' ? ' active' : ''}`}
                aria-pressed={status === 'scheduled'}
                onClick={() => setStatus('scheduled')}
                disabled={loading || isUncertain}
              >
                Programada
              </button>
            </div>
          </div>
        )}

        {/* ── Schedule datetime ─────────────────────────── */}
        <div className="cp-field">
          <label htmlFor="epf-scheduled" className="cp-section-label">Fecha y hora</label>
          <input
            id="epf-scheduled"
            type="datetime-local"
            className="cp-input"
            value={scheduledLocal}
            onChange={e => setScheduledAt(e.target.value ? fromDatetimeLocalValue(e.target.value, zones.primary) : '')}
            disabled={loading || isUncertain || isPublished || status !== 'scheduled'}
          />
          {!isPublished && status === 'scheduled' && (
            <ScheduleZoneHint value={scheduledLocal} timezone={zones.primary} secondaryTimezone={zones.secondary} />
          )}
        </div>

        {/* ── Instagram account ─────────────────────────── */}
        {instagramAccounts.length > 0 && (
          <div className="cp-field">
            <label htmlFor="epf-account" className="cp-section-label">Cuenta de Instagram</label>
            <select
              id="epf-account"
              className="cp-select"
              value={selectedAccountId}
              onChange={e => setSelectedAccountId(e.target.value)}
              disabled={loading || isUncertain}
            >
              <option value="">Sin cuenta específica</option>
              {instagramAccounts.map(acc => (
                <option key={acc.id} value={acc.id}>
                  @{acc.username ?? acc.account_name}
                </option>
              ))}
            </select>
          </div>
        )}

        {/* ── Colaboradores ─────────────────────────────── */}
        <div className="cp-field">
          <label htmlFor="epf-collaborators" className="cp-section-label">
            Colaboradores (máximo {MAX_COLLABORATORS})
          </label>
          <div className="cp-chips">
            {collaborators.map(name => (
              <span key={name} className="cp-chip" data-testid="collaborator-chip">
                @{name}
                <button
                  type="button"
                  className="cp-chip-remove"
                  aria-label={`Quitar ${name}`}
                  onClick={() => setCollaborators(collaborators.filter(c => c !== name))}
                  disabled={loading || isUncertain}
                >
                  <CloseIcon size={10} />
                </button>
              </span>
            ))}
          </div>
          <input
            id="epf-collaborators"
            type="text"
            className="cp-input"
            data-testid="collaborators-input"
            placeholder="@usuario y Enter"
            value={collabInput}
            onChange={e => setCollabInput(e.target.value)}
            onBlur={commitCollaborators}
            onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); commitCollaborators(); } }}
            disabled={loading || isUncertain || collaborators.length >= MAX_COLLABORATORS}
          />
          {collabError && <p className="cp-chip-error" role="alert">{collabError}</p>}
        </div>

        {/* ── Feedback ──────────────────────────────────── */}
        {message && (
          <p
            className={`cp-msg ${isError ? 'cp-msg-error' : 'cp-msg-success'}`}
            role={isError ? 'alert' : 'status'}
          >
            <i className={`bi ${isError ? 'bi-exclamation-circle' : 'bi-check-circle'}`} aria-hidden="true"></i>
            {message}
          </p>
        )}
        </div>

        {/* ── Actions ───────────────────────────────────── */}
        <div className="cp-actions epf-footer">
          <button type="button" className="sl-key" onClick={onCancel} disabled={loading}>
            Cancelar
          </button>
          <button type="submit" className="sl-key sl-key--pri" disabled={loading || isUncertain}>
            {loading ? 'Guardando...' : 'Guardar cambios'}
          </button>
        </div>

      </form>
    </div>
  );
};

export default EditPostForm;
