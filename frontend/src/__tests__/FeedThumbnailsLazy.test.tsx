import { render, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import FeedView from '../components/planner/FeedView';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount, Post } from '../types';

vi.mock('../context/AuthContext', () => ({ useAuth: vi.fn() }));

const ACCOUNTS = [{ id: 12, username: 'casa.kuching', primary_timezone: 'Asia/Kuala_Lumpur' } as InstagramAccount];
const VISIBLE = 6;

const posts: Post[] = Array.from({ length: 60 }, (_, i) => ({
  id: i + 1,
  user_id: 'u1',
  instagram_account_id: 12,
  content: `Pieza ${i + 1}`,
  media_url: `https://cdn.example.test/p-${i + 1}.jpg`,
  post_type: 'IMAGE',
  content_format: 'post',
  status: 'published',
  scheduled_at: null,
  publication_date: '2026-12-05T10:00:00Z',
  created_at: '2026-12-01T10:00:00Z',
  is_ai_generated: false,
}) as Post);

let thumbnailSignals: AbortSignal[] = [];

beforeEach(() => {
  thumbnailSignals = [];
  vi.mocked(useAuth).mockReturnValue({ token: 'tok', user: { id: 'u1' } } as unknown as ReturnType<typeof useAuth>);
  // Solo las primeras fichas están en pantalla
  class FakeObserver {
    private cb: (entries: Array<{ isIntersecting: boolean }>) => void;
    constructor(cb: (entries: Array<{ isIntersecting: boolean }>) => void) {
      this.cb = cb;
    }
    observe(el: Element) {
      const idx = Array.from(document.querySelectorAll('.fv-cell img')).indexOf(el as HTMLImageElement);
      if (idx >= 0 && idx < VISIBLE) this.cb([{ isIntersecting: true }]);
    }
    disconnect() {}
    unobserve() {}
  }
  vi.stubGlobal('IntersectionObserver', FakeObserver);
  globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
    if (url.includes('/thumbnail')) {
      if (init?.signal) thumbnailSignals.push(init.signal);
      return Promise.resolve({ ok: true, status: 200, blob: () => Promise.resolve(new Blob(['x'])) });
    }
    if (url.includes('/api/posts')) {
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(posts) });
    }
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(null) });
  }) as unknown as typeof fetch;
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
});

afterEach(() => vi.unstubAllGlobals());

const renderFeed = () =>
  render(
    <MemoryRouter>
      <FeedView accountId={12} accounts={ACCOUNTS} timezone="Asia/Kuala_Lumpur" />
    </MemoryRouter>,
  );

describe('Feed: miniaturas (interfaz-planner 17.5)', () => {
  test('no pide de golpe las miniaturas de todas las piezas, solo las visibles', async () => {
    const { container } = renderFeed();
    await waitFor(() => expect(container.querySelectorAll('.fv-cell').length).toBe(60));
    await waitFor(() => expect(thumbnailSignals.length).toBeGreaterThan(0));
    expect(thumbnailSignals.length).toBeLessThanOrEqual(VISIBLE);
  });

  test('al desmontar Feed se cancelan las peticiones de miniaturas en curso', async () => {
    const { container, unmount } = renderFeed();
    await waitFor(() => expect(container.querySelectorAll('.fv-cell').length).toBe(60));
    await waitFor(() => expect(thumbnailSignals.length).toBeGreaterThan(0));
    unmount();
    expect(thumbnailSignals.every(s => s.aborted)).toBe(true);
  });
});
