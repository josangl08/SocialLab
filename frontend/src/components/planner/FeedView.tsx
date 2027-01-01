import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import { apiClient } from '../../api/client';
import { postThumbnailUrl } from '../../api/media';
import type { InstagramAccount, Post } from '../../types';
import { accountZones, toWallClock } from '../../utils/timezone';
import { AuthImage } from '../media/AuthImage';
import PostStatusGlyph from '../posts/PostStatusGlyph';
import PostDetailModal from '../posts/PostDetailModal';
import { PhotoPlaceholder } from './PhotoPlaceholder';
import './PlannerKeys.css';
import './FeedView.css';

interface FeedViewProps {
  accountId: number | null;
  accounts?: InstagramAccount[];
  timezone?: string;
  secondaryTimezone?: string;
  refreshSignal?: number;
  onEdit?: (post: Post) => void;
  onActionSuccess?: () => void;
  onNewPost?: () => void;
}

const MESES_CORTOS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

const FORMAT_LABELS: Record<string, string> = {
  post: 'Post',
  image: 'Post',
  reel: 'Reel',
  video: 'Reel',
  carousel: 'Carrusel',
  carousel_album: 'Carrusel',
};

function isStoryPost(post: Post): boolean {
  const fmt = (post.content_format ?? '').toLowerCase();
  const pt = (post.post_type ?? '').toLowerCase();
  return fmt === 'story' || pt === 'story' || pt === 'stories';
}

function isProposalPost(post: Post): boolean {
  return (post.status as string) === 'proposal' || (post.status === 'draft' && !!post.is_ai_generated);
}

function hasPostDate(post: Post): boolean {
  const raw = post.scheduled_at || post.publication_date;
  if (!raw || typeof raw !== 'string' || !raw.trim()) return false;
  return Number.isFinite(new Date(raw).getTime());
}

function isPastProposal(post: Post, nowMs: number): boolean {
  if (!isProposalPost(post) || !post.scheduled_at) return false;
  const ts = new Date(post.scheduled_at).getTime();
  return Number.isFinite(ts) && ts < nowMs;
}

function postTimestamp(post: Post): number {
  const iso = post.publication_date ?? post.scheduled_at ?? post.created_at;
  return new Date(iso).getTime();
}

function shortDateInZone(post: Post, timezone?: string): string {
  const iso = post.publication_date ?? post.scheduled_at ?? post.created_at;
  const d = timezone ? toWallClock(iso, timezone) : new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return `${d.getDate()} ${MESES_CORTOS[d.getMonth()]}`;
}

function accountInitials(username: string | null | undefined): string {
  if (!username) return 'IG';
  const parts = username.split(/[._\s-]+/).filter(Boolean);
  if (parts.length >= 2) return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  return username.slice(0, 2).toUpperCase();
}

function formatBadge(post: Post): string | null {
  const raw = (post.content_format ?? post.post_type ?? 'post').toLowerCase();
  const label = FORMAT_LABELS[raw];
  return label && label !== 'Post' ? label : null;
}

const FeedView: React.FC<FeedViewProps> = ({
  accountId,
  accounts = [],
  timezone,
  refreshSignal = 0,
  onEdit,
  onActionSuccess,
  onNewPost,
}) => {
  const { token } = useAuth();
  const [posts, setPosts] = useState<Post[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [showScheduled, setShowScheduled] = useState(true);
  const [showProposal, setShowProposal] = useState(true);
  const [showDrafts, setShowDrafts] = useState(false);
  const [selectedPost, setSelectedPost] = useState<Post | null>(null);
  const [failedImages, setFailedImages] = useState<Record<number, boolean>>({});

  const activeAccount = useMemo(
    () => accounts.find(a => a.id === accountId) ?? accounts[0] ?? null,
    [accounts, accountId],
  );
  const username = activeAccount?.username ?? activeAccount?.account_name ?? 'tu.cuenta';

  const loadPosts = useCallback(async () => {
    if (!token) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(false);
    try {
      const data = await apiClient.get<Post[]>('/api/posts');
      setPosts(Array.isArray(data) ? data : []);
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadPosts();
  }, [loadPosts, refreshSignal, accountId]);

  const visiblePosts = useMemo(() => {
    const nowMs = Date.now();
    const filtered = posts.filter(post => {
      if (accountId !== null && post.instagram_account_id !== accountId) return false;
      if (isStoryPost(post)) return false;
      if (post.status === 'published') return true;
      if (isProposalPost(post)) return showProposal && hasPostDate(post) && !isPastProposal(post, nowMs);
      if (post.status === 'scheduled') return showScheduled;
      if (post.status === 'draft' && !post.is_ai_generated && !!post.scheduled_at) return showDrafts;
      return false;
    });

    return filtered.sort((a, b) => {
      const aPub = a.status === 'published';
      const bPub = b.status === 'published';
      if (aPub !== bPub) return aPub ? 1 : -1;
      return postTimestamp(b) - postTimestamp(a);
    });
  }, [posts, accountId, showScheduled, showProposal, showDrafts]);

  const pendingCount = useMemo(
    () => visiblePosts.filter(p => p.status !== 'published').length,
    [visiblePosts],
  );

  const headline = loading
    ? null
    : error
      ? 'Tu perfil'
      : pendingCount > 0
        ? `Así quedará tu perfil cuando ${pendingCount === 1 ? 'salga 1 pieza más' : `salgan ${pendingCount} piezas más`}`
        : 'Tu perfil hoy';

  return (
    <div className="fv-layout">
      <div>
        <div className="fv-prof-top">
          <span className="fv-ava" aria-hidden="true">
            {accountInitials(activeAccount?.username ?? activeAccount?.account_name)}
          </span>
          <div>
            <h2>@{username}</h2>
            <p className="fv-sub">
              {loading ? (
                <span className="sl-loading-label" role="status">Cargando tu perfil</span>
              ) : (
                headline
              )}
            </p>
          </div>
        </div>

        <div className="fv-grid">
          {loading ? (
            Array.from({ length: 12 }, (_, i) => (
              <PhotoPlaceholder key={i} index={i} variant="square" className="fv-skeleton" />
            ))
          ) : error ? (
            <div className="fv-note" role="alert">
              <div>
                <strong>No se ha cargado tu perfil</strong>
                <p>Comprueba la conexión y vuelve a intentarlo.</p>
              </div>
              <button type="button" className="sl-key sl-key--pri" onClick={() => { void loadPosts(); }}>
                Volver a cargar
              </button>
            </div>
          ) : visiblePosts.length === 0 ? (
            <div className="fv-note">
              <div>
                <strong>Aquí verás tu perfil</strong>
                <p>Aparecerá en cuanto programes una pieza o se sincronicen tus publicaciones de Instagram.</p>
              </div>
              {onNewPost ? (
                <button type="button" className="sl-key sl-key--pri" onClick={onNewPost}>
                  Nueva pieza
                </button>
              ) : (
                <a href="/studio?mode=piece" className="sl-key sl-key--pri">
                  Nueva pieza
                </a>
              )}
            </div>
          ) : (
            visiblePosts.map(post => {
              const isPublished = post.status === 'published';
              const dateLabel = shortDateInZone(post, timezone);
              const badge = formatBadge(post);
              const firstLine = (post.content ?? '').split('\n')[0] || badge || 'Pieza';
              const statusText = isPublished
                ? 'Publicada'
                : isProposalPost(post)
                  ? 'Propuesta por revisar'
                  : post.status === 'scheduled'
                    ? 'Programada'
                    : 'Borrador';
              const thumb = postThumbnailUrl(post, 480);
              const hasRenderableMedia =
                !!thumb &&
                !failedImages[post.id] &&
                !!(post.media_url || post.drive_file_id || post.media_thumbnail_url || post.thumbnail_url_base);

              return (
                <button
                  key={post.id}
                  type="button"
                  className={`fv-cell${isPublished ? '' : ' fv-cell--next'}`}
                  aria-label={`${firstLine}, ${dateLabel}`}
                  onClick={() => setSelectedPost(post)}
                  onKeyDown={e => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      setSelectedPost(post);
                    }
                  }}
                >
                  {hasRenderableMedia ? (
                    <AuthImage placeholderArt
                      src={thumb}
                      alt=""
                      className="fv-img"
                      loading="lazy"
                      onError={() => setFailedImages(prev => ({ ...prev, [post.id]: true }))}
                    />
                  ) : (
                    <div className="fv-empty-media">
                      <strong>{badge ?? 'Post'}</strong>
                      <span>{dateLabel}</span>
                    </div>
                  )}

                  {badge && <span className="fv-fm">{badge}</span>}

                  {!isPublished && (
                    <span className="fv-when" title={statusText}>
                      <PostStatusGlyph status={post.status} isAiGenerated={post.is_ai_generated} decorative />
                      <span>{dateLabel}</span>
                    </span>
                  )}
                </button>
              );
            })
          )}
        </div>
      </div>

      <aside className="fv-side">
        <h2>Qué enseñar encima de lo publicado</h2>
        <label>
          <input
            type="checkbox"
            checked={showScheduled}
            onChange={e => setShowScheduled(e.target.checked)}
          />
          Programadas
        </label>
        <label>
          <input
            type="checkbox"
            checked={showProposal}
            onChange={e => setShowProposal(e.target.checked)}
          />
          Propuesta por revisar
        </label>
        <label>
          <input
            type="checkbox"
            checked={showDrafts}
            onChange={e => setShowDrafts(e.target.checked)}
          />
          Borradores con fecha
        </label>
        <p>
          Las Stories no salen aquí porque no ocupan sitio en el perfil. Si has fijado publicaciones en Instagram, allí se verán primero.
        </p>
      </aside>

      <PostDetailModal
        show={selectedPost !== null}
        onHide={() => setSelectedPost(null)}
        post={selectedPost}
        zones={accountZones(accounts, selectedPost?.instagram_account_id)}
        onEdit={onEdit && selectedPost ? () => {
          const target = selectedPost;
          setSelectedPost(null);
          onEdit(target);
        } : undefined}
        onActionSuccess={() => {
          void loadPosts();
          onActionSuccess?.();
        }}
      />
    </div>
  );
};

export default FeedView;
