import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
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
    post_type: 'post',
    content_format: 'post',
    status: 'published',
    scheduled_at: null,
    publication_date: '2026-12-20T10:00:00Z',
    created_at: '2026-12-10T10:00:00Z',
    is_ai_generated: false,
    ...overrides,
  };
}

function mockPostsApi(posts: Post[]) {
  globalThis.fetch = vi.fn().mockImplementation((url: string) => {
    if (url.includes('/api/posts/')) {
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(null) });
    }
    if (url.includes('/api/posts')) {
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

describe('FeedView — propuestas sin fecha fuera del Feed (spec planner-feed, block 16.7)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-28T10:00:00Z'));
    localStorage.setItem('authToken', 'mock-token');
    vi.mocked(useAuth).mockReturnValue({ token: 'mock-token', syncCompleted: 0 } as ReturnType<typeof useAuth>);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  test('propuesta (status="proposal") sin scheduled_at ni publication_date no sale ni se cuenta', async () => {
    mockPostsApi([
      makePost(68039, {
        status: 'proposal' as Post['status'],
        is_ai_generated: true,
        scheduled_at: null,
        publication_date: null,
        content: 'Propuesta sin fecha 68039',
      }),
      makePost(1, {
        status: 'published',
        publication_date: '2026-12-20T10:00:00Z',
        content: 'Publicada del perfil',
      }),
    ]);

    renderFeed(12);

    expect(await screen.findByRole('button', { name: /Publicada del perfil/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Propuesta sin fecha 68039/i })).not.toBeInTheDocument();
    expect(screen.getByText('Tu perfil hoy')).toBeInTheDocument();
    expect(screen.queryByText(/cuando salg/i)).not.toBeInTheDocument();
  });

  test('propuesta de Billy (status="draft", is_ai_generated=true) sin fecha no sale ni altera el recuento', async () => {
    mockPostsApi([
      makePost(68037, {
        status: 'draft',
        is_ai_generated: true,
        scheduled_at: null,
        publication_date: null,
        content: 'Propuesta Billy sin fecha 68037',
      }),
      makePost(67257, {
        status: 'draft',
        is_ai_generated: true,
        scheduled_at: '',
        publication_date: null,
        content: 'Propuesta Billy fecha vacía 67257',
      }),
      makePost(67256, {
        status: 'draft',
        is_ai_generated: true,
        scheduled_at: undefined as unknown as null,
        publication_date: null,
        content: 'Propuesta Billy fecha ausente 67256',
      }),
      makePost(2, {
        status: 'draft',
        is_ai_generated: true,
        scheduled_at: '2026-12-30T10:00:00Z',
        publication_date: null,
        content: 'Propuesta futura con fecha',
      }),
      makePost(3, {
        status: 'published',
        publication_date: '2026-12-20T10:00:00Z',
        content: 'Publicada reciente',
      }),
    ]);

    renderFeed(12);

    expect(await screen.findByRole('button', { name: /Publicada reciente/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Propuesta futura con fecha/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Propuesta Billy sin fecha 68037/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Propuesta Billy fecha vacía 67257/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Propuesta Billy fecha ausente 67256/i })).not.toBeInTheDocument();
    expect(screen.getByText('Así quedará tu perfil cuando salga 1 pieza más')).toBeInTheDocument();
    expect(screen.queryByText(/cuando salgan [2-9] piezas más/i)).not.toBeInTheDocument();
  });

  test('con solo propuestas sin fecha se muestra el estado vacío', async () => {
    mockPostsApi([
      makePost(10, {
        status: 'draft',
        is_ai_generated: true,
        scheduled_at: null,
        publication_date: null,
        content: 'Única propuesta sin fecha',
      }),
      makePost(11, {
        status: 'proposal' as Post['status'],
        is_ai_generated: true,
        scheduled_at: null,
        publication_date: null,
        content: 'Otra propuesta sin fecha',
      }),
    ]);

    renderFeed(12);

    expect(await screen.findByText('Aquí verás tu perfil')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Única propuesta sin fecha/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Otra propuesta sin fecha/i })).not.toBeInTheDocument();
    expect(screen.getByText('Tu perfil hoy')).toBeInTheDocument();
  });

  test('desactivar y reactivar "Propuesta por revisar" o "Borradores con fecha" nunca muestra propuestas sin fecha', async () => {
    mockPostsApi([
      makePost(20, {
        status: 'draft',
        is_ai_generated: true,
        scheduled_at: null,
        publication_date: null,
        content: 'Propuesta oculta permanentemente',
      }),
      makePost(21, {
        status: 'published',
        publication_date: '2026-12-20T10:00:00Z',
        content: 'Pieza publicada',
      }),
    ]);

    renderFeed(12);

    const chkProposal = (await screen.findByLabelText(/Propuesta por revisar/i)) as HTMLInputElement;
    const chkDrafts = screen.getByLabelText(/Borradores con fecha/i) as HTMLInputElement;

    fireEvent.click(chkProposal);
    fireEvent.click(chkProposal);
    fireEvent.click(chkDrafts);

    expect(screen.queryByRole('button', { name: /Propuesta oculta permanentemente/i })).not.toBeInTheDocument();
    expect(screen.getByText('Tu perfil hoy')).toBeInTheDocument();
  });

  test('propuesta sin fecha en otra cuenta tampoco afecta la cuenta seleccionada', async () => {
    mockPostsApi([
      makePost(30, {
        instagram_account_id: 99,
        status: 'draft',
        is_ai_generated: true,
        scheduled_at: null,
        publication_date: null,
        content: 'Propuesta sin fecha cuenta 99',
      }),
      makePost(31, {
        instagram_account_id: 12,
        status: 'draft',
        is_ai_generated: true,
        scheduled_at: null,
        publication_date: null,
        content: 'Propuesta sin fecha cuenta 12',
      }),
      makePost(32, {
        instagram_account_id: 12,
        status: 'published',
        publication_date: '2026-12-20T10:00:00Z',
        content: 'Publicada cuenta 12',
      }),
    ]);

    renderFeed(12);

    expect(await screen.findByRole('button', { name: /Publicada cuenta 12/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Propuesta sin fecha cuenta 99/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Propuesta sin fecha cuenta 12/i })).not.toBeInTheDocument();
    expect(screen.getByText('Tu perfil hoy')).toBeInTheDocument();
  });
});
