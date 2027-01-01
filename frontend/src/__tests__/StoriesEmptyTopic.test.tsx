import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import StoriesView from '../components/planner/StoriesView';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const ACCOUNT_7: InstagramAccount = {
  id: 7,
  username: 'jose.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  telegram_chat_id: '987654',
  drive_folder_id: 'drv-kuching',
} as InstagramAccount;

const ACCOUNT_12: InstagramAccount = {
  id: 12,
  username: 'otra.cuenta',
  primary_timezone: 'Europe/Madrid',
  telegram_chat_id: '111222',
  drive_folder_id: 'drv-otra',
} as InstagramAccount;

const WEEK = [
  { date: '2026-12-28', label: 'lun 28', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-29', label: 'mar 29', published: 0, scheduled: 0, missing: 0, is_today: true },
  { date: '2026-12-30', label: 'mié 30', published: 0, scheduled: 0, missing: 0 },
  { date: '2026-12-31', label: 'jue 31', published: 0, scheduled: 0, missing: 0 },
  { date: '2027-01-01', label: 'vie 1', published: 0, scheduled: 0, missing: 0 },
  { date: '2027-01-02', label: 'sáb 2', published: 0, scheduled: 0, missing: 0 },
  { date: '2027-01-03', label: 'dom 3', published: 0, scheduled: 0, missing: 0 },
];

function makeSequence(id: number, topic: string) {
  return {
    id,
    user_id: 'u1',
    instagram_account_id: 7,
    content: 'Primera pantalla sobre ' + topic,
    media_url: null,
    post_type: 'STORIES',
    content_format: 'story',
    status: 'draft',
    scheduled_at: null,
    created_at: '2026-12-29T08:00:00Z',
    content_structure: {
      topic,
      delivery: 'instagram',
      frames: [1, 2, 3].map(idx => ({
        index: idx,
        role: idx === 1 ? 'hook' : idx === 3 ? 'cta' : 'body',
        text: `Pantalla ${idx} sobre ${topic}`,
        sticker: idx === 2 ? 'poll' : 'none',
        media_type: null,
        rendered_url: null,
        state: 'pending',
      })),
    },
  };
}

function jsonRes(data: unknown, status = 200) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(data) });
}

const renderStories = (account: InstagramAccount = ACCOUNT_7) =>
  render(
    <MemoryRouter>
      <StoriesView
        accountId={account.id}
        accounts={[ACCOUNT_7, ACCOUNT_12]}
        timezone={account.primary_timezone ?? 'Asia/Kuala_Lumpur'}
      />
    </MemoryRouter>,
  );

describe('StoriesView — estado vacío con campo de tema (story-sequences)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    vi.mocked(useAuth).mockReturnValue({ token: 'mock-token', syncCompleted: 0 } as ReturnType<typeof useAuth>);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-29T10:00:00+08:00'));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test('sin ninguna secuencia ofrece un campo de tema y «Preparar con este tema» arranca el taller con input.topic recortado', async () => {
    const startBodies: unknown[] = [];
    let sequenceCreated = false;

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/api/stories')) {
        return jsonRes({
          active: [],
          sequences: sequenceCreated ? [makeSequence(501, 'el mercado de Satok')] : [],
          week: WEEK,
        });
      }
      if (url.includes('/api/workshops/start') && init?.method === 'POST') {
        startBodies.push(JSON.parse(String(init.body)));
        return jsonRes({ id: 'sess-topic-1', status: 'ready' });
      }
      if (url.includes('/api/workshops/sess-topic-1/dispatch') && init?.method === 'POST') {
        sequenceCreated = true;
        return jsonRes({ dispatched: true, posts_count: 1, status: 'dispatched' });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStories();

    expect(await screen.findByRole('heading', { level: 2, name: /Todavía no hay ninguna secuencia/i })).toBeInTheDocument();

    const topicInput = screen.getByLabelText(/Tema/i);
    expect(topicInput).toBeInTheDocument();

    const prepareWithTopicBtn = screen.getByRole('button', { name: /Preparar con este tema/i });
    expect(prepareWithTopicBtn).toBeDisabled();

    // Solo espacios tampoco habilita ni lanza el taller
    fireEvent.change(topicInput, { target: { value: '   ' } });
    expect(prepareWithTopicBtn).toBeDisabled();
    fireEvent.click(prepareWithTopicBtn);
    expect(startBodies).toHaveLength(0);

    fireEvent.change(topicInput, { target: { value: '  el mercado de Satok  ' } });
    expect(prepareWithTopicBtn).toBeEnabled();
    fireEvent.click(prepareWithTopicBtn);

    await waitFor(() => {
      expect(startBodies).toEqual([
        {
          account_id: 7,
          workshop_type: 'daily_stories',
          input: { topic: 'el mercado de Satok' },
        },
      ]);
    });

    expect(await screen.findByText(/Tema: el mercado de Satok/i)).toBeInTheDocument();
  });

  test('sin tema y sin caption reciente (sesión failed con code missing_input) explica el error en español y deja escribir el tema para reintentar', async () => {
    const startBodies: unknown[] = [];
    let attempt = 0;
    let sequenceCreated = false;

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/api/stories')) {
        return jsonRes({
          active: [],
          sequences: sequenceCreated ? [makeSequence(502, 'Postres de Kuching')] : [],
          week: WEEK,
        });
      }
      if (url.includes('/api/workshops/start') && init?.method === 'POST') {
        attempt += 1;
        const body = JSON.parse(String(init.body));
        startBodies.push(body);
        if (attempt === 1) {
          return jsonRes({
            id: 'sess-missing-1',
            status: 'failed',
            metadata: {
              failure: {
                code: 'missing_input',
                message: 'Falta el tema de las stories del día',
              },
            },
          });
        }
        return jsonRes({ id: 'sess-retry-2', status: 'ready' });
      }
      if (url.includes('/api/workshops/sess-retry-2/dispatch') && init?.method === 'POST') {
        sequenceCreated = true;
        return jsonRes({ dispatched: true, posts_count: 1, status: 'dispatched' });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStories();

    expect(await screen.findByRole('heading', { level: 2, name: /Todavía no hay ninguna secuencia/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^Preparar secuencia$/i }));

    // Debe explicar el error sin mandarlo a revisar en Studio y sin empezar por "Error"
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).not.toMatch(/^Error\b/i);
    expect(alert.textContent).toMatch(/tema/i);
    expect(screen.queryByRole('link', { name: /Revisarla en el Studio/i })).not.toBeInTheDocument();

    // Deja escribir el tema inmediatamente y reintentar
    const topicInput = screen.getByLabelText(/Tema/i);
    fireEvent.change(topicInput, { target: { value: 'Postres de Kuching' } });
    fireEvent.click(screen.getByRole('button', { name: /Preparar con este tema/i }));

    await waitFor(() => {
      expect(startBodies).toHaveLength(2);
    });
    expect(startBodies[1]).toEqual({
      account_id: 7,
      workshop_type: 'daily_stories',
      input: { topic: 'Postres de Kuching' },
    });
    expect(await screen.findByText(/Tema: Postres de Kuching/i)).toBeInTheDocument();
  });

  test('si /api/workshops/start responde 422 missing_input explica el error y conserva el campo de tema editable', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [], week: WEEK });
      }
      if (url.includes('/api/workshops/start') && init?.method === 'POST') {
        return jsonRes(
          { detail: 'Falta el tema de las stories del día', code: 'missing_input' },
          422,
        );
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStories();

    await screen.findByRole('heading', { level: 2, name: /Todavía no hay ninguna secuencia/i });
    fireEvent.click(screen.getByRole('button', { name: /^Preparar secuencia$/i }));

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toMatch(/tema/i);
    expect(alert.textContent).not.toMatch(/^Error\b/i);

    const topicInput = screen.getByLabelText(/Tema/i);
    expect(topicInput).toBeEnabled();
    expect(screen.getByRole('button', { name: /Preparar con este tema/i })).toBeInTheDocument();
  });

  test('doble clic en «Preparar con este tema» lanza una única ejecución del taller', async () => {
    let startCalls = 0;

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [], week: WEEK });
      }
      if (url.includes('/api/workshops/start') && init?.method === 'POST') {
        startCalls += 1;
        return new Promise(() => {});
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderStories();

    const topicInput = await screen.findByLabelText(/Tema/i);
    fireEvent.change(topicInput, { target: { value: 'Rutina de entreno' } });
    const btn = screen.getByRole('button', { name: /Preparar con este tema/i });
    fireEvent.click(btn);
    fireEvent.click(btn);

    expect(startCalls).toBe(1);
  });

  test('cambiar de cuenta limpia el tema escrito en el estado vacío', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/stories')) {
        return jsonRes({ active: [], sequences: [], week: WEEK });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    const { rerender } = renderStories(ACCOUNT_7);
    const topicInput = await screen.findByLabelText(/Tema/i);
    fireEvent.change(topicInput, { target: { value: 'Tema de la cuenta 7' } });
    expect(topicInput).toHaveValue('Tema de la cuenta 7');

    rerender(
      <MemoryRouter>
        <StoriesView
          accountId={ACCOUNT_12.id}
          accounts={[ACCOUNT_7, ACCOUNT_12]}
          timezone={ACCOUNT_12.primary_timezone ?? 'Europe/Madrid'}
        />
      </MemoryRouter>,
    );

    const nextTopicInput = await screen.findByLabelText(/Tema/i);
    expect(nextTopicInput).toHaveValue('');
  });
});
