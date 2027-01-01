import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { MonthlyCampaignBlock } from '../components/planner/MonthlyCampaignBlock';
import { useAuth } from '../context/AuthContext';
import { mockFetch, type RecordedCall } from './helpers/mockFetch';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const HERMES_RE = /\bhermes\b/i;

const APPROVED_CAMPAIGN = {
  id: 'campaign-123',
  account_id: 12,
  month_date: '2026-07-01',
  strategy_mode: 'commercial_campaign',
  title: 'Campaña de Verano',
  description: 'Foco en rebajas y nuevos lanzamientos sin recortes en la descripción completa.',
  milestones: [],
  weekly_focus: {
    '1': 'Intro a la colección',
    '2': 'Ofertas especiales',
    '3': 'Último llamado',
    '4': 'Cierre de campaña',
  },
  status: 'approved',
  generated_by: 'hermes',
};

const PENDING_CAMPAIGN = {
  id: 'c1',
  account_id: 7,
  month_date: '2026-11-01',
  strategy_mode: 'commercial_campaign',
  title: 'Black Friday',
  description: 'Ofertas',
  milestones: [],
  weekly_focus: {
    telemetry_1: 'Teaser',
    week_2: 'Acceso anticipado',
    '3': 'Día fuerte',
    '4': 'Últimas horas',
  },
  status: 'pending_approval',
  generated_by: 'hermes',
};

const SHOT_LIST = {
  '1': [
    { format: 'carousel', brief: 'Despensa abierta con luz de mañana' },
    { format: 'post', brief: 'Bote de especias sobre madera' },
    { format: 'post', brief: 'Mesa preparada antes del servicio' },
  ],
  '3': [
    { format: 'reel', brief: 'Manos montando la mesa, 10 s' },
    { format: 'post', brief: 'Plato principal de Nochebuena' },
    { format: 'story', brief: 'Detalle de vela y servilleta' },
  ],
  '4': [{ format: 'reel', brief: 'Sobras en tostas de desayuno' }],
};

const renderBlock = (props: {
  accountId: number | null;
  currentDate: Date;
  timezone?: string;
  onCampaignChanged?: () => void;
}) =>
  render(
    <MemoryRouter>
      <MonthlyCampaignBlock {...props} />
    </MemoryRouter>,
  );

describe('MonthlyCampaignBlock', () => {
  let calls: RecordedCall[];

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue({ token: 'mock-token-xyz' } as ReturnType<typeof useAuth>);
    localStorage.setItem('authToken', 'mock-token-xyz');
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  test('no renderiza ni hace peticiones cuando no hay cuenta seleccionada', () => {
    calls = mockFetch([]);
    const { container } = renderBlock({
      accountId: null,
      currentDate: new Date('2026-07-15T12:00:00Z'),
    });

    expect(container.firstChild).toBeNull();
    expect(calls).toHaveLength(0);
  });

  test('muestra carga sin botones Aprobar/Rechazar mientras se obtiene el mes', () => {
    (globalThis.fetch as ReturnType<typeof vi.fn>).mockImplementation(() => new Promise(() => {}));

    renderBlock({
      accountId: 12,
      currentDate: new Date('2027-01-15T12:00:00Z'),
    });

    expect(screen.getByRole('status')).toHaveTextContent(/Cargando la campaña de enero/i);
    expect(screen.queryByRole('button', { name: /Aprobar/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Rechazar/i })).not.toBeInTheDocument();
  });

  test('sin campaña muestra aviso, "Generar campaña" y enlace a estrategia con el mes', async () => {
    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=12&month_date=2026-07-01', response: null },
      { method: 'POST', url: '/api/agent/campaign/trigger', response: { triggered: true } },
    ]);

    renderBlock({
      accountId: 12,
      currentDate: new Date('2026-07-15T12:00:00Z'),
    });

    expect(await screen.findByRole('heading', { level: 2, name: /Julio no tiene campaña/i })).toBeInTheDocument();
    const createLink = screen.getByRole('link', { name: /Crear en Estrategia/i });
    expect(createLink).toHaveAttribute('href', '/strategy?account=12&tab=campana&month=2026-07-01');
    const genBtn = screen.getByRole('button', { name: /Generar campaña/i });
    expect(genBtn).not.toHaveClass('btn-outline-primary');
  });

  test('timeout al generar con Billy muestra aviso sin mencionar Hermes', async () => {
    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2026-11-01', response: null },
      { method: 'POST', url: '/api/agent/campaign/trigger', response: { triggered: true } },
    ]);

    const { container } = renderBlock({
      accountId: 7,
      currentDate: new Date('2026-11-10T12:00:00'),
      onCampaignChanged: vi.fn(),
    });

    const generateBtn = await screen.findByRole('button', { name: /Generar campaña/i });
    vi.useFakeTimers();
    await act(async () => {
      fireEvent.click(generateBtn);
    });

    expect(calls.find(c => c.url.includes('/trigger'))?.body).toEqual({
      account_id: 7,
      month_date: '2026-11-01',
    });

    await act(async () => {
      vi.advanceTimersByTime(46000);
    });

    expect(screen.getByText(/Billy no respondió a tiempo/i)).toBeInTheDocument();
    expect(container.textContent).not.toMatch(HERMES_RE);
  });

  test('campaña configurada muestra título, descripción completa, enlace al mes y las cuatro semanas', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-07-10T12:00:00Z'));

    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=12&month_date=2026-07-01', response: APPROVED_CAMPAIGN },
    ]);

    renderBlock({
      accountId: 12,
      currentDate: new Date('2026-07-10T12:00:00'),
      timezone: 'UTC',
    });

    expect(await screen.findByRole('heading', { level: 2, name: /Campaña de julio: Campaña de Verano/i })).toBeInTheDocument();
    expect(screen.getByText(APPROVED_CAMPAIGN.description)).toBeInTheDocument();
    expect(screen.getByText('Comercial')).toBeInTheDocument();
    expect(screen.getByText('Aprobada')).toBeInTheDocument();

    const link = screen.getByRole('link', { name: /Editar en Estrategia/i });
    expect(link).toHaveAttribute('href', '/strategy?account=12&tab=campana&month=2026-07-01');

    expect(screen.getByText('Intro a la colección')).toBeInTheDocument();
    expect(screen.getByText('Ofertas especiales')).toBeInTheDocument();
    expect(screen.getByText('Último llamado')).toBeInTheDocument();
    expect(screen.getByText('Cierre de campaña')).toBeInTheDocument();

    // Semana 2 resaltada como actual (día 10 en julio de 2026)
    expect(screen.getAllByText(/esta semana/i)).toHaveLength(1);
    expect(screen.getByText('Ofertas especiales').parentElement).toHaveTextContent(/esta semana/i);
    expect(screen.getByText('Intro a la colección').parentElement).not.toHaveTextContent(/esta semana/i);
  });

  test('ninguna semana aparece resaltada cuando el mes visible no es el actual de la cuenta', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date('2026-12-31T18:00:00Z')); // Ya es 2027-01-01 02:00 en Asia/Kuala_Lumpur (UTC+8)

    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=12&month_date=2026-12-01', response: { ...APPROVED_CAMPAIGN, month_date: '2026-12-01' } },
      { url: '/api/agent/campaign?account_id=12&month_date=2027-01-01', response: { ...APPROVED_CAMPAIGN, month_date: '2027-01-01' } },
    ]);

    const { rerender } = renderBlock({
      accountId: 12,
      currentDate: new Date(2026, 11, 31, 12, 0),
      timezone: 'Asia/Kuala_Lumpur',
    });

    await screen.findByText('Intro a la colección');
    expect(screen.queryByText(/esta semana/i)).not.toBeInTheDocument();

    rerender(
      <MemoryRouter>
        <MonthlyCampaignBlock
          accountId={12}
          currentDate={new Date(2027, 0, 1, 12, 0)}
          timezone="Asia/Kuala_Lumpur"
        />
      </MemoryRouter>,
    );

    await screen.findByRole('heading', { level: 2, name: /Campaña de enero/i });
    expect(screen.getAllByText(/esta semana/i)).toHaveLength(1);
    expect(screen.getByText('Intro a la colección').parentElement).toHaveTextContent(/esta semana/i);
  });

  test('borrador pendiente: aprobar, rechazar, enlace con mes, semanas normalizadas y sin formulario/chat/Hermes', async () => {
    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2026-11-01', response: PENDING_CAMPAIGN },
      { method: 'POST', url: '/api/agent/campaign/c1/approve', response: { status: 'approved' } },
      { method: 'POST', url: '/api/agent/campaign/c1/reject', response: { status: 'rejected' } },
    ]);
    const onChanged = vi.fn();

    const { container } = renderBlock({
      accountId: 7,
      currentDate: new Date('2026-11-10T12:00:00'),
      onCampaignChanged: onChanged,
    });

    expect(await screen.findByText('Por revisar')).toBeInTheDocument();
    expect(screen.getByText('Teaser')).toBeInTheDocument();
    expect(screen.getByText('Acceso anticipado')).toBeInTheDocument();
    expect(screen.getByText('Día fuerte')).toBeInTheDocument();
    expect(screen.getByText('Últimas horas')).toBeInTheDocument();

    expect(screen.getByRole('link', { name: /Editar en Estrategia/i })).toHaveAttribute(
      'href',
      '/strategy?account=7&tab=campana&month=2026-11-01',
    );
    expect(screen.queryByLabelText('Título')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Guardar campaña/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Chat con Billy/i })).not.toBeInTheDocument();
    expect(screen.queryByTestId('chat')).not.toBeInTheDocument();
    expect(container.textContent).not.toMatch(HERMES_RE);

    fireEvent.click(screen.getByRole('button', { name: 'Aprobar campaña' }));
    await waitFor(() => {
      expect(calls.some(c => c.method === 'POST' && c.url.endsWith('/api/agent/campaign/c1/approve'))).toBe(true);
    });
    expect(onChanged).toHaveBeenCalledTimes(1);
    // Aprobada: la campaña ya no pide decisión
    expect(await screen.findByText('Aprobada')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Aprobar campaña' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Rechazar campaña' })).not.toBeInTheDocument();
  });

  test('borrador pendiente: rechazar avisa y deja de pedir decisión', async () => {
    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2026-11-01', response: PENDING_CAMPAIGN },
      { method: 'POST', url: '/api/agent/campaign/c1/reject', response: { status: 'rejected' } },
    ]);
    const onChanged = vi.fn();

    renderBlock({
      accountId: 7,
      currentDate: new Date('2026-11-10T12:00:00'),
      onCampaignChanged: onChanged,
    });

    fireEvent.click(await screen.findByRole('button', { name: 'Rechazar campaña' }));
    await waitFor(() => {
      expect(calls.some(c => c.method === 'POST' && c.url.endsWith('/api/agent/campaign/c1/reject'))).toBe(true);
    });
    expect(onChanged).toHaveBeenCalledTimes(1);
    expect(await screen.findByText('Rechazada')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Aprobar campaña' })).not.toBeInTheDocument();
  });

  test('muestra "Billy pide 5 fotos y 2 reels" plegado y desplegable por semana, incluso pendiente', async () => {
    calls = mockFetch([
      {
        url: '/api/agent/campaign?account_id=7&month_date=2026-12-01',
        response: { ...APPROVED_CAMPAIGN, account_id: 7, month_date: '2026-12-01', status: 'pending_approval', shot_list: SHOT_LIST },
      },
    ]);

    const { container } = renderBlock({
      accountId: 7,
      currentDate: new Date('2026-12-10T12:00:00'),
    });

    expect(await screen.findByText(/Billy pide 5 fotos y 2 reels/i)).toBeInTheDocument();
    const details = container.querySelector('details');
    expect(details).not.toBeNull();
    expect(details).not.toHaveAttribute('open');

    const summary = details!.querySelector('summary');
    expect(summary).not.toBeNull();
    fireEvent.click(summary!);

    expect(details).toHaveAttribute('open');
    expect(screen.getByText(/Despensa abierta con luz de mañana/)).toBeVisible();
    expect(screen.getByText(/Manos montando la mesa, 10 s/)).toBeVisible();
  });

  test('sin shot_list no muestra el resumen de peticiones de Billy', async () => {
    calls = mockFetch([
      {
        url: '/api/agent/campaign?account_id=7&month_date=2026-12-01',
        response: { ...APPROVED_CAMPAIGN, account_id: 7, month_date: '2026-12-01', shot_list: undefined },
      },
    ]);

    renderBlock({
      accountId: 7,
      currentDate: new Date('2026-12-10T12:00:00'),
    });

    await screen.findByRole('link', { name: /Editar en Estrategia/i });
    expect(screen.queryByText(/Billy pide/i)).not.toBeInTheDocument();
  });
});
