import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import DayMosaic, { POST_DRAG_TYPE, type MosaicItem } from '../components/calendar/DayMosaic';
import type { Post } from '../types';

function item(id: number, overrides: Partial<Post> = {}, className = 'event-status-scheduled'): MosaicItem {
  return {
    post: {
      id,
      user_id: 'u1',
      content: `Post ${id}`,
      media_url: null,
      drive_file_id: `file-${id}`,
      post_type: 'post',
      status: 'scheduled',
      scheduled_at: '2030-06-27T12:00:00Z',
      created_at: '2030-06-01T10:00:00Z',
      ...overrides,
    },
    className,
  };
}

const items = (n: number) => Array.from({ length: n }, (_, i) => item(i + 1));

describe('DayMosaic', () => {
  test('1 publicación → portada única sin líneas; 2–4 → 1 portada + N líneas', () => {
    const { rerender } = render(<DayMosaic items={items(1)} onOpen={() => {}} />);
    expect(screen.getAllByTestId(/^mosaic-tile-/)).toHaveLength(1);
    expect(screen.queryAllByTestId(/^mosaic-line-/)).toHaveLength(0);
    expect(screen.queryByText(/\+\d+ más/)).not.toBeInTheDocument();

    for (const n of [2, 3, 4]) {
      rerender(<DayMosaic items={items(n)} onOpen={() => {}} />);
      expect(screen.getAllByTestId(/^mosaic-tile-/)).toHaveLength(1);
      expect(screen.getAllByTestId(/^mosaic-line-/)).toHaveLength(n);
      expect(screen.queryByText(/\+\d+ más/)).not.toBeInTheDocument();
    }
  });

  test('6 publicaciones → portada, 3 líneas y "+3 más" que abre la 4.ª', () => {
    const onOpen = vi.fn();
    render(<DayMosaic items={items(6)} onOpen={onOpen} />);
    expect(screen.getAllByTestId(/^mosaic-tile-/)).toHaveLength(1);
    expect(screen.getAllByTestId(/^mosaic-line-/)).toHaveLength(3);
    fireEvent.click(screen.getByText('+3 más'));
    expect(onOpen).toHaveBeenCalledWith(3);
  });

  test('cada pieza (portada o línea) lleva la clase de su estado', () => {
    render(
      <DayMosaic
        items={[item(1, { status: 'draft' }, 'event-post event-status-draft'), item(2, { status: 'published' }, 'event-post event-status-published')]}
        onOpen={() => {}}
      />
    );
    expect(screen.getByTestId('mosaic-line-1')).toHaveClass('event-status-draft');
    expect(screen.getByTestId('mosaic-line-2')).toHaveClass('event-status-published');
  });

  test('una publicación ocupa la celda con miniatura de 160 y carga diferida', async () => {
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:http://localhost/dm-1');
    URL.revokeObjectURL = vi.fn();
    localStorage.setItem('authToken', 'tok');
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      blob: () => Promise.resolve(new Blob(['img'])),
    }) as unknown as typeof fetch;

    try {
      const { container } = render(<DayMosaic items={items(1)} onOpen={() => {}} />);
      const img = container.querySelector('img')!;
      await waitFor(() => {
        expect(img.getAttribute('src')).toBe('blob:http://localhost/dm-1');
      });
      const [fetchedUrl] = vi.mocked(globalThis.fetch).mock.calls[0];
      expect(String(fetchedUrl)).toContain('/api/posts/1/thumbnail?size=160');
      expect(String(fetchedUrl)).not.toContain('token=');
      expect(img).toHaveAttribute('loading', 'lazy');
    } finally {
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
    }
  });

  test('sin imagen o con vídeo de Storage muestra el icono del formato', () => {
    render(
      <DayMosaic
        items={[
          item(1, { drive_file_id: null }),
          item(2, { drive_file_id: null, media_url: 'https://s.test/reel.mp4', content_format: 'reel' }),
        ]}
        onOpen={() => {}}
      />
    );
    expect(screen.getByTestId('mosaic-placeholder-1')).toHaveClass('bi-image');
    expect(screen.getAllByTestId(/^mosaic-line-/)).toHaveLength(2);
    expect(screen.getByTestId('mosaic-line-2')).toHaveTextContent(/Reel/i);
  });

  test('un Reel de Instagram muestra su portada; sin portada, el icono de vídeo', async () => {
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    let n = 0;
    URL.createObjectURL = vi.fn(() => `blob:http://localhost/reel-${++n}`);
    URL.revokeObjectURL = vi.fn();
    localStorage.setItem('authToken', 'tok');
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      blob: () => Promise.resolve(new Blob(['img'])),
    }) as unknown as typeof fetch;

    try {
      const { container } = render(
        <DayMosaic
          items={[
            item(1, { drive_file_id: null, media_url: 'https://cdn.test/r.mp4?oe=1', media_thumbnail_url: 'https://cdn.test/r.jpg', post_type: 'VIDEO' }),
          ]}
          onOpen={() => {}}
        />
      );
      await waitFor(() => {
        const imgs = Array.from(container.querySelectorAll('img'));
        expect(imgs).toHaveLength(1);
        expect(imgs[0].getAttribute('src')).toMatch(/^blob:/);
      });
      const fetchedUrls = vi.mocked(globalThis.fetch).mock.calls.map(([u]) => String(u));
      expect(fetchedUrls.some(u => u.includes('/api/posts/1/thumbnail?size=160'))).toBe(true);

      const { container: c2 } = render(
        <DayMosaic
          items={[item(2, { drive_file_id: null, media_url: null, media_thumbnail_url: 'https://cdn.test/c.jpg', post_type: 'VIDEO' })]}
          onOpen={() => {}}
        />
      );
      await waitFor(() => {
        expect(c2.querySelector('img')?.getAttribute('src')).toMatch(/^blob:/);
      });

      render(
        <DayMosaic
          items={[item(3, { drive_file_id: null, media_url: 'https://cdn.test/s.mp4', post_type: 'VIDEO' })]}
          onOpen={() => {}}
        />
      );
      expect(screen.getByTestId('mosaic-placeholder-3')).toHaveClass('bi-camera-video');
    } finally {
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
    }
  });

  test('si la miniatura falla se muestra el icono', async () => {
    localStorage.setItem('authToken', 'tok');
    globalThis.fetch = vi.fn().mockResolvedValue({ ok: false, status: 404 }) as unknown as typeof fetch;
    render(<DayMosaic items={items(1)} onOpen={() => {}} />);
    await waitFor(() => {
      expect(screen.getByTestId('mosaic-placeholder-1')).toBeInTheDocument();
    });
  });

  test('clic en una línea abre su índice; arrastrar transporta el post_id', () => {
    const onOpen = vi.fn();
    render(<DayMosaic items={items(2)} onOpen={onOpen} />);
    fireEvent.click(screen.getByTestId('mosaic-line-2'));
    expect(onOpen).toHaveBeenCalledWith(1);

    const setData = vi.fn();
    fireEvent.dragStart(screen.getByTestId('mosaic-line-2'), { dataTransfer: { setData, effectAllowed: '' } });
    expect(setData).toHaveBeenCalledWith(POST_DRAG_TYPE, '2');
  });

  test('cada pieza muestra el glifo con nombre accesible de su estado', () => {
    render(
      <DayMosaic
        items={[
          item(1, { status: 'draft' }, 'event-post event-status-draft'),
          item(2, { status: 'published' }, 'event-post event-status-published'),
          item(3, { status: 'publish_uncertain' }, 'event-post event-status-publish_uncertain'),
          item(4, { status: 'sent_to_telegram' }, 'event-post event-status-sent_to_telegram'),
        ]}
        onOpen={() => {}}
      />
    );

    expect(screen.getByTestId('mosaic-line-1').querySelector('svg')).not.toBeNull();
    expect(screen.getByRole('img', { name: 'Borrador' })).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Publicada' })).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Sin confirmar' })).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Enviada a Telegram' })).toBeInTheDocument();
  });

  test('casco de Billy aparece solo en publicaciones propuestas por Billy (incluidas ya programadas/publicadas)', () => {
    render(
      <DayMosaic
        items={[
          item(1, { status: 'draft', is_ai_generated: true }, 'event-post event-proposal'),
          item(2, { status: 'scheduled', is_ai_generated: true }, 'event-post event-status-scheduled event-ai-scheduled'),
          item(3, { status: 'scheduled', is_ai_generated: false }, 'event-post event-status-scheduled'),
        ]}
        onOpen={() => {}}
      />
    );

    expect(within(screen.getByTestId('mosaic-line-1')).getByLabelText(/Propuesta por Billy/i)).toBeInTheDocument();
    expect(within(screen.getByTestId('mosaic-line-2')).getByLabelText(/Propuesta por Billy/i)).toBeInTheDocument();
    expect(within(screen.getByTestId('mosaic-line-3')).queryByLabelText(/Propuesta por Billy/i)).not.toBeInTheDocument();
  });

  test('secuencia de 4 pantallas ocupa una sola ficha con "4 pantallas"', () => {
    render(
      <DayMosaic
        items={[
          item(10, {
            content_format: 'story',
            post_type: 'STORIES',
            media_url: 'https://cdn.example.test/frame-1.jpg?v=abc',
            drive_file_id: null,
            content_structure: {
              frames: [
                { index: 1, text: 'Uno', rendered_url: 'https://cdn.example.test/frame-1.jpg?v=abc' },
                { index: 2, text: 'Dos', rendered_url: 'https://cdn.example.test/frame-2.jpg' },
                { index: 3, text: 'Tres', rendered_url: 'https://cdn.example.test/frame-3.jpg' },
                { index: 4, text: 'Cuatro', rendered_url: 'https://cdn.example.test/frame-4.jpg' },
              ],
            } as unknown as Post['content_structure'],
          }),
        ]}
        onOpen={() => {}}
      />
    );

    expect(screen.getAllByTestId(/^mosaic-tile-/)).toHaveLength(1);
    const tile = screen.getByTestId('mosaic-tile-10');
    expect(tile.querySelector('[title="4 pantallas"], [aria-label="4 pantallas"]')).not.toBeNull();
  });

  test('secuencia que empieza por vídeo muestra portada si existe y solo icono si no hay portada', async () => {
    localStorage.setItem('authToken', 'tok');
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:http://localhost/seq-cover');
    URL.revokeObjectURL = vi.fn();
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      blob: () => Promise.resolve(new Blob(['img'])),
    }) as unknown as typeof fetch;

    try {
      const { container } = render(
        <DayMosaic
          items={[
            item(21, {
              content_format: 'story',
              post_type: 'STORIES',
              drive_file_id: null,
              media_url: 'https://cdn.test/seq-1.mp4',
              media_thumbnail_url: 'https://cdn.test/seq-1-cover.jpg',
              content_structure: {
                frames: [
                  { index: 1, text: '1', media_type: 'video', cover_url: 'https://cdn.test/seq-1-cover.jpg', rendered_url: 'https://cdn.test/seq-1.mp4' },
                  { index: 2, text: '2', media_type: 'image', rendered_url: 'https://cdn.test/seq-1-b.jpg' },
                ],
              } as unknown as Post['content_structure'],
            }),
          ]}
          onOpen={() => {}}
        />
      );

      await waitFor(() => {
        expect(container.querySelectorAll('img')).toHaveLength(1);
      });
      expect(screen.queryByTestId('mosaic-placeholder-21')).not.toBeInTheDocument();

      render(
        <DayMosaic
          items={[
            item(22, {
              content_format: 'story',
              post_type: 'STORIES',
              drive_file_id: null,
              media_url: 'https://cdn.test/seq-2.mp4',
              media_thumbnail_url: null,
              content_structure: {
                frames: [
                  { index: 1, text: '1', media_type: 'video', rendered_url: 'https://cdn.test/seq-2.mp4' },
                  { index: 2, text: '2', media_type: 'image', rendered_url: 'https://cdn.test/seq-2-b.jpg' },
                ],
              } as unknown as Post['content_structure'],
            }),
          ]}
          onOpen={() => {}}
        />
      );
      expect(screen.getByTestId('mosaic-placeholder-22')).toHaveClass('bi-camera-video');
    } finally {
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
    }
  });
});
