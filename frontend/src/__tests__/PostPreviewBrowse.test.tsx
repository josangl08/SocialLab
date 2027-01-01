import React from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import DayMosaic, { type MosaicItem } from '../components/calendar/DayMosaic';
import PostPreview, { type PreviewTarget } from '../components/calendar/PostPreview';
import PostDetailModal from '../components/posts/PostDetailModal';
import type { Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'test-token' }),
}));

vi.mock('../api/content', () => ({
  contentApi: {
    getCommentsTriage: vi.fn().mockResolvedValue({ source: 'api', comments: [] }),
    triageManualComments: vi.fn().mockResolvedValue({}),
    generateDmFunnel: vi.fn().mockResolvedValue({}),
  },
}));

vi.mock('../components/media/AuthImage', () => ({
  AuthImage: ({ src, alt, className }: { src?: string; alt: string; className?: string }) => (
    <img src={src} alt={alt} className={className} data-testid="auth-image" />
  ),
}));

function makeChildren(count: number) {
  return Array.from({ length: count }, (_, i) => ({
    thumbnail_base: `https://storage.local/thumbnails/u1/1/c${i + 1}`,
    media_type: 'IMAGE' as const,
  }));
}

function makeCarousel(count: number | null, id = 30): Post {
  return {
    id,
    user_id: 'u1',
    content: 'Carrusel de prueba',
    media_url: 'https://storage.local/cover.jpg',
    post_type: 'CAROUSEL_ALBUM',
    content_format: 'carousel',
    status: 'scheduled',
    scheduled_at: '2026-12-15T12:00:00Z',
    created_at: '2026-12-01T10:00:00Z',
    is_ai_generated: false,
    ...(count === null ? { carousel_children: null } : { carousel_children: makeChildren(count) }),
  } as Post;
}

function makeSequence(framesCount: number, id = 40): Post {
  return {
    id,
    user_id: 'u1',
    content: 'Secuencia de prueba',
    media_url: 'https://storage.local/s1.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'scheduled',
    scheduled_at: '2026-12-15T12:00:00Z',
    created_at: '2026-12-01T10:00:00Z',
    is_ai_generated: false,
    content_structure: {
      topic: 'Satok',
      frames: Array.from({ length: framesCount }, (_, i) => ({
        index: i + 1,
        role: i === 0 ? 'hook' : 'body',
        text: `Pantalla ${i + 1}`,
        sticker: 'none',
        rendered_url: `https://storage.local/seq-${i + 1}.jpg`,
      })),
    },
  };
}

/** Harness que conecta DayMosaic con PostPreview como hace CalendarView. */
const MosaicPreviewHarness: React.FC<{ post: Post }> = ({ post }) => {
  const [preview, setPreview] = React.useState<(PreviewTarget & { index?: number }) | null>(null);
  const item: MosaicItem = { post, className: 'event-status-scheduled', timeLabel: '20:00' };
  return (
    <div>
      <DayMosaic items={[item]} onOpen={vi.fn()} onPreview={setPreview} />
      {preview && (
        <PostPreview
          post={preview.post}
          rect={preview.rect}
          index={preview.index}
          zones={{ primary: 'Asia/Kuala_Lumpur' }}
        />
      )}
    </div>
  );
};

function stubRect(el: Element, width = 100, left = 0) {
  vi.spyOn(el, 'getBoundingClientRect').mockReturnValue({
    left,
    right: left + width,
    top: 100,
    bottom: 225,
    width,
    height: 125,
    x: left,
    y: 100,
    toJSON: () => ({}),
  } as DOMRect);
}

describe('Pase de fotos en vista ampliada y detalle (AD-20, spec calendar-image-previews)', () => {
  test('la posición horizontal del puntero elige la foto (1/4..4/4), muestra puntos y al salir vuelve a 1/4', () => {
    const post = makeCarousel(4, 31);
    render(<MosaicPreviewHarness post={post} />);

    const tile = screen.getByTestId('mosaic-tile-31');
    stubRect(tile, 100, 0);

    fireEvent.pointerEnter(tile, { pointerType: 'mouse', clientX: 10 });
    let tooltip = screen.getByRole('tooltip');
    expect(within(tooltip).getByText('1/4')).toBeInTheDocument();
    expect(tooltip.querySelectorAll('.sl-preview-dots i')).toHaveLength(4);
    expect(within(tooltip).getByTestId('auth-image').getAttribute('src')).toContain('c1');

    fireEvent.pointerMove(tile, { pointerType: 'mouse', clientX: 30 });
    tooltip = screen.getByRole('tooltip');
    expect(within(tooltip).getByText('2/4')).toBeInTheDocument();
    expect(within(tooltip).getByTestId('auth-image').getAttribute('src')).toContain('c2');

    fireEvent.pointerMove(tile, { pointerType: 'mouse', clientX: 60 });
    expect(within(screen.getByRole('tooltip')).getByText('3/4')).toBeInTheDocument();
    expect(within(screen.getByRole('tooltip')).getByTestId('auth-image').getAttribute('src')).toContain('c3');

    fireEvent.pointerMove(tile, { pointerType: 'mouse', clientX: 95 });
    expect(within(screen.getByRole('tooltip')).getByText('4/4')).toBeInTheDocument();
    expect(within(screen.getByRole('tooltip')).getByTestId('auth-image').getAttribute('src')).toContain('c4');

    // Al salir y volver a entrar, vuelve a la primera imagen (1/4).
    fireEvent.pointerLeave(tile);
    expect(screen.queryByRole('tooltip')).toBeNull();
    fireEvent.pointerEnter(tile, { pointerType: 'mouse', clientX: 10 });
    expect(within(screen.getByRole('tooltip')).getByText('1/4')).toBeInTheDocument();
    expect(within(screen.getByRole('tooltip')).getByTestId('auth-image').getAttribute('src')).toContain('c1');
  });

  test('con foco y ← → pasa fotos sin bajar de la primera ni subir de la última', () => {
    const post = makeCarousel(3, 32);
    render(<MosaicPreviewHarness post={post} />);

    const tile = screen.getByTestId('mosaic-tile-32');
    stubRect(tile, 90, 0);
    // Simular foco de teclado
    vi.spyOn(tile, 'matches').mockImplementation(sel => sel === ':focus-visible');
    fireEvent.focus(tile);

    expect(within(screen.getByRole('tooltip')).getByText('1/3')).toBeInTheDocument();

    // No baja de la primera
    const evLeft = new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true, cancelable: true });
    tile.dispatchEvent(evLeft);
    expect(evLeft.defaultPrevented).toBe(true);
    expect(within(screen.getByRole('tooltip')).getByText('1/3')).toBeInTheDocument();

    // Avanza hasta 3/3
    fireEvent.keyDown(tile, { key: 'ArrowRight' });
    expect(within(screen.getByRole('tooltip')).getByText('2/3')).toBeInTheDocument();
    fireEvent.keyDown(tile, { key: 'ArrowRight' });
    expect(within(screen.getByRole('tooltip')).getByText('3/3')).toBeInTheDocument();

    // No sube de la última
    fireEvent.keyDown(tile, { key: 'ArrowRight' });
    expect(within(screen.getByRole('tooltip')).getByText('3/3')).toBeInTheDocument();

    // Vuelve atrás
    fireEvent.keyDown(tile, { key: 'ArrowLeft' });
    expect(within(screen.getByRole('tooltip')).getByText('2/3')).toBeInTheDocument();
  });

  test('muestra como máximo 6 puntos aunque el carrusel tenga 10 fotos', () => {
    const post = makeCarousel(10, 33);
    render(<MosaicPreviewHarness post={post} />);

    const tile = screen.getByTestId('mosaic-tile-33');
    stubRect(tile, 100, 0);
    fireEvent.pointerEnter(tile, { pointerType: 'mouse', clientX: 5 });

    const tooltip = screen.getByRole('tooltip');
    expect(within(tooltip).getByText('1/10')).toBeInTheDocument();
    expect(tooltip.querySelectorAll('.sl-preview-dots i')).toHaveLength(6);
  });

  test('una secuencia usa sus frames de content_structure para el pase de pantallas', () => {
    const post = makeSequence(3, 41);
    render(<MosaicPreviewHarness post={post} />);

    const tile = screen.getByTestId('mosaic-tile-41');
    stubRect(tile, 90, 0);
    fireEvent.pointerEnter(tile, { pointerType: 'mouse', clientX: 5 });
    expect(within(screen.getByRole('tooltip')).getByText('1/3')).toBeInTheDocument();
    expect(within(screen.getByRole('tooltip')).getByTestId('auth-image').getAttribute('src')).toContain('seq-1');

    fireEvent.pointerMove(tile, { pointerType: 'mouse', clientX: 70 });
    expect(within(screen.getByRole('tooltip')).getByText('3/3')).toBeInTheDocument();
    expect(within(screen.getByRole('tooltip')).getByTestId('auth-image').getAttribute('src')).toContain('seq-3');
  });

  test('carrusel sin lista completa muestra solo la primera imagen, sin puntos ni contador n/total', () => {
    const post = makeCarousel(null, 34);
    render(<MosaicPreviewHarness post={post} />);

    const tile = screen.getByTestId('mosaic-tile-34');
    stubRect(tile, 100, 0);
    fireEvent.pointerEnter(tile, { pointerType: 'mouse', clientX: 80 });

    const tooltip = screen.getByRole('tooltip');
    expect(tooltip.querySelectorAll('.sl-preview-dots i')).toHaveLength(0);
    expect(within(tooltip).queryByText(/^\d+\/\d+$/)).toBeNull();
    expect(within(tooltip).getByTestId('auth-image')).toBeInTheDocument();
  });

  test('el detalle de un carrusel pasa las imágenes con botones Anterior y Siguiente y muestra n/total', () => {
    const post = makeCarousel(3, 35);
    render(
      <PostDetailModal
        show
        onHide={vi.fn()}
        post={post}
        zones={{ primary: 'Asia/Kuala_Lumpur' }}
      />,
    );

    const dialog = screen.getByRole('dialog');
    const prevBtn = within(dialog).getByRole('button', { name: /Anterior/i });
    const nextBtn = within(dialog).getByRole('button', { name: /Siguiente/i });

    expect(within(dialog).getByText('1/3')).toBeInTheDocument();
    expect(prevBtn).toBeDisabled();
    expect(within(dialog).getAllByTestId('auth-image')[0].getAttribute('src')).toContain('c1');

    fireEvent.click(nextBtn);
    expect(within(dialog).getByText('2/3')).toBeInTheDocument();
    expect(prevBtn).not.toBeDisabled();
    expect(within(dialog).getAllByTestId('auth-image')[0].getAttribute('src')).toContain('c2');

    fireEvent.click(nextBtn);
    expect(within(dialog).getByText('3/3')).toBeInTheDocument();
    expect(nextBtn).toBeDisabled();
    expect(within(dialog).getAllByTestId('auth-image')[0].getAttribute('src')).toContain('c3');

    fireEvent.click(prevBtn);
    expect(within(dialog).getByText('2/3')).toBeInTheDocument();
  });
});
