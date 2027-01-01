import { render, screen, within } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import DayMosaic, { type MosaicItem } from '../components/calendar/DayMosaic';
import PostPreview from '../components/calendar/PostPreview';
import { formatBadgeInfo } from '../components/calendar/dayMosaicHelpers';
import type { Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'test-token' }),
}));

function makePost(id: number, overrides: Partial<Post> = {}): Post {
  return {
    id,
    user_id: 'u1',
    content: `Publicación ${id}`,
    media_url: `https://storage.local/p-${id}.jpg`,
    post_type: 'post',
    content_format: 'post',
    status: 'scheduled',
    scheduled_at: '2026-12-15T12:00:00Z',
    created_at: '2026-12-01T10:00:00Z',
    is_ai_generated: false,
    ...overrides,
  };
}

function makeItem(post: Post, timeLabel = '20:00'): MosaicItem {
  return {
    post,
    className: `event-status-${post.status}`,
    timeLabel,
  };
}

function makeChildren(count: number) {
  return Array.from({ length: count }, (_, i) => ({
    thumbnail_base: `https://storage.local/thumbnails/u1/1/child-${i + 1}`,
    media_type: 'IMAGE' as const,
  }));
}

describe('formatBadgeInfo — tabla única de tipos (AD-20, spec calendar-image-previews)', () => {
  test('devuelve icon, label y count coherentes para post, carrusel con/sin número, Reel, Story y secuencia', () => {
    const post = makePost(1, { content_format: 'post', post_type: 'IMAGE' });
    expect(formatBadgeInfo(post)).toMatchObject({ icon: 'post', label: 'Post' });
    expect((formatBadgeInfo(post) as { count?: number }).count).toBeUndefined();

    const carouselWithCount = makePost(2, {
      content_format: 'carousel',
      post_type: 'CAROUSEL_ALBUM',
      carousel_children: makeChildren(4),
    } as Partial<Post>);
    expect(formatBadgeInfo(carouselWithCount)).toMatchObject({
      icon: 'carousel',
      label: 'Carrusel',
      count: 4,
    });

    const carouselNoCount = makePost(3, {
      content_format: 'carousel',
      post_type: 'CAROUSEL_ALBUM',
      carousel_children: null,
    } as Partial<Post>);
    expect(formatBadgeInfo(carouselNoCount)).toMatchObject({
      icon: 'carousel',
      label: 'Carrusel',
    });
    expect((formatBadgeInfo(carouselNoCount) as { count?: number }).count).toBeUndefined();

    const reel = makePost(4, { content_format: 'reel', post_type: 'VIDEO' });
    expect(formatBadgeInfo(reel)).toMatchObject({ icon: 'reel', label: 'Reel' });
    expect((formatBadgeInfo(reel) as { count?: number }).count).toBeUndefined();

    const story = makePost(5, { content_format: 'story', post_type: 'STORIES' });
    expect(formatBadgeInfo(story)).toMatchObject({ icon: 'story', label: 'Story' });
    expect((formatBadgeInfo(story) as { count?: number }).count).toBeUndefined();

    const sequence = makePost(6, {
      content_format: 'story',
      post_type: 'STORIES',
      content_structure: {
        frames: [
          { index: 1, role: 'hook', text: 'Uno', sticker: 'none', rendered_url: 'https://storage.local/s1.jpg' },
          { index: 2, role: 'body', text: 'Dos', sticker: 'none', rendered_url: 'https://storage.local/s2.jpg' },
          { index: 3, role: 'cta', text: 'Tres', sticker: 'none', rendered_url: 'https://storage.local/s3.jpg' },
        ],
      },
    });
    expect(formatBadgeInfo(sequence)).toMatchObject({
      icon: 'sequence',
      label: 'Secuencia',
      count: 3,
    });
  });

  test('el post no lleva marca en la casilla, pero sí lleva etiqueta «Post» en la vista ampliada', () => {
    const post = makePost(10, { content_format: 'post', post_type: 'IMAGE', status: 'published' });
    render(<DayMosaic items={[makeItem(post, '18:00')]} onOpen={vi.fn()} />);

    const tile = screen.getByTestId('mosaic-tile-10');
    expect(tile.querySelector('.sl-mosaic-corner')).toBeNull();
    expect(tile.querySelector('.sl-mosaic-badge')).toBeNull();
    expect(tile).toHaveAttribute('aria-label', expect.stringContaining('Post, Publicada, 18:00'));

    const rect = { left: 100, right: 180, top: 100, bottom: 200, width: 80, height: 100, x: 100, y: 100, toJSON: () => ({}) } as DOMRect;
    render(<PostPreview post={post} rect={rect} zones={{ primary: 'Asia/Kuala_Lumpur' }} src="https://storage.local/p-10.jpg" />);

    const tooltip = screen.getByRole('tooltip');
    expect(within(tooltip).getByText('Post')).toBeInTheDocument();
  });

  test('carrusel con 4 fotos muestra icono SVG + 4 sin caja y nombre accesible «Carrusel, 4 fotos, Programada, 20:00»', () => {
    const carousel = makePost(11, {
      content_format: 'carousel',
      post_type: 'CAROUSEL_ALBUM',
      status: 'scheduled',
      carousel_children: makeChildren(4),
    } as Partial<Post>);
    render(<DayMosaic items={[makeItem(carousel, '20:00')]} onOpen={vi.fn()} />);

    const tile = screen.getByTestId('mosaic-tile-11');
    expect(tile).toHaveAttribute('aria-label', expect.stringContaining('Carrusel, 4 fotos, Programada, 20:00'));
    // Marca en esquina sin caja (.sl-mosaic-badge retirada)
    expect(tile.querySelector('.sl-mosaic-badge')).toBeNull();
    const corner = tile.querySelector('.sl-mosaic-corner');
    expect(corner).not.toBeNull();
    expect(corner?.querySelector('svg')).not.toBeNull();
    expect(corner?.textContent?.trim()).toBe('4');

    const rect = { left: 100, right: 180, top: 100, bottom: 200, width: 80, height: 100, x: 100, y: 100, toJSON: () => ({}) } as DOMRect;
    render(<PostPreview post={carousel} rect={rect} zones={{ primary: 'Asia/Kuala_Lumpur' }} src="https://storage.local/p-11.jpg" />);
    expect(within(screen.getByRole('tooltip')).getByText(/Carrusel\s*·\s*4 fotos/)).toBeInTheDocument();
  });

  test('carrusel sin número muestra solo el icono SVG sin número en la esquina ni en el nombre accesible', () => {
    const carousel = makePost(12, {
      content_format: 'carousel',
      post_type: 'CAROUSEL_ALBUM',
      status: 'published',
      carousel_children: null,
    } as Partial<Post>);
    render(<DayMosaic items={[makeItem(carousel, '11:00')]} onOpen={vi.fn()} />);

    const tile = screen.getByTestId('mosaic-tile-12');
    expect(tile).toHaveAttribute('aria-label', expect.stringContaining('Carrusel, Publicada, 11:00'));
    const corner = tile.querySelector('.sl-mosaic-corner');
    expect(corner).not.toBeNull();
    expect(corner?.querySelector('svg')).not.toBeNull();
    expect(corner?.textContent?.trim()).toBe('');
  });

  test('filas de un día con varias piezas muestran icono SVG de tipo, número y estado, y conservan la hora para >375 px', () => {
    const items: MosaicItem[] = [
      makeItem(
        makePost(21, {
          content_format: 'carousel',
          post_type: 'CAROUSEL_ALBUM',
          status: 'scheduled',
          carousel_children: makeChildren(10),
        } as Partial<Post>),
        '11:00',
      ),
      makeItem(
        makePost(22, {
          content_format: 'story',
          post_type: 'STORIES',
          status: 'published',
          content_structure: {
            frames: [
              { index: 1, role: 'hook', text: '1', sticker: 'none', rendered_url: 'https://storage.local/f1.jpg' },
              { index: 2, role: 'body', text: '2', sticker: 'none', rendered_url: 'https://storage.local/f2.jpg' },
              { index: 3, role: 'cta', text: '3', sticker: 'none', rendered_url: 'https://storage.local/f3.jpg' },
            ],
          },
        }),
        '13:00',
      ),
      makeItem(
        makePost(23, {
          content_format: 'reel',
          post_type: 'VIDEO',
          status: 'draft',
        }),
        '19:00',
      ),
    ];

    render(<DayMosaic items={items} onOpen={vi.fn()} />);

    const lineCarousel = screen.getByTestId('mosaic-line-21');
    expect(lineCarousel).toHaveAttribute('aria-label', expect.stringContaining('Carrusel, 10 fotos, Programada, 11:00'));
    expect(lineCarousel.querySelector('svg')).not.toBeNull();
    expect(within(lineCarousel).getByText('10')).toBeInTheDocument();
    expect(within(lineCarousel).getByRole('img', { name: 'Programada' })).toBeInTheDocument();
    expect(within(lineCarousel).getByText('11:00')).toBeInTheDocument();

    const lineSeq = screen.getByTestId('mosaic-line-22');
    expect(lineSeq).toHaveAttribute('aria-label', expect.stringContaining('Secuencia, 3 pantallas, Publicada, 13:00'));
    expect(lineSeq.querySelector('svg')).not.toBeNull();
    expect(within(lineSeq).getByText('3')).toBeInTheDocument();
    expect(within(lineSeq).getByRole('img', { name: 'Publicada' })).toBeInTheDocument();
    expect(within(lineSeq).getByText('13:00')).toBeInTheDocument();

    const lineReel = screen.getByTestId('mosaic-line-23');
    expect(lineReel).toHaveAttribute('aria-label', expect.stringContaining('Reel, Borrador, 19:00'));
    expect(lineReel.querySelector('svg')).not.toBeNull();
    expect(within(lineReel).getByRole('img', { name: 'Borrador' })).toBeInTheDocument();
    expect(within(lineReel).getByText('19:00')).toBeInTheDocument();
  });
});
