import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import PlannerPage from '../components/planner/PlannerPage';
import { useAuth } from '../context/AuthContext';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock('../components/planner/WeeklyProposalPanel', () => ({ default: () => null }));
vi.mock('../components/posts/PostList', () => ({
  default: () => <div data-testid="post-list-view">Piezas view</div>,
}));

const ACCOUNT_KUCHING = {
  id: 12,
  username: 'casa.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  detected_timezone: 'Europe/Madrid',
};

const CAMP_DEC = {
  id: 'camp-dec-2026',
  account_id: 12,
  month_date: '2026-12-01',
  strategy_mode: 'personal_storyline',
  title: 'Navidad a la orilla del río',
  description: 'Contar las fiestas de Kuching desde dentro.',
  milestones: [],
  weekly_focus: {
    '1': 'Mercados que madrugan',
    '2': 'Cruzar el río',
    '3': 'Comer en diciembre',
    '4': 'Quién se queda en casa',
  },
  status: 'pending_approval',
  generated_by: 'hermes',
};

const CAMP_JAN = {
  id: 'camp-jan-2027',
  account_id: 12,
  month_date: '2027-01-01',
  strategy_mode: 'commercial_campaign',
  title: 'Reservas para febrero',
  description: 'Abrir las reservas de Año Nuevo Chino.',
  milestones: [],
  weekly_focus: {
    '1': 'Así empieza el año',
    '2': 'Una noche en la casa',
    '3': 'Qué incluye la reserva',
    '4': 'Últimas habitaciones',
  },
  status: 'pending_approval',
  generated_by: 'hermes',
};

interface Deferred<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
}

function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(r => {
    resolve = r;
  });
  return { promise, resolve };
}

function jsonResponse(data: unknown, status = 200) {
  return Promise.resolve({
    ok: status < 400,
    status,
    json: () => Promise.resolve(data),
  });
}

function setupPlannerFetch(overrides?: {
  onCampaign?: (monthDate: string, url: string) => Promise<unknown> | null;
  onApprove?: (id: string) => Promise<unknown> | null;
}) {
  const campaignRequests: string[] = [];
  const approveCalls: string[] = [];

  (globalThis.fetch as ReturnType<typeof vi.fn>).mockImplementation((url: string, init?: RequestInit) => {
    const method = (init?.method ?? 'GET').toUpperCase();
    if (url.includes('/instagram/accounts') && method === 'GET') {
      return jsonResponse([ACCOUNT_KUCHING]);
    }
    if (url.includes('/api/posts')) {
      return jsonResponse([]);
    }
    if (url.includes('/api/agent/proposals')) {
      return jsonResponse([]);
    }
    if (url.includes('/api/agent/logs/latest')) {
      return jsonResponse(null);
    }
    if (/\/api\/agent\/campaign\/[^/]+\/approve/.test(url) && method === 'POST') {
      const id = url.split('/api/agent/campaign/')[1].split('/')[0];
      approveCalls.push(id);
      const custom = overrides?.onApprove?.(id);
      if (custom) return custom;
      return jsonResponse({ status: 'approved' });
    }
    if (url.includes('/api/agent/campaign?')) {
      const parsed = new URL(url, 'http://localhost');
      const monthDate = parsed.searchParams.get('month_date') ?? '';
      campaignRequests.push(monthDate);
      const custom = overrides?.onCampaign?.(monthDate, url);
      if (custom) return custom;
      if (monthDate === '2026-12-01') return jsonResponse(CAMP_DEC);
      if (monthDate === '2027-01-01') return jsonResponse(CAMP_JAN);
      return jsonResponse(null);
    }
    return jsonResponse({});
  });

  return { campaignRequests, approveCalls };
}

const renderPlanner = () =>
  render(
    <MemoryRouter initialEntries={['/planner']}>
      <PlannerPage />
    </MemoryRouter>,
  );

describe('Mes visible y campaña sincronizada (Fallo 1 y monthly-campaign-strategy)', () => {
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

  test('diciembre de 2026 → enero de 2027 actualiza titular, campaña, petición y enlace de Estrategia', async () => {
    const { campaignRequests, approveCalls } = setupPlannerFetch();
    renderPlanner();

    expect(await screen.findByRole('heading', { level: 2, name: /Diciembre 2026/i })).toBeInTheDocument();
    expect(await screen.findByRole('heading', { level: 2, name: /Navidad a la orilla del río/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Editar en Estrategia' })).toHaveAttribute(
      'href',
      '/strategy?account=12&tab=campana&month=2026-12-01',
    );

    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));

    expect(await screen.findByRole('heading', { level: 2, name: /Enero 2027/i })).toBeInTheDocument();
    expect(await screen.findByRole('heading', { level: 2, name: /Reservas para febrero/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Editar en Estrategia' })).toHaveAttribute(
      'href',
      '/strategy?account=12&tab=campana&month=2027-01-01',
    );
    expect(campaignRequests).toContain('2026-12-01');
    expect(campaignRequests).toContain('2027-01-01');

    fireEvent.click(screen.getByRole('button', { name: 'Aprobar campaña' }));
    await waitFor(() => {
      expect(approveCalls).toEqual(['camp-jan-2027']);
    });
  });

  test('respuesta tardía de diciembre no sustituye a enero; resolución de diciembre en vuelo tampoco cambia enero', async () => {
    let decResolveDeferred: Deferred<unknown> | null = null;
    let decLoadDeferred: Deferred<unknown> | null = null;

    setupPlannerFetch({
      onCampaign: monthDate => {
        if (monthDate === '2026-12-01' && decLoadDeferred) {
          return decLoadDeferred.promise;
        }
        return null;
      },
      onApprove: id => {
        if (id === 'camp-dec-2026') {
          decResolveDeferred = deferred();
          return decResolveDeferred.promise;
        }
        return null;
      },
    });

    renderPlanner();
    expect(await screen.findByRole('heading', { level: 2, name: /Navidad a la orilla del río/i })).toBeInTheDocument();

    // 1. Lanzar aprobación de diciembre y cambiar a enero antes de que resuelva
    fireEvent.click(screen.getByRole('button', { name: 'Aprobar campaña' }));
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));

    expect(await screen.findByRole('heading', { level: 2, name: /Reservas para febrero/i })).toBeInTheDocument();
    expect(screen.getByText('Por revisar')).toBeInTheDocument();

    await act(async () => {
      decResolveDeferred?.resolve({ ok: true, status: 200, json: () => Promise.resolve({ status: 'approved' }) });
    });

    // Enero sigue mostrando su campaña pendiente, sin quedar sobrescrito por la resolución de diciembre
    expect(screen.getByRole('heading', { level: 2, name: /Reservas para febrero/i })).toBeInTheDocument();
    expect(screen.getByText('Por revisar')).toBeInTheDocument();

    // 2. Volver a diciembre con respuesta lenta y regresar enseguida a enero
    decLoadDeferred = deferred();
    fireEvent.click(screen.getByRole('button', { name: 'Anterior' }));
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));

    expect(await screen.findByRole('heading', { level: 2, name: /Reservas para febrero/i })).toBeInTheDocument();

    await act(async () => {
      decLoadDeferred?.resolve({ ok: true, status: 200, json: () => Promise.resolve(CAMP_DEC) });
    });

    expect(screen.getByRole('heading', { level: 2, name: /Reservas para febrero/i })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { level: 2, name: /Navidad a la orilla del río/i })).not.toBeInTheDocument();
  });

  test('sin botones Aprobar/Rechazar mientras carga el mes nuevo', async () => {
    const janDeferred = deferred<unknown>();
    setupPlannerFetch({
      onCampaign: monthDate => (monthDate === '2027-01-01' ? janDeferred.promise : null),
    });

    renderPlanner();
    expect(await screen.findByRole('button', { name: 'Aprobar campaña' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Rechazar campaña' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));

    expect(await screen.findByRole('heading', { level: 2, name: /Enero 2027/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Aprobar campaña' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Rechazar campaña' })).not.toBeInTheDocument();

    await act(async () => {
      janDeferred.resolve({ ok: true, status: 200, json: () => Promise.resolve(CAMP_JAN) });
    });
    expect(await screen.findByRole('button', { name: 'Aprobar campaña' })).toBeInTheDocument();
  });

  test('cambiar de semana dentro del mes hace una sola petición; semana a caballo respeta el mes ancla', async () => {
    const { campaignRequests } = setupPlannerFetch();
    renderPlanner();

    await screen.findByRole('heading', { level: 2, name: /Navidad a la orilla del río/i });
    const decCountAfterInit = campaignRequests.filter(m => m === '2026-12-01').length;
    expect(decCountAfterInit).toBe(1);

    fireEvent.click(screen.getByRole('button', { name: 'Semana' }));
    expect(await screen.findByRole('heading', { level: 2, name: '14 dic – 20 dic' })).toBeInTheDocument();

    // Siguiente semana dentro de diciembre (21 dic – 27 dic)
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    expect(await screen.findByRole('heading', { level: 2, name: '21 dic – 27 dic' })).toBeInTheDocument();
    expect(campaignRequests.filter(m => m === '2026-12-01')).toHaveLength(1);

    // Semana a caballo: 28 dic – 3 ene (fecha ancla 29 dic sigue en diciembre)
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    expect(await screen.findByRole('heading', { level: 2, name: '28 dic – 3 ene' })).toBeInTheDocument();
    expect(campaignRequests.filter(m => m === '2026-12-01')).toHaveLength(1);
    expect(campaignRequests.filter(m => m === '2027-01-01')).toHaveLength(0);

    // Siguiente semana ya cae en enero (4 ene – 10 ene) → carga enero
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    expect(await screen.findByRole('heading', { level: 2, name: '4 ene – 10 ene' })).toBeInTheDocument();
    await waitFor(() => {
      expect(campaignRequests).toContain('2027-01-01');
    });
  });

  test('«Hoy» y flechas en Mes, Semana, Día y Agenda', async () => {
    setupPlannerFetch();
    renderPlanner();

    expect(await screen.findByRole('heading', { level: 2, name: /Diciembre 2026/i })).toBeInTheDocument();

    // Mes → enero → Hoy vuelve a diciembre
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    expect(await screen.findByRole('heading', { level: 2, name: /Enero 2027/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Hoy' }));
    expect(await screen.findByRole('heading', { level: 2, name: /Diciembre 2026/i })).toBeInTheDocument();

    // Día: Mar 15 dic → Mié 16 dic → Mar 15 dic
    fireEvent.click(screen.getByRole('button', { name: 'Día' }));
    expect(await screen.findByRole('heading', { level: 2, name: /Mar 15 dic/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    expect(await screen.findByRole('heading', { level: 2, name: /Mié 16 dic/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Anterior' }));
    expect(await screen.findByRole('heading', { level: 2, name: /Mar 15 dic/i })).toBeInTheDocument();

    // Agenda: 15 dic – 13 ene → avanza 30 días (14 ene – 12 feb)
    fireEvent.click(screen.getByRole('button', { name: 'Agenda' }));
    expect(await screen.findByRole('heading', { level: 2, name: '15 dic – 13 ene' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    expect(await screen.findByRole('heading', { level: 2, name: '14 ene – 12 feb' })).toBeInTheDocument();
  });

  test('cuenta en UTC+8 y navegador en otra zona, el último día del mes, abre en el mes de la cuenta', async () => {
    // 31 dic 18:00 UTC = 1 ene 02:00 en Asia/Kuala_Lumpur (UTC+8), pero 31 dic 19:00 en Europe/Madrid (UTC+1)
    vi.setSystemTime(new Date('2026-12-31T18:00:00Z'));
    const tzSpy = vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions')
      .mockReturnValue({ timeZone: 'Europe/Madrid' } as Intl.ResolvedDateTimeFormatOptions);

    try {
      const { campaignRequests } = setupPlannerFetch();
      renderPlanner();

      expect(await screen.findByRole('heading', { level: 2, name: /Enero 2027/i })).toBeInTheDocument();
      await waitFor(() => {
        expect(campaignRequests).toContain('2027-01-01');
      });
    } finally {
      tzSpy.mockRestore();
    }
  });

  test('semana en curso resaltada solo en el mes actual', async () => {
    setupPlannerFetch();
    renderPlanner();

    await screen.findByRole('heading', { level: 2, name: /Navidad a la orilla del río/i });
    expect(screen.getAllByText(/esta semana/i)).toHaveLength(1);
    expect(screen.getByText('Comer en diciembre').parentElement).toHaveTextContent(/esta semana/i);

    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    await screen.findByRole('heading', { level: 2, name: /Reservas para febrero/i });
    expect(screen.queryByText(/esta semana/i)).not.toBeInTheDocument();
  });

  test('mes y vista conservados al volver de otra pestaña', async () => {
    setupPlannerFetch();
    renderPlanner();

    await screen.findByRole('heading', { level: 2, name: /Diciembre 2026/i });
    fireEvent.click(screen.getByRole('button', { name: 'Semana' }));
    expect(await screen.findByRole('heading', { level: 2, name: '14 dic – 20 dic' })).toBeInTheDocument();

    // Avanzar 3 semanas hasta enero (4 ene – 10 ene)
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }));
    expect(await screen.findByRole('heading', { level: 2, name: '4 ene – 10 ene' })).toBeInTheDocument();
    expect(await screen.findByRole('heading', { level: 2, name: /Reservas para febrero/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Piezas' }));
    expect(await screen.findByTestId('post-list-view')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Calendario' }));
    expect(await screen.findByRole('heading', { level: 2, name: '4 ene – 10 ene' })).toBeInTheDocument();
    expect(await screen.findByRole('heading', { level: 2, name: /Reservas para febrero/i })).toBeInTheDocument();
  });
});
