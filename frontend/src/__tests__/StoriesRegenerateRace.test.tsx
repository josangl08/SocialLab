/**
 * Tests adversariales para W4 («Programar mientras se regenera», bloque 26.2a).
 *
 * Spec (`story-sequences` → «Cambiar el tema o regenerar» → «Programar mientras se regenera»):
 *   WHEN el usuario programa la secuencia mientras Billy genera la nueva
 *   THEN la secuencia programada se conserva y no se borra.
 */

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import StoriesView from '../components/planner/StoriesView';
import { AuthProvider } from '../context/AuthContext';
import type { InstagramAccount } from '../types';

const ACCOUNT: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  telegram_chat_id: '987654',
  drive_folder_id: 'drv-kuching',
} as InstagramAccount;

function makeSequence(
  id: number,
  status: string,
  opts: { topic?: string; scheduledAt?: string | null } = {},
) {
  return {
    id,
    user_id: 'u1',
    instagram_account_id: ACCOUNT.id,
    content: `Secuencia ${id}`,
    media_url: `https://cdn.example.test/${id}-1.jpg`,
    post_type: 'STORIES',
    content_format: 'story',
    status,
    scheduled_at: opts.scheduledAt ?? (status === 'scheduled' ? '2026-12-20T10:00:00Z' : null),
    created_at: '2026-12-15T00:00:00Z',
    content_structure: {
      topic: opts.topic ?? `Tema ${id}`,
      delivery: 'instagram',
      frames: [1, 2, 3, 4].map(idx => ({
        index: idx,
        role: idx === 1 ? 'hook' : idx === 4 ? 'cta' : 'body',
        text: `Pantalla ${idx} de ${id}`,
        sticker: 'none',
        media_type: 'image',
        rendered_url: `https://cdn.example.test/${id}-${idx}.jpg`,
        state: 'pending',
      })),
    },
  };
}

function jsonRes(data: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: () => Promise.resolve(data),
    text: () => Promise.resolve(JSON.stringify(data)),
  } as Response;
}

describe('StoriesView — W4: programar mientras se regenera (26.2a)', () => {
  const originalFetch = window.fetch;

  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'valid-session-token');
  });

  afterEach(() => {
    window.fetch = originalFetch;
    localStorage.clear();
    vi.restoreAllMocks();
  });

  test('si la secuencia anterior pasa a scheduled mientras Billy genera la nueva, NO se borra', async () => {
    const seqOldDraft = makeSequence(701, 'draft', { topic: 'Secuencia anterior' });
    const seqOldScheduled = makeSequence(701, 'scheduled', { topic: 'Secuencia anterior' });
    const seqNew = makeSequence(702, 'draft', { topic: 'Secuencia nueva' });

    let resolveStart!: (res: Response) => void;
    const startPromise = new Promise<Response>(r => {
      resolveStart = r;
    });
    let oldScheduledDuringRegen = false;
    let dispatched = false;
    const deleteCalls: string[] = [];

    window.fetch = vi.fn().mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.includes('/api/posts/701') && method === 'DELETE') {
        deleteCalls.push(url);
        return Promise.resolve(jsonRes({}, 204));
      }
      if (url.includes('/api/posts/701') && method === 'GET') {
        return Promise.resolve(jsonRes(oldScheduledDuringRegen ? seqOldScheduled : seqOldDraft));
      }
      if (url.includes('/api/stories') && method === 'GET') {
        const oldCurrent = oldScheduledDuringRegen ? seqOldScheduled : seqOldDraft;
        const sequences = dispatched ? [seqNew, oldCurrent] : [oldCurrent];
        return Promise.resolve(jsonRes({ active: [], sequences, week: [] }));
      }
      if (url.includes('/api/workshops/start') && method === 'POST') {
        return startPromise;
      }
      if (url.includes('/api/workshops/sess-w4/dispatch') && method === 'POST') {
        dispatched = true;
        return Promise.resolve(jsonRes({ status: 'dispatched', post_id: 702 }));
      }
      if (url.includes('/api/workshops/sess-w4') && method === 'GET') {
        return Promise.resolve(jsonRes({ id: 'sess-w4', status: 'ready' }));
      }
      return Promise.resolve(jsonRes({}));
    }) as typeof fetch;

    render(
      <MemoryRouter initialEntries={['/planner']}>
        <AuthProvider>
          <StoriesView accountId={ACCOUNT.id} accounts={[ACCOUNT]} timezone="Asia/Kuala_Lumpur" />
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/Secuencia anterior/i)).toBeInTheDocument();

    // Iniciar regeneración y confirmar (la secuencia tiene fotos elegidas)
    fireEvent.click(screen.getByRole('button', { name: 'Regenerar secuencia' }));
    const confirmBtn = await screen.findByRole('button', { name: /Regenerar|Confirmar/i });
    fireEvent.click(confirmBtn);

    // Mientras Billy genera la nueva secuencia, la anterior se programa
    oldScheduledDuringRegen = true;

    // Billy termina la generación y guarda la nueva secuencia
    await act(async () => {
      resolveStart(jsonRes({ id: 'sess-w4', status: 'ready' }));
      await new Promise(r => setTimeout(r, 80));
    });

    await waitFor(() => {
      expect(dispatched).toBe(true);
    });

    // La secuencia programada (701) nunca debe haberse borrado
    expect(deleteCalls).toEqual([]);
  });

  test('control: si la secuencia anterior sigue en draft al terminar la nueva, sí se borra', async () => {
    const seqOldDraft = makeSequence(711, 'draft', { topic: 'Secuencia borrador' });
    const seqNew = makeSequence(712, 'draft', { topic: 'Secuencia nueva' });

    let dispatched = false;
    const deleteCalls: string[] = [];

    window.fetch = vi.fn().mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.includes('/api/posts/711') && method === 'DELETE') {
        deleteCalls.push(url);
        return Promise.resolve(jsonRes({}, 204));
      }
      if (url.includes('/api/posts/711') && method === 'GET') {
        return Promise.resolve(jsonRes(seqOldDraft));
      }
      if (url.includes('/api/stories') && method === 'GET') {
        const sequences = dispatched
          ? deleteCalls.length > 0
            ? [seqNew]
            : [seqNew, seqOldDraft]
          : [seqOldDraft];
        return Promise.resolve(jsonRes({ active: [], sequences, week: [] }));
      }
      if (url.includes('/api/workshops/start') && method === 'POST') {
        return Promise.resolve(jsonRes({ id: 'sess-w4-ctrl', status: 'ready' }));
      }
      if (url.includes('/api/workshops/sess-w4-ctrl/dispatch') && method === 'POST') {
        dispatched = true;
        return Promise.resolve(jsonRes({ status: 'dispatched', post_id: 712 }));
      }
      if (url.includes('/api/workshops/sess-w4-ctrl') && method === 'GET') {
        return Promise.resolve(jsonRes({ id: 'sess-w4-ctrl', status: 'ready' }));
      }
      return Promise.resolve(jsonRes({}));
    }) as typeof fetch;

    render(
      <MemoryRouter initialEntries={['/planner']}>
        <AuthProvider>
          <StoriesView accountId={ACCOUNT.id} accounts={[ACCOUNT]} timezone="Asia/Kuala_Lumpur" />
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/Secuencia borrador/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Regenerar secuencia' }));
    const confirmBtn = await screen.findByRole('button', { name: /Regenerar|Confirmar/i });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(deleteCalls).toHaveLength(1);
    });
  });

  test('si la secuencia anterior pasa a sent_to_telegram mientras se regenera, tampoco se borra', async () => {
    const seqOldDraft = makeSequence(721, 'draft', { topic: 'Secuencia enviada' });
    const seqOldSent = makeSequence(721, 'sent_to_telegram', { topic: 'Secuencia enviada' });
    const seqNew = makeSequence(722, 'draft', { topic: 'Secuencia nueva' });

    let resolveStart!: (res: Response) => void;
    const startPromise = new Promise<Response>(r => {
      resolveStart = r;
    });
    let transitioned = false;
    let dispatched = false;
    const deleteCalls: string[] = [];

    window.fetch = vi.fn().mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.includes('/api/posts/721') && method === 'DELETE') {
        deleteCalls.push(url);
        return Promise.resolve(jsonRes({}, 204));
      }
      if (url.includes('/api/posts/721') && method === 'GET') {
        return Promise.resolve(jsonRes(transitioned ? seqOldSent : seqOldDraft));
      }
      if (url.includes('/api/stories') && method === 'GET') {
        const oldCurrent = transitioned ? seqOldSent : seqOldDraft;
        const sequences = dispatched ? [seqNew, oldCurrent] : [oldCurrent];
        return Promise.resolve(jsonRes({ active: [], sequences, week: [] }));
      }
      if (url.includes('/api/workshops/start') && method === 'POST') {
        return startPromise;
      }
      if (url.includes('/api/workshops/sess-w4-tg/dispatch') && method === 'POST') {
        dispatched = true;
        return Promise.resolve(jsonRes({ status: 'dispatched', post_id: 722 }));
      }
      if (url.includes('/api/workshops/sess-w4-tg') && method === 'GET') {
        return Promise.resolve(jsonRes({ id: 'sess-w4-tg', status: 'ready' }));
      }
      return Promise.resolve(jsonRes({}));
    }) as typeof fetch;

    render(
      <MemoryRouter initialEntries={['/planner']}>
        <AuthProvider>
          <StoriesView accountId={ACCOUNT.id} accounts={[ACCOUNT]} timezone="Asia/Kuala_Lumpur" />
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/Secuencia enviada/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Regenerar secuencia' }));
    const confirmBtn = await screen.findByRole('button', { name: /Regenerar|Confirmar/i });
    fireEvent.click(confirmBtn);

    transitioned = true;

    await act(async () => {
      resolveStart(jsonRes({ id: 'sess-w4-tg', status: 'ready' }));
      await new Promise(r => setTimeout(r, 80));
    });

    await waitFor(() => {
      expect(dispatched).toBe(true);
    });

    expect(deleteCalls).toEqual([]);
  });
});
