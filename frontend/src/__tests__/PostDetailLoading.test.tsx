import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { apiClient } from '../api/client';
import { contentApi } from '../api/content';
import PostDetailModal from '../components/posts/PostDetailModal';
import type { Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'test-token' }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    putForm: vi.fn(),
    delete: vi.fn(),
    getUrl: (p: string) => p,
  },
  ApiError: class ApiError extends Error {
    detail: string;
    constructor(detail = 'Error') {
      super(detail);
      this.detail = detail;
    }
  },
}));

vi.mock('../api/content', () => ({
  contentApi: {
    getCommentsTriage: vi.fn(),
    triageManualComments: vi.fn(),
    generateDmFunnel: vi.fn(),
  },
}));

function deferred<T>() {
  let resolve!: (val: T) => void;
  let reject!: (err?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const makePublishedPost = (overrides: Partial<Post> = {}): Post => ({
  id: 77,
  user_id: 'u1',
  instagram_account_id: 12,
  content: 'El mercado de Satok abre antes que el sol.',
  media_url: 'https://cdn.example.test/satok.jpg',
  post_type: 'IMAGE',
  content_format: 'post',
  status: 'published',
  is_ai_generated: true,
  collaborators: ['mercado.satok'],
  scheduled_at: null,
  created_at: '2026-12-09T08:00:00Z',
  publication_date: '2026-12-10T11:00:00Z',
  ...overrides,
});

const renderDetail = (post: Post) =>
  render(
    <MemoryRouter>
      <PostDetailModal
        show
        onHide={() => {}}
        post={post}
        onEdit={() => {}}
        onOpenStories={() => {}}
        zones={{ primary: 'Asia/Kuala_Lumpur' }}
      />
    </MemoryRouter>,
  );

describe('Abrir el detalle y comunidad plegada (planner-workspace)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('partes fijas al momento y nombres de métricas con huecos sin cifras mientras llegan los datos', async () => {
    const postGate = deferred<Post>();
    const campaignGate = deferred<{ strategy_mode: string } | null>();
    const commentsGate = deferred<{ source: 'api'; comments: [] }>();

    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/api/posts/77') return postGate.promise;
      if (url.includes('/api/agent/campaign')) return campaignGate.promise;
      return Promise.resolve(null);
    });
    vi.mocked(contentApi.getCommentsTriage).mockReturnValue(commentsGate.promise);

    const post = makePublishedPost();
    renderDetail(post);

    const dialog = screen.getByRole('dialog', { name: 'Detalle de la pieza' });

    // Estado, formato, texto, origen, fechas, colaboradores y botones visibles al instante
    expect(within(dialog).getByText('Publicada', { selector: 'span' })).toBeInTheDocument();
    expect(within(dialog).getByText('Post')).toBeInTheDocument();
    expect(within(dialog).getByText(post.content)).toBeInTheDocument();
    expect(within(dialog).getByText('Propuesta por Billy')).toBeInTheDocument();
    expect(within(dialog).queryByText('Creada')).not.toBeInTheDocument();
    expect(within(dialog).getByText('Publicada', { selector: 'dt' })).toBeInTheDocument();
    expect(within(dialog).getByText('@mercado.satok')).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Editar pieza' })).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Eliminar' })).toBeInTheDocument();

    // Nombres de métricas visibles desde el inicio y sin cifras inventadas ni ceros
    const loadingPerf = within(dialog).getByTestId('performance-loading');
    expect(within(loadingPerf).getByText('Cargando las métricas')).toBeInTheDocument();
    for (const label of ['Visualizaciones', 'Alcance', 'Me gusta', 'Comentarios', 'Guardados', 'Veces compartida']) {
      expect(within(loadingPerf).getByText(label)).toBeInTheDocument();
    }
    expect(within(loadingPerf).queryByText('Tasa de salto')).not.toBeInTheDocument();
    expect(within(loadingPerf).queryByText(/\d/)).not.toBeInTheDocument();

    // Al llegar las métricas reales, desaparecen los huecos y aparecen las cifras
    postGate.resolve({
      ...post,
      post_metrics: {
        impressions: 840,
        reach: 620,
        likes: 45,
        comments: 12,
        saves: 34,
        shares: 9,
        reels_skip_rate: null,
      },
    });
    campaignGate.resolve(null);
    commentsGate.resolve({ source: 'api', comments: [] });

    const perf = await within(dialog).findByTestId('post-performance');
    expect(within(dialog).queryByTestId('performance-loading')).not.toBeInTheDocument();
    expect(within(perf).getByText('840')).toBeInTheDocument();
    expect(within(perf).getByText('620')).toBeInTheDocument();
  });

  test('Reel y Story muestran los nombres de sus métricas propias mientras cargan, sin cifras', () => {
    vi.mocked(apiClient.get).mockImplementation(() => new Promise(() => {}));
    vi.mocked(contentApi.getCommentsTriage).mockImplementation(() => new Promise(() => {}));

    const reel = makePublishedPost({
      id: 78,
      post_type: 'VIDEO',
      content_format: 'reel',
      media_url: 'https://cdn.example.test/reel.mp4',
    });
    const { unmount } = renderDetail(reel);

    const reelLoading = screen.getByTestId('performance-loading');
    expect(within(reelLoading).getByText('Tasa de salto')).toBeInTheDocument();
    expect(within(reelLoading).queryByText(/\d/)).not.toBeInTheDocument();
    unmount();

    const story = makePublishedPost({
      id: 79,
      post_type: 'STORIES',
      content_format: 'story',
    });
    renderDetail(story);

    const storyLoading = screen.getByTestId('performance-loading');
    expect(within(storyLoading).getByText('Rendimiento de la Story')).toBeInTheDocument();
    for (const label of ['Vistas', 'Respuestas', 'Clics en enlace', 'Avances']) {
      expect(within(storyLoading).getByText(label)).toBeInTheDocument();
    }
    expect(within(storyLoading).queryByText(/\d/)).not.toBeInTheDocument();
  });

  test('secuencia publicada muestra pantallas y botones al momento sin inventar cifras mientras carga', async () => {
    const seqGate = deferred<Post>();
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/api/posts/80') return seqGate.promise;
      return Promise.resolve(null);
    });
    vi.mocked(contentApi.getCommentsTriage).mockResolvedValue({ source: 'api', comments: [] });

    const seq = makePublishedPost({
      id: 80,
      post_type: 'STORIES',
      content_format: 'story',
      status: 'sequence_done',
      content: 'Secuencia Satok',
      content_structure: {
        delivery: 'instagram',
        frames: [
          { index: 1, role: 'hook', text: 'Primera pantalla', rendered_url: 'https://cdn.example.test/1.jpg', state: 'published' },
          { index: 2, role: 'cta', text: 'Segunda pantalla', rendered_url: 'https://cdn.example.test/2.jpg', state: 'published' },
        ],
      } as unknown as Post['content_structure'],
    });

    renderDetail(seq);

    expect(screen.getByText('1. Primera pantalla')).toBeInTheDocument();
    expect(screen.getByText('2. Segunda pantalla')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ver en Stories' })).toBeInTheDocument();
    expect(screen.queryByText(/vistas/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Métricas disponibles en la próxima sincronización/i)).not.toBeInTheDocument();

    seqGate.resolve({
      ...seq,
      sequence_metrics: [{ views: 210, reach: 180, replies: 4 }, null],
    });

    expect(await screen.findByText(/210 vistas/i)).toBeInTheDocument();
    expect(screen.getByText('Métricas disponibles en la próxima sincronización')).toBeInTheDocument();
  });

  test('si falla la carga de métricas muestra aviso en español y «Reintentar» vuelve a pedirlas', async () => {
    let postCalls = 0;
    const post = makePublishedPost({ id: 81 });
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/api/posts/81') {
        postCalls += 1;
        if (postCalls === 1) return Promise.reject(new Error('network down'));
        return Promise.resolve({
          ...post,
          post_metrics: {
            impressions: 500,
            reach: 410,
            likes: 30,
            comments: 4,
            saves: 12,
            shares: 3,
            reels_skip_rate: null,
          },
        });
      }
      return Promise.resolve(null);
    });
    vi.mocked(contentApi.getCommentsTriage).mockResolvedValue({ source: 'api', comments: [] });

    renderDetail(post);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('No se han cargado las métricas.');
    expect(screen.queryByText(/Métricas disponibles en la próxima sincronización/i)).not.toBeInTheDocument();

    const retryBtn = within(alert).getByRole('button', { name: 'Reintentar' });
    fireEvent.click(retryBtn);

    const perf = await screen.findByTestId('post-performance');
    expect(within(perf).getByText('500')).toBeInTheDocument();
    expect(screen.queryByText('No se han cargado las métricas.')).not.toBeInTheDocument();
    expect(postCalls).toBe(2);
  });

  test('si fallan los comentarios el plegable lo indica y «Reintentar» vuelve a consultarlos', async () => {
    let triageCalls = 0;
    const post = makePublishedPost({ id: 82 });
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/api/posts/82') return Promise.resolve({ ...post, post_metrics: null });
      return Promise.resolve(null);
    });
    vi.mocked(contentApi.getCommentsTriage).mockImplementation(() => {
      triageCalls += 1;
      if (triageCalls === 1) return Promise.reject(new Error('ig timeout'));
      return Promise.resolve({
        source: 'api',
        comments: [
          {
            id: 'c1',
            username: 'ana.borneo',
            text: '¿Cuánto cuesta?',
            label: 'lead',
            suggested_reply: 'Hola Ana, te paso el detalle por DM.',
          },
        ],
      });
    });

    renderDetail(post);

    const panel = await screen.findByTestId('comment-triage-panel');
    await waitFor(() => {
      expect(within(panel).getByText('No se han cargado')).toBeInTheDocument();
    });
    expect(panel).not.toHaveAttribute('open');

    // Al abrir el plegable aparece el error y «Reintentar»
    fireEvent.click(panel.querySelector('summary') as HTMLElement);
    const alert = within(panel).getByRole('alert');
    expect(alert).toHaveTextContent('No se han cargado los comentarios.');

    fireEvent.click(within(alert).getByRole('button', { name: 'Reintentar' }));

    await waitFor(() => {
      expect(within(panel).getByText('1 con respuesta sugerida')).toBeInTheDocument();
    });
    expect(within(panel).getByText('@ana.borneo')).toBeInTheDocument();
    expect(triageCalls).toBe(2);
  });

  test('Comentarios y mensajes del detalle: en cuenta personal «Comentarios» aparece plegado con su recuento y sin embudo DM', async () => {
    const post = makePublishedPost({ id: 83 });
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/api/posts/83') return Promise.resolve({ ...post, post_metrics: null });
      if (url.includes('/api/agent/campaign')) return Promise.resolve({ strategy_mode: 'personal_storyline' });
      return Promise.resolve(null);
    });
    vi.mocked(contentApi.getCommentsTriage).mockResolvedValue({
      source: 'api',
      comments: [
        { id: '1', username: 'uno', text: '¡Genial!', label: 'support', suggested_reply: '¡Gracias!' },
        { id: '2', username: 'dos', text: '¿Dónde es?', label: 'question', suggested_reply: 'En Satok.' },
      ],
    });

    renderDetail(post);

    const commentsPanel = await screen.findByTestId('comment-triage-panel');
    expect(commentsPanel.tagName).toBe('DETAILS');
    expect(commentsPanel).not.toHaveAttribute('open');
    await waitFor(() => {
      expect(within(commentsPanel).getByText('2 con respuesta sugerida')).toBeInTheDocument();
    });
    expect(screen.queryByTestId('dm-funnel-panel')).not.toBeInTheDocument();
  });

  test('Comentarios y mensajes del detalle: en campaña comercial ambos bloques aparecen plegados por defecto', async () => {
    const post = makePublishedPost({ id: 84 });
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/api/posts/84') return Promise.resolve({ ...post, post_metrics: null });
      if (url.includes('/api/agent/campaign')) return Promise.resolve({ strategy_mode: 'commercial_campaign' });
      return Promise.resolve(null);
    });
    vi.mocked(contentApi.getCommentsTriage).mockResolvedValue({
      source: 'api',
      comments: [],
    });

    renderDetail(post);

    const commentsPanel = await screen.findByTestId('comment-triage-panel');
    const dmPanel = await screen.findByTestId('dm-funnel-panel');

    expect(commentsPanel.tagName).toBe('DETAILS');
    expect(dmPanel.tagName).toBe('DETAILS');
    expect(commentsPanel).not.toHaveAttribute('open');
    expect(dmPanel).not.toHaveAttribute('open');

    await waitFor(() => {
      expect(within(commentsPanel).getByText('Sin comentarios')).toBeInTheDocument();
    });
  });

  test('publicación en borrador no pide métricas ni enseña huecos de rendimiento', async () => {
    vi.mocked(apiClient.get).mockResolvedValue(null);
    vi.mocked(contentApi.getCommentsTriage).mockResolvedValue({ source: 'api', comments: [] });

    const draft = makePublishedPost({
      id: 85,
      status: 'draft',
      publication_date: null,
    });
    renderDetail(draft);

    await waitFor(() => {
      expect(apiClient.get).toHaveBeenCalledWith(expect.stringContaining('/api/agent/campaign'));
    });
    expect(screen.queryByTestId('performance-loading')).not.toBeInTheDocument();
    expect(screen.queryByText('Cargando las métricas')).not.toBeInTheDocument();
    expect(apiClient.get).not.toHaveBeenCalledWith('/api/posts/85');
  });
});
