import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryMind } from '../components/studio/mind/FactoryMind';
import { apiClient } from '../api/client';

/**
 * Spec hermes-mind "Suggestions Visible Alongside Decisions" y performance-learning
 * "Reversión de Ajustes Automáticos" en la pestaña Mente de una fábrica:
 *  - sugerencia, ajuste automático y decisión ejecutada llevan badges distintos;
 *  - una sugerencia no ofrece corregir (no hay acción real que deshacer);
 *  - tras revertir, el ajuste queda marcado como revertido y no se puede revertir otra vez.
 */

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
  },
  ApiError: class ApiError extends Error {
    detail: string;
    status: number;
    constructor(detail: string, status = 400) {
      super(detail);
      this.detail = detail;
      this.status = status;
    }
  },
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    getMind: vi.fn(),
    listMindDecisions: vi.fn(),
    overrideDecision: vi.fn(),
  },
}));

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof RO }).ResizeObserver = RO;

const base = {
  confidence_score: 0.9,
  applied_rule_labels: [],
  created_at: '2026-10-28T10:00:00Z',
  tool_args: {},
};

const decisions = [
  { ...base, id: 601, decision_type: 'supabase_create_post', rationale: 'Post creado para el jueves', status: 'active' },
  { ...base, id: 602, decision_type: 'suggest_mix_change', rationale: 'Más carruseles esta semana', status: 'suggested' },
  {
    ...base,
    id: 603,
    decision_type: 'suggest_schedule_change',
    rationale: 'Horario movido a las 21:00',
    status: 'auto_applied',
    previous_value: { best_times: ['10:00'] },
  },
] as const;

const renderMind = (selectedDecisionId?: number) =>
  render(
    <FactoryMind
      accountId={1}
      factory="learning"
      decisions={decisions.map((d) => ({ ...d }))}
      rules={[]}
      influences={{ directives: [], lessons: [] }}
      selectedDecisionId={selectedDecisionId}
    />
  );

const cardOf = (text: string) => {
  const card = screen.getByText(text).closest('article');
  if (!card) throw new Error(`Sin tarjeta para "${text}"`);
  return card;
};

describe('FactoryMind — estados de decisiones, sugerencias y ajustes', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('sugerencia, ajuste automático y decisión ejecutada llevan badges distintos en la lista', () => {
    renderMind();

    const active = cardOf('Post creado para el jueves').querySelector('.hm-badge');
    const suggested = cardOf('Más carruseles esta semana').querySelector('.hm-badge');
    const auto = cardOf('Horario movido a las 21:00').querySelector('.hm-badge');

    expect(active).toHaveTextContent('registrada');
    expect(suggested).toHaveTextContent('sugerencia');
    expect(auto).toHaveTextContent('auto-aplicada');

    const classes = [active, suggested, auto].map((b) => b?.className);
    expect(new Set(classes).size).toBe(3);
  });

  test('una sugerencia no ofrece corregir a Hermes ni revertir', () => {
    renderMind(602);

    expect(screen.queryByPlaceholderText(/escribe qué corregir/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /corregir a hermes/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^revertir$/i })).not.toBeInTheDocument();
  });

  test('una decisión ejecutada sigue ofreciendo corregir a Hermes', () => {
    renderMind(601);

    expect(screen.getByRole('button', { name: /corregir a hermes/i })).toBeInTheDocument();
  });

  test('tras revertir, el ajuste queda revertido y no se puede revertir otra vez', async () => {
    vi.mocked(apiClient.post).mockResolvedValueOnce({ reverted: true, restored_value: ['10:00'] });
    renderMind(603);

    fireEvent.click(screen.getByRole('button', { name: /^revertir$/i }));

    await waitFor(() => {
      expect(screen.getByText(/ajuste revertido/i)).toBeInTheDocument();
    });
    expect(apiClient.post).toHaveBeenCalledTimes(1);
    expect(apiClient.post).toHaveBeenCalledWith(
      expect.stringContaining('/api/agent/decisions/603/revert-auto-tuning'),
      expect.anything()
    );
    expect(screen.queryByRole('button', { name: /^revertir$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /corregir a hermes/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /volver a lista/i }));
    expect(cardOf('Horario movido a las 21:00').querySelector('.hm-badge')).toHaveTextContent('revertida');
  });
});
