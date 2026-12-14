import { render, screen } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import { StrategyCampaignTab } from '../components/strategy/StrategyCampaignTab';
import { mockFetch } from './helpers/mockFetch';

vi.mock('../features/agent/CampaignChatBox', () => ({
  CampaignChatBox: ({ campaignId }: { campaignId: string }) => (
    <div data-testid="chat">chat {campaignId}</div>
  ),
}));

const BASE_CAMPAIGN = {
  id: 'c-no-shots',
  account_id: 7,
  month_date: '2026-12-01',
  strategy_mode: 'commercial_campaign',
  title: 'Campaña sin peticiones',
  description: 'Campaña antigua o sin déficit',
  milestones: [],
  weekly_focus: {
    '1': 'Semana 1',
    '2': 'Semana 2',
    '3': 'Semana 3',
    '4': 'Semana 4',
  },
  status: 'approved',
  generated_by: 'hermes',
};

describe('StrategyCampaignTab sin shot_list', () => {
  test('sin la clave shot_list no aparece el bloque de fotos ni el mensaje de semana vacía', async () => {
    mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2026-12-01', response: BASE_CAMPAIGN },
    ]);

    render(
      <StrategyCampaignTab
        accountId={7}
        monthDate="2026-12-01"
        onMonthChange={vi.fn()}
        onDirtyChange={vi.fn()}
      />
    );

    expect(await screen.findByLabelText('Título')).toHaveValue('Campaña sin peticiones');
    expect(screen.queryByText('Billy no ha pedido fotos para esta semana.')).not.toBeInTheDocument();
    expect(screen.queryByText(/Fotos para producir/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Idea para fotografiar/i)).not.toBeInTheDocument();
  });

  test('con shot_list vacío ({}) tampoco aparece el bloque de fotos ni el mensaje de semana vacía', async () => {
    mockFetch([
      {
        url: '/api/agent/campaign?account_id=7&month_date=2026-12-01',
        response: { ...BASE_CAMPAIGN, shot_list: {} },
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

    expect(await screen.findByLabelText('Título')).toHaveValue('Campaña sin peticiones');
    expect(screen.queryByText('Billy no ha pedido fotos para esta semana.')).not.toBeInTheDocument();
    expect(screen.queryByText(/Fotos para producir/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Idea para fotografiar/i)).not.toBeInTheDocument();
  });
});
