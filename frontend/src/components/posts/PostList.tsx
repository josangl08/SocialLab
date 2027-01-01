import React, { useCallback, useEffect, useState, useRef } from 'react';
import { useAuth } from '../../context/AuthContext';
import { apiClient } from '../../api/client';
import type { InstagramAccount, Post } from '../../types';
import { accountZones } from '../../utils/timezone';
import { isStorageVideo, postThumbnailUrl } from '../../api/media';
import { AuthImage } from '../media/AuthImage';
import { PhotoPlaceholder } from '../planner/PhotoPlaceholder';
import CloseIcon from '../common/CloseIcon';
import EditPostForm from './EditPostForm';
import PostDetailModal from './PostDetailModal';
import PostStatusGlyph, { BillyHelmet } from './PostStatusGlyph';
import '../planner/PlannerKeys.css';
import './PostList.css';

interface PostListProps {
  refresh?: boolean;
  accounts?: InstagramAccount[];
  onOpenStories?: (postId?: number, accountId?: number) => void;
  onNewPost?: () => void;
}

type StatusFilter = 'all' | 'scheduled' | 'draft' | 'published';

const PAGE_SIZE = 24;

const STATUS_FILTERS: { key: StatusFilter; label: string }[] = [
  { key: 'all', label: 'Todas' },
  { key: 'scheduled', label: 'Programadas' },
  { key: 'draft', label: 'Borradores' },
  { key: 'published', label: 'Publicadas' },
];

function matchesFilter(post: Post, filter: StatusFilter): boolean {
  if (filter === 'all') return true;
  if (filter === 'scheduled') return post.status === 'scheduled' || post.status === 'sent_to_telegram';
  if (filter === 'draft') return post.status === 'draft' || (post.status as string) === 'proposal';
  if (filter === 'published') return post.status === 'published' || post.status === 'sequence_done';
  return true;
}

const MESES_CORTOS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

function shortPostDate(post: Post): string {
  const iso = post.publication_date ?? post.scheduled_at ?? post.created_at;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return `${d.getDate()} ${MESES_CORTOS[d.getMonth()]}`;
}

// ── Self-contained video cell with play/pause toggle ─────
const VideoCell: React.FC<{ src: string }> = ({ src }) => {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [isPlaying, setIsPlaying] = useState(false);

  const handlePlayToggle = (e: React.SyntheticEvent) => {
    e.stopPropagation(); // prevent opening the detail modal
    const video = videoRef.current;
    if (!video) return;
    if (isPlaying) {
      video.pause();
    } else {
      video.play().catch(() => {});
    }
  };

  return (
    <>
      <video
        ref={videoRef}
        src={src}
        className="sl-post-cell-img"
        muted
        playsInline
        preload="auto"
        onLoadedMetadata={e => { (e.target as HTMLVideoElement).currentTime = 0.001; }}
        onPlay={() => setIsPlaying(true)}
        onPause={() => setIsPlaying(false)}
        onEnded={() => setIsPlaying(false)}
      />
      <span
        role="button"
        tabIndex={0}
        className={`sl-cell-play-btn${isPlaying ? ' is-playing' : ''}`}
        onClick={handlePlayToggle}
        onKeyDown={e => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            handlePlayToggle(e);
          }
        }}
        aria-label={isPlaying ? 'Pausar' : 'Reproducir'}
      >
        <i className={`bi ${isPlaying ? 'bi-pause-fill' : 'bi-play-fill'}`}></i>
      </span>
    </>
  );
};

const PostList: React.FC<PostListProps> = ({ refresh, accounts, onOpenStories, onNewPost }) => {
  const { token } = useAuth();
  const [posts, setPosts] = useState<Post[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedPost, setSelectedPost] = useState<Post | null>(null);
  const [editingPost, setEditingPost] = useState<Post | null>(null);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [visibleCount, setVisibleCount] = useState<number>(PAGE_SIZE);
  const [failedThumbs, setFailedThumbs] = useState<Set<string>>(() => new Set());

  const markThumbFailed = useCallback((url: string) => {
    setFailedThumbs((prev) => (prev.has(url) ? prev : new Set(prev).add(url)));
  }, []);

  const fetchPosts = useCallback(async () => {
    if (!token) {
      setError('No hay sesión activa.');
      setLoading(false);
      return;
    }
    setError(null);
    try {
      setPosts(await apiClient.get<Post[]>('/api/posts'));
    } catch {
      setError('Comprueba la conexión y vuelve a intentarlo.');
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => { void fetchPosts(); }, [fetchPosts, refresh]);

  useEffect(() => {
    if (!editingPost) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setEditingPost(null); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [editingPost]);

  if (loading) {
    return (
      <div className="sl-post-list">
        <p className="sl-loading-label sl-post-loading" role="status">Cargando piezas</p>
        <div className="sl-post-grid" aria-hidden="true">
          {Array.from({ length: 6 }, (_, i) => (
            <PhotoPlaceholder key={i} index={i} className="sl-post-skeleton" />
          ))}
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="sl-post-list">
        <div className="sl-post-note" role="alert">
          <div>
            <strong>No se han cargado tus piezas</strong>
            <p>{error}</p>
          </div>
          <button type="button" className="sl-key sl-key--pri" onClick={() => { setLoading(true); void fetchPosts(); }}>
            Volver a cargar
          </button>
        </div>
      </div>
    );
  }

  const isVideoMedia = (post: Post) =>
    post.post_type === 'reel' || isStorageVideo(post.media_url);

  const sortedPosts = [...posts].sort((a, b) => {
    const da = new Date(a.publication_date ?? a.scheduled_at ?? a.created_at).getTime();
    const db = new Date(b.publication_date ?? b.scheduled_at ?? b.created_at).getTime();
    return db - da;
  });

  const filteredPosts = sortedPosts.filter(p => matchesFilter(p, statusFilter));
  const shownPosts = filteredPosts.slice(0, visibleCount);
  const remaining = filteredPosts.length - shownPosts.length;

  const handleFilterChange = (next: StatusFilter) => {
    setStatusFilter(next);
    setVisibleCount(PAGE_SIZE);
  };

  return (
    <div className="sl-post-list">
      {sortedPosts.length === 0 ? (
        <div className="sl-post-note">
          <div>
            <strong>Todavía no hay piezas</strong>
            <p>Aquí verás todas las que crees o te proponga Billy.</p>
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
        <>
          <div className="sl-grid-header">
            <div className="sl-post-filters" role="group" aria-label="Estado">
              {STATUS_FILTERS.map(f => (
                <button
                  key={f.key}
                  type="button"
                  className="sl-post-filter"
                  aria-pressed={statusFilter === f.key}
                  onClick={() => handleFilterChange(f.key)}
                >
                  {f.label}
                </button>
              ))}
            </div>
            <span className="sl-grid-count">
              {filteredPosts.length} {filteredPosts.length === 1 ? 'pieza' : 'piezas'}
            </span>
          </div>

          {filteredPosts.length === 0 ? (
            <div className="sl-post-note">
              <div>
                <strong>No hay piezas en este estado</strong>
                <p>Prueba otro filtro para ver el resto de tus piezas.</p>
              </div>
              <button type="button" className="sl-key" onClick={() => handleFilterChange('all')}>
                Ver todas
              </button>
            </div>
          ) : (
            <>
              <div className="sl-post-grid">
                {shownPosts.map(post => {
                  const thumb = postThumbnailUrl(post, 320);
                  const showThumb = !!thumb && !failedThumbs.has(thumb) && !!(post.media_url || post.media_thumbnail_url);
                  const typeKey = (post.content_format ?? post.post_type ?? '').toLowerCase();
                  const frameCount =
                    (typeKey === 'story' || typeKey === 'stories') &&
                    (post.content_structure?.frames?.length ?? 0) >= 2
                      ? post.content_structure!.frames!.length
                      : null;

                  return (
                    <button
                      key={post.id}
                      type="button"
                      className="sl-post-card"
                      onClick={() => setSelectedPost(post)}
                    >
                      <div className="sl-post-cell">
                        {showThumb ? (
                          <AuthImage placeholderArt
                            src={thumb}
                            alt=""
                            className="sl-post-cell-img"
                            onError={() => markThumbFailed(thumb)}
                          />
                        ) : isVideoMedia(post) && post.media_url ? (
                          <VideoCell src={post.media_url} />
                        ) : (
                          <div className={`sl-post-cell-text status-${post.status}`}>
                            {post.content}
                          </div>
                        )}

                        {post.is_ai_generated && (
                          <span className="sl-cell-billy">
                            <BillyHelmet />
                          </span>
                        )}

                        {frameCount !== null && (
                          <span className="sl-cell-seq" title={`${frameCount} pantallas`}>
                            {frameCount}
                          </span>
                        )}
                      </div>

                      <div className="sl-post-meta">
                        <PostStatusGlyph status={post.status} isAiGenerated={post.is_ai_generated} showLabel />
                        <span className="sl-post-date">{shortPostDate(post)}</span>
                      </div>
                      {post.content && <p className="sl-post-excerpt">{post.content}</p>}
                    </button>
                  );
                })}
              </div>

              {remaining > 0 && (
                <div className="sl-post-more">
                  <button
                    type="button"
                    className="sl-key"
                    onClick={() => setVisibleCount(prev => prev + PAGE_SIZE)}
                  >
                    Cargar más
                  </button>
                </div>
              )}
            </>
          )}
        </>
      )}

      <PostDetailModal
        show={selectedPost !== null}
        onHide={() => setSelectedPost(null)}
        post={selectedPost}
        zones={accountZones(accounts, selectedPost?.instagram_account_id)}
        onEdit={() => {
          const post = selectedPost;
          setSelectedPost(null);
          if (post) setEditingPost(post);
        }}
        onActionSuccess={() => { void fetchPosts(); }}
        onOpenStories={onOpenStories}
      />

      {editingPost && (
        <div className="sl-post-drawer-backdrop" onClick={() => setEditingPost(null)}>
          <div
            className="sl-post-drawer"
            role="dialog"
            aria-modal="true"
            aria-labelledby="sl-post-drawer-title"
            onClick={e => e.stopPropagation()}
          >
            <div className="sl-post-drawer-header">
              <h2 id="sl-post-drawer-title" className="sl-post-drawer-title">
                Editar pieza
              </h2>
              <button
                type="button"
                className="sl-post-drawer-close"
                onClick={() => setEditingPost(null)}
                aria-label="Cerrar"
              >
                <CloseIcon />
              </button>
            </div>
            <div className="sl-post-drawer-body">
              <EditPostForm
                post={editingPost}
                onSave={() => { setEditingPost(null); void fetchPosts(); }}
                onCancel={() => setEditingPost(null)}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default PostList;
