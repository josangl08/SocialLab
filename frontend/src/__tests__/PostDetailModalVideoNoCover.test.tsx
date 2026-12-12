import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import PostDetailModal from '../components/posts/PostDetailModal';
import { apiClient } from '../api/client';
import { contentApi } from '../api/content';
import type { Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    token: 'mock-token',
    isInstagramConnected: true,
    setInstagramConnected: vi.fn(),
    isSyncing: false,
    setSyncing: vi.fn(),
    lastSync: null,
    setLastSync: vi.fn(),
    setSyncCompleted: vi.fn(),
  }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    putForm: vi.fn(),
    delete: vi.fn(),
    getUrl: (p: string) => p,
  },
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/content', () => ({
  contentApi: {
    getCommentsTriage: vi.fn(),
    triageManualComments: vi.fn(),
    generateDmFunnel: vi.fn(),
  },
}));

const CDN_VIDEO = 'https://scontent.cdninstagram.com/v/t51/reel-nocover.mp4?oe=6ADA9999';
const CDN_VIDEO_NEXT = 'https://scontent.cdninstagram.com/v/t51/reel-next.mp4?oe=6ADA7777';
const STORAGE_VIDEO = 'https://p.supabase.co/storage/v1/object/public/media/u1/uploaded-nocover.mp4';

const makePost = (overrides: Partial<Post> = {}): Post => ({
  id: 801,
  user_id: 'u1',
  content: 'Vídeo sin portada',
  media_url: CDN_VIDEO,
  post_type: 'VIDEO',
  status: 'published',
  scheduled_at: null,
  created_at: '2026-12-01T10:00:00Z',
  publication_date: '2026-12-01T10:00:00Z',
  instagram_account_id: 1,
  media_thumbnail_url: null,
  thumbnail_url_base: null,
  drive_file_id: null,
  ...overrides,
});

describe('PostDetailModal — vídeo sin portada que falla (spec + AD-5)', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    fetchMock.mockResolvedValue({
      ok: true,
      status: 200,
      blob: () => Promise.resolve(new Blob(['webp'], { type: 'image/webp' })),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    vi.mocked(apiClient.get).mockResolvedValue(null);
    vi.mocked(contentApi.getCommentsTriage).mockResolvedValue({ source: 'api', comments: [] });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  test('vídeo del CDN sin portada: al fallar <video> aparece .pdm-media-none y ya no hay <video>', async () => {
    const post = makePost({
      id: 801,
      post_type: 'VIDEO',
      media_url: CDN_VIDEO,
      media_thumbnail_url: null,
      thumbnail_url_base: null,
      drive_file_id: null,
    });

    const { container } = render(<PostDetailModal show onHide={vi.fn()} post={post} />);

    const video = container.querySelector('video.pdm-media-video');
    expect(video).toBeInTheDocument();
    if (!video) throw new Error('Se esperaba video.pdm-media-video');

    fireEvent.error(video);

    await waitFor(() => {
      expect(container.querySelector('.pdm-media-none')).toBeInTheDocument();
    });
    expect(container.querySelector('video.pdm-media-video')).not.toBeInTheDocument();
    expect(container.querySelector('video')).not.toBeInTheDocument();
    expect(container.querySelector('img.pdm-media-img')).not.toBeInTheDocument();
    expect(screen.getByText('Vídeo sin portada')).toBeInTheDocument();
  });

  test('vídeo subido a Storage con drive_file_id y sin portada: al fallar <video> muestra .pdm-media-none sin <img> sin src ni roto', async () => {
    const post = makePost({
      id: 802,
      post_type: 'reel',
      status: 'scheduled',
      media_url: STORAGE_VIDEO,
      drive_file_id: 'drv-video-802',
      media_thumbnail_url: null,
      thumbnail_url_base: null,
    });

    const { container } = render(<PostDetailModal show onHide={vi.fn()} post={post} />);

    const video = container.querySelector('video.pdm-media-video');
    expect(video).toBeInTheDocument();
    expect(video?.getAttribute('src')).toBe(STORAGE_VIDEO);
    if (!video) throw new Error('Se esperaba video.pdm-media-video');

    fireEvent.error(video);

    await waitFor(() => {
      expect(container.querySelector('.pdm-media-none')).toBeInTheDocument();
    });
    expect(container.querySelector('video')).not.toBeInTheDocument();
    expect(container.querySelector('img.pdm-media-img')).not.toBeInTheDocument();
    expect(container.querySelector('img:not([src]), img[src=""]')).not.toBeInTheDocument();
    expect(container.querySelectorAll('img')).toHaveLength(0);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test('videoFailed se reinicia al cambiar de post: el siguiente vídeo vuelve a mostrar su <video>', async () => {
    const failedPost = makePost({
      id: 803,
      post_type: 'VIDEO',
      media_url: CDN_VIDEO,
      media_thumbnail_url: null,
      thumbnail_url_base: null,
      drive_file_id: null,
    });
    const nextPost = makePost({
      id: 804,
      post_type: 'reel',
      media_url: CDN_VIDEO_NEXT,
      media_thumbnail_url: null,
      thumbnail_url_base: null,
      drive_file_id: null,
    });

    const { container, rerender } = render(
      <PostDetailModal show onHide={vi.fn()} post={failedPost} />,
    );

    const firstVideo = container.querySelector('video.pdm-media-video');
    expect(firstVideo).toBeInTheDocument();
    if (!firstVideo) throw new Error('Se esperaba video.pdm-media-video');

    fireEvent.error(firstVideo);

    await waitFor(() => {
      expect(container.querySelector('.pdm-media-none')).toBeInTheDocument();
    });
    expect(container.querySelector('video.pdm-media-video')).not.toBeInTheDocument();

    rerender(<PostDetailModal show onHide={vi.fn()} post={nextPost} />);

    await waitFor(() => {
      const nextVideo = container.querySelector('video.pdm-media-video');
      expect(nextVideo).toBeInTheDocument();
      expect(nextVideo?.getAttribute('src')).toBe(CDN_VIDEO_NEXT);
    });
    expect(container.querySelector('.pdm-media-none')).not.toBeInTheDocument();
  });
});
