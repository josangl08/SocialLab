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

const CDN_VIDEO = 'https://scontent.cdninstagram.com/v/t51/reel.mp4?oe=6ADA9999';
const CDN_COVER = 'https://scontent.cdninstagram.com/v/t51/cover.jpg?oe=6ADA8888';
const STORAGE_BASE = 'https://p.supabase.co/storage/v1/object/public/thumbnails/u1/701/abc';

const makePost = (overrides: Partial<Post> = {}): Post => ({
  id: 701,
  user_id: 'u1',
  content: 'Texto de prueba del vídeo',
  media_url: CDN_VIDEO,
  post_type: 'VIDEO',
  status: 'published',
  scheduled_at: null,
  created_at: '2026-12-01T10:00:00Z',
  publication_date: '2026-12-01T10:00:00Z',
  instagram_account_id: 1,
  ...overrides,
});

describe('PostDetailModal — fallback cuando falla también la portada (spec + AD-5)', () => {
  const fetchMock = vi.fn();
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    let objCount = 0;
    URL.createObjectURL = vi.fn(() => `blob:http://localhost/cover-fallback-${++objCount}`);
    URL.revokeObjectURL = vi.fn();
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
    URL.createObjectURL = originalCreateObjectURL;
    URL.revokeObjectURL = originalRevokeObjectURL;
    vi.restoreAllMocks();
  });

  test('vídeo con media_url del CDN y portada /thumbnail que devuelve 502 → muestra .pdm-media-none sin <img> roto', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 502 });
    const post = makePost({
      id: 701,
      media_url: CDN_VIDEO,
      media_thumbnail_url: CDN_COVER,
      thumbnail_url_base: null,
    });

    const { container } = render(<PostDetailModal show onHide={vi.fn()} post={post} />);

    const video = container.querySelector('video.pdm-media-video');
    expect(video).toBeInTheDocument();

    fireEvent.error(video!);

    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u]) => /^\/api\/posts\/701\/thumbnail\?size=640/.test(String(u))),
      ).toBe(true);
    });

    await waitFor(() => {
      expect(container.querySelector('.pdm-media-none')).toBeInTheDocument();
    });
    expect(container.querySelector('img.pdm-media-img')).not.toBeInTheDocument();
    expect(container.querySelector('video.pdm-media-video')).not.toBeInTheDocument();
    expect(screen.getByText('Texto de prueba del vídeo')).toBeInTheDocument();
  });

  test('vídeo con thumbnail_url_base: si fallan <video> y luego <img> de portada → muestra .pdm-media-none sin <img> roto', async () => {
    const post = makePost({
      id: 702,
      media_url: CDN_VIDEO,
      media_thumbnail_url: CDN_COVER,
      thumbnail_url_base: `${STORAGE_BASE}-702`,
    });

    const { container } = render(<PostDetailModal show onHide={vi.fn()} post={post} />);

    const video = container.querySelector('video.pdm-media-video');
    expect(video).toBeInTheDocument();
    fireEvent.error(video!);

    await waitFor(() => {
      const img = container.querySelector('img.pdm-media-img');
      expect(img).toBeInTheDocument();
      expect(img?.getAttribute('src')).toBe(`${STORAGE_BASE}-702_640.webp`);
    });

    const coverImg = container.querySelector('img.pdm-media-img')!;
    fireEvent.error(coverImg);

    await waitFor(() => {
      expect(container.querySelector('.pdm-media-none')).toBeInTheDocument();
    });
    expect(container.querySelector('img.pdm-media-img')).not.toBeInTheDocument();
    expect(container.querySelector('video.pdm-media-video')).not.toBeInTheDocument();
  });

  test('vídeo sin media_url (copyright) cuya portada /thumbnail devuelve 404 → muestra .pdm-media-none sin <img> roto', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 404 });
    const post = makePost({
      id: 703,
      media_url: null,
      drive_file_id: null,
      media_thumbnail_url: CDN_COVER,
      thumbnail_url_base: null,
    });

    const { container } = render(<PostDetailModal show onHide={vi.fn()} post={post} />);

    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u]) => /^\/api\/posts\/703\/thumbnail\?size=640/.test(String(u))),
      ).toBe(true);
    });

    await waitFor(() => {
      expect(container.querySelector('.pdm-media-none')).toBeInTheDocument();
    });
    expect(container.querySelector('img.pdm-media-img')).not.toBeInTheDocument();
    expect(container.querySelector('video.pdm-media-video')).not.toBeInTheDocument();
  });

  test('coverFailed se reinicia al cambiar de post: tras vídeo+portada fallidos, un nuevo post vuelve a mostrar su medio/portada', async () => {
    fetchMock.mockImplementation((url: unknown) => {
      if (String(url).includes('/api/posts/704/')) {
        return Promise.resolve({ ok: false, status: 502 });
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        blob: () => Promise.resolve(new Blob(['webp'], { type: 'image/webp' })),
      });
    });

    const failedPost = makePost({
      id: 704,
      media_url: CDN_VIDEO,
      media_thumbnail_url: CDN_COVER,
      thumbnail_url_base: null,
    });
    const nextVideoPost = makePost({
      id: 705,
      media_url: CDN_VIDEO,
      media_thumbnail_url: CDN_COVER,
      thumbnail_url_base: null,
    });

    const { container, rerender } = render(
      <PostDetailModal show onHide={vi.fn()} post={failedPost} />,
    );

    fireEvent.error(container.querySelector('video.pdm-media-video')!);
    await waitFor(() => {
      expect(container.querySelector('.pdm-media-none')).toBeInTheDocument();
    });

    // Cambiar a otro vídeo con portada válida: debe reiniciar videoFailed y coverFailed
    rerender(<PostDetailModal show onHide={vi.fn()} post={nextVideoPost} />);
    await waitFor(() => {
      expect(container.querySelector('video.pdm-media-video')).toBeInTheDocument();
    });
    expect(container.querySelector('.pdm-media-none')).not.toBeInTheDocument();

    fireEvent.error(container.querySelector('video.pdm-media-video')!);
    await waitFor(() => {
      const img = container.querySelector('img.pdm-media-img');
      expect(img).toBeInTheDocument();
      expect(img?.getAttribute('src')).toMatch(/^blob:/);
    });
    expect(container.querySelector('.pdm-media-none')).not.toBeInTheDocument();
  });

  test('coverFailed se reinicia al cambiar de post sin media_url (copyright) fallido a otro con portada válida', async () => {
    fetchMock.mockImplementation((url: unknown) => {
      if (String(url).includes('/api/posts/706/')) {
        return Promise.resolve({ ok: false, status: 502 });
      }
      return Promise.resolve({
        ok: true,
        status: 200,
        blob: () => Promise.resolve(new Blob(['webp'], { type: 'image/webp' })),
      });
    });

    const failedCopyrightPost = makePost({
      id: 706,
      media_url: null,
      drive_file_id: null,
      media_thumbnail_url: CDN_COVER,
      thumbnail_url_base: null,
    });
    const okCopyrightPost = makePost({
      id: 707,
      media_url: null,
      drive_file_id: null,
      media_thumbnail_url: CDN_COVER,
      thumbnail_url_base: null,
    });

    const { container, rerender } = render(
      <PostDetailModal show onHide={vi.fn()} post={failedCopyrightPost} />,
    );

    await waitFor(() => {
      expect(container.querySelector('.pdm-media-none')).toBeInTheDocument();
    });

    rerender(<PostDetailModal show onHide={vi.fn()} post={okCopyrightPost} />);
    await waitFor(() => {
      const img = container.querySelector('img.pdm-media-img');
      expect(img).toBeInTheDocument();
      expect(img?.getAttribute('src')).toMatch(/^blob:/);
    });
    expect(container.querySelector('.pdm-media-none')).not.toBeInTheDocument();
  });
});
