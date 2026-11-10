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

describe('FactoryDrawerMindFailureDirect (spec: Fallo en Mente directa sin pasar por "Ver qué falló")', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(workshopsApi.getMind).mockResolvedValue({});
    vi.mocked(workshopsApi.listRules).mockResolvedValue([]);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValue({
      data: [],
      meta: { total: 0, limit: 20 },
    });
  });

  test('abrir el panel directamente en Mente (station="mind") con una sesión con paso en error muestra el mensaje real del fallo y "Reintentar", que reejecuta ese paso', async () => {
    const failedSession: WorkshopSession = {
      id: 'sess-stories-fail-direct',
      account_id: 1,
      workshop_type: 'daily_stories',
      stage: 'fabrication',
      status: 'failed',
      trigger: 'manual',
      input: { topic: 'Stories de lanzamiento' },
      substeps: [
        {
          id: 101,
          session_id: 'sess-stories-fail-direct',
          step_key: 'context',
          position: 1,
          status: 'done',
          payload: {},
          decision_ids: [1001],
          created_at: '2026-11-07T10:00:00Z',
        },
        {
          id: 102,
          session_id: 'sess-stories-fail-direct',
          step_key: 'story',
          position: 2,
          status: 'error',
          payload: { error: 'Timeout generando la historia 2 en Stories' },
          decision_ids: [1002],
          created_at: '2026-11-07T10:01:00Z',
        },
        {
          id: 103,
          session_id: 'sess-stories-fail-direct',
          step_key: 'control',
          position: 3,
          status: 'pending',
          payload: {},
          decision_ids: [],
          created_at: '2026-11-07T10:02:00Z',
        },
      ],
      metadata: {
        failure: {
          step_key: 'story',
          position: 2,
          total: 3,
          message: 'Timeout generando la historia 2 en Stories',
        },
      },
      created_at: '2026-11-07T10:00:00Z',
      updated_at: '2026-11-07T10:02:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(failedSession);
    vi.mocked(workshopsApi.runSubstep).mockResolvedValue({
      id: 102,
      session_id: 'sess-stories-fail-direct',
      step_key: 'story',
      position: 2,
      status: 'running',
      payload: {},
      decision_ids: [],
      created_at: '',
    });

    const item: WorkshopHubItem = {
      workshop_type: 'daily_stories',
      state: 'failed',
      session_id: 'sess-stories-fail-direct',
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

    // Sin pasar por "Ver qué falló", Mente debe mostrar el mensaje real del fallo directamente
    await waitFor(() => {
      expect(screen.getByText('Timeout generando la historia 2 en Stories')).toBeInTheDocument();
    });

    // Muestra "Reintentar" y reejecuta el paso fallido
    const retryBtn = screen.getByRole('button', { name: /reintentar/i });
    expect(retryBtn).toBeInTheDocument();

    fireEvent.click(retryBtn);

    await waitFor(() => {
      expect(workshopsApi.runSubstep).toHaveBeenCalledWith(
        'sess-stories-fail-direct',
        'story',
        expect.anything()
      );
    });
  });

  test('abrir el panel en otra estación y cambiar a Mente pulsando la pestaña muestra el mensaje de fallo y "Reintentar"', async () => {
    const failedSession: WorkshopSession = {
      id: 'sess-rapid-fail-tab',
      account_id: 1,
      workshop_type: 'rapid_reaction',
      stage: 'fabrication',
      status: 'failed',
      trigger: 'manual',
      input: { query: 'Novedades de la semana' },
      substeps: [
        {
          id: 201,
          session_id: 'sess-rapid-fail-tab',
          step_key: 'search',
          position: 1,
          status: 'done',
          payload: {},
          decision_ids: [2001],
          created_at: '2026-11-07T10:00:00Z',
        },
        {
          id: 202,
          session_id: 'sess-rapid-fail-tab',
          step_key: 'angles',
          position: 2,
          status: 'error',
          payload: { error: 'Error de conexión con el proveedor de IA en paso angles' },
          decision_ids: [2002],
          created_at: '2026-11-07T10:01:00Z',
        },
      ],
      metadata: {
        failure: {
          step_key: 'angles',
          position: 2,
          total: 3,
          message: 'Error de conexión con el proveedor de IA en paso angles',
        },
      },
      created_at: '2026-11-07T10:00:00Z',
      updated_at: '2026-11-07T10:02:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(failedSession);
    vi.mocked(workshopsApi.runSubstep).mockResolvedValue({
      id: 202,
      session_id: 'sess-rapid-fail-tab',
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
      session_id: 'sess-rapid-fail-tab',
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

    // Cambiar a la pestaña Mente directamente pulsando la pestaña, sin tocar "Ver qué falló"
    const mindTab = screen.getByRole('tab', { name: /mente/i });
    fireEvent.click(mindTab);

    await waitFor(() => {
      expect(
        screen.getByText('Error de conexión con el proveedor de IA en paso angles')
      ).toBeInTheDocument();
    });

    const retryBtn = screen.getByRole('button', { name: /reintentar/i });
    expect(retryBtn).toBeInTheDocument();

    fireEvent.click(retryBtn);

    await waitFor(() => {
      expect(workshopsApi.runSubstep).toHaveBeenCalledWith(
        'sess-rapid-fail-tab',
        'angles',
        expect.anything()
      );
    });
  });

  test('cuando metadata.failure no está presente pero un subpaso tiene status="error" con mensaje en payload, muestra ese mensaje y permite reintentar ese paso', async () => {
    const failedSubstepSession: WorkshopSession = {
      id: 'sess-editorial-payload-error',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'fabrication',
      status: 'failed',
      trigger: 'manual',
      input: { theme: 'Estrategia de contenidos' },
      substeps: [
        {
          id: 301,
          session_id: 'sess-editorial-payload-error',
          step_key: 'context',
          position: 1,
          status: 'done',
          payload: {},
          decision_ids: [3001],
          created_at: '2026-11-07T10:00:00Z',
        },
        {
          id: 302,
          session_id: 'sess-editorial-payload-error',
          step_key: 'batch',
          position: 2,
          status: 'error',
          payload: { error: 'Fallo al estructurar el lote de publicaciones' },
          decision_ids: [],
          created_at: '2026-11-07T10:01:00Z',
        },
      ],
      metadata: {},
      created_at: '2026-11-07T10:00:00Z',
      updated_at: '2026-11-07T10:02:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(failedSubstepSession);
    vi.mocked(workshopsApi.runSubstep).mockResolvedValue({
      id: 302,
      session_id: 'sess-editorial-payload-error',
      step_key: 'batch',
      position: 2,
      status: 'running',
      payload: {},
      decision_ids: [],
      created_at: '',
    });

    const item: WorkshopHubItem = {
      workshop_type: 'editorial_planner',
      state: 'failed',
      session_id: 'sess-editorial-payload-error',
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
      expect(
        screen.getByText('Fallo al estructurar el lote de publicaciones')
      ).toBeInTheDocument();
    });

    const retryBtn = screen.getByRole('button', { name: /reintentar/i });
    expect(retryBtn).toBeInTheDocument();

    fireEvent.click(retryBtn);

    await waitFor(() => {
      expect(workshopsApi.runSubstep).toHaveBeenCalledWith(
        'sess-editorial-payload-error',
        'batch',
        expect.anything()
      );
    });
  });

  test('sin paso en error ni fallo en la sesión, la pestaña Mente no muestra el bloque de fallo ni "Reintentar"', async () => {
    const okSession: WorkshopSession = {
      id: 'sess-clean',
      account_id: 1,
      workshop_type: 'daily_stories',
      stage: 'destination',
      status: 'ready',
      trigger: 'manual',
      input: { topic: 'Historias listas' },
      substeps: [
        {
          id: 401,
          session_id: 'sess-clean',
          step_key: 'context',
          position: 1,
          status: 'done',
          payload: {},
          decision_ids: [4001],
          created_at: '2026-11-07T10:00:00Z',
        },
        {
          id: 402,
          session_id: 'sess-clean',
          step_key: 'story',
          position: 2,
          status: 'done',
          payload: {},
          decision_ids: [4002],
          created_at: '2026-11-07T10:01:00Z',
        },
      ],
      metadata: {},
      created_at: '2026-11-07T10:00:00Z',
      updated_at: '2026-11-07T10:02:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(okSession);

    const item: WorkshopHubItem = {
      workshop_type: 'daily_stories',
      state: 'ready',
      session_id: 'sess-clean',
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

    // Esperar a que cargue la sesión y verificar que en Mente NO existe el bloque de fallo
    await waitFor(() => {
      expect(workshopsApi.getSession).toHaveBeenCalled();
    });

    // En Mente no debe haber alerta de fallo ni botón Reintentar
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /reintentar/i })).not.toBeInTheDocument();
    expect(workshopsApi.runSubstep).not.toHaveBeenCalled();
  });
});
