import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import PlannerPage from '../components/planner/PlannerPage';
import { useAuth } from '../context/AuthContext';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

const LocationProbe: React.FC = () => {
  const loc = useLocation();
  return <div data-testid="route-probe">{loc.pathname}{loc.search}</div>;
};

function jsonResponse(data: unknown, status = 200) {
  return Promise.resolve({
    ok: status < 400,
    status,
    json: () => Promise.resolve(data),
  });
}

function setupFetch(options?: {
  triggerStatus?: number;
  triggerBody?: unknown;
  latestLog?: { run_at: string; error: string | null } | null;
}) {
  (globalThis.fetch as ReturnType<typeof vi.fn>).mockImplementation((url: string, init?: RequestInit) => {
    const method = (init?.method ?? 'GET').toUpperCase();
    if (url.includes('/instagram/accounts') && method === 'GET') {
      return jsonResponse([{ id: 5, username: 'casa.kuching', primary_timezone: 'Asia/Kuala_Lumpur', detected_timezone: 'Asia/Kuala_Lumpur' }]);
    }
    if (url.includes('/api/agent/trigger') && method === 'POST') {
      const status = options?.triggerStatus ?? 200;
      return jsonResponse(options?.triggerBody ?? { ok: true }, status);
    }
    if (url.includes('/api/agent/logs/latest')) {
      return jsonResponse(options?.latestLog ?? null);
    }
    if (url.includes('/api/agent/proposals')) {
      return jsonResponse([]);
    }
    if (url.includes('/api/agent/campaign')) {
      return jsonResponse(null);
    }
    if (url.includes('/api/posts')) {
      return jsonResponse([]);
    }
    if (url.includes('/api/stories')) {
      return jsonResponse({ active: [], sequences: [], week: [] });
    }
    return jsonResponse({});
  });
}

const renderPlanner = () =>
  render(
    <MemoryRouter initialEntries={['/planner']}>
      <Routes>
        <Route path="/planner" element={<PlannerPage />} />
        <Route path="/studio" element={<LocationProbe />} />
        <Route path="/settings" element={<LocationProbe />} />
      </Routes>
    </MemoryRouter>,
  );

describe('PlannerTabs y estados de Billy (ui-navigation + Planner en español)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    vi.mocked(useAuth).mockReturnValue({ token: 'mock-token', syncCompleted: 0 } as ReturnType<typeof useAuth>);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test('muestra las cuatro pestañas con role="tab", navega con flechas del teclado moviendo el foco y sin salir del Planner', async () => {
    setupFetch();
    renderPlanner();

    const tablist = await screen.findByRole('tablist');
    expect(tablist).toBeInTheDocument();

    const tabs = screen.getAllByRole('tab');
    expect(tabs.map(t => t.textContent?.trim())).toEqual(['Calendario', 'Feed', 'Stories', 'Piezas']);
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true');
    expect(tabs[1]).toHaveAttribute('aria-selected', 'false');

    tabs[0].focus();
    fireEvent.keyDown(tabs[0], { key: 'ArrowRight' });
    expect(tabs[1]).toHaveAttribute('aria-selected', 'true');
    expect(document.activeElement).toBe(tabs[1]);

    fireEvent.keyDown(tabs[1], { key: 'ArrowRight' });
    expect(tabs[2]).toHaveAttribute('aria-selected', 'true');
    expect(document.activeElement).toBe(tabs[2]);

    fireEvent.keyDown(tabs[2], { key: 'ArrowRight' });
    expect(tabs[3]).toHaveAttribute('aria-selected', 'true');
    expect(document.activeElement).toBe(tabs[3]);

    // Vuelve al principio y atrás con ArrowLeft
    fireEvent.keyDown(tabs[3], { key: 'ArrowRight' });
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true');
    expect(document.activeElement).toBe(tabs[0]);

    fireEvent.keyDown(tabs[0], { key: 'ArrowLeft' });
    expect(tabs[3]).toHaveAttribute('aria-selected', 'true');
    expect(document.activeElement).toBe(tabs[3]);

    expect(screen.queryByTestId('route-probe')).not.toBeInTheDocument();
  });

  test('el botón "Nueva pieza" navega a /studio?mode=piece', async () => {
    setupFetch();
    renderPlanner();

    const newBtn = await screen.findByRole('button', { name: /Nueva pieza/i });
    fireEvent.click(newBtn);
    expect(await screen.findByTestId('route-probe')).toHaveTextContent('/studio?mode=piece');
  });

  test('muestra aviso en español con enlace a Ajustes cuando Drive está desconectado (503)', async () => {
    setupFetch({ triggerStatus: 503, triggerBody: { detail: 'Google Drive not connected' } });
    renderPlanner();

    const planBtn = await screen.findByRole('button', { name: /Planificar semana/i });
    await act(async () => {
      fireEvent.click(planBtn);
    });

    const notice = await screen.findByRole('status');
    expect(notice).toHaveTextContent(/Drive está desconectado/i);
    expect(notice.textContent).not.toMatch(/Google Drive is not connected/i);
    expect(screen.getByRole('link', { name: /Conectar Drive/i })).toHaveAttribute('href', '/settings');
  });

  test('Billy planificando y luego sin fotos nuevas muestra textos en español', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const now = new Date('2026-12-15T10:00:00Z');
    vi.setSystemTime(now);

    setupFetch({
      latestLog: { run_at: new Date(now.getTime() + 5000).toISOString(), error: null },
    });
    renderPlanner();

    const planBtn = await screen.findByRole('button', { name: /Planificar semana/i });
    await act(async () => {
      fireEvent.click(planBtn);
    });

    expect(screen.getByRole('button', { name: /Planificando semana/i })).toBeDisabled();
    expect(screen.getByRole('status')).toHaveTextContent(/Estoy con la propuesta de la semana/i);

    await act(async () => {
      vi.advanceTimersByTime(16_000);
    });

    await waitFor(() => {
      expect(screen.getByRole('status')).toHaveTextContent(/No hay fotos nuevas en la carpeta de Drive/i);
    });
    expect(document.body.textContent).not.toMatch(/No new images in Drive/i);
  });

  test('latestLog.error técnico se traduce a español y oculta el mensaje técnico original', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const now = new Date('2026-12-15T10:00:00Z');
    vi.setSystemTime(now);

    const rawTechnicalError = "Traceback (most recent call last): KeyError 'media_url' at orchestrator.py:142";
    setupFetch({
      latestLog: { run_at: new Date(now.getTime() + 5000).toISOString(), error: rawTechnicalError },
    });
    renderPlanner();

    const planBtn = await screen.findByRole('button', { name: /Planificar semana/i });
    await act(async () => {
      fireEvent.click(planBtn);
    });

    await act(async () => {
      vi.advanceTimersByTime(16_000);
    });

    await waitFor(() => {
      expect(screen.getByRole('status')).toBeInTheDocument();
    });

    const status = screen.getByRole('status').textContent ?? '';
    expect(status).not.toContain(rawTechnicalError);
    expect(status).not.toContain('Traceback');
    expect(status).not.toContain('orchestrator.py');
    expect(status).not.toContain('The agent failed');
    expect(status).toMatch(/Billy|propuesta|intentar|revisa|conexión/i);
  });
});
