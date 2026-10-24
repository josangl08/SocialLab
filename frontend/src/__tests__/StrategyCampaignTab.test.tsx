import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import { StrategyCampaignTab } from '../components/strategy/StrategyCampaignTab';
import { mockFetch, type RecordedCall } from './helpers/mockFetch';

vi.mock('../features/agent/CampaignChatBox', () => ({
  CampaignChatBox: ({ campaignId, onCampaignUpdated }: {
    campaignId: string;
    onCampaignUpdated: (c: { title: string }) => void;
  }) => (
    <div data-testid="chat">
      chat {campaignId}
      <button type="button" onClick={() => onCampaignUpdated({ title: 'Black Friday XL' })}>Respuesta de Hermes</button>
    </div>
  ),
}));

const PENDING = {
  id: 'c1',
  account_id: 7,
  month_date: '2026-11-01',
  strategy_mode: 'commercial_campaign',
  title: 'Black Friday',
  description: 'Ofertas',
  milestones: [{ date: '2026-11-20', event: 'Lanzamiento' }],
  weekly_focus: { '1': 'Teaser' },
  status: 'pending_approval',
  generated_by: 'hermes',
};

let calls: RecordedCall[];

describe('StrategyCampaignTab', () => {
  afterEach(() => vi.useRealTimers());

  describe('with existing campaign', () => {
    beforeEach(() => {
      calls = mockFetch([
        { url: '/api/agent/campaign?account_id=7&month_date=2026-11-01', response: PENDING },
        { method: 'POST', url: '/api/agent/campaign/c1/approve', response: { status: 'approved' } },
        { method: 'POST', url: /\/api\/agent\/campaign$/, response: (body: unknown) => body },
      ]);
    });

    test('carga del mes con sus datos en el formulario', async () => {
      render(
        <StrategyCampaignTab
          accountId={7}
          monthDate="2026-11-01"
          onMonthChange={vi.fn()}
          onDirtyChange={vi.fn()}
        />
      );

      const titleInput = await screen.findByLabelText('Título');
      expect(titleInput).toHaveValue('Black Friday');
      expect(screen.getByLabelText('Descripción')).toHaveValue('Ofertas');
      expect(screen.getByDisplayValue('2026-11')).toBeInTheDocument();
    });

    test('cambio de mes llama a onMonthChange con el nuevo mes', async () => {
      const onMonthChange = vi.fn();
      const { container } = render(
        <StrategyCampaignTab
          accountId={7}
          monthDate="2026-11-01"
          onMonthChange={onMonthChange}
          onDirtyChange={vi.fn()}
        />
      );

      await screen.findByLabelText('Título');
      const monthInput = container.querySelector('input[type="month"]') ?? screen.getByLabelText(/Mes/i);
      fireEvent.change(monthInput, { target: { value: '2026-12' } });

      expect(onMonthChange).toHaveBeenCalledWith('2026-12-01');
    });

    test('aprobar el borrador pendiente', async () => {
      render(
        <StrategyCampaignTab
          accountId={7}
          monthDate="2026-11-01"
          onMonthChange={vi.fn()}
          onDirtyChange={vi.fn()}
        />
      );

      const approveBtn = await screen.findByRole('button', { name: /Aprobar/i });
      fireEvent.click(approveBtn);

      await waitFor(() => {
        expect(calls.some(c => c.method === 'POST' && c.url.endsWith('/api/agent/campaign/c1/approve'))).toBe(true);
      });
    });

    test('chat con Hermes se abre al pulsar el botón', async () => {
      render(
        <StrategyCampaignTab
          accountId={7}
          monthDate="2026-11-01"
          onMonthChange={vi.fn()}
          onDirtyChange={vi.fn()}
        />
      );

      const chatBtn = await screen.findByRole('button', { name: /Chat con Hermes/i });
      fireEvent.click(chatBtn);

      expect(await screen.findByTestId('chat')).toHaveTextContent('chat c1');
    });

    test('la respuesta de Hermes en el chat actualiza el formulario sin dejarlo sin guardar', async () => {
      const onDirtyChange = vi.fn();
      render(
        <StrategyCampaignTab
          accountId={7}
          monthDate="2026-11-01"
          onMonthChange={vi.fn()}
          onDirtyChange={onDirtyChange}
        />
      );

      fireEvent.click(await screen.findByRole('button', { name: /Chat con Hermes/i }));
      fireEvent.click(await screen.findByRole('button', { name: 'Respuesta de Hermes' }));

      expect(await screen.findByDisplayValue('Black Friday XL')).toBeInTheDocument();
      expect(screen.queryByText('Cambios sin guardar')).not.toBeInTheDocument();
      expect(onDirtyChange).not.toHaveBeenCalledWith(true);
    });

    test('editar y guardar sin duplicar', async () => {
      render(
        <StrategyCampaignTab
          accountId={7}
          monthDate="2026-11-01"
          onMonthChange={vi.fn()}
          onDirtyChange={vi.fn()}
        />
      );

      await screen.findByLabelText('Título');
      fireEvent.change(screen.getByLabelText('Foco semana 2'), { target: { value: 'Lanzamiento' } });
      fireEvent.click(screen.getByRole('button', { name: 'Guardar campaña' }));

      await waitFor(() => {
        expect(calls.some(c => c.method === 'POST' && c.url.endsWith('/api/agent/campaign'))).toBe(true);
      });
      const body = calls.find(c => c.method === 'POST' && c.url.endsWith('/api/agent/campaign'))!.body as Record<string, unknown>;
      expect(body).toMatchObject({ id: 'c1', weekly_focus: { '1': 'Teaser', '2': 'Lanzamiento' } });
    });

    test('onDirtyChange notifica cambios pendientes y se limpia al guardar', async () => {
      const onDirtyChange = vi.fn();
      render(
        <StrategyCampaignTab
          accountId={7}
          monthDate="2026-11-01"
          onMonthChange={vi.fn()}
          onDirtyChange={onDirtyChange}
        />
      );

      const titleInput = await screen.findByLabelText('Título');
      expect(onDirtyChange).not.toHaveBeenCalledWith(true);

      fireEvent.change(titleInput, { target: { value: 'Nuevo título' } });
      expect(onDirtyChange).toHaveBeenCalledWith(true);

      fireEvent.click(screen.getByRole('button', { name: 'Guardar campaña' }));
      await waitFor(() => {
        expect(onDirtyChange).toHaveBeenLastCalledWith(false);
      });
    });
  });

  test('guardar en un mes sin campaña crea una nueva para esa cuenta y mes', async () => {
    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2026-11-01', response: null },
      { method: 'POST', url: /\/api\/agent\/campaign$/, response: (body: unknown) => ({ ...(body as object), id: 'c2', status: 'approved' }) },
    ]);

    render(
      <StrategyCampaignTab
        accountId={7}
        monthDate="2026-11-01"
        onMonthChange={vi.fn()}
        onDirtyChange={vi.fn()}
      />
    );

    fireEvent.change(await screen.findByLabelText('Título'), { target: { value: 'Navidad' } });
    fireEvent.click(screen.getByRole('button', { name: 'Guardar campaña' }));

    await waitFor(() => {
      expect(calls.some(c => c.method === 'POST' && c.url.endsWith('/api/agent/campaign'))).toBe(true);
    });
    const body = calls.find(c => c.method === 'POST' && c.url.endsWith('/api/agent/campaign'))!.body as Record<string, unknown>;
    expect(body).toMatchObject({ account_id: 7, month_date: '2026-11-01', title: 'Navidad' });
    expect(body).not.toHaveProperty('id');
    expect(await screen.findByRole('button', { name: /Chat con Hermes/i })).toBeInTheDocument();
  });

  test('generar con timeout', async () => {
    calls = mockFetch([
      { url: '/api/agent/campaign?account_id=7&month_date=2026-11-01', response: null },
      { method: 'POST', url: '/api/agent/campaign/trigger', response: { triggered: true } },
    ]);

    render(
      <StrategyCampaignTab
        accountId={7}
        monthDate="2026-11-01"
        onMonthChange={vi.fn()}
        onDirtyChange={vi.fn()}
      />
    );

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
