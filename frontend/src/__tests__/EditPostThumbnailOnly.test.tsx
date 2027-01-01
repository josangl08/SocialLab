/**
 * Vitest — Editar una publicada sin archivo original (bloque 21.9g).
 *
 * Pruebas desde `specs/planner-workspace/spec.md`:
 * «Cuando el usuario edita una pieza publicada de la que solo se conserva la miniatura,
 *  el editor muestra esa imagen, no el hueco para subir un archivo, y puede guardar los
 *  demás cambios sin subir ninguno.»
 */

import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import EditPostForm from '../components/posts/EditPostForm';
import { apiClient } from '../api/client';
import type { Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'tok' }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    putForm: vi.fn(),
    getUrl: (path: string) => path,
  },
  ApiError: class ApiError extends Error {
    detail = '';
    code = '';
  },
}));

const PUBLISHED_THUMB_ONLY: Post = {
  id: 55,
  user_id: 'u1',
  instagram_account_id: 7,
  content: 'Texto original publicado',
  media_url: null,
  drive_file_id: null,
  thumbnail_url_base: 'https://storage.test/thumbnails/u1/55/key',
  post_type: 'post',
  content_format: 'post',
  status: 'published',
  scheduled_at: null,
  publication_date: '2026-10-15T10:00:00Z',
  created_at: '2026-10-15T10:00:00Z',
};

describe('EditPostForm — publicada sin archivo original (spec: Detalle y confirmaciones)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue([
      { id: 7, username: 'acc', primary_timezone: 'Asia/Kuala_Lumpur' },
    ]);
    vi.mocked(apiClient.putForm).mockResolvedValue({});
  });

  test('muestra la miniatura guardada en vez del hueco para subir un archivo', async () => {
    render(<EditPostForm post={PUBLISHED_THUMB_ONLY} onSave={vi.fn()} onCancel={vi.fn()} />);
    await screen.findByText('Cuenta de Instagram');

    expect(screen.queryByText(/Arrastra tu archivo aquí/i)).not.toBeInTheDocument();
    const previewImg = screen.getByRole('img', { name: /Vista previa del medio/i });
    expect(previewImg.getAttribute('src')).toContain('https://storage.test/thumbnails/u1/55/key_');
    expect(previewImg.getAttribute('src')).toMatch(/\.webp$/);
  });

  test('permite guardar cambios de texto sin exigir subir archivo ni borrar la imagen', async () => {
    const onSave = vi.fn();
    render(<EditPostForm post={PUBLISHED_THUMB_ONLY} onSave={onSave} onCancel={vi.fn()} />);
    await screen.findByText('Cuenta de Instagram');

    const textarea = screen.getByLabelText(/Texto/i);
    fireEvent.change(textarea, { target: { value: 'Texto corregido sin resubir foto' } });
    fireEvent.click(screen.getByRole('button', { name: /Guardar cambios/i }));

    await waitFor(() => expect(onSave).toHaveBeenCalledTimes(1));
    expect(screen.queryByText(/Un archivo multimedia es obligatorio/i)).not.toBeInTheDocument();

    expect(apiClient.putForm).toHaveBeenCalledTimes(1);
    const [url, form] = vi.mocked(apiClient.putForm).mock.calls[0] as [string, FormData];
    expect(url).toBe('/api/posts/55');
    expect(form.get('content')).toBe('Texto corregido sin resubir foto');
    expect(form.has('media_file')).toBe(false);
    expect(form.has('status')).toBe(false);
  });

  test('una publicada sin media_url ni miniatura sigue mostrando el hueco y exigiendo archivo', async () => {
    const onSave = vi.fn();
    const noMedia: Post = {
      ...PUBLISHED_THUMB_ONLY,
      id: 56,
      thumbnail_url_base: null,
      media_thumbnail_url: null,
    };
    render(<EditPostForm post={noMedia} onSave={onSave} onCancel={vi.fn()} />);
    await screen.findByText('Cuenta de Instagram');

    expect(screen.getByText(/Arrastra tu archivo aquí/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Guardar cambios/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent(/archivo multimedia es obligatorio/i);
    expect(apiClient.putForm).not.toHaveBeenCalled();
    expect(onSave).not.toHaveBeenCalled();
  });

  test('un borrador sin media_url ni miniatura sigue exigiendo archivo', async () => {
    const draftNoMedia: Post = {
      ...PUBLISHED_THUMB_ONLY,
      id: 57,
      status: 'draft',
      publication_date: null,
      thumbnail_url_base: null,
    };
    render(<EditPostForm post={draftNoMedia} onSave={vi.fn()} onCancel={vi.fn()} />);
    await screen.findByText('Cuenta de Instagram');

    fireEvent.click(screen.getByRole('button', { name: /Guardar cambios/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/archivo multimedia es obligatorio/i);
    expect(apiClient.putForm).not.toHaveBeenCalled();
  });
});
