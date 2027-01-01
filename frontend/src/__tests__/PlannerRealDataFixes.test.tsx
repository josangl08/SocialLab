import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { MonthlyCampaignBlock } from '../components/planner/MonthlyCampaignBlock';
import CalendarView from '../components/calendar/CalendarView';
import FeedView from '../components/planner/FeedView';
import EditPostForm from '../components/posts/EditPostForm';
import PostList from '../components/posts/PostList';
import PostStatusGlyph from '../components/posts/PostStatusGlyph';
import { apiClient } from '../api/client';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount, Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const ACCOUNT: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  primary_timezone: 'Europe/Madrid',
} as InstagramAccount;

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
    created_at: '2026-12-01T10:00:00Z',
    is_ai_generated: false,
    ...overrides,
  };
}

function jsonRes(data: unknown, status = 200) {
  return Promise.resolve({
    ok: status < 400,
    status,
    json: () => Promise.resolve(data),
    text: () => Promise.resolve(JSON.stringify(data)),
  });
}

describe('Ajustes pedidos con datos reales (block 15.1)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'tok');
    vi.mocked(useAuth).mockReturnValue({ token: 'tok', syncCompleted: 0 } as ReturnType<typeof useAuth>);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  test('la campaña rechazada no lleva el glifo de publicada', async () => {
    const rejected = {
      id: 'c-rej',
      account_id: 12,
      month_date: '2026-12-01',
      strategy_mode: 'commercial_campaign',
      title: 'Campaña descartada',
      description: 'No se aprueba.',
      milestones: [],
      weekly_focus: { '1': 'Foco' },
      status: 'rejected',
      generated_by: 'hermes',
    };
    globalThis.fetch = vi.fn(() => jsonRes(rejected)) as unknown as typeof fetch;

    const { container: refGlyphContainer } = render(
      <PostStatusGlyph status="published" decorative />,
    );
    const publishedSvgHtml = refGlyphContainer.querySelector('svg')?.innerHTML ?? '';

    render(
      <MemoryRouter>
        <MonthlyCampaignBlock
          accountId={12}
          currentDate={new Date(2026, 11, 15)}
          timezone="Europe/Madrid"
        />
      </MemoryRouter>,
    );

    const statusChip = (await screen.findByText('Rechazada')).closest('.mcb-chip');
    expect(statusChip).not.toBeNull();
    const chipSvgHtml = statusChip?.querySelector('svg')?.innerHTML ?? '';
    expect(chipSvgHtml).not.toBe(publishedSvgHtml);
    expect(chipSvgHtml).not.toContain('var(--sl-ok)');
  });

  test('la franja horaria de Semana y Día sale solo de las publicaciones visibles', async () => {
    const posts = [
      // Visible en la semana 14–20 dic (y el día 15 dic) a las 14:00 hora local de Madrid
      makePost(1, {
        status: 'scheduled',
        publication_date: null,
        scheduled_at: '2026-12-15T14:00:00+01:00',
        content: 'Visible martes 14h',
      }),
      // Fuera de la semana visible (1 dic) a las 02:00 de la madrugada
      makePost(2, {
        status: 'scheduled',
        publication_date: null,
        scheduled_at: '2026-12-01T02:00:00+01:00',
        content: 'Fuera de semana 02h',
      }),
      // Fuera del día 15 (día 16) a las 03:00 de la madrugada
      makePost(3, {
        status: 'scheduled',
        publication_date: null,
        scheduled_at: '2026-12-16T03:00:00+01:00',
        content: 'Otro día 03h',
      }),
    ];
    globalThis.fetch = vi.fn(() => jsonRes(posts)) as unknown as typeof fetch;

    const { container, rerender } = render(
      <MemoryRouter>
        <CalendarView
          accounts={[ACCOUNT]}
          timezone="Europe/Madrid"
          date={new Date(2026, 11, 15)}
          view="week"
          hideToolbar
        />
      </MemoryRouter>,
    );

    // La columna de horas se actualiza un efecto después que las piezas
    await waitFor(() => {
      expect(container.querySelector('.rbc-time-gutter .rbc-label')?.textContent?.trim()).toBe('3:00');
    });
    const weekLabels = [...container.querySelectorAll('.rbc-time-gutter .rbc-label')].map(el =>
      (el.textContent ?? '').trim(),
    );
    expect(weekLabels).not.toContain('2:00');
    expect(weekLabels).not.toContain('02:00');
    expect(weekLabels).toContain('3:00');

    rerender(
      <MemoryRouter>
        <CalendarView
          accounts={[ACCOUNT]}
          timezone="Europe/Madrid"
          date={new Date(2026, 11, 15)}
          view="day"
          hideToolbar
        />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText('Visible martes 14h')).toBeInTheDocument();
    });
    const dayLabels = [...container.querySelectorAll('.rbc-time-gutter .rbc-label')].map(el =>
      (el.textContent ?? '').trim(),
    );
    expect(dayLabels).not.toContain('2:00');
    expect(dayLabels).not.toContain('02:00');
    expect(dayLabels).not.toContain('3:00');
    expect(dayLabels).not.toContain('03:00');
  });

  test('el Feed no cuenta ni enseña como "por salir" una propuesta con fecha pasada', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-28T10:00:00Z'));

    const posts = [
      makePost(1, {
        status: 'draft',
        is_ai_generated: true,
        publication_date: null,
        scheduled_at: '2026-10-10T10:00:00Z',
        content: 'Propuesta pasada de octubre',
      }),
      makePost(2, {
        status: 'draft',
        is_ai_generated: true,
        publication_date: null,
        scheduled_at: '2026-12-30T10:00:00Z',
        content: 'Propuesta futura de diciembre',
      }),
      makePost(3, {
        status: 'published',
        publication_date: '2026-12-20T10:00:00Z',
        scheduled_at: null,
        content: 'Publicada reciente',
      }),
    ];
    globalThis.fetch = vi.fn(() => jsonRes(posts)) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <FeedView accountId={12} accounts={[ACCOUNT]} timezone="Europe/Madrid" />
      </MemoryRouter>,
    );

    expect(await screen.findByRole('button', { name: /Publicada reciente/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Propuesta futura de diciembre/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Propuesta pasada de octubre/i })).not.toBeInTheDocument();
    expect(screen.getByText(/cuando salga 1 pieza más/i)).toBeInTheDocument();
    expect(screen.queryByText(/cuando salgan 2 piezas más/i)).not.toBeInTheDocument();
  });

  test('el Feed muestra "Tu perfil hoy" si la única propuesta pendiente tiene fecha pasada', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-28T10:00:00Z'));

    const posts = [
      makePost(1, {
        status: 'proposal' as Post['status'],
        is_ai_generated: true,
        publication_date: null,
        scheduled_at: '2026-10-05T10:00:00Z',
        content: 'Propuesta vencida',
      }),
      makePost(2, {
        status: 'published',
        publication_date: '2026-12-20T10:00:00Z',
        content: 'Foto publicada',
      }),
    ];
    globalThis.fetch = vi.fn(() => jsonRes(posts)) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <FeedView accountId={12} accounts={[ACCOUNT]} timezone="Europe/Madrid" />
      </MemoryRouter>,
    );

    expect(await screen.findByRole('button', { name: /Foto publicada/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Propuesta vencida/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Tu perfil hoy/i)).toBeInTheDocument();
  });

  test('una pieza publicada abierta en el editor oculta "Estado" y fecha editable', async () => {
    vi.spyOn(apiClient, 'get').mockResolvedValue([ACCOUNT]);

    const publishedPost = makePost(42, {
      status: 'published',
      content: 'Pieza ya publicada',
      publication_date: '2026-12-20T10:00:00Z',
      scheduled_at: '2026-12-20T10:00:00Z',
    });

    render(
      <MemoryRouter>
        <EditPostForm post={publishedPost} onSave={vi.fn()} onCancel={vi.fn()} />
      </MemoryRouter>,
    );

    expect(screen.queryByText('Estado')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Borrador' })).not.toBeInTheDocument();
    const dateInput = screen.queryByLabelText(/Fecha/i);
    if (dateInput) {
      expect(dateInput).toBeDisabled();
    }
  });

  test('una pieza publicada guardada desde el editor no envía status=draft', async () => {
    const putFormSpy = vi.spyOn(apiClient, 'putForm').mockResolvedValue({});
    vi.spyOn(apiClient, 'get').mockResolvedValue([ACCOUNT]);

    const publishedPost = makePost(42, {
      status: 'published',
      content: 'Pieza ya publicada',
      publication_date: '2026-12-20T10:00:00Z',
      scheduled_at: '2026-12-20T10:00:00Z',
    });

    render(
      <MemoryRouter>
        <EditPostForm post={publishedPost} onSave={vi.fn()} onCancel={vi.fn()} />
      </MemoryRouter>,
    );

    const textarea = screen.getByLabelText(/Texto/i);
    fireEvent.change(textarea, { target: { value: 'Texto corregido' } });
    fireEvent.click(screen.getByRole('button', { name: /Guardar/i }));

    await waitFor(() => {
      expect(putFormSpy).toHaveBeenCalledTimes(1);
    });
    const sent = putFormSpy.mock.calls[0][1] as FormData;
    expect(sent.get('status')).not.toBe('draft');
  });

  test('desde Piezas el editor se abre con título y botón "Cerrar"', async () => {
    const posts = [
      makePost(55, {
        status: 'draft',
        scheduled_at: '2026-12-30T10:00:00Z',
        publication_date: null,
        content: 'Borrador para editar desde Piezas',
      }),
    ];
    vi.spyOn(apiClient, 'get').mockImplementation((url: string) => {
      if (url === '/api/posts') return Promise.resolve(posts);
      if (url === '/instagram/accounts') return Promise.resolve([ACCOUNT]);
      return Promise.resolve(null);
    });

    render(
      <MemoryRouter>
        <PostList accounts={[ACCOUNT]} />
      </MemoryRouter>,
    );

    const card = await screen.findByRole('button', { name: /Borrador para editar desde Piezas/i });
    fireEvent.click(card);

    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: /Editar pieza/i }));

    const heading = await screen.findByRole('heading', { name: /Editar pieza/i });
    expect(heading).toBeInTheDocument();
    const closeBtn = screen.getByRole('button', { name: 'Cerrar' });
    expect(closeBtn).toBeInTheDocument();

    fireEvent.click(closeBtn);
    await waitFor(() => {
      expect(screen.queryByRole('heading', { name: /Editar pieza/i })).not.toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: /Borrador para editar desde Piezas/i })).toBeInTheDocument();
  });
});
