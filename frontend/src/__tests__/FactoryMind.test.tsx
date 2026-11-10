import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryMind } from '../components/studio/mind/FactoryMind';
import type { DecisionSummary } from '../components/studio/mind/types';
import { workshopsApi } from '../api/workshops';
import { apiClient, ApiError } from '../api/client';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
  },
  ApiError: class ApiError extends Error {
    detail: string;
    status: number;
    constructor(status: number, detail: string) {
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
    regeneratePieceWithComment: vi.fn(),
  },
}));

// Mock ResizeObserver for charts / orbit
class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof RO }).ResizeObserver = RO;

describe('FactoryMind Component (AD-17)', () => {
  const mockOnWidthChange = vi.fn();
  const mockOnRegenerate = vi.fn();

  const mockDecisions: (DecisionSummary & { applied_rule_ids?: string[] })[] = [
    {
      id: 501,
      decision_type: 'rapid_reaction_angle',
      confidence_score: 0.85,
      rationale: 'Ángulo centrado en impacto económico',
      status: 'active',
      created_at: '2026-10-27T10:00:00Z',
      target_label: 'Ángulo debate',
      applied_rule_labels: ['Tono directo'],
      applied_rule_ids: ['rule-1'],
      tool_args: {
        influences: {
          lessons: ['lesson-1'],
          directives: ['dir-1'],
        },
      },
    },
    {
      id: 502,
      decision_type: 'suggest_schedule_change',
      confidence_score: 0.9,
      rationale: 'Ajuste de horario a 21:00 por mayor tracción',
      status: 'auto_applied',
      created_at: '2026-10-28T10:00:00Z',
      target_label: 'Horario · 21:00',
      applied_rule_labels: [],
      tool_args: {},
      previous_value: { best_times: ['10:00'] },
    },
  ];

  const mockRules = [
    {
      id: 'rule-1',
      rule_text: 'Ganchos de menos de 10 palabras',
      rule_type: 'hook',
      workshop_type: 'rapid_reaction',
      is_active: true,
    },
  ];

  const mockInfluences = {
    directives: [{ id: 'dir-1', title: 'Priorizar ganchos cuantitativos' }],
    lessons: [{ id: 'lesson-1', title: 'Evitar tecnicismos en economía' }],
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('lista decisiones de la fábrica, reglas aprendidas con desactivar e influencias', async () => {
    render(
      <FactoryMind
        accountId={1}
        factory="rapid_reaction"
        decisions={mockDecisions}
        rules={mockRules}
        influences={mockInfluences}
        onWidthChange={mockOnWidthChange}
      />
    );

    // Lista de decisiones
    expect(screen.getByText('Ángulo centrado en impacto económico')).toBeInTheDocument();
    expect(screen.getByText('Ajuste de horario a 21:00 por mayor tracción')).toBeInTheDocument();

    // Reglas aprendidas en esta fábrica
    expect(screen.getByText('Ganchos de menos de 10 palabras')).toBeInTheDocument();
    const deactivateBtn = screen.getByRole('button', { name: /desactivar/i });
    expect(deactivateBtn).toBeInTheDocument();

    // Influencias
    expect(screen.getByText('Priorizar ganchos cuantitativos')).toBeInTheDocument();
    expect(screen.getByText('Evitar tecnicismos en economía')).toBeInTheDocument();

    // Desactivar regla
    fireEvent.click(deactivateBtn);
    await waitFor(() => {
      expect(apiClient.patch).toHaveBeenCalledWith(
        expect.stringContaining('/rules/rule-1'),
        expect.objectContaining({ is_active: false })
      );
    });
  });

  test('abrir una decisión ensancha el panel y pinta DecisionOrbit con navegación ← / →', async () => {
    render(
      <FactoryMind
        accountId={1}
        factory="rapid_reaction"
        decisions={mockDecisions}
        rules={mockRules}
        influences={mockInfluences}
        onWidthChange={mockOnWidthChange}
      />
    );

    // Pulsar primera decisión
    fireEvent.click(screen.getByText('Ángulo centrado en impacto económico'));

    // Ensancha el panel
    expect(mockOnWidthChange).toHaveBeenCalledWith('wide');

    // Muestra DecisionOrbit
    expect(screen.getByTestId('decision-orbit')).toBeInTheDocument();

    // Botones de navegación ← / →
    const nextBtn = screen.getByRole('button', { name: /siguiente|→/i });
    const prevBtn = screen.getByRole('button', { name: /anterior|←/i });
    expect(nextBtn).toBeInTheDocument();
    expect(prevBtn).toBeInTheDocument();

    // Pasar a la siguiente decisión
    fireEvent.click(nextBtn);
    expect(screen.getByText('Ajuste de horario a 21:00 por mayor tracción')).toBeInTheDocument();
  });

  test('corregir a Hermes guarda regla del taller y ofrece regenerar pieza', async () => {
    vi.mocked(workshopsApi.overrideDecision).mockResolvedValue({
      id: 501,
      status: 'overridden',
      learned_rule: 'Más cercanía en la apertura',
    } as never);

    render(
      <FactoryMind
        accountId={1}
        factory="rapid_reaction"
        decisions={mockDecisions}
        rules={mockRules}
        influences={mockInfluences}
        selectedDecisionId={501}
        onWidthChange={mockOnWidthChange}
        onRegeneratePiece={mockOnRegenerate}
      />
    );

    const correctInput = screen.getByPlaceholderText(/escribe qué corregir|corrección/i);
    fireEvent.change(correctInput, { target: { value: 'Más cercanía en la apertura' } });
    fireEvent.click(screen.getByRole('button', { name: /corregir a hermes|enviar corrección/i }));

    await waitFor(() => {
      expect(workshopsApi.overrideDecision).toHaveBeenCalledWith(
        501,
        expect.objectContaining({
          user_message: 'Más cercanía en la apertura',
          workshop_type: 'rapid_reaction',
        })
      );
    });

    // Ofrece botón de Regenerar pieza con la regla aprendida
    const regenBtn = await screen.findByRole('button', { name: /regenerar esta pieza/i });
    fireEvent.click(regenBtn);
    expect(mockOnRegenerate).toHaveBeenCalledWith(501);
  });

  test('decisión auto_applied muestra Revertir y gestiona el error 409 con explicación', async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(409, 'La configuración cambió después del ajuste automático; revísala a mano')
    );

    render(
      <FactoryMind
        accountId={1}
        factory="rapid_reaction"
        decisions={mockDecisions}
        rules={mockRules}
        influences={mockInfluences}
        selectedDecisionId={502}
        onWidthChange={mockOnWidthChange}
      />
    );

    // Muestra Revertir en vez de corregir
    const revertBtn = screen.getByRole('button', { name: /revertir/i });
    expect(revertBtn).toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/escribe qué corregir/i)).not.toBeInTheDocument();

    fireEvent.click(revertBtn);

    // Explica el error 409
    await waitFor(() => {
      expect(
        screen.getByText(/la configuración cambió después del ajuste automático; revísala a mano/i)
      ).toBeInTheDocument();
    });
  });
});
