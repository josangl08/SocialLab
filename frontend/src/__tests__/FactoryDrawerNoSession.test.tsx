import { render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { workshopsApi } from '../api/workshops';
import type { WorkshopHubItem } from '../types';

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
  },
}));

vi.mock('../components/studio/zones/InputZone', () => ({
  InputZone: () => <div data-testid="input-zone">Zona de Entrada</div>,
}));

vi.mock('../components/studio/zones/FabricationZone', () => ({
  FabricationZone: ({ session }: { session?: { id?: string; substeps?: Array<{ status?: string; decision_ids?: number[] }> } }) => (
    <div data-testid="fabrication-zone">
      <span>Zona de Fabricación</span>
      <span data-testid="fab-session-id">{session?.id}</span>
      <span data-testid="fab-substeps-count">{session?.substeps?.length ?? 0}</span>
    </div>
  ),
}));

vi.mock('../components/studio/zones/ReviewRoom', () => ({
  ReviewRoom: ({ session }: { session?: { id?: string; substeps?: Array<{ status?: string; decision_ids?: number[] }> } }) => (
    <div data-testid="review-room">
      <span>Sala de Revisión</span>
      <span data-testid="review-substeps-count">{session?.substeps?.length ?? 0}</span>
    </div>
  ),
}));

vi.mock('../components/studio/zones/DestinationZone', () => ({
  DestinationZone: () => <div data-testid="destination-zone">Zona de Destino</div>,
}));

describe('FactoryDrawer - sin sesión cargada (getSession pendiente o fallido)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('con sessionId y getSession pendiente: el panel muestra estado de carga y ningún paso aparece como hecho', () => {
    vi.mocked(workshopsApi.getSession).mockReturnValue(new Promise(() => {}));

    const item: WorkshopHubItem = {
      workshop_type: 'rapid_reaction',
      state: 'working',
      session_id: 'sess-pending-1',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };

    const { container } = render(
      <FactoryDrawer item={item} station="fabrication" onClose={vi.fn()} onOpenLine={vi.fn()} />
    );

    // Debe mostrar estado de carga (rol status o indicador textual)
    const loadingStatus = screen.getByRole('status');
    expect(loadingStatus).toBeInTheDocument();
    expect(screen.getByText(/cargando/i)).toBeInTheDocument();

    // Ningún paso del stepper debe aparecer como hecho
    const doneSteps = container.querySelectorAll('.factory-drawer__step--done');
    expect(doneSteps).toHaveLength(0);

    const steps = container.querySelectorAll('.factory-drawer__step');
    expect(steps.length).toBeGreaterThan(0);
    steps.forEach((step) => {
      expect(step).not.toHaveClass('factory-drawer__step--done');
    });
  });

  test('con sessionId y getSession fallido: el panel muestra estado de error y ningún paso aparece como hecho', async () => {
    vi.mocked(workshopsApi.getSession).mockRejectedValue(
      new Error('Error de red al conectar con el servidor')
    );

    const item: WorkshopHubItem = {
      workshop_type: 'rapid_reaction',
      state: 'working',
      session_id: 'sess-failed-1',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };

    const { container } = render(
      <FactoryDrawer item={item} station="fabrication" onClose={vi.fn()} onOpenLine={vi.fn()} />
    );

    // Debe mostrar estado de error accesible
    const alertEl = await screen.findByRole('alert');
    expect(alertEl).toBeInTheDocument();
    expect(screen.getByText(/Error de red al conectar con el servidor|No se pudo cargar la sesión/i)).toBeInTheDocument();

    // Ningún paso del stepper debe aparecer como hecho
    const doneSteps = container.querySelectorAll('.factory-drawer__step--done');
    expect(doneSteps).toHaveLength(0);

    const steps = container.querySelectorAll('.factory-drawer__step');
    expect(steps.length).toBeGreaterThan(0);
    steps.forEach((step) => {
      expect(step).not.toHaveClass('factory-drawer__step--done');
    });
  });

  test('con sessionId pero sin sesión cargada: la Mente no selecciona ninguna decisión automáticamente', async () => {
    vi.mocked(workshopsApi.getSession).mockReturnValue(new Promise(() => {}));
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValue({
      data: [
        {
          id: 100,
          factory: 'rapid_reaction',
          decision_type: 'angle_choice',
          confidence_score: 0.9,
          rationale: 'Elegido por audiencia',
          topic: 'Ángulo principal',
          summary: 'Resumen de decisión 100',
          status: 'auto_applied',
          created_at: '2026-10-26T10:00:00Z',
        },
      ],
      meta: { total: 1, limit: 10 },
    });
    vi.mocked(workshopsApi.getMind).mockResolvedValue({});
    vi.mocked(workshopsApi.listRules).mockResolvedValue([]);

    const onOpenDrawer = vi.fn();
    const item: WorkshopHubItem = {
      workshop_type: 'rapid_reaction',
      state: 'working',
      session_id: 'sess-pending-mind',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };

    render(
      <FactoryDrawer
        item={item}
        station="mind"
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
        onOpenDrawer={onOpenDrawer}
      />
    );

    // En Mente, sin sesión cargada, debe mostrarse la lista general de decisiones recientes
    await waitFor(() => {
      expect(screen.getByText('Decisiones recientes')).toBeInTheDocument();
    });

    // No debe haber ninguna decisión seleccionada (no debe mostrarse el botón Volver a lista ni el detalle de decisión 100)
    expect(screen.queryByRole('button', { name: /volver a lista/i })).not.toBeInTheDocument();

    // No debe llamarse a onOpenDrawer con decisionIds [100] inventado
    expect(onOpenDrawer).not.toHaveBeenCalledWith(
      expect.objectContaining({
        decisionIds: [100],
      })
    );
  });

  test('con sessionId pero sin sesión cargada: no renderiza zonas de fabricación ni revisión con substeps inventados en done ni decision_ids [100]', () => {
    vi.mocked(workshopsApi.getSession).mockReturnValue(new Promise(() => {}));

    const item: WorkshopHubItem = {
      workshop_type: 'rapid_reaction',
      state: 'working',
      session_id: 'sess-pending-zone',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };

    render(
      <FactoryDrawer item={item} station="fabrication" onClose={vi.fn()} onOpenLine={vi.fn()} />
    );

    // La zona de fabricación no debe recibir una sesión falsa con substeps done
    expect(screen.queryByTestId('fabrication-zone')).not.toBeInTheDocument();
  });
});
