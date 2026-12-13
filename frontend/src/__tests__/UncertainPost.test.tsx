import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import PostDetailModal from '../components/posts/PostDetailModal';
import EditPostForm from '../components/posts/EditPostForm';
import PostList from '../components/posts/PostList';
import { apiClient } from '../api/client';
import type { InstagramAccount, Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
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

const uncertainPost: Post = {
  id: 42,
  user_id: 'user-1',
  content: 'Contenido regular sin palabras clave',
  media_url: 'https://cdn.example.com/test.jpg',
  post_type: 'post',
  status: 'publish_uncertain',
  scheduled_at: null,
  created_at: '2026-10-30T10:00:00Z',
  instagram_account_id: 1,
};

describe('Publicación incierta en la interfaz (Task 85 / AD-8)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockImplementation(((url: string) => {
      if (url.includes('/api/posts')) return Promise.resolve([uncertainPost]);
      if (url.includes('/instagram/accounts')) return Promise.resolve([{ id: 1, username: 'acc' }]);
      return Promise.resolve(null);
    }) as (url: string) => Promise<unknown>);
    vi.mocked(apiClient.post).mockResolvedValue({ success: true });
    vi.mocked(apiClient.putForm).mockResolvedValue({});
  });

  test('PostDetailModal muestra "Publicación incierta" y botones de confirmación "Sí, salió" y "No salió"', async () => {
    const onActionSuccess = vi.fn();
    render(
      <PostDetailModal
        show={true}
        onHide={() => {}}
        post={uncertainPost}
        onActionSuccess={onActionSuccess}
      />
    );

    // Debe mostrar la etiqueta / chip de "Publicación incierta"
    expect(screen.getByText(/Publicación incierta/i)).toBeInTheDocument();

    // Debe mostrar los dos botones de confirmación
    const yesButton = screen.getByRole('button', { name: /Sí, salió/i });
    const noButton = screen.getByRole('button', { name: /No salió/i });
    expect(yesButton).toBeInTheDocument();
    expect(noButton).toBeInTheDocument();

    // Pulsar "Sí, salió" llama al endpoint con published: true
    fireEvent.click(yesButton);
    await waitFor(() => {
      expect(apiClient.post).toHaveBeenCalledWith(
        '/api/posts/42/resolve-uncertain',
        { published: true }
      );
    });

    // Pulsar "No salió" llama al endpoint con published: false
    fireEvent.click(noButton);
    await waitFor(() => {
      expect(apiClient.post).toHaveBeenCalledWith(
        '/api/posts/42/resolve-uncertain',
        { published: false }
      );
    });
  });

  test('PostList muestra la etiqueta "Publicación incierta" para posts en estado incierto', async () => {
    render(<PostList accounts={[{ id: 1, username: 'testuser', account_name: 'testuser' } as InstagramAccount]} />);

    await waitFor(() => {
      expect(screen.getByText(/Publicación incierta/i)).toBeInTheDocument();
    });
  });

  test('EditPostForm no reabre el post como borrador y lo trata como no editable hasta confirmar', async () => {
    const onSave = vi.fn();
    render(
      <EditPostForm
        post={uncertainPost}
        onSave={onSave}
        onCancel={() => {}}
      />
    );
    await screen.findByText('Cuenta de Instagram');

    // Un post en publish_uncertain no debe considerarse borrador editable:
    // debe mostrar un aviso indicando que está pendiente de confirmación,
    // o no permitir guardar como 'draft' directamente
    const noticeOrDisabled =
      screen.queryByText(/confirmar.*Instagram|publicación incierta.*no editable|debes confirmar si salió/i) !== null ||
      screen.queryByRole('button', { name: /Guardar cambios/i }) === null ||
      (screen.getByRole('button', { name: /Guardar cambios/i }) as HTMLButtonElement).disabled;

    expect(noticeOrDisabled).toBe(true);

    // Y si se intenta guardar, no debe enviar status='draft' silenciosamente a la API
    const saveBtn = screen.queryByRole('button', { name: /Guardar cambios/i });
    if (saveBtn && !(saveBtn as HTMLButtonElement).disabled) {
      fireEvent.click(saveBtn);
      const calls = vi.mocked(apiClient.putForm).mock.calls;
      if (calls.length > 0) {
        const formData: FormData = calls[0][1] as unknown as FormData;
        expect(formData.get('status')).not.toBe('draft');
      }
    }
  });
});
