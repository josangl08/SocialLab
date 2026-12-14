import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, test, vi } from 'vitest';
import { MonthlyCampaignPanel } from '../components/planner/MonthlyCampaignPanel';
import { StrategyCampaignTab } from '../components/strategy/StrategyCampaignTab';
import { mockFetch, type RecordedCall } from './helpers/mockFetch';

vi.mock('../features/agent/CampaignChatBox', () => ({
  CampaignChatBox: ({ campaignId }: { campaignId: string }) => (
    <div data-testid="chat">chat {campaignId}</div>
  ),
}));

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

const CAMPAIGN_WITH_SHOTS = {
  id: 'c-shots',
  account_id: 7,
  month_date: '2026-12-01',
  strategy_mode: 'commercial_campaign',
  title: 'Navidad en casa',
  description: 'Cocina de temporada',
  milestones: [],
  weekly_focus: {
    '1': 'Preparativos y despensa',
    '2': 'Recetas de picoteo',
    '3': 'La mesa del día 24',
    '4': 'Sobras con gracia',
  },
  shot_list: SHOT_LIST,
  status: 'approved',
  generated_by: 'hermes',
};

const DATE_DEC = new Date('2026-12-10T12:00:00');
let calls: RecordedCall[];

describe('CampaignShotList (StrategyCampaignTab + MonthlyCampaignPanel)', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  test('StrategyCampaignTab muestra shot_list por semana en solo lectura y mensaje en semana vacía', async () => {
    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2026-12-01', response: CAMPAIGN_WITH_SHOTS },
    ]);

    render(
      <StrategyCampaignTab
        accountId={7}
        monthDate="2026-12-01"
        onMonthChange={vi.fn()}
        onDirtyChange={vi.fn()}
      />
    );

    expect(await screen.findByText('Despensa abierta con luz de mañana')).toBeInTheDocument();
    expect(screen.getByText('Manos montando la mesa, 10 s')).toBeInTheDocument();
    expect(screen.getByText('Sobras en tostas de desayuno')).toBeInTheDocument();
    expect(screen.getByText('Billy no ha pedido fotos para esta semana.')).toBeInTheDocument();

    // Solo lectura: ninguna petición está dentro de un input/textarea editable
    expect(screen.queryByDisplayValue('Despensa abierta con luz de mañana')).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue('Manos montando la mesa, 10 s')).not.toBeInTheDocument();
  });

  test('StrategyCampaignTab en campaña personal titula el bloque "Idea para fotografiar"', async () => {
    calls = mockFetch([
      {
        url: '/api/agent/campaign?account_id=7&month_date=2026-12-01',
        response: {
          ...CAMPAIGN_WITH_SHOTS,
          strategy_mode: 'personal_storyline',
          shot_list: { '1': [{ format: 'post', brief: 'Retrato en el obrador' }] },
        },
      },
    ]);

    render(
      <StrategyCampaignTab
        accountId={7}
        monthDate="2026-12-01"
        onMonthChange={vi.fn()}
        onDirtyChange={vi.fn()}
      />
    );

    expect(await screen.findByText('Retrato en el obrador')).toBeInTheDocument();
    expect(screen.getAllByText(/Idea para fotografiar/i).length).toBeGreaterThan(0);
  });

  test('StrategyCampaignTab al guardar reenvía shot_list intacta', async () => {
    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2026-12-01', response: CAMPAIGN_WITH_SHOTS },
      { method: 'POST', url: /\/api\/agent\/campaign$/, response: (body: unknown) => body },
    ]);

    render(
      <StrategyCampaignTab
        accountId={7}
        monthDate="2026-12-01"
        onMonthChange={vi.fn()}
        onDirtyChange={vi.fn()}
      />
    );

    await screen.findByLabelText('Título');
    fireEvent.change(screen.getByLabelText('Foco semana 2'), {
      target: { value: 'Picoteo rápido' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Guardar campaña' }));

    await waitFor(() => {
      expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/api/agent/campaign'))).toBe(true);
    });
    const postCall = calls.find((c) => c.method === 'POST' && c.url.endsWith('/api/agent/campaign'));
    expect((postCall?.body as { shot_list?: unknown })?.shot_list).toEqual(SHOT_LIST);
  });

  test('MonthlyCampaignPanel muestra "Billy pide 5 fotos y 2 reels" plegado y desplegable por semana, incluso pendiente', async () => {
    calls = mockFetch([
      {
        url: '/api/agent/campaign?account_id=7&month_date=2026-12-01',
        response: { ...CAMPAIGN_WITH_SHOTS, status: 'pending_approval' },
      },
    ]);

    const { container } = render(
      <MemoryRouter>
        <MonthlyCampaignPanel accountId={7} currentDate={DATE_DEC} onCampaignChanged={vi.fn()} />
      </MemoryRouter>
    );

    expect(await screen.findByText(/Billy pide 5 fotos y 2 reels/i)).toBeInTheDocument();
    const details = container.querySelector('details');
    expect(details).not.toBeNull();
    expect(details).not.toHaveAttribute('open');

    const summary = details!.querySelector('summary');
    expect(summary).not.toBeNull();
    fireEvent.click(summary!);

    expect(details).toHaveAttribute('open');
    expect(screen.getByText('Despensa abierta con luz de mañana')).toBeVisible();
    expect(screen.getByText('Manos montando la mesa, 10 s')).toBeVisible();
  });

  test('MonthlyCampaignPanel sin shot_list no muestra el resumen de peticiones', async () => {
    calls = mockFetch([
      {
        url: '/api/agent/campaign?account_id=7&month_date=2026-12-01',
        response: { ...CAMPAIGN_WITH_SHOTS, shot_list: undefined },
      },
    ]);

    render(
      <MemoryRouter>
        <MonthlyCampaignPanel accountId={7} currentDate={DATE_DEC} onCampaignChanged={vi.fn()} />
      </MemoryRouter>
    );

    await screen.findByText(/Editar en Estrategia/i);
    expect(screen.queryByText(/Billy pide/i)).not.toBeInTheDocument();
  });

  test('"Generar con Billy" en MonthlyCampaignPanel y StrategyCampaignTab no usa btn-outline-primary', async () => {
    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2026-12-01', response: null },
    ]);

    render(
      <MemoryRouter>
        <MonthlyCampaignPanel accountId={7} currentDate={DATE_DEC} onCampaignChanged={vi.fn()} />
      </MemoryRouter>
    );

    const plannerBtn = await screen.findByRole('button', { name: /Generar con Billy/i });
    expect(plannerBtn).not.toHaveClass('btn-outline-primary');

    render(
      <StrategyCampaignTab
        accountId={7}
        monthDate="2026-12-01"
        onMonthChange={vi.fn()}
        onDirtyChange={vi.fn()}
      />
    );

    const strategyBtns = await screen.findAllByRole('button', { name: /Generar con Billy/i });
    for (const btn of strategyBtns) {
      expect(btn).not.toHaveClass('btn-outline-primary');
    }
  });
});
