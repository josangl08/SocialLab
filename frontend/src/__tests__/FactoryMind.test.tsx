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

  test('lista decisiones de la fábrica, filtros por tipo y selector Decisiones | Contexto', async () => {
    render(
      <FactoryMind
        accountId={1}
        factory="rapid_reaction"
        decisions={mockDecisions}
        rules={mockRules}
        influences={mockInfluences}
      />
    );

    // Lista de decisiones
    expect(screen.getByText('Ángulo centrado en impacto económico')).toBeInTheDocument();
    expect(screen.getByText('Ajuste de horario a 21:00 por mayor tracción')).toBeInTheDocument();

    // Selector Decisiones | Contexto y filtros por tipo de decisión
    expect(screen.getByRole('button', { name: /^Decisiones$/i })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: /^Contexto$/i })).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByRole('button', { name: /Todas/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Eligió/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Sugirió/i })).toBeInTheDocument();

    // Cambiar a vista Contexto muestra las secciones del glosario
    fireEvent.click(screen.getByRole('button', { name: /^Contexto$/i }));
    expect(screen.getByRole('heading', { name: /^Investigaciones$/i })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /^Lecciones$/i })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /^Correcciones$/i })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /^Siempre presentes$/i })).toBeInTheDocument();
  });

  test('pulsar una decisión ya no abre la órbita ni las flechas ← / →: el contexto se ve en «Ver por qué»', async () => {
    render(
      <FactoryMind
        accountId={1}
        factory="rapid_reaction"
        decisions={mockDecisions}
        rules={mockRules}
        influences={mockInfluences}
      />
    );

    fireEvent.click(screen.getByText('Ángulo centrado en impacto económico'));

    expect(screen.queryByTestId('decision-orbit')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^siguiente$|^anterior$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /volver a lista/i })).not.toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /ver por qué/i }).length).toBeGreaterThan(0);
  });

  test('corregir a Billy guarda regla del taller y ofrece regenerar pieza', async () => {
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
        onRegeneratePiece={mockOnRegenerate}
      />
    );

    // «Ver razón» apunta a la decisión: su «Ver por qué» sale abierto y el botón abre el visor con la corrección
    fireEvent.click(await screen.findByRole('button', { name: /esto no era lo esperado/i }));
    const correctInput = await screen.findByPlaceholderText(/escribe qué corregir|corrección/i);
    fireEvent.change(correctInput, { target: { value: 'Más cercanía en la apertura' } });
    const correctBtns = screen.getAllByRole('button', { name: /^corregir a Billy$/i });
    fireEvent.click(correctBtns[correctBtns.length - 1]);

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

  test('corregir una decisión anterior al registro abre el visor con el aviso «Contexto no registrado» y sin pestañas de grupo', async () => {
    render(
      <FactoryMind
        accountId={1}
        factory="rapid_reaction"
        decisions={mockDecisions}
        rules={mockRules}
        influences={mockInfluences}
        selectedDecisionId={501}
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: /esto no era lo esperado/i }));

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(/contexto no registrado/i);
    expect(dialog).not.toHaveTextContent(/sin texto registrado para este grupo/i);
    expect(screen.queryByRole('tab')).not.toBeInTheDocument();
    expect(await screen.findByPlaceholderText(/escribe qué corregir/i)).toBeInTheDocument();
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
