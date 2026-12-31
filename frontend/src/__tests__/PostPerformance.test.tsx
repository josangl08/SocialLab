import { render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import PostDetailModal from '../components/posts/PostDetailModal';
import { apiClient } from '../api/client';
import { contentApi } from '../api/content';
import type { Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'test-token' }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn().mockImplementation(() => Promise.resolve(null)),
    post: vi.fn().mockImplementation(() => Promise.resolve({})),
    putForm: vi.fn().mockImplementation(() => Promise.resolve({})),
    delete: vi.fn().mockImplementation(() => Promise.resolve({})),
    getUrl: (p: string) => p,
  },
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/content', () => ({
  contentApi: {
    getCommentsTriage: vi.fn().mockImplementation(() => Promise.resolve({ source: 'api', comments: [] })),
    triageManualComments: vi.fn().mockImplementation(() => Promise.resolve({})),
    generateDmFunnel: vi.fn().mockImplementation(() => Promise.resolve({})),
  },
}));

const makePost = (overrides: Partial<Post> = {}): Post => ({
  id: 42,
  user_id: 'u1',
  content: 'Desayuno en el mercado de Satok.',
  media_url: 'https://cdn.example.test/satok.jpg',
  post_type: 'IMAGE',
  content_format: 'post',
  status: 'published',
  scheduled_at: null,
  created_at: '2026-12-10T08:00:00Z',
  publication_date: '2026-12-11T09:00:00Z',
  instagram_account_id: 12,
  ...overrides,
});

const renderDetail = (post: Post) =>
  render(
    <MemoryRouter>
      <PostDetailModal show onHide={() => {}} post={post} />
    </MemoryRouter>,
  );

describe('PostDetailModal — Rendimiento de publicaciones y Reels (story-insights)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue(null);
    vi.mocked(contentApi.getCommentsTriage).mockResolvedValue({ source: 'api', comments: [] });
  });

  test.each([
    { label: 'publicación de feed', post_type: 'IMAGE', content_format: 'post' as const },
    { label: 'carrusel', post_type: 'CAROUSEL_ALBUM', content_format: 'carousel' as const },
  ])('muestra visualizaciones, alcance, me gusta, comentarios, guardados y veces compartida en $label', async ({ post_type, content_format }) => {
    const post = makePost({ id: 42, post_type, content_format });
    const postMetrics = {
      impressions: 840,
      reach: 620,
      likes: 45,
      comments: 12,
      saves: 34,
      shares: 9,
      reels_skip_rate: null,
    };
    vi.mocked(apiClient.get).mockImplementation((url: string) =>
      Promise.resolve(url === '/api/posts/42' ? { ...post, post_metrics: postMetrics } : null),
    );

    renderDetail(post);

    const block = await screen.findByTestId('post-performance');
    expect(screen.queryByTestId('story-performance')).not.toBeInTheDocument();

    expect(within(block).getByText(/visualizaciones/i)).toBeInTheDocument();
    expect(within(block).getByText('840')).toBeInTheDocument();
    expect(within(block).getByText(/alcance/i)).toBeInTheDocument();
    expect(within(block).getByText('620')).toBeInTheDocument();
    expect(within(block).getByText(/me gusta/i)).toBeInTheDocument();
    expect(within(block).getByText('45')).toBeInTheDocument();
    expect(within(block).getByText(/comentarios/i)).toBeInTheDocument();
    expect(within(block).getByText('12')).toBeInTheDocument();
    expect(within(block).getByText(/guardados/i)).toBeInTheDocument();
    expect(within(block).getByText('34')).toBeInTheDocument();
    expect(within(block).getByText(/veces compartida/i)).toBeInTheDocument();
    expect(within(block).getByText('9')).toBeInTheDocument();
    expect(within(block).queryByText(/tasa de salto/i)).not.toBeInTheDocument();
  });

  test('muestra la tasa de salto en un Reel cuando se conoce', async () => {
    const reel = makePost({
      id: 43,
      post_type: 'VIDEO',
      content_format: 'reel',
      media_url: 'https://cdn.example.test/reel.mp4',
    });
    const reelMetrics = {
      impressions: 950,
      reach: 710,
      likes: 64,
      comments: 8,
      saves: 27,
      shares: 14,
      reels_skip_rate: 38.5,
    };
    vi.mocked(apiClient.get).mockImplementation((url: string) =>
      Promise.resolve(url === '/api/posts/43' ? { ...reel, post_metrics: reelMetrics } : null),
    );

    renderDetail(reel);

    const block = await screen.findByTestId('post-performance');
    expect(screen.queryByTestId('story-performance')).not.toBeInTheDocument();
    expect(within(block).getByText(/tasa de salto/i)).toBeInTheDocument();
    expect(within(block).getByText(/38[.,]5/)).toBeInTheDocument();
  });

  test('métrica desconocida (null) no se muestra como cero; un 0 real sí se muestra', async () => {
    const reel = makePost({
      id: 44,
      post_type: 'VIDEO',
      content_format: 'reel',
      media_url: 'https://cdn.example.test/reel.mp4',
    });
    const partialMetrics = {
      impressions: 840,
      reach: 620,
      likes: 0,
      comments: 5,
      saves: null,
      shares: null,
      reels_skip_rate: null,
    };
    vi.mocked(apiClient.get).mockImplementation((url: string) =>
      Promise.resolve(url === '/api/posts/44' ? { ...reel, post_metrics: partialMetrics } : null),
    );

    renderDetail(reel);

    const block = await screen.findByTestId('post-performance');
    expect(within(block).getByText('840')).toBeInTheDocument();
    expect(within(block).getByText('620')).toBeInTheDocument();
    expect(within(block).getByText('5')).toBeInTheDocument();

    // Solo existe un "0" (el de Me gusta = 0), nunca para saves/shares/reels_skip_rate desconocidos
    expect(within(block).getAllByText(/^0$/)).toHaveLength(1);
    for (const labelRe of [/guardados/i, /veces compartida/i, /tasa de salto/i]) {
      const labelEl = within(block).queryByText(labelRe);
      if (labelEl) {
        expect(labelEl.parentElement).not.toHaveTextContent(/\b0\b/);
      }
    }
  });

  test('publicada sin métricas guardadas todavía muestra el aviso de próxima sincronización', async () => {
    const post = makePost({
      id: 45,
      publication_date: '2026-12-01T09:00:00Z',
    });
    vi.mocked(apiClient.get).mockImplementation((url: string) =>
      Promise.resolve(url === '/api/posts/45' ? { ...post, post_metrics: null } : null),
    );

    renderDetail(post);

    expect(await screen.findByText(/Métricas disponibles en la próxima sincronización/i)).toBeInTheDocument();
    expect(screen.queryByTestId('post-performance')).not.toBeInTheDocument();
    expect(screen.queryByTestId('story-performance')).not.toBeInTheDocument();
  });

  test.each([
    { label: 'borrador', status: 'draft' as const, is_ai_generated: false, scheduled_at: null },
    { label: 'propuesta', status: 'draft' as const, is_ai_generated: true, scheduled_at: null },
    { label: 'programada', status: 'scheduled' as const, is_ai_generated: false, scheduled_at: '2026-12-22T10:00:00Z' },
  ])('no publicada ($label) no muestra ningún bloque de rendimiento ni aviso de sincronización', async ({ status, is_ai_generated, scheduled_at }) => {
    const post = makePost({
      id: 46,
      status,
      is_ai_generated,
      scheduled_at,
      publication_date: null,
    });

    renderDetail(post);

    await waitFor(() => expect(apiClient.get).toHaveBeenCalled());
    expect(apiClient.get).not.toHaveBeenCalledWith('/api/posts/46');
    expect(screen.queryByTestId('post-performance')).not.toBeInTheDocument();
    expect(screen.queryByTestId('story-performance')).not.toBeInTheDocument();
    expect(screen.queryByText(/Métricas disponibles en la próxima sincronización/i)).not.toBeInTheDocument();
  });

  test('una Story publicada sigue usando story-performance y nunca post-performance', async () => {
    const story = makePost({
      id: 47,
      post_type: 'STORIES',
      content_format: 'story',
    });
    vi.mocked(apiClient.get).mockImplementation((url: string) =>
      Promise.resolve(
        url === '/api/posts/47'
          ? { ...story, story_metrics: { views: 200, reach: 150, likes: 10, replies: 2, link_clicks: 0 } }
          : null,
      ),
    );

    renderDetail(story);

    expect(await screen.findByTestId('story-performance')).toBeInTheDocument();
    expect(screen.queryByTestId('post-performance')).not.toBeInTheDocument();
  });

  test('una secuencia publicada no muestra post-performance', async () => {
    const seq = makePost({
      id: 48,
      post_type: 'STORIES',
      content_format: 'story',
      status: 'sequence_done',
      content_structure: {
        delivery: 'instagram',
        frames: [
          { index: 1, role: 'hook', text: 'F1', rendered_url: 'https://cdn.example.test/1.jpg', state: 'published' },
          { index: 2, role: 'cta', text: 'F2', rendered_url: 'https://cdn.example.test/2.jpg', state: 'published' },
        ],
      } as unknown as Post['content_structure'],
    });
    vi.mocked(apiClient.get).mockImplementation((url: string) =>
      Promise.resolve(
        url === '/api/posts/48'
          ? { ...seq, sequence_metrics: [{ views: 100, reach: 80, replies: 1 }, null] }
          : null,
      ),
    );

    renderDetail(seq);

    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/48'));
    expect(screen.queryByTestId('post-performance')).not.toBeInTheDocument();
    expect(screen.queryByTestId('story-performance')).not.toBeInTheDocument();
  });
});
