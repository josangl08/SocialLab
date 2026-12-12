import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import PostList from '../components/posts/PostList';
import PostDetailModal from '../components/posts/PostDetailModal';
import { apiClient } from '../api/client';
import { contentApi } from '../api/content';
import type { InstagramAccount, Post } from '../types';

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

vi.mock('react-router-dom', () => ({
  useLocation: () => ({ search: '' }),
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
const CDN_IMG = 'https://scontent.cdninstagram.com/v/t51/photo.jpg?oe=6ADA7777';
const STORAGE_VIDEO = 'https://p.supabase.co/storage/v1/object/public/media/u1/uploaded.mp4';
const STORAGE_BASE = 'https://p.supabase.co/storage/v1/object/public/thumbnails/u1/501/abc';

const ACCOUNTS = [{ id: 1, username: 'testuser', account_name: 'testuser' } as InstagramAccount];

const makePost = (overrides: Partial<Post> = {}): Post => ({
  id: 501,
  user_id: 'u1',
  content: 'Texto del post',
  media_url: CDN_VIDEO,
  post_type: 'VIDEO',
  status: 'published',
  scheduled_at: null,
  created_at: '2026-12-01T10:00:00Z',
  publication_date: '2026-12-01T10:00:00Z',
  instagram_account_id: 1,
  ...overrides,
});

const mockPostsList = (posts: Post[]) => {
  vi.mocked(apiClient.get).mockImplementation(((url: string) => {
    if (url.includes('/api/posts')) return Promise.resolve(posts);
    return Promise.resolve(null);
  }) as (url: string) => Promise<unknown>);
};

describe('PostList y PostDetailModal — miniaturas de vídeo (spec + AD-4 + AD-5)', () => {
  const fetchMock = vi.fn();
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    let objCount = 0;
    URL.createObjectURL = vi.fn(() => `blob:http://localhost/video-thumb-${++objCount}`);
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

  // ── PostList (AD-4) ──────────────────────────────────────

  test('PostList: Reel de Instagram con thumbnail_url_base pinta Storage 320 y sin <video> del CDN', async () => {
    mockPostsList([
      makePost({ id: 501, post_type: 'reel', media_url: CDN_VIDEO, thumbnail_url_base: STORAGE_BASE }),
    ]);

    const { container } = render(<PostList accounts={ACCOUNTS} />);

    await waitFor(() => {
      const img = container.querySelector('img.sl-post-cell-img');
      expect(img?.getAttribute('src')).toBe(`${STORAGE_BASE}_320.webp`);
    });
    expect(container.querySelector('video')).not.toBeInTheDocument();
  });

  test('PostList: Reel de Instagram con media_thumbnail_url (sin base) pide /thumbnail?size=320 y sin <video> del CDN', async () => {
    mockPostsList([
      makePost({ id: 502, post_type: 'VIDEO', media_url: CDN_VIDEO, media_thumbnail_url: CDN_COVER }),
    ]);

    const { container } = render(<PostList accounts={ACCOUNTS} />);

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/^\/api\/posts\/502\/thumbnail\?size=320/);
    expect((init as RequestInit).headers).toMatchObject({ Authorization: expect.stringMatching(/^Bearer /) });
    await waitFor(() => {
      expect(container.querySelector('img.sl-post-cell-img')?.getAttribute('src')).toMatch(/^blob:/);
    });
    expect(container.querySelector('video')).not.toBeInTheDocument();
  });

  test('PostList: vídeo sin media_url pero con media_thumbnail_url (copyright) pinta miniatura y no el texto', async () => {
    mockPostsList([
      makePost({ id: 503, post_type: 'VIDEO', media_url: null, media_thumbnail_url: CDN_COVER }),
    ]);

    const { container } = render(<PostList accounts={ACCOUNTS} />);

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/^\/api\/posts\/503\/thumbnail\?size=320/);
    await waitFor(() => {
      expect(container.querySelector('img.sl-post-cell-img')?.getAttribute('src')).toMatch(/^blob:/);
    });
    expect(container.querySelector('.sl-post-cell-text')).not.toBeInTheDocument();
  });

  test('PostList: vídeo subido a Storage sin portada sigue mostrando <video> (VideoCell)', async () => {
    mockPostsList([
      makePost({
        id: 504,
        post_type: 'reel',
        status: 'scheduled',
        media_url: STORAGE_VIDEO,
        media_thumbnail_url: null,
        thumbnail_url_base: null,
      }),
    ]);

    const { container } = render(<PostList accounts={ACCOUNTS} />);

    await waitFor(() => {
      const video = container.querySelector('video.sl-post-cell-img');
      expect(video).toBeInTheDocument();
      expect(video?.getAttribute('src')).toBe(STORAGE_VIDEO);
    });
    expect(container.querySelector('img.sl-post-cell-img')).not.toBeInTheDocument();
  });

  test('PostList: borrador con solo drive_file_id sigue mostrando el texto (guarda AD-4)', async () => {
    mockPostsList([
      makePost({
        id: 505,
        post_type: 'post',
        status: 'draft',
        content: 'Borrador de Drive',
        media_url: null,
        media_thumbnail_url: null,
        thumbnail_url_base: null,
        drive_file_id: 'drv-only-1',
      }),
    ]);

    const { container } = render(<PostList accounts={ACCOUNTS} />);

    await waitFor(() => {
      expect(container.querySelector('.sl-post-cell-text')).toHaveTextContent('Borrador de Drive');
    });
    expect(container.querySelector('img.sl-post-cell-img')).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test('PostList: /thumbnail responde 502 en vídeo con media_url → cae a <video> (VideoCell), nunca <img> roto', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 502 });
    mockPostsList([
      makePost({ id: 506, post_type: 'VIDEO', media_url: CDN_VIDEO, media_thumbnail_url: CDN_COVER }),
    ]);

    const { container } = render(<PostList accounts={ACCOUNTS} />);

    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u]) => /^\/api\/posts\/506\/thumbnail\?size=320/.test(String(u))),
      ).toBe(true);
    });
    await waitFor(() => {
      const video = container.querySelector('video.sl-post-cell-img');
      expect(video).toBeInTheDocument();
      expect(video?.getAttribute('src')).toBe(CDN_VIDEO);
    });
    expect(container.querySelector('img.sl-post-cell-img')).not.toBeInTheDocument();
  });

  test('PostList: /thumbnail responde 502 en vídeo sin media_url (copyright) → cae al texto, nunca <img> roto', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 502 });
    mockPostsList([
      makePost({
        id: 507,
        post_type: 'VIDEO',
        content: 'Texto fallback copyright',
        media_url: null,
        media_thumbnail_url: CDN_COVER,
      }),
    ]);

    const { container } = render(<PostList accounts={ACCOUNTS} />);

    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u]) => /^\/api\/posts\/507\/thumbnail\?size=320/.test(String(u))),
      ).toBe(true);
    });
    await waitFor(() => {
      expect(container.querySelector('.sl-post-cell-text')).toHaveTextContent('Texto fallback copyright');
    });
    expect(container.querySelector('img.sl-post-cell-img')).not.toBeInTheDocument();
  });

  // ── PostDetailModal (AD-5) ───────────────────────────────

  test('PostDetailModal: vídeo no-Story del CDN muestra portada 640 al fallar <video> y reinicia al cambiar de post', async () => {
    const post1 = makePost({
      id: 601,
      post_type: 'VIDEO',
      media_url: CDN_VIDEO,
      media_thumbnail_url: CDN_COVER,
      thumbnail_url_base: `${STORAGE_BASE}-601`,
    });
    const post2 = makePost({
      id: 602,
      post_type: 'reel',
      media_url: CDN_VIDEO,
      media_thumbnail_url: CDN_COVER,
      thumbnail_url_base: `${STORAGE_BASE}-602`,
    });

    const { container, rerender } = render(
      <PostDetailModal show onHide={vi.fn()} post={post1} />,
    );

    const video = container.querySelector('video.pdm-media-video');
    expect(video).toBeInTheDocument();
    expect(container.querySelector('img.pdm-media-img')).not.toBeInTheDocument();

    fireEvent.error(video!);

    await waitFor(() => {
      const img = container.querySelector('img.pdm-media-img');
      expect(img).toBeInTheDocument();
      expect(img?.getAttribute('src')).toBe(`${STORAGE_BASE}-601_640.webp`);
    });
    expect(container.querySelector('video.pdm-media-video')).not.toBeInTheDocument();

    // Al cambiar de post, videoFailed se reinicia y vuelve a intentar <video>
    rerender(<PostDetailModal show onHide={vi.fn()} post={post2} />);
    await waitFor(() => {
      expect(container.querySelector('video.pdm-media-video')).toBeInTheDocument();
    });
    expect(container.querySelector('img.pdm-media-img')).not.toBeInTheDocument();
  });

  test('PostDetailModal: vídeo sin media_url con media_thumbnail_url muestra img.pdm-media-img (640), no .pdm-media-none', async () => {
    const post = makePost({
      id: 603,
      post_type: 'VIDEO',
      media_url: null,
      drive_file_id: null,
      media_thumbnail_url: CDN_COVER,
      thumbnail_url_base: null,
    });

    const { container } = render(
      <PostDetailModal show onHide={vi.fn()} post={post} />,
    );

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(
      fetchMock.mock.calls.some(([u]) => /^\/api\/posts\/603\/thumbnail\?size=640/.test(String(u))),
    ).toBe(true);
    await waitFor(() => {
      expect(container.querySelector('img.pdm-media-img')?.getAttribute('src')).toMatch(/^blob:/);
    });
    expect(container.querySelector('.pdm-media-none')).not.toBeInTheDocument();
  });

  test('PostDetailModal: regresión de Story e imagen se comportan como hoy', async () => {
    const story = makePost({
      id: 604,
      post_type: 'story',
      media_url: CDN_VIDEO,
      thumbnail_url_base: `${STORAGE_BASE}-story`,
    });
    const { container: storyContainer } = render(
      <PostDetailModal show onHide={vi.fn()} post={story} />,
    );
    expect(storyContainer.querySelector('video')).not.toBeInTheDocument();
    expect(storyContainer.querySelector('img.pdm-media-img')?.getAttribute('src')).toBe(
      `${STORAGE_BASE}-story_640.webp`,
    );

    const imagePost = makePost({
      id: 605,
      post_type: 'IMAGE',
      media_url: CDN_IMG,
      thumbnail_url_base: `${STORAGE_BASE}-img`,
    });
    const { container: imgContainer } = render(
      <PostDetailModal show onHide={vi.fn()} post={imagePost} />,
    );
    expect(imgContainer.querySelector('img.pdm-media-img')?.getAttribute('src')).toBe(
      `${STORAGE_BASE}-img_640.webp`,
    );
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });
});
