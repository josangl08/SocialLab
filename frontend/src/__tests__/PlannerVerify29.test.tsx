/**
 * Tests adversariales del bloque 29.1 (hallazgos de /opsx-verify, quinta pasada).
 *
 * - (a) W1: si el borrado de una secuencia falla y se reintenta con éxito, el aviso desaparece.
 * - (b) W1: un 500 muestra «No se ha eliminado la secuencia. Vuelve a intentarlo.», sin el
 *       `detail` del servidor; un 409 muestra su motivo.
 * - (c) W1: un borrado que falla mientras Billy genera o pide revisión no quita ese estado ni
 *       el enlace al Studio.
 * - (d) «Ver en Stories» en una secuencia terminada muestra esa secuencia, solo para consultar
 *       (sin cambiar, programar ni regenerar), con un titular que diga que ya salió; nunca otra
 *       pendiente.
 * - (e) desde el detalle abierto dentro de Stories, «Abrir en Stories» / «Ver en Stories»
 *       muestra la secuencia de ese detalle.
 * - (f) con dos cuentas, abrir desde Calendario o Piezas una secuencia de la segunda lleva a
 *       Stories de su cuenta; al volver a entrar por la pestaña se ve la cuenta principal.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import PlannerPage from '../components/planner/PlannerPage';
import StoriesView from '../components/planner/StoriesView';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount, Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

const ACCOUNT_A: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  account_name: 'Casa Kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  is_active: true,
};

const ACCOUNT_B: InstagramAccount = {
  id: 24,
  username: 'cafe.borneo',
  account_name: 'Café Borneo',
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
    accountId?: number;
    day?: number;
    createdDay?: number;
    topic?: string;
    framePrefix?: string;
    withMedia?: boolean;
    frameStates?: Array<'pending' | 'publishing' | 'published' | 'sent'>;
  } = {},
): Post {
  const accountId = opts.accountId ?? ACCOUNT_A.id;
  const day = opts.day ?? 15;
  const createdDay = opts.createdDay ?? 1;
  const withMedia = opts.withMedia ?? true;
  const states = opts.frameStates ?? ['pending', 'pending'];
  const prefix = opts.framePrefix ?? `Secuencia ${id}`;
  const iso = monthIso(day, 10);
  return {
    id,
    user_id: 'u1',
    instagram_account_id: accountId,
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

function renderStoriesView(
  account: InstagramAccount = ACCOUNT_A,
  accounts: InstagramAccount[] = [account],
) {
  return render(
    <MemoryRouter initialEntries={['/planner']}>
      <StoriesView
        accountId={account.id}
        accounts={accounts}
        timezone={account.primary_timezone ?? 'Asia/Kuala_Lumpur'}
      />
    </MemoryRouter>,
  );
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

async function openOthersAndConfirmDelete(countLabel: RegExp) {
  const othersSummary = await screen.findByText(countLabel);
  const othersSection = othersSummary.closest('details') as HTMLElement;
  expect(othersSection).not.toBeNull();
  if (!othersSection.hasAttribute('open')) {
    fireEvent.click(othersSummary);
  }
  fireEvent.click(within(othersSection).getByRole('button', { name: 'Eliminar' }));
  fireEvent.click(within(othersSection).getByRole('button', { name: 'Eliminar secuencia' }));
  return othersSection;
}

describe('Bloque 29.1 — Hallazgos de /opsx-verify (quinta pasada)', () => {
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

  test('29.1(a): si el borrado de una secuencia falla y se reintenta con éxito, el aviso desaparece', async () => {
    const seqMain = makeSequencePost(941, 'draft', {
      day: 16,
      createdDay: 14,
      topic: 'Secuencia principal',
      framePrefix: 'Principal',
    });
    const seqOther = makeSequencePost(942, 'draft', {
      day: 15,
      createdDay: 12,
      topic: 'Secuencia reintentable',
      framePrefix: 'Reintentable',
    });

    let deleteAttempts = 0;
    let deleted = false;

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.includes('/api/posts/942') && method === 'DELETE') {
        deleteAttempts += 1;
        if (deleteAttempts === 1) {
          return jsonRes({ detail: 'Storage timeout' }, 500);
        }
        deleted = true;
        return jsonRes({}, 204);
      }
      if (url.includes('/api/stories')) {
        return jsonRes({
          active: [],
          sequences: deleted ? [seqMain] : [seqMain, seqOther],
          week: [],
        });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStoriesView();

    // Primer intento: falla
    await openOthersAndConfirmDelete(/Otras secuencias \(1\)/i);

    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.getByText('Secuencia reintentable')).toBeInTheDocument();

    // Segundo intento: tiene éxito → la secuencia desaparece y el aviso también
    await openOthersAndConfirmDelete(/Otras secuencias \(1\)/i);

    await waitFor(() => {
      expect(screen.queryByText('Secuencia reintentable')).not.toBeInTheDocument();
    });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  test('29.1(b): un 500 muestra el mensaje genérico sin el detail del servidor; un 409 muestra su motivo', async () => {
    const seqMain = makeSequencePost(943, 'draft', {
      day: 16,
      createdDay: 14,
      topic: 'Secuencia principal',
      framePrefix: 'Principal',
    });
    const seqOther = makeSequencePost(944, 'draft', {
      day: 15,
      createdDay: 12,
      topic: 'Secuencia protegida',
      framePrefix: 'Protegida',
    });

    let nextStatus = 500;
    let nextBody: Record<string, string> = {
      detail: 'psycopg2.OperationalError: connection refused at 10.0.0.5',
    };

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.includes('/api/posts/944') && method === 'DELETE') {
        return jsonRes(nextBody, nextStatus);
      }
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [seqMain, seqOther], week: [] });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStoriesView();

    // Caso 500: mensaje genérico en español, nunca el detail técnico del servidor
    await openOthersAndConfirmDelete(/Otras secuencias \(1\)/i);

    const alert500 = await screen.findByRole('alert');
    expect(alert500).toHaveTextContent('No se ha eliminado la secuencia. Vuelve a intentarlo.');
    expect(alert500.textContent).not.toMatch(/psycopg2|connection refused|10\.0\.0\.5/i);
    expect(screen.getByText('Secuencia protegida')).toBeInTheDocument();

    // Caso 409: muestra el motivo devuelto por el servidor
    nextStatus = 409;
    nextBody = {
      code: 'PUBLISH_IN_PROGRESS',
      detail: 'La secuencia se está publicando ahora mismo.',
    };

    await openOthersAndConfirmDelete(/Otras secuencias \(1\)/i);

    await waitFor(() => {
      const alert409 = screen.getByRole('alert');
      expect(alert409).toHaveTextContent('La secuencia se está publicando ahora mismo.');
      expect(alert409.textContent).not.toContain('No se ha eliminado la secuencia. Vuelve a intentarlo.');
    });
    expect(screen.getByText('Secuencia protegida')).toBeInTheDocument();
  });

  test('29.1(c): un borrado que falla mientras Billy genera no quita el estado de generación', async () => {
    const seqMain = makeSequencePost(945, 'draft', {
      day: 16,
      createdDay: 14,
      topic: 'Secuencia en curso',
      framePrefix: 'EnCurso',
    });
    const seqOther = makeSequencePost(946, 'draft', {
      day: 15,
      createdDay: 12,
      topic: 'Otra secuencia borrable',
      framePrefix: 'Otra',
    });

    // La generación queda pendiente indefinidamente mientras se prueba el borrado
    const pendingStart = new Promise<Response>(() => {});

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.includes('/api/workshops/start') && method === 'POST') {
        return pendingStart;
      }
      if (url.includes('/api/posts/946') && method === 'DELETE') {
        return jsonRes({ detail: 'Internal error' }, 500);
      }
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [seqMain, seqOther], week: [] });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStoriesView();

    // Iniciar regeneración (con fotos elegidas pide confirmación)
    fireEvent.click(await screen.findByRole('button', { name: 'Regenerar secuencia' }));
    const confirmBtn = await screen.findByRole('button', { name: /Regenerar|Confirmar/i });
    fireEvent.click(confirmBtn);

    expect(await screen.findByText('Estoy preparando la nueva secuencia')).toBeInTheDocument();

    // Mientras Billy genera, falla el borrado de la otra secuencia
    await openOthersAndConfirmDelete(/Otras secuencias \(1\)/i);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'No se ha eliminado la secuencia. Vuelve a intentarlo.',
    );
    // El estado de generación sigue visible y no ha sido pisado por el error de borrado
    expect(screen.getByText('Estoy preparando la nueva secuencia')).toBeInTheDocument();
  });

  test('29.1(c): un borrado que falla mientras Billy pide revisión no quita el estado ni el enlace al Studio', async () => {
    const seqMain = makeSequencePost(947, 'draft', {
      day: 16,
      createdDay: 14,
      topic: 'Secuencia con revisión',
      framePrefix: 'ConRev',
    });
    const seqOther = makeSequencePost(948, 'draft', {
      day: 15,
      createdDay: 12,
      topic: 'Otra secuencia en revisión',
      framePrefix: 'OtraRev',
    });

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.includes('/api/workshops/start') && method === 'POST') {
        return jsonRes({ id: 'sess-review-29', status: 'review' });
      }
      if (url.includes('/api/workshops/sess-review-29')) {
        return jsonRes({ id: 'sess-review-29', status: 'review' });
      }
      if (url.includes('/api/posts/948') && method === 'DELETE') {
        return jsonRes({ detail: 'Internal error' }, 500);
      }
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [seqMain, seqOther], week: [] });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStoriesView();

    fireEvent.click(await screen.findByRole('button', { name: 'Regenerar secuencia' }));
    const confirmBtn = await screen.findByRole('button', { name: /Regenerar|Confirmar/i });
    fireEvent.click(confirmBtn);

    const studioLinkBefore = await screen.findByRole('link', { name: /Studio/i });
    expect(studioLinkBefore).toHaveAttribute('href', expect.stringContaining('/studio?session=sess-review-29'));

    // Falla el borrado de la otra secuencia
    await openOthersAndConfirmDelete(/Otras secuencias \(1\)/i);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'No se ha eliminado la secuencia. Vuelve a intentarlo.',
    );
    // El enlace al Studio sigue presente y apuntando a la misma sesión
    const studioLinkAfter = screen.getByRole('link', { name: /Studio/i });
    expect(studioLinkAfter).toHaveAttribute('href', expect.stringContaining('/studio?session=sess-review-29'));
  });

  test('29.1(d): «Ver en Stories» en una secuencia terminada la muestra solo para consultar, con titular de ya publicada y nunca otra pendiente', async () => {
    const seqPending = makeSequencePost(951, 'draft', {
      day: 16,
      createdDay: 14,
      topic: 'Secuencia pendiente que no debe salir',
      framePrefix: 'Pendiente',
    });
    const seqDone = makeSequencePost(953, 'sequence_done', {
      day: 8,
      createdDay: 6,
      topic: 'Secuencia ya publicada en Satok',
      framePrefix: 'Terminada',
      frameStates: ['published', 'published'],
    });

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/instagram/accounts')) return jsonRes([ACCOUNT_A]);
      if (url.includes('/api/posts/953')) {
        return jsonRes({
          ...seqDone,
          sequence_metrics: [
            { views: 210, reach: 160, replies: 3 },
            { views: 180, reach: 140, replies: 1 },
          ],
        });
      }
      if (url.includes('/api/posts/951')) return jsonRes(seqPending);
      if (url.includes('/api/posts')) return jsonRes([seqPending, seqDone]);
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [seqPending], week: [] });
      }
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      if (url.includes('/api/agent/proposals')) return jsonRes([]);
      if (url.includes('/api/agent/logs/latest')) return jsonRes(null);
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderPlannerPage();

    const doneTile = await screen.findByTestId('mosaic-tile-953');
    fireEvent.click(doneTile);

    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Ver en Stories' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: 'Stories' })).toHaveAttribute('aria-selected', 'true');

    // Muestra la secuencia terminada (953), NUNCA la pendiente (951)
    await waitFor(() => {
      expect(document.querySelector('img[src*="seq-953-1.jpg"]')).not.toBeNull();
      expect(document.querySelector('img[src*="seq-953-2.jpg"]')).not.toBeNull();
    });
    expect(document.querySelector('img[src*="seq-951-1.jpg"]')).toBeNull();

    // Titular indicando que la secuencia ya salió / se publicó
    const headings = screen.getAllByRole('heading');
    const publishedHeading = headings.find(h => /ya salió|publicada|salió/i.test(h.textContent ?? ''));
    expect(publishedHeading).toBeDefined();

    // Solo consulta: sin botones para cambiar, programar ni regenerar
    expect(screen.queryByRole('button', { name: 'Cambiar' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Cambiar texto' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Elegir de Drive' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Subir del dispositivo' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Estilo' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Programar secuencia/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Regenerar secuencia/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Cambiar tema/i })).not.toBeInTheDocument();
  });

  test('29.1(e): desde el detalle abierto dentro de Stories, «Abrir en Stories» muestra la secuencia de ese detalle', async () => {
    const seqRecent = makeSequencePost(961, 'draft', {
      day: 16,
      createdDay: 14,
      topic: 'Secuencia borrador más reciente',
      framePrefix: 'Reciente',
    });
    const seqPartial = makeSequencePost(962, 'failed', {
      day: 15,
      createdDay: 10,
      topic: 'Secuencia a medias desde activa',
      framePrefix: 'ActivaParcial',
      frameStates: ['published', 'pending'],
    });
    const now = Date.now();
    const activeFromPartial = {
      id: 962,
      text: 'ActivaParcial pantalla 1',
      media_url: 'https://cdn.example.test/seq-962-1.jpg',
      published_at: new Date(now - 2 * 3_600_000).toISOString(),
      expires_at: new Date(now + 22 * 3_600_000).toISOString(),
      views: 85,
    };

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/posts/962')) return jsonRes(seqPartial);
      if (url.includes('/api/stories')) {
        return jsonRes({
          active: [activeFromPartial],
          sequences: [seqRecent, seqPartial],
          week: [],
        });
      }
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStoriesView();

    // Inicialmente se ve la más reciente (961)
    await waitFor(() => {
      expect(document.querySelector('img[src*="seq-961-1.jpg"]')).not.toBeNull();
    });

    // Abrir el detalle de la Story activa (962) dentro de Stories
    const activeBtn = await screen.findByRole('button', { name: /ActivaParcial pantalla 1/i });
    fireEvent.click(activeBtn);

    const dialog = await screen.findByRole('dialog');
    const openBtn = await within(dialog).findByRole('button', { name: 'Abrir en Stories' });
    fireEvent.click(openBtn);

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    // Ahora Stories muestra la secuencia del detalle (962), no la más reciente (961)
    await waitFor(() => {
      expect(document.querySelector('img[src*="seq-962-2.jpg"]')).not.toBeNull();
    });
    expect(document.querySelector('img[src*="seq-961-1.jpg"]')).toBeNull();
  });

  test('29.1(e): desde el detalle abierto dentro de Stories, «Ver en Stories» en una secuencia terminada muestra esa secuencia', async () => {
    const seqRecent = makeSequencePost(963, 'draft', {
      day: 16,
      createdDay: 14,
      topic: 'Secuencia borrador actual',
      framePrefix: 'Actual',
    });
    const seqDone = makeSequencePost(964, 'sequence_done', {
      day: 15,
      createdDay: 10,
      topic: 'Secuencia terminada activa',
      framePrefix: 'ActivaTerminada',
      frameStates: ['published', 'published'],
    });
    const now = Date.now();
    const activeFromDone = {
      id: 964,
      text: 'ActivaTerminada pantalla 1',
      media_url: 'https://cdn.example.test/seq-964-1.jpg',
      published_at: new Date(now - 3 * 3_600_000).toISOString(),
      expires_at: new Date(now + 21 * 3_600_000).toISOString(),
      views: 190,
    };

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/posts/964')) {
        return jsonRes({ ...seqDone, sequence_metrics: [null, null] });
      }
      if (url.includes('/api/stories')) {
        return jsonRes({
          active: [activeFromDone],
          sequences: [seqRecent],
          week: [],
        });
      }
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStoriesView();

    await waitFor(() => {
      expect(document.querySelector('img[src*="seq-963-1.jpg"]')).not.toBeNull();
    });

    const activeBtn = await screen.findByRole('button', { name: /ActivaTerminada pantalla 1/i });
    fireEvent.click(activeBtn);

    const dialog = await screen.findByRole('dialog');
    const viewBtn = await within(dialog).findByRole('button', { name: 'Ver en Stories' });
    fireEvent.click(viewBtn);

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(document.querySelector('img[src*="seq-964-2.jpg"]')).not.toBeNull();
    });
    expect(document.querySelector('img[src*="seq-963-1.jpg"]')).toBeNull();
  });

  test('29.1(f): con dos cuentas, abrir desde Calendario o Piezas una secuencia de la segunda lleva a Stories de su cuenta; al volver por la pestaña se ve la principal', async () => {
    const seqAccountA = makeSequencePost(971, 'draft', {
      accountId: ACCOUNT_A.id,
      day: 14,
      createdDay: 12,
      topic: 'Secuencia cuenta principal',
      framePrefix: 'CuentaUno',
    });
    const seqAccountB = makeSequencePost(972, 'scheduled', {
      accountId: ACCOUNT_B.id,
      day: 16,
      createdDay: 13,
      topic: 'Secuencia cuenta segunda',
      framePrefix: 'CuentaDos',
    });

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/instagram/accounts')) return jsonRes([ACCOUNT_A, ACCOUNT_B]);
      if (url.includes('/api/posts/971')) return jsonRes(seqAccountA);
      if (url.includes('/api/posts/972')) return jsonRes(seqAccountB);
      if (url.includes('/api/posts')) return jsonRes([seqAccountA, seqAccountB]);
      if (url.includes('/api/stories')) {
        if (url.includes(`account_id=${ACCOUNT_B.id}`)) {
          return jsonRes({ active: [], sequences: [seqAccountB], week: [] });
        }
        return jsonRes({ active: [], sequences: [seqAccountA], week: [] });
      }
      if (url.includes('/api/agent/campaign')) return jsonRes(null);
      if (url.includes('/api/agent/proposals')) return jsonRes([]);
      if (url.includes('/api/agent/logs/latest')) return jsonRes(null);
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderPlannerPage();

    // 1) Desde Calendario: abrir la secuencia de la segunda cuenta (972)
    const tileB = await screen.findByTestId('mosaic-tile-972');
    fireEvent.click(tileB);
    const dialogCal = await screen.findByRole('dialog');
    fireEvent.click(within(dialogCal).getByRole('button', { name: 'Abrir en Stories' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: 'Stories' })).toHaveAttribute('aria-selected', 'true');
    await waitFor(() => {
      expect(document.querySelector('img[src*="seq-972-1.jpg"]')).not.toBeNull();
    });
    expect(document.querySelector('img[src*="seq-971-1.jpg"]')).toBeNull();

    // 2) Volver a entrar por la pestaña Stories → muestra la cuenta principal (ACCOUNT_A)
    fireEvent.click(screen.getByRole('tab', { name: 'Calendario' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Stories' }));

    await waitFor(() => {
      expect(document.querySelector('img[src*="seq-971-1.jpg"]')).not.toBeNull();
    });
    expect(document.querySelector('img[src*="seq-972-1.jpg"]')).toBeNull();

    // 3) Desde Piezas: abrir la secuencia de la segunda cuenta (972)
    fireEvent.click(screen.getByRole('tab', { name: 'Piezas' }));
    const cardB = await screen.findByRole('button', { name: /CuentaDos: pantalla 1/i });
    fireEvent.click(cardB);

    const dialogList = await screen.findByRole('dialog');
    fireEvent.click(within(dialogList).getByRole('button', { name: 'Abrir en Stories' }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: 'Stories' })).toHaveAttribute('aria-selected', 'true');
    await waitFor(() => {
      expect(document.querySelector('img[src*="seq-972-1.jpg"]')).not.toBeNull();
    });
    expect(document.querySelector('img[src*="seq-971-1.jpg"]')).toBeNull();

    // 4) Al volver a entrar por la pestaña Stories se ve de nuevo la cuenta principal
    fireEvent.click(screen.getByRole('tab', { name: 'Piezas' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Stories' }));

    await waitFor(() => {
      expect(document.querySelector('img[src*="seq-971-1.jpg"]')).not.toBeNull();
    });
    expect(document.querySelector('img[src*="seq-972-1.jpg"]')).toBeNull();
  });
});
