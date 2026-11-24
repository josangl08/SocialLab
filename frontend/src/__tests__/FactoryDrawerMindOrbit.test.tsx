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

describe('FactoryDrawer Mente sin órbita (adversarial: la tarjeta no abre detalle ni flechas)', () => {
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

  test('en la pestaña Mente, pulsar una tarjeta de decisión no ensancha el cajón ni abre ninguna órbita', async () => {
    render(
      <FactoryDrawer
        item={mockItem}
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
        accountId={1}
      />
    );

    fireEvent.click(screen.getByRole('tab', { name: /mente/i }));

    await waitFor(() => {
      expect(screen.getByText('Ángulo centrado en impacto económico')).toBeInTheDocument();
    });

    const firstCard = screen.getByText('Ángulo centrado en impacto económico').closest('.exp');
    expect(firstCard).not.toBeNull();

    const drawer = document.querySelector('.factory-drawer');
    fireEvent.click(firstCard!);

    expect(drawer).not.toHaveClass('factory-drawer--wide');
    expect(firstCard).not.toHaveClass('sel');
    expect(screen.queryByTestId('decision-orbit')).not.toBeInTheDocument();
    expect(screen.queryByText('Estrategia')).not.toBeInTheDocument();
  });

  test('la Mente ya no ofrece flechas Anterior y Siguiente: cada decisión se abre desde su propia tarjeta', async () => {
    render(
      <FactoryDrawer
        item={mockItem}
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
        accountId={1}
      />
    );

    fireEvent.click(screen.getByRole('tab', { name: /mente/i }));

    await waitFor(() => {
      expect(screen.getByText('Ángulo centrado en impacto económico')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Ángulo centrado en impacto económico').closest('.exp')!);

    expect(screen.queryByRole('button', { name: 'Anterior' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Siguiente' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /volver a lista/i })).not.toBeInTheDocument();
  });
});
