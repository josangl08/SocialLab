import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import PlannerPage from '../components/planner/PlannerPage';
import StorySequenceEditor from '../components/planner/StorySequenceEditor';
import PostDetailModal from '../components/posts/PostDetailModal';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount, Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

const ACCOUNT: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  account_name: 'Casa Kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  is_active: true,
};

function monthIso(day: number, hourUtc = 10): string {
  const now = new Date();
  return new Date(Date.UTC(now.getFullYear(), now.getMonth(), day, hourUtc, 0, 0)).toISOString();
}

function makeSequencePost(
  id: number,
  status: Post['status'],
  opts: {
    day?: number;
    createdDay?: number;
    topic?: string;
    framePrefix?: string;
    withMedia?: boolean;
    frameStates?: Array<'pending' | 'publishing' | 'published' | 'sent'>;
  } = {},
): Post {
  const day = opts.day ?? 15;
  const createdDay = opts.createdDay ?? 1;
  const withMedia = opts.withMedia ?? true;
  const states = opts.frameStates ?? ['pending', 'pending'];
  const prefix = opts.framePrefix ?? `Secuencia ${id}`;
  const iso = monthIso(day, 10);
  return {
    id,
    user_id: 'u1',
    instagram_account_id: ACCOUNT.id,
    content: `${prefix}: pantalla 1`,
    media_url: withMedia ? `https://cdn.example.test/seq-${id}-1.jpg` : null,
    post_type: 'STORIES',
    content_format: 'story',
    status,
    scheduled_at: status === 'scheduled' || status === 'failed' ? iso : null,
    publication_date: status === 'sequence_done' || status === 'published' ? iso : null,
    created_at: monthIso(createdDay, 8),
    is_ai_generated: false,
    content_structure: {
      topic: opts.topic ?? `Tema ${id}`,
      delivery: 'instagram',
      frames: states.map((state, i) => ({
        index: i + 1,
        role: i === 0 ? 'hook' : 'cta',
        text: `${prefix} pantalla ${i + 1}`,
        sticker: 'none',
        media_type: withMedia ? 'image' : undefined,
        rendered_url: withMedia ? `https://cdn.example.test/seq-${id}-${i + 1}.jpg` : null,
        state,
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
    blob: () => Promise.resolve(new Blob([JSON.stringify(data)], { type: 'application/json' })),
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

describe('Bloque 28.2 — Hallazgos de /opsx-verify (cuarta pasada)', () => {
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

  test('28.2(a): «Abrir en Stories» abre la secuencia del detalle, no la más reciente, y «Ver en Stories» en una terminada lleva a Stories sin romperse', async () => {
    const seqRecent = makeSequencePost(901, 'draft', {
      day: 16,
      createdDay: 14,
      topic: 'Tema más reciente',
      framePrefix: 'Reciente',
    });
    const seqTarget = makeSequencePost(902, 'scheduled', {
      day: 12,
      createdDay: 10,
      topic: 'Tema objetivo elegido',
      framePrefix: 'Objetivo',
    });
    const seqDone = makeSequencePost(903, 'sequence_done', {
      day: 8,
      createdDay: 6,
      topic: 'Tema ya terminado',
      framePrefix: 'Terminada',
      frameStates: ['published', 'published'],
    });
    const posts = [seqRecent, seqTarget, seqDone];
    // GET /api/stories devuelve las pendientes ordenadas de más reciente a más antigua
    const pendingSequences = [seqRecent, seqTarget];

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/instagram/accounts')) return jsonRes([ACCOUNT]);
      if (url.includes('/api/posts/901')) return jsonRes(seqRecent);
      if (url.includes('/api/posts/902')) return jsonRes(seqTarget);
      if (url.includes('/api/posts/903')) return jsonRes({ ...seqDone, sequence_metrics: [null, null] });
      if (url.includes('/api/posts')) return jsonRes(posts);
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: pendingSequences, week: [] });
      }
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      if (url.includes('/api/agent/proposals')) return jsonRes([]);
      if (url.includes('/api/agent/logs/latest')) return jsonRes(null);
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderPlannerPage();

    // 1) Abrir desde Calendario la secuencia más antigua (902) y pulsar «Abrir en Stories»
    const targetTile = await screen.findByTestId('mosaic-tile-902');
    fireEvent.click(targetTile);

    const dialog1 = await screen.findByRole('dialog');
    fireEvent.click(within(dialog1).getByRole('button', { name: 'Abrir en Stories' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: 'Stories' })).toHaveAttribute('aria-selected', 'true');

    // El editor debe mostrar la secuencia del detalle (902), NO la más reciente (901)
    const editButtons = await screen.findAllByRole('button', { name: 'Cambiar texto' });
    fireEvent.click(editButtons[0]);
    expect(await screen.findByDisplayValue('Objetivo pantalla 1')).toBeInTheDocument();
    expect(screen.queryByDisplayValue('Reciente pantalla 1')).not.toBeInTheDocument();

    // 2) Volver a Calendario, abrir la secuencia ya terminada (903) y pulsar «Ver en Stories»
    fireEvent.click(screen.getByRole('tab', { name: 'Calendario' }));
    const doneTile = await screen.findByTestId('mosaic-tile-903');
    fireEvent.click(doneTile);

    const dialog2 = await screen.findByRole('dialog');
    fireEvent.click(within(dialog2).getByRole('button', { name: 'Ver en Stories' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: 'Stories' })).toHaveAttribute('aria-selected', 'true');
    // Lleva a Stories limpia (sin alertas de error y con contenido visible de Stories)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(await screen.findByRole('region', { name: /Stories de la semana/i })).toBeInTheDocument();
  });

  test('28.2(b): una miniatura de Drive que falla en StorySequenceEditor muestra una alternativa, no una imagen rota', async () => {
    const seq = makeSequencePost(910, 'draft', { withMedia: false, frameStates: ['pending', 'pending'] });

    const originalCreateObjectURL = URL.createObjectURL;
    const originalRevokeObjectURL = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn(() => 'blob:mock-ok-thumb');
    URL.revokeObjectURL = vi.fn();

    try {
      globalThis.fetch = vi.fn().mockImplementation((url: string) => {
        if (url.includes('/api/drive/images')) {
          return jsonRes([
            { id: 'drv-bad', name: 'foto-rota.jpg', mime_type: 'image/jpeg' },
            { id: 'drv-ok', name: 'foto-buena.jpg', mime_type: 'image/jpeg' },
          ]);
        }
        if (url.includes('/api/drive/files/drv-bad/image')) {
          return Promise.resolve({
            ok: false,
            status: 404,
            json: () => Promise.resolve({ detail: 'Not found' }),
            text: () => Promise.resolve('Not found'),
          });
        }
        if (url.includes('/api/drive/files/drv-ok/image')) {
          return Promise.resolve({
            ok: true,
            status: 200,
            blob: () => Promise.resolve(new Blob(['img'], { type: 'image/jpeg' })),
          });
        }
        return jsonRes({});
      }) as unknown as typeof fetch;

      render(
        <MemoryRouter>
          <StorySequenceEditor
            sequence={seq}
            account={ACCOUNT}
            timezone="Asia/Kuala_Lumpur"
            onUpdated={vi.fn()}
          />
        </MemoryRouter>,
      );

      const driveButtons = screen.getAllByRole('button', { name: 'Elegir de Drive' });
      fireEvent.click(driveButtons[0]);

      const picker = await screen.findByRole('dialog');
      const badBtn = await within(picker).findByRole('button', { name: 'Foto 1' });
      const okBtn = await within(picker).findByRole('button', { name: 'Foto 2' });

      // La miniatura buena carga su imagen
      await waitFor(() => {
        const okImg = okBtn.querySelector('img');
        expect(okImg).not.toBeNull();
        expect(okImg).toHaveAttribute('src', 'blob:mock-ok-thumb');
      });

      // La miniatura que falla NO deja un <img> roto sin src: muestra una alternativa visual
      await waitFor(() => {
        const badImg = badBtn.querySelector('img');
        const hasBrokenImg = badImg !== null && !badImg.getAttribute('src');
        expect(hasBrokenImg).toBe(false);
        // Debe mostrar alguna alternativa (icono SVG, texto o elemento sustituto) dentro del botón
        const hasFallback =
          badBtn.querySelector('svg') !== null ||
          (badBtn.textContent ?? '').trim().length > 0 ||
          badBtn.querySelector('[aria-hidden="true"]') !== null;
        expect(hasFallback).toBe(true);
      });
    } finally {
      URL.createObjectURL = originalCreateObjectURL;
      URL.revokeObjectURL = originalRevokeObjectURL;
    }
  });

  test('28.2(c): si falla el borrado de una secuencia con un error distinto de 409, se avisa al usuario y la secuencia sigue en la lista', async () => {
    const seqMain = makeSequencePost(921, 'draft', {
      day: 16,
      createdDay: 14,
      topic: 'Secuencia principal',
      framePrefix: 'Principal',
    });
    const seqOther = makeSequencePost(922, 'draft', {
      day: 15,
      createdDay: 12,
      topic: 'Secuencia que falla al borrar',
      framePrefix: 'Secundaria',
    });

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.includes('/instagram/accounts')) return jsonRes([ACCOUNT]);
      if (url.includes('/api/posts/922') && method === 'DELETE') {
        return jsonRes({ detail: 'No se pudo borrar en el servidor.' }, 500);
      }
      if (url.includes('/api/posts') && method === 'GET') return jsonRes([seqMain, seqOther]);
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [seqMain, seqOther], week: [] });
      }
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      if (url.includes('/api/agent/proposals')) return jsonRes([]);
      if (url.includes('/api/agent/logs/latest')) return jsonRes(null);
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderPlannerPage();

    const storiesTab = await screen.findByRole('tab', { name: 'Stories' });
    fireEvent.click(storiesTab);

    // Abrir «Otras secuencias (1)» y confirmar borrado de seqOther
    const othersSummary = await screen.findByText(/Otras secuencias \(1\)/i);
    fireEvent.click(othersSummary);

    const othersSection = othersSummary.closest('details');
    expect(othersSection).not.toBeNull();
    fireEvent.click(within(othersSection as HTMLElement).getByRole('button', { name: 'Eliminar' }));
    fireEvent.click(
      within(othersSection as HTMLElement).getByRole('button', { name: 'Eliminar secuencia' }),
    );

    // Debe mostrarse un aviso de error al usuario
    const alert = await screen.findByRole('alert');
    expect(alert.textContent?.trim().length).toBeGreaterThan(0);

    // Y la secuencia sigue en la lista de «Otras secuencias»
    expect(screen.getByText('Secuencia que falla al borrar')).toBeInTheDocument();
  });

  test('28.2(d): en una Story publicada, una métrica que no ha llegado (null) no se muestra como 0 y un 0 real sí', async () => {
    const story: Post = {
      id: 931,
      user_id: 'u1',
      instagram_account_id: ACCOUNT.id,
      content: 'Story suelta publicada',
      media_url: 'https://cdn.example.test/story-931.jpg',
      post_type: 'STORIES',
      content_format: 'story',
      status: 'published',
      scheduled_at: null,
      publication_date: '2026-12-10T09:00:00Z',
      created_at: '2026-12-10T08:00:00Z',
      is_ai_generated: false,
    } as Post;

    const partialStoryMetrics = {
      views: 250,
      reach: 180,
      likes: 0,
      replies: null,
      link_clicks: null,
      story_navigation: {
        tap_forward: 40,
        tap_back: 0,
        tap_exit: null,
        swipe_forward: null,
      },
    };

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/posts/931')) {
        return jsonRes({ ...story, story_metrics: partialStoryMetrics });
      }
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      if (url.includes('/content/comments/931/triage')) return jsonRes({ source: 'api', comments: [] });
      return jsonRes({});
    }) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <PostDetailModal show onHide={vi.fn()} post={story} />
      </MemoryRouter>,
    );

    const block = await screen.findByTestId('story-performance');
    expect(within(block).getByText('250')).toBeInTheDocument();
    expect(within(block).getByText('180')).toBeInTheDocument();
    expect(within(block).getByText('40')).toBeInTheDocument();

    // Solo dos ceros reales (Me gusta = 0 y Retrocesos = 0), nunca para las 4 métricas null
    expect(within(block).getAllByText(/^0$/)).toHaveLength(2);
    for (const labelRe of [/respuestas/i, /clics en enlace/i, /salidas/i, /siguiente historia/i]) {
      const labelEl = within(block).queryByText(labelRe);
      if (labelEl) {
        expect(labelEl.parentElement).not.toHaveTextContent(/\b0\b/);
      }
    }
  });

  test('28.2(d): en una secuencia publicada, una métrica de pantalla que no ha llegado (null) no se muestra como 0 y un 0 real sí', async () => {
    const seqDone = makeSequencePost(932, 'sequence_done', {
      day: 10,
      topic: 'Secuencia con métricas parciales',
      framePrefix: 'Métrica',
      frameStates: ['published', 'published'],
    });

    const partialSeqMetrics = [
      { views: 310, reach: 0, replies: null },
      { views: null, reach: 95, replies: 4 },
    ];

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/posts/932')) {
        return jsonRes({ ...seqDone, sequence_metrics: partialSeqMetrics });
      }
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      if (url.includes('/content/comments/932/triage')) return jsonRes({ source: 'api', comments: [] });
      return jsonRes({});
    }) as unknown as typeof fetch;

    render(
      <MemoryRouter>
        <PostDetailModal show onHide={vi.fn()} post={seqDone} />
      </MemoryRouter>,
    );

    const dialog = await screen.findByRole('dialog');

    // Esperar a que lleguen las métricas de ambas pantallas
    await waitFor(() => {
      expect(within(dialog).getByText(/310 vistas/i)).toBeInTheDocument();
      expect(within(dialog).getByText(/95 cuentas alcanzadas/i)).toBeInTheDocument();
    });

    const frame1Item = within(dialog).getByText(/Métrica pantalla 1/i).closest('li') as HTMLElement;
    const frame2Item = within(dialog).getByText(/Métrica pantalla 2/i).closest('li') as HTMLElement;

    // Pantalla 1: 310 vistas y 0 real en alcance sí salen; replies (null) NO sale como "0 respuestas"
    expect(frame1Item).toHaveTextContent(/310 vistas/i);
    expect(frame1Item).toHaveTextContent(/0 cuentas alcanzadas/i);
    expect(frame1Item).not.toHaveTextContent(/0 respuestas/i);

    // Pantalla 2: 95 alcance y 4 respuestas sí salen; views (null) NO sale como "0 vistas"
    expect(frame2Item).toHaveTextContent(/95 cuentas alcanzadas/i);
    expect(frame2Item).toHaveTextContent(/4 respuestas/i);
    expect(frame2Item).not.toHaveTextContent(/0 vistas/i);
  });
});
