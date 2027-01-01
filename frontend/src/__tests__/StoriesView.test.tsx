import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import StoriesView from '../components/planner/StoriesView';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const ACCOUNT_12: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  telegram_chat_id: '987654',
  drive_folder_id: 'drv-kuching',
} as InstagramAccount;

const ACCOUNT_99: InstagramAccount = {
  id: 99,
  username: 'otra.cuenta',
  primary_timezone: 'Europe/Madrid',
  telegram_chat_id: '111222',
  drive_folder_id: 'drv-otra',
} as InstagramAccount;

function makeSequence(
  id: number,
  status: string,
  opts: {
    topic?: string | null;
    delivery?: 'instagram' | 'telegram';
    missingIdx?: number;
    frameStates?: string[];
  } = {},
) {
  const states = opts.frameStates ?? ['pending', 'pending', 'pending', 'pending'];
  return {
    id,
    user_id: 'u1',
    instagram_account_id: 12,
    content: 'Son las seis de la mañana y Satok ya está lleno.',
    media_url: 'https://cdn.example.test/1.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status,
    scheduled_at: status === 'scheduled' ? '2026-12-15T10:00:00Z' : null,
    created_at: '2026-12-15T00:00:00Z',
    content_structure: {
      topic: opts.topic === undefined ? 'el mercado de Satok un domingo' : opts.topic,
      delivery: opts.delivery ?? 'instagram',
      frames: [1, 2, 3, 4].map(idx => ({
        index: idx,
        role: idx === 1 ? 'hook' : idx === 4 ? 'cta' : 'body',
        text: idx === 1 ? 'Son las seis de la mañana y Satok ya está lleno.' : `Texto pantalla ${idx}`,
        sticker: idx === 2 ? 'poll' : idx === 4 ? 'question' : null,
        sticker_payload: idx === 2 ? { question: 'Laksa / Kolo mee' } : idx === 4 ? { prompt: 'Pregúntame' } : undefined,
        media_type: opts.missingIdx === idx ? null : 'image',
        rendered_url: opts.missingIdx === idx ? null : `https://cdn.example.test/${idx}.jpg`,
        state: states[idx - 1],
      })),
    },
  };
}

const WEEK = [
  { date: '2026-12-14', label: 'lun 14', published: 2, scheduled: 0, missing: 0 },
  { date: '2026-12-15', label: 'mar 15', published: 0, scheduled: 0, missing: 1, is_today: true },
  { date: '2026-12-16', label: 'mié 16', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-17', label: 'jue 17', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-18', label: 'vie 18', published: 0, scheduled: 2, missing: 0 },
  { date: '2026-12-19', label: 'sáb 19', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-20', label: 'dom 20', published: 0, scheduled: 0, missing: 0 },
];

const ACTIVE = [
  {
    id: 8,
    text: '¿Laksa o kolo mee?',
    media_url: 'https://cdn.example.test/active-8.jpg',
    published_at: '2026-12-14T14:00:00+08:00',
    expires_at: '2026-12-15T14:00:00+08:00',
    views: 212,
  },
];

function jsonRes(data: unknown, status = 200) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(data) });
}

const renderStories = (account: InstagramAccount = ACCOUNT_12, accounts: InstagramAccount[] = [ACCOUNT_12, ACCOUNT_99]) =>
  render(
    <MemoryRouter>
      <StoriesView accountId={account.id} accounts={accounts} timezone={account.primary_timezone ?? 'Asia/Kuala_Lumpur'} />
    </MemoryRouter>,
  );

describe('StoriesView (story-sequences)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    vi.mocked(useAuth).mockReturnValue({ token: 'mock-token', syncCompleted: 0 } as ReturnType<typeof useAuth>);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-15T10:00:00+08:00'));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test('muestra activas con tiempo restante y vistas, secuencia y resumen semanal; error de carga permite reintentar', async () => {
    let shouldFail = true;
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/stories')) {
        if (shouldFail) return jsonRes({ detail: 'error' }, 500);
        return jsonRes({ active: ACTIVE, sequences: [makeSequence(101, 'draft', { missingIdx: 3 })], week: WEEK });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStories();

    expect(await screen.findByText('No se han cargado tus Stories')).toBeInTheDocument();
    shouldFail = false;
    fireEvent.click(screen.getByRole('button', { name: /Volver a cargar/i }));

    expect(await screen.findByText('Ahora en tu perfil')).toBeInTheDocument();
    expect(screen.getByText(/¿Laksa o kolo mee\?/i)).toBeInTheDocument();
    expect(screen.getByText(/Quedan 4 h/i)).toBeInTheDocument();
    expect(screen.getByText(/212 vistas/i)).toBeInTheDocument();

    expect(screen.getByRole('region', { name: 'Stories de la semana' })).toBeInTheDocument();
    expect(screen.getByText(/2 publicadas/i)).toBeInTheDocument();
    expect(screen.getByText(/2 programadas/i)).toBeInTheDocument();
  });

  test.each([
    {
      name: 'preparando (falta 1 foto)',
      account: ACCOUNT_12,
      seq: makeSequence(101, 'draft', { missingIdx: 3 }),
      heading: /Me falta 1 foto para la secuencia de hoy/i,
      buttons: ['Cambiar tema', 'Regenerar secuencia', 'Programar secuencia'],
    },
    {
      name: 'sin Telegram',
      account: { ...ACCOUNT_12, telegram_chat_id: null } as InstagramAccount,
      seq: makeSequence(101, 'draft', { missingIdx: 3 }),
      heading: /Me falta 1 foto para la secuencia de hoy/i,
      buttons: ['Publicar desde SocialLab', 'Recibirlas en el móvil'],
    },
    {
      name: 'programada',
      account: ACCOUNT_12,
      seq: makeSequence(101, 'scheduled'),
      heading: /La secuencia sale hoy a las 18:00/i,
      buttons: ['Pasar a borrador'],
    },
    {
      name: 'salieron 2 de 4',
      account: ACCOUNT_12,
      seq: makeSequence(101, 'failed', { frameStates: ['published', 'published', 'pending', 'pending'] }),
      heading: /Han salido 2 de 4 Stories/i,
      buttons: ['Publicar las que faltan'],
    },
    {
      name: 'sin confirmar',
      account: ACCOUNT_12,
      seq: makeSequence(101, 'publish_uncertain', { frameStates: ['published', 'published', 'publishing', 'pending'] }),
      heading: /¿Ha salido la tercera Story\?/i,
      buttons: ['Se publicó', 'No se publicó'],
    },
    {
      name: 'enviada a Telegram',
      account: ACCOUNT_12,
      seq: makeSequence(101, 'sent_to_telegram', { delivery: 'telegram', frameStates: ['sent', 'sent', 'sent', 'sent'] }),
      heading: /Tienes 4 Stories en Telegram/i,
      buttons: ['Ya las he subido'],
    },
    {
      name: 'sin secuencias',
      account: ACCOUNT_12,
      seq: null,
      heading: /Todavía no hay ninguna secuencia/i,
      buttons: ['Preparar secuencia'],
    },
  ])('estado "$name" muestra su titular y botones exactos', async ({ account, seq, heading, buttons }) => {
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/stories')) {
        return jsonRes({ active: ACTIVE, sequences: seq ? [seq] : [], week: WEEK });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStories(account, [account]);

    expect(await screen.findByRole('heading', { level: 2, name: heading })).toBeInTheDocument();
    for (const label of buttons) {
      expect(screen.getByRole('button', { name: label === 'Se publicó' ? /^Se publicó$/i : new RegExp(label, 'i') })).toBeInTheDocument();
    }
  });

  test('«Otras secuencias»: se oculta si solo hay 1; con varias permite abrir, nombra sin tema por su primera pantalla y confirma antes de eliminar', async () => {
    const seq1 = makeSequence(101, 'draft', { topic: 'el mercado de Satok', missingIdx: 3 });
    const seq2 = {
      ...makeSequence(102, 'draft', { topic: null, missingIdx: 2 }),
      content_structure: {
        topic: null,
        frames: [
          { index: 1, text: 'Tres cosas que no sabías del laksa.', state: 'pending', rendered_url: null },
          { index: 2, text: 'Segunda', state: 'pending', rendered_url: null },
        ],
      },
    };

    // 1 sola secuencia → no aparece "Otras secuencias"
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [seq1], week: WEEK });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    const { rerender } = renderStories();
    await screen.findByRole('heading', { level: 2, name: /Me falta 1 foto/i });
    expect(screen.queryByText(/Otras secuencias/i)).not.toBeInTheDocument();

    // 2 secuencias → aparece "Otras secuencias (1)"
    const deletedIds: string[] = [];
    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [seq1, seq2], week: WEEK });
      }
      if (/\/api\/posts\/\d+$/.test(url) && init?.method === 'DELETE') {
        deletedIds.push(url.split('/').pop()!);
        return jsonRes({}, 204);
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    rerender(
      <MemoryRouter>
        <StoriesView accountId={99} accounts={[ACCOUNT_12, ACCOUNT_99]} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );
    rerender(
      <MemoryRouter>
        <StoriesView accountId={12} accounts={[ACCOUNT_12, ACCOUNT_99]} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );

    const summary = await screen.findByText('Otras secuencias (1)');
    fireEvent.click(summary);
    expect(screen.getByText('Tres cosas que no sabías del laksa.')).toBeInTheDocument();

    // Abrir la segunda secuencia
    fireEvent.click(screen.getByRole('button', { name: 'Abrir' }));
    expect(await screen.findByText('Tres cosas que no sabías del laksa.')).toBeInTheDocument();

    // Eliminar pide confirmación y "Conservar" no borra
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar' }));
    expect(screen.getByText('¿Eliminar esta secuencia?')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Conservar' }));
    expect(deletedIds).toEqual([]);

    fireEvent.click(screen.getByRole('button', { name: 'Eliminar' }));
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar secuencia' }));
    await waitFor(() => {
      expect(deletedIds.length).toBe(1);
    });
  });

  test('regenerar con fotos pide confirmación, evita doble clic y borra la anterior solo tras guardar la nueva', async () => {
    const seqWithPhotos = makeSequence(101, 'draft');
    const events: string[] = [];
    let sessionPolls = 0;

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [seqWithPhotos], week: WEEK });
      }
      if (url.includes('/api/workshops/start') && init?.method === 'POST') {
        events.push('start');
        return jsonRes({ id: 'sess-new', status: 'in_progress' });
      }
      if (url.includes('/api/workshops/sess-new/dispatch') && init?.method === 'POST') {
        events.push('dispatch');
        return jsonRes({ dispatched: true, posts_count: 1, status: 'completed' });
      }
      if (url.includes('/api/workshops/sess-new')) {
        sessionPolls += 1;
        return jsonRes({ id: 'sess-new', status: sessionPolls >= 1 ? 'completed' : 'in_progress' });
      }
      if (url.includes('/api/posts/101') && init?.method === 'DELETE') {
        events.push('delete-old');
        return jsonRes({}, 204);
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStories();
    await screen.findByRole('heading', { level: 2, name: /Tengo lista la secuencia/i });

    fireEvent.click(screen.getByRole('button', { name: 'Regenerar secuencia' }));
    const confirmBtn = await screen.findByRole('button', { name: /Regenerar|Confirmar/i });
    fireEvent.click(confirmBtn);
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(events).toContain('delete-old');
    });
    expect(events.filter(e => e === 'start')).toHaveLength(1);
    expect(events.indexOf('dispatch')).toBeLessThan(events.indexOf('delete-old'));
  });

  test('regenerar en revisión o fallida conserva la anterior y enlaza al Studio', async () => {
    const seqWithPhotos = makeSequence(101, 'draft', { missingIdx: 4 });
    let deletedOld = false;

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [seqWithPhotos], week: WEEK });
      }
      if (url.includes('/api/workshops/start')) {
        return jsonRes({ id: 'sess-rev', status: 'review' });
      }
      if (url.includes('/api/workshops/sess-rev')) {
        return jsonRes({ id: 'sess-rev', status: 'review' });
      }
      if (init?.method === 'DELETE') {
        deletedOld = true;
        return jsonRes({}, 204);
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStories();
    await screen.findByRole('button', { name: 'Regenerar secuencia' });
    fireEvent.click(screen.getByRole('button', { name: 'Regenerar secuencia' }));
    const confirmBtn = await screen.findByRole('button', { name: /Regenerar|Confirmar/i });
    fireEvent.click(confirmBtn);

    const studioLink = await screen.findByRole('link', { name: /Studio/i });
    expect(studioLink).toHaveAttribute('href', expect.stringContaining('/studio?session=sess-rev'));
    expect(deletedOld).toBe(false);
  });

  test('«Publicar las que faltan» y «Ya las he subido» llaman a sus endpoints', async () => {
    const calls: string[] = [];
    let currentSeq = makeSequence(101, 'failed', { frameStates: ['published', 'published', 'pending', 'pending'] });

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      calls.push(`${init?.method ?? 'GET'} ${url}`);
      if (url.includes('/api/stories') && !url.includes('confirm-manual') && !url.includes('schedule')) {
        return jsonRes({ active: [], sequences: [currentSeq], week: WEEK });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    const { rerender } = renderStories();
    const pubMissing = await screen.findByRole('button', { name: 'Publicar las que faltan' });
    fireEvent.click(pubMissing);
    await waitFor(() => {
      expect(calls.some(c => c.includes('PUT') && c.includes('/api/stories/101/schedule'))).toBe(true);
    });

    currentSeq = makeSequence(102, 'sent_to_telegram', { delivery: 'telegram', frameStates: ['sent', 'sent', 'sent', 'sent'] });
    rerender(
      <MemoryRouter>
        <StoriesView accountId={99} accounts={[ACCOUNT_12, ACCOUNT_99]} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );
    rerender(
      <MemoryRouter>
        <StoriesView accountId={12} accounts={[ACCOUNT_12, ACCOUNT_99]} timezone="Asia/Kuala_Lumpur" />
      </MemoryRouter>,
    );

    const doneBtn = await screen.findByRole('button', { name: 'Ya las he subido' });
    fireEvent.click(doneBtn);
    await waitFor(() => {
      expect(calls.some(c => c.includes('POST') && c.includes('/api/stories/102/confirm-manual'))).toBe(true);
    });
  });

  test('cambiar de cuenta durante una carga no mezcla secuencias', async () => {
    let resolveAcc12!: (res: unknown) => void;
    const acc12Promise = new Promise(r => { resolveAcc12 = r; });

    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('account_id=12')) return acc12Promise;
      if (url.includes('account_id=99')) {
        return jsonRes({
          active: [],
          sequences: [makeSequence(990, 'draft', { topic: 'Secuencia cuenta 99' })],
          week: WEEK,
        });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    const { rerender } = renderStories(ACCOUNT_12);
    rerender(
      <MemoryRouter>
        <StoriesView accountId={99} accounts={[ACCOUNT_12, ACCOUNT_99]} timezone="Europe/Madrid" />
      </MemoryRouter>,
    );

    expect(await screen.findByText(/Secuencia cuenta 99/i)).toBeInTheDocument();

    await act(async () => {
      resolveAcc12({
        ok: true,
        status: 200,
        json: () => Promise.resolve({
          active: [],
          sequences: [makeSequence(120, 'draft', { topic: 'Secuencia cuenta 12 tardía' })],
          week: WEEK,
        }),
      });
    });

    expect(screen.getByText(/Secuencia cuenta 99/i)).toBeInTheDocument();
    expect(screen.queryByText(/Secuencia cuenta 12 tardía/i)).not.toBeInTheDocument();
  });
});
