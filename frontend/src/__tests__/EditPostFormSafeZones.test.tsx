import { render, screen, fireEvent } from '@testing-library/react';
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

const post = (over: Partial<Post>): Post => ({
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

describe('EditPostForm — zonas seguras (specs/zonas-seguras, AD-12)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue([{ id: 1, username: 'acc' }]);
    vi.mocked(apiClient.putForm).mockResolvedValue({});
  });

  test('Post con imagen: previsualizador único desde el inicio, zonas apagadas y guía de Feed al encender', async () => {
    const { container } = render(<EditPostForm post={post({})} onSave={vi.fn()} onCancel={vi.fn()} />);
    await screen.findByText('Cuenta de Instagram');

    expect(screen.getByTestId('safe-zone-media-frame')).toHaveAttribute('data-kind', 'feed');
    expect(container.querySelectorAll('img')).toHaveLength(1);
    expect(screen.queryByTestId('safe-zone-overlay')).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'feed');
    expect(container.querySelectorAll('img')).toHaveLength(1);
  });

  test('Reel con vídeo: marco 9:16 con <video> silenciado desde el inicio, sin encuadre y con franjas al encender', async () => {
    render(
      <EditPostForm
        post={post({ post_type: 'reel', media_url: 'https://mock.storage.test/drafts/a.mp4' })}
        onSave={vi.fn()}
        onCancel={vi.fn()}
      />
    );
    await screen.findByText('Cuenta de Instagram');

    const frame = screen.getByTestId('safe-zone-media-frame');
    expect(frame).toHaveAttribute('data-kind', 'reel');
    const video = frame.querySelector('video');
    expect(video).not.toBeNull();
    expect(video?.muted).toBe(true);
    expect(frame.querySelector('img')).toBeNull();
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText(/Zonas seguras/i));
    expect(screen.getByTestId('safe-zone-overlay')).toHaveAttribute('data-kind', 'reel');
  });

  test('al cambiar entre Post y Story el marco cambia entre 4:5 y 9:16', async () => {
    render(<EditPostForm post={post({})} onSave={vi.fn()} onCancel={vi.fn()} />);
    await screen.findByText('Cuenta de Instagram');

    expect(screen.getByTestId('safe-zone-media-frame').style.aspectRatio.replace(/\s/g, '')).toBe('4/5');
    fireEvent.click(screen.getByRole('button', { name: /Story/i }));
    expect(screen.getByTestId('safe-zone-media-frame').style.aspectRatio.replace(/\s/g, '')).toBe('9/16');
  });

  test('sin medio no hay ni marco ni interruptor', async () => {
    render(<EditPostForm post={post({ media_url: null as unknown as string })} onSave={vi.fn()} onCancel={vi.fn()} />);
    await screen.findByText('Cuenta de Instagram');

    expect(screen.queryByTestId('safe-zone-media-frame')).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Zonas seguras/i)).not.toBeInTheDocument();
  });
});
