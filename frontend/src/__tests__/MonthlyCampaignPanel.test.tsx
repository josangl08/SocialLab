import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import { MonthlyCampaignPanel } from '../components/planner/MonthlyCampaignPanel';
import { mockFetch, type RecordedCall } from './helpers/mockFetch';

const PENDING = {
  id: 'c1',
  account_id: 7,
  month_date: '2026-11-01',
  strategy_mode: 'commercial_campaign',
  title: 'Black Friday',
  description: 'Ofertas',
  milestones: [],
  weekly_focus: { '1': 'Teaser' },
  status: 'pending_approval',
  generated_by: 'hermes',
};

const DATE = new Date('2026-11-10T12:00:00');
let calls: RecordedCall[];

const renderPanel = (props: React.ComponentProps<typeof MonthlyCampaignPanel>) =>
  render(
    <MemoryRouter>
      <MonthlyCampaignPanel {...props} />
    </MemoryRouter>
  );

describe('MonthlyCampaignPanel', () => {
  afterEach(() => vi.useRealTimers());

  describe('con borrador pendiente', () => {
    beforeEach(() => {
      calls = mockFetch([
        { url: '/api/agent/campaign?account_id=7&month_date=2026-11-01', response: PENDING },
        { method: 'POST', url: '/api/agent/campaign/c1/approve', response: { status: 'approved' } },
        { method: 'POST', url: '/api/agent/campaign/c1/reject', response: { status: 'rejected' } },
      ]);
    });

    test('aprobar y rechazar el borrador desde el planner', async () => {
      const onChanged = vi.fn();
      renderPanel({ accountId: 7, currentDate: DATE, onCampaignChanged: onChanged });

      expect(await screen.findByTestId('campaign-pending')).toBeInTheDocument();

      // Aprobar
      fireEvent.click(screen.getByRole('button', { name: /Aprobar/i }));
      await waitFor(() => {
        expect(calls.some(c => c.method === 'POST' && c.url.endsWith('/api/agent/campaign/c1/approve'))).toBe(true);
      });
      expect(onChanged).toHaveBeenCalled();
    });

    test('rechazar el borrador desde el planner', async () => {
      const onChanged = vi.fn();
      renderPanel({ accountId: 7, currentDate: DATE, onCampaignChanged: onChanged });

      expect(await screen.findByTestId('campaign-pending')).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: /Rechazar/i }));
      await waitFor(() => {
        expect(calls.some(c => c.method === 'POST' && c.url.endsWith('/api/agent/campaign/c1/reject'))).toBe(true);
      });
      expect(onChanged).toHaveBeenCalled();
    });

    test('enlace "Editar en Estrategia" con cuenta y mes', async () => {
      renderPanel({ accountId: 7, currentDate: DATE, onCampaignChanged: vi.fn() });

      const link = await screen.findByRole('link', { name: /Editar en Estrategia/i });
      expect(link).toHaveAttribute('href', '/strategy?account=7&tab=campana&month=2026-11-01');
    });

    test('sin formulario ni chat', async () => {
      renderPanel({ accountId: 7, currentDate: DATE, onCampaignChanged: vi.fn() });

      await screen.findByTestId('campaign-pending');
      expect(screen.queryByLabelText('Título')).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Guardar campaña/i })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Chat con Hermes/i })).not.toBeInTheDocument();
      expect(screen.queryByTestId('chat')).not.toBeInTheDocument();
    });
  });

  describe('sin campaña', () => {
    beforeEach(() => {
      calls = mockFetch([
        { url: '/api/agent/campaign?account_id=7&month_date=2026-11-01', response: null },
        { method: 'POST', url: '/api/agent/campaign/trigger', response: { triggered: true } },
      ]);
    });

    test('"Crear en Estrategia" y "Generar con Hermes"', async () => {
      renderPanel({ accountId: 7, currentDate: DATE, onCampaignChanged: vi.fn() });

      const createLink = await screen.findByRole('link', { name: /Crear en Estrategia/i });
      expect(createLink).toHaveAttribute('href', '/strategy?account=7&tab=campana&month=2026-11-01');

      expect(screen.getByRole('button', { name: /Generar con Hermes/i })).toBeInTheDocument();
    });

    test('timeout al generar con Hermes', async () => {
      renderPanel({ accountId: 7, currentDate: DATE, onCampaignChanged: vi.fn() });

      const generateBtn = await screen.findByRole('button', { name: /Generar con Hermes/i });

      vi.useFakeTimers();
      await act(async () => {
        fireEvent.click(generateBtn);
      });

      expect(calls.find(c => c.url.includes('/trigger'))!.body).toEqual({
        account_id: 7,
        month_date: '2026-11-01',
      });

      await act(async () => {
        vi.advanceTimersByTime(46000);
      });

      expect(screen.getByText(/Hermes no respondió a tiempo/i)).toBeInTheDocument();
    });
  });
});
