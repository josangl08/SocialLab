import { render, screen } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import { FactoryMind } from '../components/studio/mind/FactoryMind';
import type { DecisionSummary } from '../components/studio/mind/types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

vi.mock('../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn() },
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: { listMindDecisions: vi.fn(), listRules: vi.fn(), getMindContextStats: vi.fn() },
}));

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof RO }).ResizeObserver = RO;

const decision = (id: number, stepKey: string, text: string): DecisionSummary => ({
  id,
  decision_type: 'stories_sequence',
  confidence_score: 0.8,
  rationale: `Razón de ${text}`,
  status: 'active',
  created_at: '2026-11-18T10:00:00Z',
  target_label: text,
  applied_rule_labels: [],
  tool_args: { step_key: stepKey },
});

const renderMind = (failure: React.ComponentProps<typeof FactoryMind>['failure'], decisions: DecisionSummary[]) =>
  render(
    <FactoryMind
      accountId={1}
      factory="daily_stories"
      decisions={decisions}
      rules={[]}
      influences={{ directives: [], lessons: [] }}
      failure={failure}
    />
  );

describe('Mente al abrirla desde «Ver qué falló»', () => {
  test('el aviso nombra el paso que falló y cuándo, además de la causa', () => {
    renderMind(
      { message: 'Gemini no tiene cuota disponible ahora.', step: 'story', stepLabel: 'Secuencia', when: 'hace 20 d' },
      []
    );

    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('Falló en «Secuencia» · hace 20 d');
    expect(alert).toHaveTextContent('Gemini no tiene cuota disponible ahora.');
  });

  test('resalta la última decisión del paso que falló y no las de otros pasos', () => {
    renderMind({ message: 'Gemini ha tardado demasiado en responder.', step: 'story', stepLabel: 'Secuencia' }, [
      decision(2, 'context', 'Contexto elegido'),
      decision(1, 'story', 'Secuencia anterior'),
    ]);

    expect(screen.getByText('Razón de Secuencia anterior').closest('article')).toHaveClass('sel');
    expect(screen.getByText('Razón de Contexto elegido').closest('article')).not.toHaveClass('sel');
  });

  test('sin decisiones de ese paso no resalta nada y el aviso sigue visible', () => {
    renderMind({ message: 'Ha fallado algo que no esperaba.', step: 'story', stepLabel: 'Secuencia' }, [
      decision(2, 'context', 'Contexto elegido'),
    ]);

    expect(screen.getByRole('alert')).toHaveTextContent('Falló en «Secuencia»');
    expect(document.querySelector('article.sel')).toBeNull();
  });
});
