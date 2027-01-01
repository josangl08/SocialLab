import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import PlannerPage from '../components/planner/PlannerPage';
import { useAuth } from '../context/AuthContext';
import type { Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

function monthIso(day: number, hourUtc = 10): string {
  const now = new Date();
  return new Date(Date.UTC(now.getFullYear(), now.getMonth(), day, hourUtc, 0, 0)).toISOString();
}

function makeSequencePost(
  id: number,
  status: Post['status'],
  opts: {
    day?: number;
    topic?: string;
    frameStates?: Array<'pending' | 'publishing' | 'published' | 'sent'>;
  } = {},
): Post {
  const day = opts.day ?? 15;
  const states = opts.frameStates ?? ['pending', 'pending', 'pending', 'pending'];
  const iso = monthIso(day, 10);
  return {
    id,
    user_id: 'u1',
    instagram_account_id: 12,
    content: `Secuencia ${id}: primera pantalla`,
    media_url: `https://cdn.example.test/seq-${id}-1.jpg`,
    post_type: 'STORIES',
    content_format: 'story',
    status,
    scheduled_at: status === 'scheduled' || status === 'failed' ? iso : null,
    publication_date: status === 'sequence_done' || status === 'published' ? iso : null,
    created_at: monthIso(1, 8),
    is_ai_generated: false,
    content_structure: {
      topic: opts.topic ?? `Tema secuencia ${id}`,
      delivery: 'instagram',
      frames: [1, 2, 3, 4].map(idx => ({
        index: idx,
        role: idx === 1 ? 'hook' : idx === 4 ? 'cta' : 'body',
        text: `Texto pantalla ${idx} de secuencia ${id}`,
        sticker: 'none',
        media_type: 'image',
        rendered_url: `https://cdn.example.test/seq-${id}-${idx}.jpg`,
        state: states[idx - 1],
      })),
    },
  } as unknown as Post;
}

function jsonRes(data: unknown, status = 200) {
  return Promise.resolve({
    ok: status < 400,
    status,
    json: () => Promise.resolve(data),
    text: () => Promise.resolve(JSON.stringify(data)),
  });
}

function renderPlannerPage() {
  return render(
    <MemoryRouter initialEntries={['/planner']}>
      <Routes>
        <Route path="/planner" element={<PlannerPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('Detalle de secuencias desde PlannerPage (25.1: C2, W1, S3)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    vi.mocked(useAuth).mockReturnValue({
      token: 'mock-token',
      syncCompleted: 0,
    } as ReturnType<typeof useAuth>);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  test('C2: desde Calendario, «Abrir en Stories» y «Ver en Stories» cierran el detalle y activan la pestaña Stories', async () => {
    const seqScheduled = makeSequencePost(501, 'scheduled', { day: 10 });
    const seqDone = makeSequencePost(502, 'sequence_done', {
      day: 12,
      frameStates: ['published', 'published', 'published', 'published'],
    });
    const posts = [seqScheduled, seqDone];

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/instagram/accounts')) {
        return jsonRes([{ id: 12, username: 'casa.kuching', primary_timezone: 'Asia/Kuala_Lumpur' }]);
      }
      if (url.includes('/api/posts/501')) return jsonRes(seqScheduled);
      if (url.includes('/api/posts/502')) return jsonRes(seqDone);
      if (url.includes('/api/posts')) return jsonRes(posts);
      if (url.includes('/api/stories')) return jsonRes({ active: [], sequences: [seqScheduled], week: [] });
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      if (url.includes('/api/agent/proposals')) return jsonRes([]);
      if (url.includes('/api/agent/logs/latest')) return jsonRes(null);
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderPlannerPage();

    // 1) Secuencia programada en Calendario -> «Abrir en Stories»
    const tileScheduled = await screen.findByTestId('mosaic-tile-501');
    fireEvent.click(tileScheduled);

    const dialog1 = await screen.findByRole('dialog');
    fireEvent.click(within(dialog1).getByRole('button', { name: 'Abrir en Stories' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: 'Stories' })).toHaveAttribute('aria-selected', 'true');

    // Volver a Calendario y abrir secuencia publicada -> «Ver en Stories»
    fireEvent.click(screen.getByRole('tab', { name: 'Calendario' }));
    const tileDone = await screen.findByTestId('mosaic-tile-502');
    fireEvent.click(tileDone);

    const dialog2 = await screen.findByRole('dialog');
    fireEvent.click(within(dialog2).getByRole('button', { name: 'Ver en Stories' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: 'Stories' })).toHaveAttribute('aria-selected', 'true');
  });

  test('C2: desde Piezas, «Abrir en Stories» y «Ver en Stories» cierran el detalle y activan la pestaña Stories', async () => {
    const seqDraft = makeSequencePost(503, 'draft', { day: 14 });
    const seqDone = makeSequencePost(504, 'sequence_done', {
      day: 16,
      frameStates: ['published', 'published', 'published', 'published'],
    });
    const posts = [seqDraft, seqDone];

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/instagram/accounts')) {
        return jsonRes([{ id: 12, username: 'casa.kuching', primary_timezone: 'Asia/Kuala_Lumpur' }]);
      }
      if (url.includes('/api/posts/503')) return jsonRes(seqDraft);
      if (url.includes('/api/posts/504')) return jsonRes(seqDone);
      if (url.includes('/api/posts')) return jsonRes(posts);
      if (url.includes('/api/stories')) return jsonRes({ active: [], sequences: [seqDraft], week: [] });
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      if (url.includes('/api/agent/proposals')) return jsonRes([]);
      if (url.includes('/api/agent/logs/latest')) return jsonRes(null);
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderPlannerPage();

    // Ir a Piezas
    const piezasTab = await screen.findByRole('tab', { name: 'Piezas' });
    fireEvent.click(piezasTab);

    // 1) Secuencia en borrador -> «Abrir en Stories»
    const draftCard = await screen.findByText(/Secuencia 503: primera pantalla/i);
    fireEvent.click(draftCard);

    const dialog1 = await screen.findByRole('dialog');
    fireEvent.click(within(dialog1).getByRole('button', { name: 'Abrir en Stories' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: 'Stories' })).toHaveAttribute('aria-selected', 'true');

    // 2) Volver a Piezas y abrir secuencia publicada -> «Ver en Stories»
    fireEvent.click(screen.getByRole('tab', { name: 'Piezas' }));
    const doneCard = await screen.findByText(/Secuencia 504: primera pantalla/i);
    fireEvent.click(doneCard);

    const dialog2 = await screen.findByRole('dialog');
    fireEvent.click(within(dialog2).getByRole('button', { name: 'Ver en Stories' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: 'Stories' })).toHaveAttribute('aria-selected', 'true');
  });

  test('W1: «Pasar a borrador» en una secuencia programada llama a DELETE /api/stories/{id}/schedule, nunca a PUT /api/posts/{id}, y conserva fotos y textos', async () => {
    let currentSeq = makeSequencePost(601, 'scheduled', { day: 15 });
    const calls: Array<{ method: string; url: string }> = [];

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      const method = (init?.method ?? 'GET').toUpperCase();
      calls.push({ method, url });

      if (url.includes('/instagram/accounts')) {
        return jsonRes([{ id: 12, username: 'casa.kuching', primary_timezone: 'Asia/Kuala_Lumpur' }]);
      }
      if (url.includes('/api/stories/601/schedule') && method === 'DELETE') {
        currentSeq = {
          ...currentSeq,
          status: 'draft',
          scheduled_at: null,
        };
        return jsonRes(currentSeq);
      }
      if (url.includes('/api/posts/601') && method === 'PUT') {
        return jsonRes({ detail: 'Esta secuencia solo se edita desde Stories.', code: 'STORY_SEQUENCE' }, 409);
      }
      if (url.includes('/api/posts/601') && method === 'GET') {
        return jsonRes(currentSeq);
      }
      if (url.includes('/api/posts') && method === 'GET') {
        return jsonRes([currentSeq]);
      }
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [currentSeq], week: [] });
      }
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      if (url.includes('/api/agent/proposals')) return jsonRes([]);
      if (url.includes('/api/agent/logs/latest')) return jsonRes(null);
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderPlannerPage();

    const tile = await screen.findByTestId('mosaic-tile-601');
    fireEvent.click(tile);

    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Pasar a borrador' }));

    await waitFor(() => {
      expect(calls.some(c => c.method === 'DELETE' && c.url.includes('/api/stories/601/schedule'))).toBe(true);
    });

    // Nunca debe tocar PUT /api/posts/601
    expect(calls.some(c => c.method === 'PUT' && c.url.includes('/api/posts/601'))).toBe(false);

    // La secuencia vuelve a borrador conservando sus 4 fotos y textos
    expect(currentSeq.status).toBe('draft');
    const frames = (currentSeq.content_structure as { frames: Array<{ text: string; rendered_url: string }> }).frames;
    expect(frames).toHaveLength(4);
    expect(frames.every(f => Boolean(f.rendered_url) && Boolean(f.text))).toBe(true);
  });

  test('W1: si DELETE /api/stories/{id}/schedule falla, muestra un mensaje de error en español y nunca llama a PUT /api/posts/{id}', async () => {
    const seq = makeSequencePost(602, 'scheduled', { day: 15 });
    const calls: Array<{ method: string; url: string }> = [];

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      const method = (init?.method ?? 'GET').toUpperCase();
      calls.push({ method, url });

      if (url.includes('/instagram/accounts')) {
        return jsonRes([{ id: 12, username: 'casa.kuching', primary_timezone: 'Asia/Kuala_Lumpur' }]);
      }
      if (url.includes('/api/stories/602/schedule') && method === 'DELETE') {
        return jsonRes(
          { detail: 'La secuencia se está publicando ahora mismo.', code: 'PUBLISH_IN_PROGRESS' },
          409,
        );
      }
      if (url.includes('/api/posts/602') && method === 'GET') return jsonRes(seq);
      if (url.includes('/api/posts') && method === 'GET') return jsonRes([seq]);
      if (url.includes('/api/stories')) return jsonRes({ active: [], sequences: [seq], week: [] });
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      if (url.includes('/api/agent/proposals')) return jsonRes([]);
      if (url.includes('/api/agent/logs/latest')) return jsonRes(null);
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderPlannerPage();

    const tile = await screen.findByTestId('mosaic-tile-602');
    fireEvent.click(tile);

    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Pasar a borrador' }));

    await waitFor(() => {
      expect(calls.some(c => c.method === 'DELETE' && c.url.includes('/api/stories/602/schedule'))).toBe(true);
    });
    expect(calls.some(c => c.method === 'PUT' && c.url.includes('/api/posts/602'))).toBe(false);

    // Mensaje de error en español visible dentro del detalle
    await waitFor(() => {
      const alert = within(dialog).getByRole('alert');
      expect(alert.textContent).toMatch(/publicando|no se pudo|no se ha podido|error/i);
    });
  });

  test('S3: secuencia fallida con 2 de 4 pantallas publicadas marca esas dos como publicadas y solo las otras dos como «Sin publicar»', async () => {
    const partialSeq = makeSequencePost(701, 'failed', {
      day: 15,
      frameStates: ['published', 'published', 'pending', 'pending'],
    });

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/instagram/accounts')) {
        return jsonRes([{ id: 12, username: 'casa.kuching', primary_timezone: 'Asia/Kuala_Lumpur' }]);
      }
      if (url.includes('/api/posts/701')) {
        return jsonRes({
          ...partialSeq,
          sequence_metrics: [null, null, null, null],
        });
      }
      if (url.includes('/api/posts')) return jsonRes([partialSeq]);
      if (url.includes('/api/stories')) return jsonRes({ active: [], sequences: [partialSeq], week: [] });
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      if (url.includes('/api/agent/proposals')) return jsonRes([]);
      if (url.includes('/api/agent/logs/latest')) return jsonRes(null);
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderPlannerPage();

    const tile = await screen.findByTestId('mosaic-tile-701');
    fireEvent.click(tile);

    const dialog = await screen.findByRole('dialog');
    const items = await within(dialog).findAllByRole('listitem');
    expect(items).toHaveLength(4);

    // Pantallas 1 y 2 salieron → marcadas como publicadas, nunca «Sin publicar»
    expect(items[0]).toHaveTextContent(/Publicada/i);
    expect(items[0]).not.toHaveTextContent(/Sin publicar/i);
    expect(items[1]).toHaveTextContent(/Publicada/i);
    expect(items[1]).not.toHaveTextContent(/Sin publicar/i);

    // Pantallas 3 y 4 no salieron → «Sin publicar»
    expect(items[2]).toHaveTextContent(/Sin publicar/i);
    expect(items[3]).toHaveTextContent(/Sin publicar/i);
  });
});
