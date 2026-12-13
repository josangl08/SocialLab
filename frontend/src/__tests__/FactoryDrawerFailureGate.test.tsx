import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { workshopsApi } from '../api/workshops';
import type { WorkshopHubItem, WorkshopSession } from '../types';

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

describe('FactoryDrawerFailureGate (spec: Fallo - compuerta vs error real)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(workshopsApi.getMind).mockResolvedValue({});
    vi.mocked(workshopsApi.listRules).mockResolvedValue([]);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValue({
      data: [],
      meta: { total: 0, limit: 20 },
    });
  });

  test('sesión needs_review parada en decisión (gate) sin pasos en error: ni cabecera ni pestaña Fábrica muestran "Ver qué falló", y Mente no muestra bloque de fallo ni "Reintentar"', async () => {
    const gateSession: WorkshopSession = {
      id: 'sess-rapid-gate',
      account_id: 1,
      workshop_type: 'rapid_reaction',
      stage: 'fabrication',
      status: 'needs_review',
      trigger: 'manual',
      input: { query: 'Tendencias IA' },
      substeps: [
        {
          id: 101,
          session_id: 'sess-rapid-gate',
          step_key: 'search',
          position: 1,
          status: 'done',
          payload: { brief: 'Tendencias detectadas' },
          decision_ids: [1001],
          created_at: '2026-11-08T10:00:00Z',
        },
        {
          id: 102,
          session_id: 'sess-rapid-gate',
          step_key: 'angles',
          position: 2,
          status: 'done',
          payload: { angles: [{ angle: 'Educativo' }, { angle: 'Polémico' }] },
          decision_ids: [1002],
          created_at: '2026-11-08T10:01:00Z',
        },
        {
          id: 103,
          session_id: 'sess-rapid-gate',
          step_key: 'panel',
          position: 3,
          status: 'needs_review',
          payload: { proposals: [{ score: 8.5 }] },
          decision_ids: [],
          created_at: '2026-11-08T10:02:00Z',
        },
      ],
      metadata: {
        gate: {
          step_key: 'panel',
          reason: 'Elige la mejor propuesta del panel de audiencia',
        },
      },
      created_at: '2026-11-08T10:00:00Z',
      updated_at: '2026-11-08T10:02:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(gateSession);

    const item: WorkshopHubItem = {
      workshop_type: 'rapid_reaction',
      state: 'needs_review',
      session_id: 'sess-rapid-gate',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    };

    render(
      <FactoryDrawer
        item={item}
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
      />
    );

    // Esperar a que la sesión cargue
    await waitFor(() => {
      expect(screen.getByText(/requiere tu decisión/i)).toBeInTheDocument();
    });

    // En una compuerta sana sin fallo, NI la cabecera NI la pestaña Fábrica deben mostrar "Ver qué falló"
    expect(screen.queryByRole('button', { name: /ver qué falló/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/ojo: algo falló|algo falló|falló hace/i)).not.toBeInTheDocument();

    // Cambiar a la pestaña Mente
    const mindTab = screen.getByRole('tab', { name: /mente/i });
    fireEvent.click(mindTab);

    await waitFor(() => {
      expect(workshopsApi.listMindDecisions).toHaveBeenCalled();
    });

    // En Mente no debe haber bloque de fallo genérico ni botón Reintentar (no se puede reejecutar un paso sano)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /reintentar/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/error al fabricar este paso/i)).not.toBeInTheDocument();
  });

  test('sesión needs_review parada en decisión abierta directamente en station="mind": no muestra bloque de fallo ni "Reintentar"', async () => {
    const gateSession: WorkshopSession = {
      id: 'sess-stories-gate',
      account_id: 1,
      workshop_type: 'daily_stories',
      stage: 'fabrication',
      status: 'needs_review',
      trigger: 'manual',
      input: { topic: 'Historias del día' },
      substeps: [
        {
          id: 201,
          session_id: 'sess-stories-gate',
          step_key: 'context',
          position: 1,
          status: 'done',
          payload: {},
          decision_ids: [2001],
          created_at: '2026-11-08T10:00:00Z',
        },
        {
          id: 202,
          session_id: 'sess-stories-gate',
          step_key: 'story',
          position: 2,
          status: 'needs_review',
          payload: { draft: 'Borrador 1' },
          decision_ids: [],
          created_at: '2026-11-08T10:01:00Z',
        },
      ],
      metadata: {
        gate: {
          step_key: 'story',
          reason: 'Confirma la estructura de las historias',
        },
      },
      created_at: '2026-11-08T10:00:00Z',
      updated_at: '2026-11-08T10:01:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(gateSession);

    const item: WorkshopHubItem = {
      workshop_type: 'daily_stories',
      state: 'needs_review',
      session_id: 'sess-stories-gate',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    };

    render(
      <FactoryDrawer
        item={item}
        station="mind"
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(workshopsApi.getSession).toHaveBeenCalled();
    });

    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /reintentar/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/error al fabricar este paso/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /ver qué falló/i })).not.toBeInTheDocument();
  });

  test('sesión con un paso en error muestra un ÚNICO botón "Ver qué falló" y al pulsarlo lleva a Mente con "Reintentar"', async () => {
    const errorSession: WorkshopSession = {
      id: 'sess-rapid-err',
      account_id: 1,
      workshop_type: 'rapid_reaction',
      stage: 'fabrication',
      status: 'failed',
      trigger: 'manual',
      input: { query: 'Noticias urgentes' },
      substeps: [
        {
          id: 301,
          session_id: 'sess-rapid-err',
          step_key: 'search',
          position: 1,
          status: 'done',
          payload: {},
          decision_ids: [3001],
          created_at: '2026-11-08T10:00:00Z',
        },
        {
          id: 302,
          session_id: 'sess-rapid-err',
          step_key: 'angles',
          position: 2,
          status: 'error',
          payload: { error: 'Error de API al generar ángulos' },
          decision_ids: [],
          created_at: '2026-11-08T10:01:00Z',
        },
      ],
      metadata: {},
      created_at: '2026-11-08T10:00:00Z',
      updated_at: '2026-11-08T10:01:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(errorSession);
    vi.mocked(workshopsApi.runSubstep).mockResolvedValue({
      id: 302,
      session_id: 'sess-rapid-err',
      step_key: 'angles',
      position: 2,
      status: 'running',
      payload: {},
      decision_ids: [],
      created_at: '',
    });

    const item: WorkshopHubItem = {
      workshop_type: 'rapid_reaction',
      state: 'failed',
      session_id: 'sess-rapid-err',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    };

    render(
      <FactoryDrawer
        item={item}
        onClose={vi.fn()}
        onOpenLine={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/algo falló|Falló hace/i)).toBeInTheDocument();
    });

    // Debe existir un ÚNICO botón "Ver qué falló" (no duplicado en cabecera y pestaña Fábrica)
    const failureButtons = screen.getAllByRole('button', { name: /ver qué falló/i });
    expect(failureButtons).toHaveLength(1);

    // Pulsar el único botón "Ver qué falló"
    fireEvent.click(failureButtons[0]);

    // Lleva a la pestaña Mente mostrando el error real y botón Reintentar
    await waitFor(() => {
      expect(screen.getByText('Error de API al generar ángulos')).toBeInTheDocument();
    });

    const retryBtn = screen.getByRole('button', { name: /reintentar/i });
    expect(retryBtn).toBeInTheDocument();

    fireEvent.click(retryBtn);

    await waitFor(() => {
      expect(workshopsApi.runSubstep).toHaveBeenCalledWith(
        'sess-rapid-err',
        'angles',
        expect.anything()
      );
    });
  });
});
