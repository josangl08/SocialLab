import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import EditPostForm from '../components/posts/EditPostForm';
import { apiClient } from '../api/client';
import type { Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'tok' }),
}));

vi.mock('../api/client', () => ({
  apiClient: { get: vi.fn(), putForm: vi.fn() },
  ApiError: class ApiError extends Error {
    detail = '';
  },
}));

const post = (over: Partial<Post> = {}): Post => ({
  id: 9,
  user_id: 'u1',
  content: 'Caption',
  media_url: 'https://mock.storage.test/drafts/a.png',
  post_type: 'post',
  status: 'draft',
  scheduled_at: null,
  created_at: '2026-10-01T10:00:00',
  ...over,
});

const fileInput = (container: HTMLElement) => container.querySelector('input[type="file"]') as HTMLInputElement;

describe('EditPostForm — Story (specs/zonas-seguras, Story como formato manual)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue([]);
    vi.mocked(apiClient.putForm).mockResolvedValue({});
  });

  test('elegir Story desactiva el caption, acepta vídeo y guarda post_type=story con el texto intacto', async () => {
    const onSave = vi.fn();
    const { container } = render(<EditPostForm post={post()} onSave={onSave} onCancel={vi.fn()} />);

    expect(screen.queryByText(/El caption no se publica en las Stories/i)).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText(/Texto de la publicación/i)).toBeEnabled();
    fireEvent.click(screen.getByRole('button', { name: /Story/i }));

    expect(screen.getByText(/El caption no se publica en las Stories/i)).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/Texto de la publicación/i)).toBeDisabled();
    expect(fileInput(container).getAttribute('accept')).toContain('video');

    fireEvent.click(screen.getByRole('button', { name: /Guardar cambios/i }));
    await waitFor(() => expect(onSave).toHaveBeenCalled());
    const form = vi.mocked(apiClient.putForm).mock.calls[0][1] as FormData;
    expect(form.get('post_type')).toBe('story');
    expect(form.get('content')).toBe('Caption');
  });

  test('un post que ya es Story abre con la tarjeta Story seleccionada', () => {
    render(<EditPostForm post={post({ post_type: 'story' })} onSave={vi.fn()} onCancel={vi.fn()} />);

    expect(screen.getByRole('button', { name: /Story/i })).toHaveClass('active');
    expect(screen.getByText(/El caption no se publica en las Stories/i)).toBeInTheDocument();
  });

  test('una Story sin texto se puede guardar', async () => {
    const onSave = vi.fn();
    render(<EditPostForm post={post({ post_type: 'story', content: '' })} onSave={onSave} onCancel={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: /Guardar cambios/i }));
    await waitFor(() => expect(onSave).toHaveBeenCalled());
  });

  test('volver de Story a Post reactiva el caption con su texto', () => {
    render(<EditPostForm post={post()} onSave={vi.fn()} onCancel={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: /Story/i }));
    fireEvent.click(screen.getByRole('button', { name: /^Post$/i }));

    expect(screen.getByPlaceholderText(/Texto de la publicación/i)).toBeEnabled();
    expect(screen.getByPlaceholderText(/Texto de la publicación/i)).toHaveValue('Caption');
  });

  test('con Story las zonas seguras usan el marco 9:16 de Story', () => {
    render(<EditPostForm post={post({ post_type: 'story' })} onSave={vi.fn()} onCancel={vi.fn()} />);

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.getByTestId('safe-zone-media-frame')).toHaveAttribute('data-kind', 'story');
  });
});
