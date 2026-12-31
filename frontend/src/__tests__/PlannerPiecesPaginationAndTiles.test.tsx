import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import PostList from '../components/posts/PostList';
import DayMosaic, { type MosaicItem } from '../components/calendar/DayMosaic';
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
  const day = String(((id - 1) % 28) + 1).padStart(2, '0');
  return {
    id,
    user_id: 'u1',
    instagram_account_id: 12,
    content: `Pieza ${id}`,
    media_url: null,
    post_type: 'post',
    content_format: 'post',
    status: 'published',
    scheduled_at: null,
    publication_date: `2026-12-${day}T10:00:00Z`,
    created_at: `2026-12-${day}T09:00:00Z`,
    is_ai_generated: false,
    ...overrides,
  };
}

function mosaicItem(id: number, overrides: Partial<Post> = {}): MosaicItem {
  return {
    post: makePost(id, {
      scheduled_at: '2026-12-15T12:00:00Z',
      publication_date: null,
      ...overrides,
    }),
    className: `event-status-${overrides.status ?? 'published'}`,
  };
}

describe('Piezas paginación/filtros y nombre accesible de fichas (block 15.4)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'tok');
    vi.mocked(useAuth).mockReturnValue({ token: 'tok', syncCompleted: 0 } as ReturnType<typeof useAuth>);
  });

  test('Piezas carga de 24 en 24 con "Cargar más" cuando hay más de 24 piezas', async () => {
    const posts = Array.from({ length: 52 }, (_, i) => makePost(i + 1));
    vi.spyOn(apiClient, 'get').mockResolvedValue(posts);

    const { container } = render(
      <MemoryRouter>
        <PostList accounts={[ACCOUNT]} />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(container.querySelectorAll('.sl-post-card')).toHaveLength(24);
    });

    const loadMoreBtn = screen.getByRole('button', { name: /Cargar más/i });
    fireEvent.click(loadMoreBtn);
    await waitFor(() => {
      expect(container.querySelectorAll('.sl-post-card')).toHaveLength(48);
    });

    fireEvent.click(screen.getByRole('button', { name: /Cargar más/i }));
    await waitFor(() => {
      expect(container.querySelectorAll('.sl-post-card')).toHaveLength(52);
    });
    expect(screen.queryByRole('button', { name: /Cargar más/i })).not.toBeInTheDocument();
  });

  test('Piezas permite filtrar por estado y actualiza el listado', async () => {
    const posts = [
      ...Array.from({ length: 26 }, (_, i) => makePost(i + 1, { status: 'published' })),
      ...Array.from({ length: 3 }, (_, i) =>
        makePost(100 + i, { status: 'draft', content: `Borrador ${i + 1}` }),
      ),
      makePost(200, { status: 'scheduled', content: 'Programada única' }),
    ];
    vi.spyOn(apiClient, 'get').mockResolvedValue(posts);

    const { container } = render(
      <MemoryRouter>
        <PostList accounts={[ACCOUNT]} />
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(container.querySelectorAll('.sl-post-card')).toHaveLength(24);
    });

    const filterGroup = screen.getByRole('group', { name: /Estado/i });
    expect(filterGroup).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Borradores$/i }));
    await waitFor(() => {
      expect(container.querySelectorAll('.sl-post-card')).toHaveLength(3);
    });
    expect(screen.queryByRole('button', { name: /Cargar más/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Borrador 1\b/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Programadas$/i }));
    await waitFor(() => {
      expect(container.querySelectorAll('.sl-post-card')).toHaveLength(1);
    });
    expect(screen.getByRole('button', { name: /Programada única/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Todas$/i }));
    await waitFor(() => {
      expect(container.querySelectorAll('.sl-post-card')).toHaveLength(24);
    });
  });

  test('el nombre accesible de cada ficha del mes incluye su estado', () => {
    render(
      <DayMosaic
        items={[
          mosaicItem(1, { status: 'published', content: 'Atardecer en el río' }),
          mosaicItem(2, { status: 'scheduled', content: 'Menú de viernes' }),
          mosaicItem(3, { status: 'draft', is_ai_generated: true, content: 'Idea de Billy' }),
          mosaicItem(4, { status: 'failed', content: 'Fallo de red' }),
        ]}
        onOpen={vi.fn()}
      />,
    );
    render(
      <DayMosaic
        items={[
          mosaicItem(5, { status: 'publish_uncertain', content: 'En duda' }),
          mosaicItem(6, { status: 'sent_to_telegram', content: 'Para subir' }),
        ]}
        onOpen={vi.fn()}
      />,
    );

    expect(screen.getByTestId('mosaic-tile-1').getAttribute('aria-label')).toMatch(/Publicada/i);
    expect(screen.getByTestId('mosaic-line-2').getAttribute('aria-label')).toMatch(/Programada/i);
    expect(screen.getByTestId('mosaic-line-3').getAttribute('aria-label')).toMatch(/Propuesta/i);
    expect(screen.getByTestId('mosaic-line-4').getAttribute('aria-label')).toMatch(/No publicada/i);
    expect(screen.getByTestId('mosaic-tile-5').getAttribute('aria-label')).toMatch(/Sin confirmar/i);
    expect(screen.getByTestId('mosaic-line-6').getAttribute('aria-label')).toMatch(/Enviada a Telegram/i);
  });
});
