import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import FeedView from '../components/planner/FeedView';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount, Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const ACCOUNTS: InstagramAccount[] = [
  { id: 12, username: 'casa.kuching', primary_timezone: 'Asia/Kuala_Lumpur' } as InstagramAccount,
  { id: 99, username: 'otra.cuenta', primary_timezone: 'Europe/Madrid' } as InstagramAccount,
];

function makePost(id: number, overrides: Partial<Post> = {}): Post {
  return {
    id,
    user_id: 'u1',
    instagram_account_id: 12,
    content: `Pieza ${id}`,
    media_url: `https://cdn.example.test/p-${id}.jpg`,
    post_type: 'IMAGE',
    content_format: 'post',
    status: 'published',
    scheduled_at: null,
    publication_date: '2026-12-05T10:00:00Z',
    created_at: '2026-12-01T10:00:00Z',
    is_ai_generated: false,
    ...overrides,
  };
}

function mockPostsApi(posts: Post[] | (() => Promise<Response>)) {
  globalThis.fetch = vi.fn().mockImplementation((url: string) => {
    if (url.includes('/api/posts/')) {
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(null) });
    }
    if (url.includes('/api/posts')) {
      if (typeof posts === 'function') return posts();
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(posts) });
    }
    if (url.includes('/api/agent/campaign')) {
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(null) });
    }
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) });
  }) as unknown as typeof fetch;
}

const renderFeed = (accountId: number | null = 12) =>
  render(
    <MemoryRouter>
      <FeedView accountId={accountId} accounts={ACCOUNTS} timezone="Asia/Kuala_Lumpur" />
    </MemoryRouter>,
  );

describe('FeedView (planner-feed)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // Las fechas de estos tests son de diciembre: el reloj se fija antes de ellas
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-15T10:00:00Z'));
    localStorage.setItem('authToken', 'mock-token');
    vi.mocked(useAuth).mockReturnValue({ token: 'mock-token', syncCompleted: 0 } as ReturnType<typeof useAuth>);
  });

  test('muestra solo la cuenta seleccionada, excluye Stories (content_format y post_type) e incluye IMAGE/VIDEO/CAROUSEL_ALBUM', async () => {
    mockPostsApi([
      makePost(1, { instagram_account_id: 12, post_type: 'IMAGE', content: 'Foto sincronizada' }),
      makePost(2, { instagram_account_id: 12, post_type: 'VIDEO', content_format: 'reel', content: 'Reel sincronizado' }),
      makePost(3, { instagram_account_id: 12, post_type: 'CAROUSEL_ALBUM', content_format: 'carousel', content: 'Carrusel sincronizado' }),
      makePost(4, { instagram_account_id: 99, post_type: 'IMAGE', content: 'De otra cuenta' }),
      makePost(5, { instagram_account_id: 12, post_type: 'IMAGE', content_format: 'story', content: 'Story por formato' }),
      makePost(6, { instagram_account_id: 12, post_type: 'STORIES', content_format: 'story', content: 'Story por post_type' }),
    ]);

    renderFeed(12);

    expect(await screen.findByRole('heading', { level: 2, name: '@casa.kuching' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Foto sincronizada/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Reel sincronizado/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Carrusel sincronizado/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /De otra cuenta/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Story por formato/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Story por post_type/i })).not.toBeInTheDocument();
  });

  test('ordena por fecha descendente con lo programado encima de lo publicado y sin marca en publicadas', async () => {
    mockPostsApi([
      makePost(1, { status: 'published', publication_date: '2026-12-02T10:00:00Z', content: 'Antigua publicada' }),
      makePost(2, { status: 'published', publication_date: '2026-12-10T10:00:00Z', content: 'Reciente publicada' }),
      makePost(3, { status: 'scheduled', scheduled_at: '2026-12-20T10:00:00Z', publication_date: null, content: 'Programada 20' }),
      makePost(4, { status: 'draft', is_ai_generated: true, scheduled_at: '2026-12-22T10:00:00Z', publication_date: null, content: 'Propuesta 22' }),
    ]);

    renderFeed(12);

    await screen.findByRole('button', { name: /Propuesta 22/i });
    const tiles = screen.getAllByRole('button', { name: /Pieza|Propuesta|Programada|Reciente|Antigua/i });
    expect(tiles.map(el => el.getAttribute('aria-label'))).toEqual([
      expect.stringContaining('Propuesta 22'),
      expect.stringContaining('Programada 20'),
      expect.stringContaining('Reciente publicada'),
      expect.stringContaining('Antigua publicada'),
    ]);

    // Publicadas sin glifo/marca de estado; programadas y propuestas con marca
    expect(screen.getByRole('button', { name: /Reciente publicada/i }).querySelector('svg')).toBeNull();
    expect(screen.getByRole('button', { name: /Programada 20/i }).querySelector('svg')).not.toBeNull();
  });

  test('interruptores iniciales, recuento en singular/plural y borradores con y sin fecha', async () => {
    mockPostsApi([
      makePost(1, { status: 'scheduled', scheduled_at: '2026-12-20T10:00:00Z', publication_date: null, content: 'Programada uno' }),
      makePost(2, { status: 'draft', is_ai_generated: true, scheduled_at: '2026-12-21T10:00:00Z', publication_date: null, content: 'Propuesta dos' }),
      makePost(3, { status: 'draft', scheduled_at: '2026-12-23T10:00:00Z', publication_date: null, content: 'Borrador con fecha' }),
      makePost(4, { status: 'draft', scheduled_at: null, publication_date: null, content: 'Borrador sin fecha' }),
      makePost(5, { status: 'published', publication_date: '2026-12-01T10:00:00Z', content: 'Ya publicada' }),
    ]);

    renderFeed(12);

    const chkScheduled = await screen.findByLabelText(/Programadas/i) as HTMLInputElement;
    const chkProposal = screen.getByLabelText(/Propuesta por revisar/i) as HTMLInputElement;
    const chkDraft = screen.getByLabelText(/Borradores con fecha/i) as HTMLInputElement;

    expect(chkScheduled.checked).toBe(true);
    expect(chkProposal.checked).toBe(true);
    expect(chkDraft.checked).toBe(false);

    // 2 piezas por salir (plural)
    expect(screen.getByText('Así quedará tu perfil cuando salgan 2 piezas más')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Borrador con fecha/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Borrador sin fecha/i })).not.toBeInTheDocument();

    // Quitar propuesta → queda 1 (singular)
    fireEvent.click(chkProposal);
    expect(screen.getByText('Así quedará tu perfil cuando salga 1 pieza más')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Propuesta dos/i })).not.toBeInTheDocument();

    // Quitar programadas → 0 → "Tu perfil hoy"
    fireEvent.click(chkScheduled);
    expect(screen.getByText('Tu perfil hoy')).toBeInTheDocument();

    // Activar borradores → aparece solo el borrador con fecha, marcado como Borrador
    fireEvent.click(chkDraft);
    expect(screen.getByRole('button', { name: /Borrador con fecha/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Borrador sin fecha/i })).not.toBeInTheDocument();
    expect(screen.getByText('Así quedará tu perfil cuando salga 1 pieza más')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Ya publicada/i })).toBeInTheDocument();
  });

  test('pieza sin imagen muestra formato y fecha sin <img> roto; lista vacía muestra aviso', async () => {
    mockPostsApi([
      makePost(1, {
        status: 'scheduled',
        content_format: 'reel',
        post_type: 'REELS',
        media_url: null,
        drive_file_id: null,
        scheduled_at: '2026-12-20T18:00:00+08:00',
        publication_date: null,
        content: 'Reel sin foto',
      }),
    ]);

    const { container } = renderFeed(12);
    const tile = await screen.findByRole('button', { name: /Reel sin foto/i });
    expect(tile).toHaveTextContent(/Reel/i);
    expect(tile).toHaveTextContent(/20 dic/i);
    expect(container.querySelector('img[src=""], img[src="null"]')).toBeNull();

    // Lista vacía
    mockPostsApi([]);
    render(
      <MemoryRouter>
        <FeedView accountId={12} accounts={ACCOUNTS} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );
    expect(await screen.findByText('Aquí verás tu perfil')).toBeInTheDocument();
  });

  test('muestra aviso de publicaciones fijadas', async () => {
    mockPostsApi([makePost(1)]);
    renderFeed(12);

    expect(await screen.findByText(/Si has fijado publicaciones en Instagram, allí se verán primero/i)).toBeInTheDocument();
  });

  test('pulsar Intro sobre una pieza enfocada abre su detalle', async () => {
    mockPostsApi([makePost(1, { content: 'Pieza enfocable del perfil' })]);
    renderFeed(12);

    const tile = await screen.findByRole('button', { name: /Pieza enfocable del perfil/i });
    tile.focus();
    fireEvent.keyDown(tile, { key: 'Enter', code: 'Enter' });

    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText('Pieza enfocable del perfil')).toBeInTheDocument();
  });

  test('error de red muestra estado de error y permite reintentar', async () => {
    let fail = true;
    mockPostsApi(() => {
      if (fail) {
        return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({ detail: 'boom' }) } as Response);
      }
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve([makePost(1)]) } as Response);
    });

    renderFeed(12);

    expect(await screen.findByText('No se ha cargado tu perfil')).toBeInTheDocument();
    fail = false;
    fireEvent.click(screen.getByRole('button', { name: /Volver a cargar/i }));

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Pieza 1/i })).toBeInTheDocument();
    });
  });
});
