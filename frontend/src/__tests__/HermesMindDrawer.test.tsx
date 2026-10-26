import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { HermesMindDrawer, type DrawerTarget } from '../components/studio/HermesMindDrawer';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import type { DecisionDetail } from '../components/hermes-mind/shared/types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
  },
  ApiError: class ApiError extends Error {
    detail: string;
    constructor(detail: string) {
      super(detail);
      this.detail = detail;
    }
  },
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    overrideDecision: vi.fn(),
  },
}));

// Mock ExpedienteCard
vi.mock('../components/hermes-mind/expedientes/ExpedienteCard', () => ({
  ExpedienteCard: ({ decision, onSelect }: any) => (
    <div data-testid={`expediente-${decision.id}`} onClick={() => onSelect?.(decision.id)}>
      <span>{decision.rationale}</span>
    </div>
  ),
}));

describe('HermesMindDrawer Component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  const mockDecisionDetail: DecisionDetail = {
    decision: {
      id: 301,
      decision_type: 'rapid_reaction_angle',
      confidence_score: 0.85,
      rationale: 'Ángulo centrado en impacto económico',
      status: 'active',
      created_at: '2026-10-26T10:00:00Z',
      target_label: 'Ángulo',
      applied_rule_labels: ['Tono'],
      tool_args: {
        influences: {
          lessons: [{ id: 1, title: 'Evitar tecnicismos en economía' }],
          directives: [{ id: 2, title: 'Priorizar ganchos cuantitativos' }],
        },
      },
    },
    applied_rules: [
      {
        id: 11,
        rule_type: 'tone',
        rule_text: 'Tono divulgativo y cercano',
        conflicts_with_id: null,
        source_correction_id: null,
        workshop_type: null,
      },
      {
        id: 12,
        rule_type: 'hook',
        rule_text: 'Gancho directo con cifra',
        conflicts_with_id: null,
        source_correction_id: null,
        workshop_type: 'rapid_reaction',
      },
    ],
    post: null,
    proposal: null,
  };

  test('no renderiza nada cuando isOpen es false o target es null', () => {
    const { container, rerender } = render(
      <HermesMindDrawer isOpen={false} onClose={vi.fn()} target={null} />
    );
    expect(container).toBeEmptyDOMElement();

    rerender(
      <HermesMindDrawer
        isOpen={true}
        onClose={vi.fn()}
        target={null}
      />
    );
    expect(container).toBeEmptyDOMElement();
  });

  test('muestra panel de qué falló con mensaje y botón reintentar', () => {
    const onRetry = vi.fn();
    const onClose = vi.fn();
    const target: DrawerTarget = {
      decisionIds: [],
      failure: {
        message: 'Límite de cuota alcanzado',
        stepLabel: 'Producción',
      },
      onRetry,
    };

    render(<HermesMindDrawer isOpen={true} onClose={onClose} target={target} />);

    expect(screen.getByText('Qué falló en «Producción»')).toBeInTheDocument();
    expect(screen.getByText('Límite de cuota alcanzado')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  test('carga y muestra decisiones, confianza, reglas globales y del taller, e influencias', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockDecisionDetail);

    const target: DrawerTarget = {
      decisionIds: [301],
      workshopType: 'rapid_reaction',
      panelOpinion: 'Panel 9/10: Muy claro y relevante',
    };

    render(<HermesMindDrawer isOpen={true} onClose={vi.fn()} target={target} />);

    expect(screen.getByText('Cargando decisiones…')).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByText('Cargando decisiones…')).not.toBeInTheDocument()
    );

    // Confianza y rationale
    expect(screen.getByText('Confianza: 85 %')).toBeInTheDocument();
    expect(screen.getAllByText('Ángulo centrado en impacto económico').length).toBeGreaterThanOrEqual(1);

    // Panel de audiencia
    expect(screen.getByText('Panel 9/10: Muy claro y relevante')).toBeInTheDocument();

    // Reglas aplicadas con distintivos
    expect(screen.getByText('Tono divulgativo y cercano')).toBeInTheDocument();
    expect(screen.getByText('Global')).toBeInTheDocument();
    expect(screen.getByText('Gancho directo con cifra')).toBeInTheDocument();
    expect(screen.getByText('Reacción Rápida')).toBeInTheDocument();

    // Influencias (lecciones y directivas)
    expect(screen.getByText('Evitar tecnicismos en economía')).toBeInTheDocument();
    expect(screen.getByText('Priorizar ganchos cuantitativos')).toBeInTheDocument();
  });

  test('corregir a Hermes registra la corrección y permite regenerar esta pieza', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockDecisionDetail);
    vi.mocked(workshopsApi.overrideDecision).mockResolvedValueOnce({
      decision: { ...mockDecisionDetail.decision, status: 'overridden' },
      rule: { id: 99, rule_text: 'Usar lenguaje más simple' },
    } as any);

    const onRegenerate = vi.fn();
    const onClose = vi.fn();
    const target: DrawerTarget = {
      decisionIds: [301],
      workshopType: 'rapid_reaction',
      onRegenerate,
    };

    render(<HermesMindDrawer isOpen={true} onClose={onClose} target={target} />);

    await waitFor(() =>
      expect(screen.getByText('Confianza: 85 %')).toBeInTheDocument()
    );

    const textarea = screen.getByRole('textbox', { name: /Corrección para Hermes/i });
    fireEvent.change(textarea, { target: { value: 'Usar lenguaje más simple' } });

    fireEvent.click(screen.getByRole('button', { name: 'Corregir a Hermes' }));

    await waitFor(() =>
      expect(workshopsApi.overrideDecision).toHaveBeenCalledWith(
        301,
        'Usar lenguaje más simple',
        'rapid_reaction'
      )
    );

    // Mensaje de éxito y botón de regenerar
    expect(
      screen.getByText(/Corrección registrada como regla del taller Reacción Rápida/i)
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Regenerar esta pieza' }));
    expect(onRegenerate).toHaveBeenCalledWith('Usar lenguaje más simple');
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  test('botón de cerrar llama a onClose', () => {
    const onClose = vi.fn();
    const target: DrawerTarget = { decisionIds: [] };

    render(<HermesMindDrawer isOpen={true} onClose={onClose} target={target} />);

    fireEvent.click(screen.getByRole('button', { name: 'Cerrar' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
