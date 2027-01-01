import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import DayMosaic, { POST_DRAG_TYPE, type MosaicItem } from '../components/calendar/DayMosaic';
import type { Post } from '../types';

function makeItem(id: number, overrides: Partial<Post> = {}, timeLabel?: string): MosaicItem {
  const status = overrides.status ?? 'scheduled';
  return {
    post: {
      id,
      user_id: 'u1',
      content: `Pieza ${id}`,
      media_url: `https://cdn.example.test/p-${id}.jpg`,
      post_type: 'post',
      content_format: 'post',
      status,
      scheduled_at: `2026-12-18T${String(9 + id).padStart(2, '0')}:00:00Z`,
      created_at: '2026-12-01T10:00:00Z',
      is_ai_generated: false,
      ...overrides,
    },
    className: `event-status-${status}`,
    timeLabel: timeLabel ?? `${String(9 + id).padStart(2, '0')}:00`,
  };
}

describe('DayMosaic — portada y lista (casillas-mes.html variante B, spec calendar-image-previews)', () => {
  test('una publicación: portada centrada con glifo, hora y casco (si es de Billy), sin líneas', () => {
    render(
      <DayMosaic
        items={[makeItem(1, { status: 'scheduled', is_ai_generated: true }, '19:00')]}
        onOpen={vi.fn()}
      />,
    );

    const tile = screen.getByTestId('mosaic-tile-1');
    expect(tile).toBeInTheDocument();
    expect(screen.queryAllByTestId(/^mosaic-line-/)).toHaveLength(0);
    expect(within(tile).getByRole('img', { name: 'Programada' })).toBeInTheDocument();
    expect(within(tile).getByText('19:00')).toBeInTheDocument();
    expect(within(tile).getByLabelText(/Propuesta por Billy/i)).toBeInTheDocument();
  });

  test('2 a 4 publicaciones: 1 portada (la primera por hora) y una línea por pieza con glifo, hora, formato y casco', () => {
    const items: MosaicItem[] = [
      makeItem(1, { status: 'failed', content_format: 'story', post_type: 'story', is_ai_generated: false }, '10:00'),
      makeItem(2, { status: 'scheduled', content_format: 'reel', post_type: 'reel', is_ai_generated: true }, '19:00'),
      makeItem(3, { status: 'draft', content_format: 'carousel', post_type: 'carousel', is_ai_generated: false }, '21:00'),
    ];
    render(<DayMosaic items={items} onOpen={vi.fn()} />);

    expect(screen.getAllByTestId(/^mosaic-tile-/)).toHaveLength(1);
    expect(screen.getByTestId('mosaic-tile-1')).toBeInTheDocument();

    const lines = screen.getAllByTestId(/^mosaic-line-/);
    expect(lines.map(el => el.dataset.testid)).toEqual(['mosaic-line-1', 'mosaic-line-2', 'mosaic-line-3']);
    expect(screen.queryByText(/\+\d+\s*más/i)).not.toBeInTheDocument();

    // Línea 1: Story fallida sin Billy
    expect(within(lines[0]).getByRole('img', { name: 'No publicada' })).toBeInTheDocument();
    expect(within(lines[0]).getByText('10:00')).toBeInTheDocument();
    expect(within(lines[0]).getByText('Story')).toBeInTheDocument();
    expect(within(lines[0]).queryByLabelText(/Propuesta por Billy/i)).not.toBeInTheDocument();

    // Línea 2: Reel programado por Billy
    expect(within(lines[1]).getByRole('img', { name: 'Programada' })).toBeInTheDocument();
    expect(within(lines[1]).getByText('19:00')).toBeInTheDocument();
    expect(within(lines[1]).getByText('Reel')).toBeInTheDocument();
    expect(within(lines[1]).getByLabelText(/Propuesta por Billy/i)).toBeInTheDocument();

    // Línea 3: Carrusel borrador
    expect(within(lines[2]).getByRole('img', { name: 'Borrador' })).toBeInTheDocument();
    expect(within(lines[2]).getByText('21:00')).toBeInTheDocument();
    expect(within(lines[2]).getByText('Carrusel')).toBeInTheDocument();
  });

  test('más de 4 publicaciones (7): portada, 3 primeras líneas y "+4 más" que abre el índice 3', () => {
    const onOpen = vi.fn();
    const items = Array.from({ length: 7 }, (_, i) =>
      makeItem(i + 1, { status: 'published' }, `${String(9 + i * 2).padStart(2, '0')}:00`),
    );
    render(<DayMosaic items={items} onOpen={onOpen} />);

    expect(screen.getAllByTestId(/^mosaic-tile-/)).toHaveLength(1);
    expect(screen.getByTestId('mosaic-tile-1')).toBeInTheDocument();
    expect(screen.getAllByTestId(/^mosaic-line-/).map(el => el.dataset.testid)).toEqual([
      'mosaic-line-1',
      'mosaic-line-2',
      'mosaic-line-3',
    ]);

    const moreBtn = screen.getByRole('button', { name: /\+4 más/i });
    fireEvent.click(moreBtn);
    expect(onOpen).toHaveBeenCalledWith(3);
  });

  test('marca de formato en la portada: Post sin marca; Reel, Story, secuencia y carrusel con glifo sin caja (AD-20)', () => {
    const { rerender } = render(
      <DayMosaic items={[makeItem(1, { content_format: 'post', post_type: 'post' })]} onOpen={vi.fn()} />,
    );
    expect(screen.getByTestId('mosaic-tile-1').querySelector('.sl-mosaic-badge')).toBeNull();
    expect(screen.getByTestId('mosaic-tile-1').querySelector('.sl-mosaic-corner')).toBeNull();

    rerender(
      <DayMosaic items={[makeItem(2, { content_format: 'reel', post_type: 'reel' })]} onOpen={vi.fn()} />,
    );
    expect(screen.getByTestId('mosaic-tile-2').querySelector('.sl-mosaic-badge')).toBeNull();
    const reelCorner = screen.getByTestId('mosaic-tile-2').querySelector('.sl-mosaic-corner');
    expect(reelCorner).not.toBeNull();
    expect(reelCorner?.querySelector('svg')).not.toBeNull();

    rerender(
      <DayMosaic items={[makeItem(3, { content_format: 'story', post_type: 'story' })]} onOpen={vi.fn()} />,
    );
    const storyCorner = screen.getByTestId('mosaic-tile-3').querySelector('.sl-mosaic-corner');
    expect(storyCorner).not.toBeNull();
    expect(storyCorner?.querySelector('svg')).not.toBeNull();
    expect(storyCorner?.textContent?.trim()).toBe('');

    rerender(
      <DayMosaic
        items={[
          makeItem(4, {
            content_format: 'story',
            post_type: 'STORIES',
            content_structure: {
              frames: [1, 2, 3, 4].map(index => ({ index, text: `F${index}`, rendered_url: `https://cdn.example.test/${index}.jpg` })),
            } as unknown as Post['content_structure'],
          }),
        ]}
        onOpen={vi.fn()}
      />,
    );
    const seqCorner = screen.getByTestId('mosaic-tile-4').querySelector('.sl-mosaic-corner');
    expect(seqCorner).not.toBeNull();
    expect(seqCorner?.querySelector('svg')).not.toBeNull();
    expect(seqCorner?.textContent?.trim()).toBe('4');
    expect(seqCorner).toHaveAttribute('title', '4 pantallas');

    rerender(
      <DayMosaic items={[makeItem(5, { content_format: 'carousel', post_type: 'carousel' })]} onOpen={vi.fn()} />,
    );
    const carouselCorner = screen.getByTestId('mosaic-tile-5').querySelector('.sl-mosaic-corner');
    expect(carouselCorner).not.toBeNull();
    expect(carouselCorner?.querySelector('svg')).not.toBeNull();
    expect(carouselCorner?.textContent?.trim()).toBe('');
  });

  test('actuar sobre una línea: vista previa, clic, teclado y arrastrar', () => {
    const onOpen = vi.fn();
    const onPreview = vi.fn();
    render(
      <DayMosaic
        items={[
          makeItem(1, { status: 'draft' }, '10:00'),
          makeItem(2, { status: 'published' }, '12:00'),
        ]}
        onOpen={onOpen}
        onPreview={onPreview}
      />,
    );

    const line2 = screen.getByTestId('mosaic-line-2');
    fireEvent.pointerOver(line2, { pointerType: 'mouse' });
    expect(onPreview).toHaveBeenCalledWith(
      expect.objectContaining({ post: expect.objectContaining({ id: 2 }) }),
    );
    fireEvent.pointerOut(line2, { pointerType: 'mouse' });
    expect(onPreview).toHaveBeenLastCalledWith(null);

    fireEvent.click(line2);
    expect(onOpen).toHaveBeenCalledWith(1);

    fireEvent.keyDown(line2, { key: 'Enter' });
    expect(onOpen).toHaveBeenCalledWith(1);

    const setData = vi.fn();
    fireEvent.dragStart(line2, { dataTransfer: { setData, effectAllowed: '' } });
    expect(setData).toHaveBeenCalledWith(POST_DRAG_TYPE, '2');
  });

  test('varios estados con glifos y estado desconocido como Borrador', () => {
    render(
      <DayMosaic
        items={[
          makeItem(1, { status: 'estado_raro' as Post['status'] }, '10:00'),
          makeItem(2, { status: 'publish_uncertain' }, '12:00'),
          makeItem(3, { status: 'sent_to_telegram' }, '14:00'),
        ]}
        onOpen={vi.fn()}
      />,
    );

    expect(within(screen.getByTestId('mosaic-line-1')).getByRole('img', { name: 'Borrador' })).toBeInTheDocument();
    expect(within(screen.getByTestId('mosaic-line-2')).getByRole('img', { name: 'Sin confirmar' })).toBeInTheDocument();
    expect(within(screen.getByTestId('mosaic-line-3')).getByRole('img', { name: 'Enviada a Telegram' })).toBeInTheDocument();
  });
});
