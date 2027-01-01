import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import StoriesView from '../components/planner/StoriesView';
import { AuthProvider } from '../context/AuthContext';
import type { InstagramAccount } from '../types';

const ACCOUNT_A: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  telegram_chat_id: '987654',
  drive_folder_id: 'drv-kuching',
} as InstagramAccount;

const ACCOUNT_B: InstagramAccount = {
  id: 99,
  username: 'otra.cuenta',
  primary_timezone: 'Europe/Madrid',
  telegram_chat_id: '111222',
  drive_folder_id: 'drv-otra',
} as InstagramAccount;

function makeSequence(
  id: number,
  accountId: number,
  status: string,
  opts: {
    topic?: string;
    delivery?: 'instagram' | 'telegram';
    frameStates?: Array<'pending' | 'publishing' | 'published' | 'sent'>;
  } = {},
) {
  const states = opts.frameStates ?? ['pending', 'pending', 'pending', 'pending'];
  return {
    id,
    user_id: 'u1',
    instagram_account_id: accountId,
    content: `Secuencia ${id}`,
    media_url: `https://cdn.example.test/${id}-1.jpg`,
    post_type: 'STORIES',
    content_format: 'story',
    status,
    scheduled_at: status === 'scheduled' ? '2026-12-20T10:00:00Z' : null,
    created_at: '2026-12-15T00:00:00Z',
    content_structure: {
      topic: opts.topic ?? `Tema ${id}`,
      delivery: opts.delivery ?? 'instagram',
      frames: [1, 2, 3, 4].map(idx => ({
        index: idx,
        role: idx === 1 ? 'hook' : idx === 4 ? 'cta' : 'body',
        text: `Pantalla ${idx} de ${id}`,
        sticker: 'none',
        media_type: 'image',
        rendered_url: `https://cdn.example.test/${id}-${idx}.jpg`,
        state: states[idx - 1],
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

describe('StoriesView — hallazgos 25.2 (W3, W7, S1)', () => {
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

  test('W3: secuencia en draft con pantallas ya publicadas y otras pendientes ofrece «Publicar las que faltan», sin «Tengo lista la secuencia» ni «Regenerar secuencia»', async () => {
    const partialDraft = makeSequence(301, ACCOUNT_A.id, 'draft', {
      topic: 'Secuencia tras confirmar incierto',
      frameStates: ['published', 'published', 'pending', 'pending'],
    });
    const calls: Array<{ method: string; url: string }> = [];

    window.fetch = vi.fn().mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method ?? 'GET').toUpperCase();
      calls.push({ method, url });

      if (url.includes('/api/stories/301/schedule') && method === 'PUT') {
        return Promise.resolve(jsonRes({ ...partialDraft, status: 'scheduled' }));
      }
      if (url.includes('/api/stories')) {
        return Promise.resolve(jsonRes({ active: [], sequences: [partialDraft], week: [] }));
      }
      return Promise.resolve(jsonRes({}));
    }) as typeof fetch;

    render(
      <MemoryRouter initialEntries={['/planner']}>
        <AuthProvider>
          <StoriesView
            accountId={ACCOUNT_A.id}
            accounts={[ACCOUNT_A]}
            timezone="Asia/Kuala_Lumpur"
          />
        </AuthProvider>
      </MemoryRouter>,
    );

    const publishMissingBtn = await screen.findByRole('button', { name: 'Publicar las que faltan' });
    expect(publishMissingBtn).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: /Tengo lista la secuencia/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Regenerar secuencia' })).not.toBeInTheDocument();

    fireEvent.click(publishMissingBtn);
    await waitFor(() => {
      expect(calls.some(c => c.method === 'PUT' && c.url.includes('/api/stories/301/schedule'))).toBe(true);
    });
  });

  test('W7: Drive sin conectar (401 real del backend con AuthProvider real) muestra «Drive no está conectado» y mantiene la sesión abierta', async () => {
    const draftSeq = makeSequence(401, ACCOUNT_A.id, 'draft', { topic: 'Secuencia con Drive caído' });

    window.fetch = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/api/stories')) {
        return Promise.resolve(jsonRes({ active: [], sequences: [draftSeq], week: [] }));
      }
      if (url.includes('/api/drive/images')) {
        // Respuesta 401 real de backend/routes/drive_routes.py cuando Drive no está conectado
        return Promise.resolve(jsonRes({ detail: 'Drive no conectado. Reconecta en Ajustes.' }, 401));
      }
      return Promise.resolve(jsonRes({}));
    }) as typeof fetch;

    render(
      <MemoryRouter initialEntries={['/planner']}>
        <AuthProvider>
          <Routes>
            <Route
              path="/planner"
              element={
                <StoriesView
                  accountId={ACCOUNT_A.id}
                  accounts={[ACCOUNT_A]}
                  timezone="Asia/Kuala_Lumpur"
                />
              }
            />
            <Route path="/login" element={<div data-testid="login-screen">Iniciar sesión</div>} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );

    const driveButtons = await screen.findAllByRole('button', { name: /^(Elegir de Drive|Cambiar)$/ });
    fireEvent.click(driveButtons[0]);

    // Si es un menú desplegable «Cambiar», pulsar «Elegir de Drive»
    const menuDriveBtn = screen.queryByRole('menuitem', { name: /Elegir de Drive/i })
      ?? screen.queryByRole('button', { name: /Elegir de Drive/i });
    if (menuDriveBtn && menuDriveBtn !== driveButtons[0]) {
      fireEvent.click(menuDriveBtn);
    }

    expect(await screen.findByText(/Drive no está conectado/i)).toBeInTheDocument();
    expect(screen.queryByTestId('login-screen')).not.toBeInTheDocument();
    expect(localStorage.getItem('authToken')).toBe('valid-session-token');
  });

  test('W7: un 401 de sesión caducada con AuthProvider real sigue cerrando sesión y redirigiendo a /login', async () => {
    const draftSeq = makeSequence(402, ACCOUNT_A.id, 'draft', { topic: 'Secuencia con sesión caducada' });

    window.fetch = vi.fn().mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.includes('/api/stories/402/schedule') && method === 'PUT') {
        return Promise.resolve(jsonRes({ detail: 'Could not validate credentials' }, 401));
      }
      if (url.includes('/api/stories')) {
        return Promise.resolve(jsonRes({ active: [], sequences: [draftSeq], week: [] }));
      }
      return Promise.resolve(jsonRes({}));
    }) as typeof fetch;

    render(
      <MemoryRouter initialEntries={['/planner']}>
        <AuthProvider>
          <Routes>
            <Route
              path="/planner"
              element={
                <StoriesView
                  accountId={ACCOUNT_A.id}
                  accounts={[ACCOUNT_A]}
                  timezone="Asia/Kuala_Lumpur"
                />
              }
            />
            <Route path="/login" element={<div data-testid="login-screen">Iniciar sesión</div>} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );

    const scheduleBtn = await screen.findByRole('button', { name: 'Programar secuencia' });
    fireEvent.click(scheduleBtn);

    expect(await screen.findByTestId('login-screen')).toBeInTheDocument();
    expect(localStorage.getItem('authToken')).toBeNull();
  });

  test('S1: cambiar de cuenta mientras se regenera mantiene solo las Stories de la cuenta B cuando termina la regeneración de la cuenta A', async () => {
    const seqA = makeSequence(501, ACCOUNT_A.id, 'draft', { topic: 'Secuencia original A' });
    const seqANew = makeSequence(502, ACCOUNT_A.id, 'draft', { topic: 'Secuencia regenerada A' });
    const seqB = makeSequence(601, ACCOUNT_B.id, 'draft', { topic: 'Secuencia de la cuenta B' });

    let resolveStartA!: (res: Response) => void;
    const startAPromise = new Promise<Response>(r => {
      resolveStartA = r;
    });
    let accountARegenerated = false;

    window.fetch = vi.fn().mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.includes('/api/stories') && url.includes('account_id=12')) {
        return Promise.resolve(
          jsonRes({ active: [], sequences: [accountARegenerated ? seqANew : seqA], week: [] }),
        );
      }
      if (url.includes('/api/stories') && url.includes('account_id=99')) {
        return Promise.resolve(jsonRes({ active: [], sequences: [seqB], week: [] }));
      }
      if (url.includes('/api/workshops/start') && method === 'POST') {
        return startAPromise;
      }
      if (url.includes('/api/workshops/sess-a/dispatch') && method === 'POST') {
        accountARegenerated = true;
        return Promise.resolve(jsonRes({ status: 'dispatched', post_id: 502 }));
      }
      if (url.includes('/api/workshops/sess-a') && method === 'GET') {
        return Promise.resolve(jsonRes({ id: 'sess-a', status: 'ready' }));
      }
      if (url.includes('/api/posts/501') && method === 'DELETE') {
        return Promise.resolve(jsonRes({}, 204));
      }
      return Promise.resolve(jsonRes({}));
    }) as typeof fetch;

    const { rerender } = render(
      <MemoryRouter initialEntries={['/planner']}>
        <AuthProvider>
          <StoriesView
            accountId={ACCOUNT_A.id}
            accounts={[ACCOUNT_A, ACCOUNT_B]}
            timezone="Asia/Kuala_Lumpur"
          />
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/Secuencia original A/i)).toBeInTheDocument();

    // Iniciar regeneración en cuenta A (confirmando porque tiene fotos)
    fireEvent.click(screen.getByRole('button', { name: 'Regenerar secuencia' }));
    const confirmBtn = await screen.findByRole('button', { name: /Regenerar|Confirmar/i });
    fireEvent.click(confirmBtn);

    // Cambiar a la cuenta B antes de que termine la regeneración de A
    rerender(
      <MemoryRouter initialEntries={['/planner']}>
        <AuthProvider>
          <StoriesView
            accountId={ACCOUNT_B.id}
            accounts={[ACCOUNT_A, ACCOUNT_B]}
            timezone="Europe/Madrid"
          />
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/Secuencia de la cuenta B/i)).toBeInTheDocument();

    // Ahora termina la regeneración de la cuenta A
    await act(async () => {
      resolveStartA(jsonRes({ id: 'sess-a', status: 'ready' }));
      await new Promise(r => setTimeout(r, 50));
    });

    // La interfaz debe seguir mostrando SOLO la cuenta B, nunca la nueva secuencia de A
    expect(screen.getByText(/Secuencia de la cuenta B/i)).toBeInTheDocument();
    expect(screen.queryByText(/Secuencia regenerada A/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Secuencia original A/i)).not.toBeInTheDocument();
  });
});
