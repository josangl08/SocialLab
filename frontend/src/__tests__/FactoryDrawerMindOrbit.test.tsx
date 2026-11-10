import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { workshopsApi } from '../api/workshops';
import type { WorkshopHubItem, WorkshopSession } from '../types';
import type { DecisionSummary } from '../components/studio/mind/types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    getSession: vi.fn(),
    startWorkshop: vi.fn(),
    continueWorkshop: vi.fn(),
    runSubstep: vi.fn(),
    patchSubstep: vi.fn(),
    createReviewComment: vi.fn(),
    dispatchWorkshop: vi.fn(),
    chainToWorkshop: vi.fn(),
    discardWorkshop: vi.fn(),
    listMindDecisions: vi.fn(),
    getMind: vi.fn(),
    listRules: vi.fn(),
    overrideDecision: vi.fn(),
    revertAutoTuning: vi.fn(),
  },
}));

vi.mock('../components/studio/zones/InputZone', () => ({
  InputZone: () => <div data-testid="input-zone">Zona de Entrada</div>,
}));

vi.mock('../components/studio/zones/FabricationZone', () => ({
  FabricationZone: () => <div data-testid="fabrication-zone">Zona de Fabricación</div>,
}));

vi.mock('../components/studio/zones/ReviewRoom', () => ({
  ReviewRoom: () => <div data-testid="review-room">Sala de Revisión</div>,
}));

vi.mock('../components/studio/zones/DestinationZone', () => ({
  DestinationZone: () => <div data-testid="destination-zone">Zona de Destino</div>,
}));

class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof ResizeObserverMock }).ResizeObserver = ResizeObserverMock;

describe('FactoryDrawer Mind Orbit (adversarial: Mente con Órbita montando FactoryDrawer)', () => {
  const mockItem: WorkshopHubItem = {
    workshop_type: 'rapid_reaction',
    state: 'idle',
    session_id: null,
    queue_count: 0,
    stored_count: 0,
    autorun: true,
  };

  const mockDecisions: DecisionSummary[] = [
    {
      id: 501,
      decision_type: 'rapid_reaction_angle',
      confidence_score: 0.85,
      rationale: 'Ángulo centrado en impacto económico',
      status: 'active',
      created_at: '2026-10-27T10:00:00Z',
      target_label: 'Ángulo debate',
      applied_rule_labels: ['Tono directo'],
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
      status: 'active',
      created_at: '2026-10-28T10:00:00Z',
      target_label: 'Horario · 21:00',
      applied_rule_labels: [],
      tool_args: {},
    },
    {
      id: 503,
      decision_type: 'repurposing_selection',
      confidence_score: 0.75,
      rationale: 'Reutilizar infografía previa sobre inflación',
      status: 'active',
      created_at: '2026-10-29T10:00:00Z',
      target_label: 'Post #42',
      applied_rule_labels: [],
      tool_args: {},
    },
  ];

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(workshopsApi.getSession).mockResolvedValue(null as unknown as WorkshopSession);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValue({
      data: mockDecisions,
      meta: { total: mockDecisions.length, limit: 20 },
    } as unknown as { data: DecisionSummary[]; meta: { total: number; limit: number } });
    vi.mocked(workshopsApi.getMind).mockResolvedValue({
      rapid_reaction: {
        influences: {
          directives: [{ id: 'dir-1', title: 'Priorizar ganchos cuantitativos' }],
          lessons: [{ id: 'lesson-1', title: 'Evitar tecnicismos en economía' }],
        },
      },
    });
    vi.mocked(workshopsApi.listRules).mockResolvedValue([]);
  });

  test('en la pestaña Mente, pulsar una tarjeta de decisión ensancha el panel y muestra la Órbita manteniendo la decisión seleccionada (.sel)', async () => {
    render(
      <FactoryDrawer
        item={mockItem}
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
        accountId={1}
      />
    );

    // Ir a la pestaña Mente
    const mindTab = screen.getByRole('tab', { name: /mente/i });
    fireEvent.click(mindTab);

    // Esperar a que se carguen las decisiones
    await waitFor(() => {
      expect(screen.getByText('Ángulo centrado en impacto económico')).toBeInTheDocument();
    });

    const firstCard = screen.getByText('Ángulo centrado en impacto económico').closest('.exp');
    expect(firstCard).not.toBeNull();
    expect(firstCard).not.toHaveClass('sel');

    const drawer = document.querySelector('.factory-drawer');
    expect(drawer).not.toHaveClass('factory-drawer--wide');
    expect(screen.queryByTestId('decision-orbit')).not.toBeInTheDocument();

    // Pulsar la tarjeta de la primera decisión
    fireEvent.click(firstCard!);

    // El drawer debe pasar a ancho
    expect(drawer).toHaveClass('factory-drawer--wide');

    // La tarjeta pulsada debe seguir seleccionada (.sel)
    expect(firstCard).toHaveClass('sel');

    // La Órbita debe mostrarse
    expect(screen.getByTestId('decision-orbit')).toBeInTheDocument();
    expect(screen.getByText('Estrategia')).toBeInTheDocument();
  });

  test('las flechas Anterior y Siguiente cambian de decisión sin perder la Órbita ni la clase .sel', async () => {
    render(
      <FactoryDrawer
        item={mockItem}
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
        accountId={1}
      />
    );

    // Ir a la pestaña Mente
    fireEvent.click(screen.getByRole('tab', { name: /mente/i }));

    // Esperar a que se carguen las decisiones
    await waitFor(() => {
      expect(screen.getByText('Ángulo centrado en impacto económico')).toBeInTheDocument();
    });

    const card1 = screen.getByText('Ángulo centrado en impacto económico').closest('.exp')!;
    const card2 = screen.getByText('Ajuste de horario a 21:00 por mayor tracción').closest('.exp')!;
    const card3 = screen.getByText('Reutilizar infografía previa sobre inflación').closest('.exp')!;

    // Seleccionar la primera decisión
    fireEvent.click(card1);

    expect(screen.getByTestId('decision-orbit')).toBeInTheDocument();
    expect(card1).toHaveClass('sel');

    // En la primera decisión, Anterior debe estar deshabilitado
    const prevBtn = screen.getByRole('button', { name: 'Anterior' });
    const nextBtn = screen.getByRole('button', { name: 'Siguiente' });
    expect(prevBtn).toBeDisabled();
    expect(nextBtn).toBeEnabled();

    // Avanzar a la segunda decisión
    fireEvent.click(nextBtn);

    expect(screen.getByTestId('decision-orbit')).toBeInTheDocument();
    expect(card2).toHaveClass('sel');
    expect(card1).not.toHaveClass('sel');
    expect(prevBtn).toBeEnabled();
    expect(nextBtn).toBeEnabled();

    // Avanzar a la tercera decisión
    fireEvent.click(nextBtn);

    expect(screen.getByTestId('decision-orbit')).toBeInTheDocument();
    expect(card3).toHaveClass('sel');
    expect(card2).not.toHaveClass('sel');
    expect(prevBtn).toBeEnabled();
    expect(nextBtn).toBeDisabled();

    // Retroceder a la segunda decisión
    fireEvent.click(prevBtn);

    expect(screen.getByTestId('decision-orbit')).toBeInTheDocument();
    expect(card2).toHaveClass('sel');
    expect(card3).not.toHaveClass('sel');
  });
});
