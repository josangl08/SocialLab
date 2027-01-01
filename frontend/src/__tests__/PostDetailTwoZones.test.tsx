import { render, screen } from '@testing-library/react';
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
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/content', () => ({
  contentApi: {
    getCommentsTriage: vi.fn(),
    triageManualComments: vi.fn(),
    generateDmFunnel: vi.fn(),
  },
}));

const renderModal = (
  post: Post,
  zones: { primary?: string | null; secondary?: string | null },
) =>
  render(
    <MemoryRouter>
      <PostDetailModal show onHide={vi.fn()} post={post} zones={zones} />
    </MemoryRouter>,
  );

describe('PostDetailModal — dos zonas horarias en publicadas y programadas (planner-workspace)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue(null);
    vi.mocked(contentApi.getCommentsTriage).mockResolvedValue({ source: 'api', comments: [] });
  });
  test('pieza publicada del 15 de octubre (con cambio de día) muestra Kuching y Madrid con hora y día', () => {
    // 2026-10-14T18:00:00Z = jue 15 oct 02:00 en Asia/Kuching (UTC+8) = mié 14 oct 20:00 en Europe/Madrid (UTC+2)
    const published: Post = {
      id: 901,
      user_id: 'u1',
      instagram_account_id: 7,
      content: 'Foto nocturna del 15 de octubre',
      media_url: null,
      post_type: 'IMAGE',
      content_format: 'post',
      status: 'published',
      scheduled_at: null,
      publication_date: '2026-10-14T18:00:00Z',
      created_at: '2026-10-14T10:00:00Z',
    };

    renderModal(published, { primary: 'Asia/Kuching', secondary: 'Europe/Madrid' });

    const clocks = screen.getByTestId('detail-clocks');
    expect(clocks).toHaveTextContent(/Kuching/i);
    expect(clocks).toHaveTextContent('02:00');
    expect(clocks).toHaveTextContent(/jue 15 oct/i);
    expect(clocks).toHaveTextContent(/Madrid/i);
    expect(clocks).toHaveTextContent('20:00');
    expect(clocks).toHaveTextContent(/mié 14 oct/i);

    // No duplica la fecha como línea de una sola zona
    const metaText = document.querySelector('.pdm-meta')?.textContent ?? '';
    expect(metaText).not.toMatch(/Publicada/i);
  });

  test('pieza publicada del 15 de octubre en el mismo día muestra ambas zonas con el mismo formato que programada', () => {
    // 2026-10-15T10:00:00Z = jue 15 oct 18:00 Kuching = jue 15 oct 12:00 Madrid
    const published: Post = {
      id: 902,
      user_id: 'u1',
      instagram_account_id: 7,
      content: 'Post publicado el 15 de octubre',
      media_url: null,
      post_type: 'post',
      content_format: 'post',
      status: 'published',
      scheduled_at: null,
      publication_date: '2026-10-15T10:00:00Z',
      created_at: '2026-10-15T08:00:00Z',
    };

    renderModal(published, { primary: 'Asia/Kuching', secondary: 'Europe/Madrid' });

    const clocks = screen.getByTestId('detail-clocks');
    expect(clocks).toHaveTextContent(/Kuching/i);
    expect(clocks).toHaveTextContent('18:00');
    expect(clocks).toHaveTextContent(/jue 15 oct/i);
    expect(clocks).toHaveTextContent(/Madrid/i);
    expect(clocks).toHaveTextContent('12:00');
  });

  test('pieza publicada que conserva scheduled_at muestra la hora de publicación en las dos zonas', () => {
    const published: Post = {
      id: 903,
      user_id: 'u1',
      instagram_account_id: 7,
      content: 'Publicada con scheduled_at residual',
      media_url: null,
      post_type: 'post',
      content_format: 'post',
      status: 'published',
      scheduled_at: '2026-10-15T09:00:00Z', // 17:00 Kuching / 11:00 Madrid
      publication_date: '2026-10-15T10:00:00Z', // 18:00 Kuching / 12:00 Madrid
      created_at: '2026-10-15T08:00:00Z',
    };

    renderModal(published, { primary: 'Asia/Kuching', secondary: 'Europe/Madrid' });

    const clocks = screen.getByTestId('detail-clocks');
    expect(clocks).toHaveTextContent('18:00');
    expect(clocks).toHaveTextContent('12:00');
    expect(clocks).toHaveTextContent(/Kuching/i);
    expect(clocks).toHaveTextContent(/Madrid/i);
    expect(document.querySelector('.pdm-meta')?.textContent ?? '').not.toMatch(/Publicada/i);
  });

  test('pieza programada con dos zonas sigue mostrando ambos relojes con el mismo formato', () => {
    const scheduled: Post = {
      id: 904,
      user_id: 'u1',
      instagram_account_id: 7,
      content: 'Programada para el 15 de octubre',
      media_url: null,
      post_type: 'post',
      content_format: 'post',
      status: 'scheduled',
      scheduled_at: '2026-10-14T18:00:00Z',
      publication_date: null,
      created_at: '2026-10-01T10:00:00Z',
    };

    renderModal(scheduled, { primary: 'Asia/Kuching', secondary: 'Europe/Madrid' });

    const clocks = screen.getByTestId('detail-clocks');
    expect(clocks).toHaveTextContent(/Kuching/i);
    expect(clocks).toHaveTextContent('02:00');
    expect(clocks).toHaveTextContent(/jue 15 oct/i);
    expect(clocks).toHaveTextContent(/Madrid/i);
    expect(clocks).toHaveTextContent('20:00');
    expect(clocks).toHaveTextContent(/mié 14 oct/i);
  });

  test('pieza publicada cuando ambas zonas coinciden muestra una sola hora y sin doble reloj', () => {
    const published: Post = {
      id: 905,
      user_id: 'u1',
      instagram_account_id: 7,
      content: 'Misma zona',
      media_url: null,
      post_type: 'post',
      content_format: 'post',
      status: 'published',
      scheduled_at: null,
      publication_date: '2026-10-15T10:00:00Z',
      created_at: '2026-10-15T08:00:00Z',
    };

    renderModal(published, { primary: 'Asia/Kuching', secondary: 'Asia/Kuching' });

    expect(screen.queryByTestId('detail-clocks')).not.toBeInTheDocument();
    const metaText = document.querySelector('.pdm-meta')?.textContent ?? '';
    expect(metaText).toMatch(/18:00/);
    expect(metaText).toMatch(/Kuching/i);
    expect(metaText).not.toMatch(/Madrid/i);
  });

  test('pieza sin fecha no muestra doble reloj y dice Sin fecha', () => {
    const undated: Post = {
      id: 906,
      user_id: 'u1',
      instagram_account_id: 7,
      content: 'Borrador sin fecha',
      media_url: null,
      post_type: 'post',
      content_format: 'post',
      status: 'draft',
      scheduled_at: null,
      publication_date: null,
      created_at: '2026-10-15T08:00:00Z',
    };

    renderModal(undated, { primary: 'Asia/Kuching', secondary: 'Europe/Madrid' });

    expect(screen.queryByTestId('detail-clocks')).not.toBeInTheDocument();
    expect(screen.getByText('Sin fecha')).toBeInTheDocument();
  });
});
