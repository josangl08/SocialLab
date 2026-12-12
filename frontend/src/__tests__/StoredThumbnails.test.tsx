import { render, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import PostList from '../components/posts/PostList';
import Dashboard from '../components/dashboard/Dashboard';
import { apiClient } from '../api/client';
import type { InstagramAccount, Post } from '../types';

// Las URLs firmadas del CDN de Instagram caducan: las rejillas usan la miniatura guardada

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

const CDN_URL = 'https://scontent.cdninstagram.com/v/t51/story.jpg?oe=6ADA6342';
const STORAGE_BASE = 'https://p.supabase.co/storage/v1/object/public/thumbnails/u1/59411/abc';

const basePost: Post = {
  id: 59411,
  user_id: 'user-1',
  content: 'Story publicada',
  media_url: CDN_URL,
  post_type: 'story',
  status: 'published',
  scheduled_at: null,
  created_at: '2026-11-20T10:00:00Z',
  instagram_account_id: 1,
};

const ACCOUNTS = [{ id: 1, username: 'testuser', account_name: 'testuser' } as InstagramAccount];

const mockPosts = (posts: Post[]) => {
  vi.mocked(apiClient.get).mockImplementation(((url: string) => {
    if (url.includes('/api/posts')) return Promise.resolve(posts);
    if (url.includes('/instagram/status')) {
      return Promise.resolve([{ id: 1, username: 'testuser', account_name: 'testuser', connected: true, expired: false }]);
    }
    return Promise.resolve(null);
  }) as (url: string) => Promise<unknown>);
};

const imageSources = (container: HTMLElement) =>
  [...container.querySelectorAll('img')].map(img => img.getAttribute('src'));

describe('Miniaturas guardadas en vez de URLs de Instagram que caducan', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    fetchMock.mockResolvedValue({ ok: false, status: 404 });
    globalThis.fetch = fetchMock as unknown as typeof fetch;
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  test('Posts: con miniatura guardada, la celda la carga de Storage y nunca usa la URL del CDN', async () => {
    mockPosts([{ ...basePost, thumbnail_url_base: STORAGE_BASE }]);
    const { container } = render(<PostList accounts={ACCOUNTS} />);

    await waitFor(() => {
      expect(imageSources(container)).toContain(`${STORAGE_BASE}_320.webp`);
    });
    expect(imageSources(container)).not.toContain(CDN_URL);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test('Posts: sin miniatura guardada, la pide al backend con la sesión en la cabecera y no pinta la URL del CDN', async () => {
    mockPosts([basePost]);
    const { container } = render(<PostList accounts={ACCOUNTS} />);

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toMatch(/^\/api\/posts\/59411\/thumbnail\?size=320/);
    expect(String(url)).not.toContain('token=');
    expect((init as RequestInit).headers).toMatchObject({ Authorization: expect.stringMatching(/^Bearer /) });
    expect(imageSources(container)).not.toContain(CDN_URL);
  });

  test('Dashboard: la tarjeta de un post programado usa su miniatura guardada', async () => {
    mockPosts([{
      ...basePost,
      id: 10,
      post_type: 'post',
      status: 'scheduled',
      scheduled_at: '2026-12-20T10:00:00Z',
      thumbnail_url_base: `${STORAGE_BASE}10`,
    }]);
    const { container } = render(<Dashboard />);

    await waitFor(() => {
      expect(imageSources(container)).toContain(`${STORAGE_BASE}10_160.webp`);
    });
    expect(imageSources(container)).not.toContain(CDN_URL);
  });
});
