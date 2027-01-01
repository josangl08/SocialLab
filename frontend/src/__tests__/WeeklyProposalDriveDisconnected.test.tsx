/**
 * Tests adversariales para el selector de foto de la propuesta semanal con Drive sin conectar (bloque 26.2c).
 *
 * Spec (`story-sequences` / `planner-workspace` → Drive sin conectar):
 *   WHEN el usuario abre el selector de Drive en la propuesta semanal y Drive no está conectado
 *   THEN lee «Drive no está conectado» y su sesión en SocialLab sigue abierta.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import WeeklyProposalPanel from '../components/planner/WeeklyProposalPanel';
import { AuthProvider } from '../context/AuthContext';

const nextMonday = (() => {
  const d = new Date();
  const delta = (8 - d.getDay()) % 7 || 7;
  d.setDate(d.getDate() + delta);
  d.setHours(10, 0, 0, 0);
  return d;
})();
const nextMondayIso = nextMonday.toISOString();
const nextMondayWeekStart = `${nextMonday.getFullYear()}-${String(nextMonday.getMonth() + 1).padStart(2, '0')}-${String(nextMonday.getDate()).padStart(2, '0')}`;

const MOCK_PROPOSALS = [
  {
    id: 'proposal-drive-26',
    account_id: '123',
    week_start: nextMondayWeekStart,
    status: 'pending_approval',
    slots: [
      {
        day: 'Monday',
        theme: 'Lunes de cocina',
        caption: 'Arrancamos la semana con plato nuevo.',
        post_type: 'post',
        post_id: 2650,
        image_id: 'file-abc',
        scheduled_at: nextMondayIso,
      },
    ],
  },
];

function jsonRes(data: unknown, status = 200): Response {
  return {
    ok: status < 400,
    status,
    json: () => Promise.resolve(data),
    text: () => Promise.resolve(JSON.stringify(data)),
  } as Response;
}

describe('WeeklyProposalPanel — selector de foto con Drive sin conectar (26.2c)', () => {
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

  async function renderAndOpenImagePicker() {
    render(
      <MemoryRouter initialEntries={['/planner']}>
        <AuthProvider>
          <Routes>
            <Route
              path="/planner"
              element={
                <WeeklyProposalPanel
                  accountId={123}
                  refreshSignal={1}
                  onProposalAction={vi.fn()}
                />
              }
            />
            <Route path="/login" element={<div data-testid="login-screen">Iniciar sesión</div>} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.queryByText(/Cargando propuesta/i)).not.toBeInTheDocument();
    });

    const lunLabel = screen.getByText(/lun/i);
    const dayBox = lunLabel.closest('button, div[class*="wpp-day-box"]') as HTMLElement;
    fireEvent.click(dayBox);

    const changeImgBtn = await screen.findByRole('button', { name: 'Cambiar imagen' });
    fireEvent.click(changeImgBtn);
  }

  test('con Drive sin conectar (401 real del backend), el selector dice «Drive no está conectado» y mantiene la sesión abierta', async () => {
    window.fetch = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/api/agent/proposals')) {
        return Promise.resolve(jsonRes(MOCK_PROPOSALS));
      }
      if (url.includes('/api/drive/images')) {
        return Promise.resolve(jsonRes({ detail: 'Drive no conectado. Reconecta en Ajustes.' }, 401));
      }
      return Promise.resolve(jsonRes({}));
    }) as typeof fetch;

    await renderAndOpenImagePicker();

    expect(await screen.findByText(/Drive no está conectado/i)).toBeInTheDocument();
    expect(screen.queryByTestId('login-screen')).not.toBeInTheDocument();
    expect(localStorage.getItem('authToken')).toBe('valid-session-token');
  });

  test('con un fallo genérico de Drive (500), no dice falsamente «Drive no está conectado»', async () => {
    window.fetch = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes('/api/agent/proposals')) {
        return Promise.resolve(jsonRes(MOCK_PROPOSALS));
      }
      if (url.includes('/api/drive/images')) {
        return Promise.resolve(jsonRes({ detail: 'Error temporal de Drive' }, 500));
      }
      return Promise.resolve(jsonRes({}));
    }) as typeof fetch;

    await renderAndOpenImagePicker();

    await waitFor(() => {
      expect(screen.queryByText(/Cargando/i)).not.toBeInTheDocument();
    });
    expect(screen.queryByText(/Drive no está conectado/i)).not.toBeInTheDocument();
  });
});
