import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import PostPreview from '../components/calendar/PostPreview';
import { postGalleryImages } from '../components/calendar/dayMosaicHelpers';
import StoriesView from '../components/planner/StoriesView';
import PostDetailModal from '../components/posts/PostDetailModal';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount, Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const ACCOUNT: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  telegram_chat_id: '987654',
  drive_folder_id: 'drv-kuching',
} as InstagramAccount;

const VIDEO_EXT_RE = /\.(mp4|mov|webm|ogg)(\?.*)?$/i;

function makeRect(): DOMRect {
  return {
    x: 100,
    y: 100,
    width: 120,
    height: 150,
    top: 100,
    left: 100,
    right: 220,
    bottom: 250,
    toJSON: () => ({}),
  } as DOMRect;
}

function makeSequence(frames: NonNullable<Post['content_structure']>['frames']): Post {
  return {
    id: 400,
    user_id: 'u1',
    instagram_account_id: 12,
    content: 'Secuencia con vídeo',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'draft',
    media_url: frames?.[0]?.rendered_url ?? null,
    scheduled_at: '2026-12-20T12:00:00+08:00',
    publication_date: null,
    created_at: '2026-12-15T08:00:00+08:00',
    is_ai_generated: true,
    content_structure: { topic: 'Mercado', frames },
  } as Post;
}

function jsonRes(data: unknown, status = 200) {
  return Promise.resolve({
    ok: status < 400,
    status,
    json: () => Promise.resolve(data),
  });
}

describe('Vídeo sin portada en secuencias y Stories activas (bloque 22.2a, S1)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    vi.mocked(useAuth).mockReturnValue({
      token: 'mock-token',
      syncCompleted: 0,
    } as ReturnType<typeof useAuth>);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-15T10:00:00+08:00'));
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  test('postGalleryImages nunca devuelve una URL de vídeo y desactiva el pase si falta portada', () => {
    const seqWithVideoNoCover = makeSequence([
      {
        index: 1,
        role: 'hook',
        text: 'Foto inicial',
        sticker: 'none',
        media_type: 'image',
        rendered_url: 'https://storage.local/stories/400/1.jpg',
        state: 'pending',
      },
      {
        index: 2,
        role: 'body',
        text: 'Vídeo sin portada',
        sticker: 'none',
        media_type: 'video',
        rendered_url: 'https://storage.local/stories/400/2.mp4?v=1',
        cover_url: null,
        state: 'pending',
      },
    ]);
    expect(postGalleryImages(seqWithVideoNoCover)).toEqual([]);

    const seqWithMovNoType = makeSequence([
      {
        index: 1,
        role: 'hook',
        text: 'Vídeo mov',
        sticker: 'none',
        rendered_url: 'https://storage.local/stories/400/1.mov?v=2',
        cover_url: null,
        state: 'pending',
      },
      {
        index: 2,
        role: 'cta',
        text: 'Foto final',
        sticker: 'none',
        media_type: 'image',
        rendered_url: 'https://storage.local/stories/400/2.jpg',
        state: 'pending',
      },
    ]);
    expect(postGalleryImages(seqWithMovNoType)).toEqual([]);

    const seqWithCover = makeSequence([
      {
        index: 1,
        role: 'hook',
        text: 'Vídeo con portada',
        sticker: 'none',
        media_type: 'video',
        rendered_url: 'https://storage.local/stories/400/1.mp4',
        cover_url: 'https://storage.local/stories/400/1_cover.jpg',
        state: 'pending',
      },
      {
        index: 2,
        role: 'cta',
        text: 'Foto final',
        sticker: 'none',
        media_type: 'image',
        rendered_url: 'https://storage.local/stories/400/2.jpg',
        state: 'pending',
      },
    ]);
    const gallery = postGalleryImages(seqWithCover);
    expect(gallery).toEqual([
      'https://storage.local/stories/400/1_cover.jpg',
      'https://storage.local/stories/400/2.jpg',
    ]);
    expect(gallery.some(u => VIDEO_EXT_RE.test(u))).toBe(false);
  });

  test('postGalleryImages no devuelve un hijo de carrusel cuya miniatura sea un vídeo', () => {
    const carousel = {
      id: 401,
      content: 'Carrusel',
      post_type: 'CAROUSEL_ALBUM',
      content_format: 'carousel',
      status: 'published',
      created_at: '2026-12-15T08:00:00+08:00',
      carousel_children: [
        { thumbnail_base: 'https://storage.local/c1.jpg', media_type: 'IMAGE' },
        { thumbnail_base: 'https://storage.local/c2.mp4', media_type: 'VIDEO' },
      ],
    } as Post;

    expect(postGalleryImages(carousel)).toEqual([]);
  });

  test('PostPreview en secuencia cuya primera pantalla es un vídeo sin portada no usa vídeo como <img> ni muestra pase', () => {
    const seq = makeSequence([
      {
        index: 1,
        role: 'hook',
        text: 'Vídeo sin portada',
        sticker: 'none',
        media_type: 'video',
        rendered_url: 'https://storage.local/stories/400/1.mp4',
        cover_url: null,
        state: 'pending',
      },
      {
        index: 2,
        role: 'cta',
        text: 'Foto',
        sticker: 'none',
        media_type: 'image',
        rendered_url: 'https://storage.local/stories/400/2.jpg',
        state: 'pending',
      },
    ]);

    const { container } = render(
      <PostPreview
        post={seq}
        rect={makeRect()}
        zones={{ primary: 'Asia/Kuala_Lumpur' }}
      />,
    );

    const imgs = Array.from(container.querySelectorAll('img'));
    for (const img of imgs) {
      expect(img.getAttribute('src') ?? '').not.toMatch(VIDEO_EXT_RE);
    }
    expect(container.querySelector('.sl-preview-dots')).toBeNull();
    expect(container.querySelector('.sl-preview-count')).toBeNull();
  });

  test('PostPreview desactiva el pase cuando la segunda pantalla es un vídeo sin portada', () => {
    const seq = makeSequence([
      {
        index: 1,
        role: 'hook',
        text: 'Foto inicial',
        sticker: 'none',
        media_type: 'image',
        rendered_url: 'https://storage.local/stories/400/1.jpg',
        state: 'pending',
      },
      {
        index: 2,
        role: 'cta',
        text: 'Vídeo sin portada',
        sticker: 'none',
        media_type: 'video',
        rendered_url: 'https://storage.local/stories/400/2.mp4',
        cover_url: null,
        state: 'pending',
      },
    ]);

    const { container } = render(
      <PostPreview
        post={seq}
        rect={makeRect()}
        zones={{ primary: 'Asia/Kuala_Lumpur' }}
        index={1}
      />,
    );

    const imgs = Array.from(container.querySelectorAll('img'));
    for (const img of imgs) {
      expect(img.getAttribute('src') ?? '').not.toMatch(VIDEO_EXT_RE);
    }
    expect(container.querySelector('.sl-preview-dots')).toBeNull();
    expect(container.querySelector('.sl-preview-count')).toBeNull();
  });

  test('StoriesView muestra el icono de formato y ninguna imagen rota en una Story activa en vídeo sin portada', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/api/stories')) {
          return jsonRes({
            active: [
              {
                id: 501,
                text: 'Story vídeo sin portada',
                media_url: null,
                published_at: '2026-12-15T06:00:00+08:00',
                expires_at: '2026-12-16T06:00:00+08:00',
                views: 42,
              },
              {
                id: 502,
                text: 'Story con mp4 crudo',
                media_url: 'https://storage.local/stories/502.mp4',
                published_at: '2026-12-15T07:00:00+08:00',
                expires_at: '2026-12-16T07:00:00+08:00',
                views: 18,
              },
            ],
            sequences: [],
            week: [
              { date: '2026-12-14', label: 'lun 14', published: 0, scheduled: 0, missing: 0 },
              { date: '2026-12-15', label: 'mar 15', published: 2, scheduled: 0, missing: 0, is_today: true },
              { date: '2026-12-16', label: 'mié 16', published: 0, scheduled: 0, missing: 0 },
              { date: '2026-12-17', label: 'jue 17', published: 0, scheduled: 0, missing: 0 },
              { date: '2026-12-18', label: 'vie 18', published: 0, scheduled: 0, missing: 0 },
              { date: '2026-12-19', label: 'sáb 19', published: 0, scheduled: 0, missing: 0 },
              { date: '2026-12-20', label: 'dom 20', published: 0, scheduled: 0, missing: 0 },
            ],
          });
        }
        return jsonRes({});
      }),
    );

    render(
      <MemoryRouter>
        <StoriesView accountId={ACCOUNT.id} accounts={[ACCOUNT]} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );

    const nullStoryBtn = await screen.findByRole('button', { name: /Story vídeo sin portada/i });
    const mp4StoryBtn = await screen.findByRole('button', { name: /Story con mp4 crudo/i });

    for (const btn of [nullStoryBtn, mp4StoryBtn]) {
      const ring = btn.querySelector('.sv-ring');
      expect(ring).not.toBeNull();
      const imgs = Array.from(ring?.querySelectorAll('img') ?? []);
      for (const img of imgs) {
        expect(img.getAttribute('src') ?? '').not.toMatch(VIDEO_EXT_RE);
      }
      expect(ring?.querySelector('.sl-format-ico')).not.toBeNull();
    }
  });

  test('la tira del detalle de una secuencia muestra el icono y no usa vídeo como <img> cuando falta portada', async () => {
    const seq = makeSequence([
      {
        index: 1,
        role: 'hook',
        text: 'Clip sin portada',
        sticker: 'none',
        media_type: 'video',
        rendered_url: 'https://storage.local/stories/400/1.mp4',
        cover_url: null,
        state: 'pending',
      },
      {
        index: 2,
        role: 'cta',
        text: 'Foto con imagen',
        sticker: 'none',
        media_type: 'image',
        rendered_url: 'https://storage.local/stories/400/2.jpg',
        state: 'pending',
      },
    ]);

    vi.stubGlobal('fetch', vi.fn(() => jsonRes(seq)));

    render(
      <MemoryRouter>
        <PostDetailModal
          show
          onHide={vi.fn()}
          post={seq}
          zones={{ primary: 'Asia/Kuala_Lumpur' }}
        />
      </MemoryRouter>,
    );

    const items = await screen.findAllByRole('listitem');
    const videoItem = items.find(li => /Clip sin portada/i.test(li.textContent ?? ''));
    expect(videoItem).toBeDefined();

    const imgs = Array.from(videoItem?.querySelectorAll('img') ?? []);
    for (const img of imgs) {
      expect(img.getAttribute('src') ?? '').not.toMatch(VIDEO_EXT_RE);
    }
    expect(videoItem?.querySelector('.sl-format-ico')).not.toBeNull();

    // Control: en la foto normal no desaparece el texto
    expect(within(items[1]).getByText(/Foto con imagen/i)).toBeVisible();
  });
});
