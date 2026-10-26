import { useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { StrategyPublishingTab } from '../components/strategy/StrategyPublishingTab';
import { DEFAULT_CONFIG } from '../components/strategy/strategyOptions';
import type { AgentConfigPatch, AgentStrategyConfig } from '../types';
import { mockFetch, type RecordedCall } from './helpers/mockFetch';

const DRAFT: AgentStrategyConfig = { ...DEFAULT_CONFIG, best_times: ['10:00'] };

const SUGGESTION = {
  id: 31, decision_type: 'suggest_schedule_change', status: 'suggested', created_at: '2026-10-20',
  rationale: 'Tu histórico rinde de noche', tool_args: { suggested_best_times: ['21:00'] },
};

let calls: RecordedCall[];

beforeEach(() => {
  calls = mockFetch([
    { url: '/api/agent/decisions?account_id=7', response: { data: [SUGGESTION] } },
    { method: 'POST', url: '/decisions/31/accept-suggestion', response: { accepted: true, config_column: 'best_times', applied_value: ['21:00'] } },
    { method: 'POST', url: '/decisions/31/dismiss-suggestion', response: { dismissed: true } },
  ]);
});

const renderTab = (draft = DRAFT, onChange = vi.fn(), onAccepted = vi.fn()) => {
  render(<StrategyPublishingTab accountId={7} draft={draft} onChange={onChange} onSuggestionAccepted={onAccepted} />);
  return { onChange, onAccepted };
};

// Aplica onChange al draft como hace StrategyPage.updateDraft
function StatefulTab({ initial, onChange }: { initial: AgentStrategyConfig; onChange: (p: AgentConfigPatch) => void }) {
  const [draft, setDraft] = useState(initial);
  return (
    <StrategyPublishingTab accountId={7} draft={draft} onSuggestionAccepted={vi.fn()}
      onChange={p => { onChange(p); setDraft(d => ({ ...d, ...p })); }} />
  );
}

describe('StrategyPublishingTab', () => {
  test('shows the agent hashtag ranges (1–2 / 3–4 / 5)', () => {
    renderTab();
    expect(screen.getByText('1–2')).toBeInTheDocument();
    expect(screen.getByText('3–4')).toBeInTheDocument();
    expect(screen.getByText('5')).toBeInTheDocument();
  });

  test('"Usar mis datos" empties best_times', () => {
    const { onChange } = renderTab();
    expect(screen.getByText('10:00')).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/Usar mis datos/));
    expect(onChange).toHaveBeenCalledWith({ best_times: [] });
  });

  test('with empty best_times the switch is on and times are hidden', () => {
    renderTab({ ...DRAFT, best_times: [] });
    expect(screen.getByLabelText(/Usar mis datos/)).toBeChecked();
    expect(screen.queryByText('Sugerir con IA')).not.toBeInTheDocument();
  });

  test('accepting a pending suggestion writes the value and removes it', async () => {
    const { onAccepted } = renderTab();
    expect(await screen.findByText('Tu histórico rinde de noche')).toBeInTheDocument();
    expect(screen.getByText('21:00')).toBeInTheDocument();

    const acceptButtons = screen.getAllByRole('button', { name: /Aceptar/ });
    fireEvent.click(acceptButtons[0]);
    await waitFor(() => expect(onAccepted).toHaveBeenCalledWith('best_times', ['21:00']));
    expect(screen.queryByText('Tu histórico rinde de noche')).not.toBeInTheDocument();
  });

  test('dismissing a suggestion does not touch the config', async () => {
    const { onAccepted } = renderTab();
    const dismissButtons = await screen.findAllByRole('button', { name: 'Descartar' });
    fireEvent.click(dismissButtons[0]);
    await waitFor(() => expect(screen.queryByText('Tu histórico rinde de noche')).not.toBeInTheDocument());
    expect(calls.some(c => c.url.includes('/dismiss-suggestion'))).toBe(true);
    expect(onAccepted).not.toHaveBeenCalled();
  });

  test('activar Auto-tuning muestra el aviso antes de confirmar y guarda vía onChange', () => {
    const onChange = vi.fn();
    render(<StatefulTab initial={DRAFT} onChange={onChange} />);
    const autoTuningSwitch = screen.getByRole('switch', { name: /Auto-tuning/i });
    expect(autoTuningSwitch).not.toBeChecked();
    expect(screen.queryByTestId('auto-tuning-warning')).not.toBeInTheDocument();

    fireEvent.click(autoTuningSwitch);
    expect(screen.getByTestId('auto-tuning-warning')).toBeInTheDocument();
    expect(screen.getByText(/horarios y la mezcla de formatos/i)).toBeInTheDocument();
    expect(screen.getByText(/confianza 0\.8 o más/i)).toBeInTheDocument();
    expect(screen.getByText(/se puede revertir/i)).toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Activar' }));

    expect(onChange).toHaveBeenCalledWith({ auto_tuning_enabled: true });
    expect(autoTuningSwitch).toBeChecked();
    expect(screen.queryByTestId('auto-tuning-warning')).not.toBeInTheDocument();
  });

  test('cancelar el aviso no toca la configuración', () => {
    const { onChange } = renderTab();
    fireEvent.click(screen.getByRole('switch', { name: /Auto-tuning/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));

    expect(screen.queryByTestId('auto-tuning-warning')).not.toBeInTheDocument();
    expect(onChange).not.toHaveBeenCalled();
    expect(calls.some(c => c.method === 'PATCH')).toBe(false);
  });

  test('desactivar Auto-tuning guarda false sin mostrar el aviso de activación', () => {
    const onChange = vi.fn();
    render(<StatefulTab initial={{ ...DRAFT, auto_tuning_enabled: true }} onChange={onChange} />);
    const autoTuningSwitch = screen.getByRole('switch', { name: /Auto-tuning/i });
    expect(autoTuningSwitch).toBeChecked();

    fireEvent.click(autoTuningSwitch);

    expect(onChange).toHaveBeenCalledWith({ auto_tuning_enabled: false });
    expect(autoTuningSwitch).not.toBeChecked();
    expect(screen.queryByTestId('auto-tuning-warning')).not.toBeInTheDocument();
  });

  test('el interruptor sigue al draft (descartar cambios lo devuelve a su valor guardado)', () => {
    const props = { accountId: 7, onChange: vi.fn(), onSuggestionAccepted: vi.fn() };
    const { rerender } = render(<StrategyPublishingTab {...props} draft={{ ...DRAFT, auto_tuning_enabled: true }} />);
    expect(screen.getByRole('switch', { name: /Auto-tuning/i })).toBeChecked();

    rerender(<StrategyPublishingTab {...props} draft={{ ...DRAFT, auto_tuning_enabled: false }} />);
    expect(screen.getByRole('switch', { name: /Auto-tuning/i })).not.toBeChecked();
  });
});
