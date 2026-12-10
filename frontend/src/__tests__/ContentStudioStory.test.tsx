import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import ContentStudio from '../components/studio/ContentStudio';
import { useAuth } from '../context/AuthContext';
import { apiClient } from '../api/client';
import { contentApi } from '../api/content';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock('../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), postForm: vi.fn() },
  ApiError: class ApiError extends Error {
    status = 0;
    detail = '';
  },
}));

vi.mock('../api/content', () => ({
  contentApi: {
    lintCaption: vi.fn(),
    getHookFormulas: vi.fn(),
    generateRepurpose: vi.fn(),
    generateReel: vi.fn(),
    generateCarousel: vi.fn(),
  },
}));

describe('ContentStudio — Story como formato manual (specs/zonas-seguras)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue({
      token: 'tok', isAuthenticated: true, user: { id: 'u1' }, logout: vi.fn(),
    } as unknown as ReturnType<typeof useAuth>);
    vi.mocked(apiClient.get).mockImplementation((url: string) =>
      Promise.resolve(url.includes('/instagram/accounts')
        ? [{ id: 1, username: 'u1', account_name: 'Cuenta', sector: 'moda', telegram_chat_id: null }]
        : [])
    );
    vi.mocked(apiClient.postForm).mockResolvedValue({ id: 10 });
    vi.mocked(contentApi.getHookFormulas).mockResolvedValue([]);
    vi.mocked(contentApi.lintCaption).mockResolvedValue({
      visible_text: '', visible_length: 0, truncated: false, hashtag_count: 0, hashtag_limit: 5,
      hashtags_over_limit: [], keywords_missing_in_visible: [],
      slop: { score: 0, hits: [], invisible_chars: 0, em_dash_count: 0 },
      hook: { formula_id: null, formula_name: null, score: 0, dealbreakers: [] }, warnings: [],
    } as never);
  });

  const renderStudio = async () => {
    render(<MemoryRouter><ContentStudio /></MemoryRouter>);
    await waitFor(() => expect(screen.getByLabelText(/Cuenta de Instagram/i)).toHaveValue('1'));
  };

  test('guardar un borrador en formato Story envía post_type y content_format = story', async () => {
    await renderStudio();

    fireEvent.click(screen.getByRole('button', { name: /^Story$/i }));
    fireEvent.change(screen.getByLabelText(/Texto del Caption/i), { target: { value: 'Story de prueba' } });
    fireEvent.click(screen.getByRole('button', { name: /Guardar borrador/i }));

    await waitFor(() => expect(apiClient.postForm).toHaveBeenCalledTimes(1));
    const [, formData] = vi.mocked(apiClient.postForm).mock.calls[0];
    expect((formData as FormData).get('post_type')).toBe('story');
    expect((formData as FormData).get('content_format')).toBe('story');
    expect((formData as FormData).get('content_structure')).toBeNull();
  });

  test('en formato Story no se ofrece el generador de ideas con IA', async () => {
    await renderStudio();

    fireEvent.click(screen.getByRole('button', { name: /^Story$/i }));
    expect(screen.queryByRole('button', { name: /Generar con IA/i })).not.toBeInTheDocument();
  });
});
