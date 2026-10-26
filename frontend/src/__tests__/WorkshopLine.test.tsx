import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { WorkshopLine } from '../components/studio/WorkshopLine';
import { workshopsApi } from '../api/workshops';
import { ApiError } from '../api/client';
import type { WorkshopSession } from '../types';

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
  },
}));

// Mock child zones that have complex internal logic
vi.mock('../components/studio/zones/InputZone', () => ({
  InputZone: ({ onStart, isLoading }: any) => (
    <div data-testid="input-zone">
      <span>Zona de Entrada</span>
      {onStart && (
        <button
          type="button"
          onClick={() => onStart({ topic: 'Inteligencia Artificial' })}
          disabled={isLoading}
        >
          Iniciar taller
        </button>
      )}
    </div>
  ),
}));

vi.mock('../components/studio/zones/FabricationZone', () => ({
  FabricationZone: ({ onContinue }: any) => (
    <div data-testid="fabrication-zone">
      <span>Zona de Fabricación</span>
      <button type="button" onClick={() => onContinue({ chosen_angle: 1 })}>
        Continuar paso
      </button>
    </div>
  ),
}));

vi.mock('../components/studio/zones/ReviewRoom', () => ({
  ReviewRoom: ({ onApprove }: any) => (
    <div data-testid="review-room">
      <span>Sala de Revisión</span>
      {onApprove && (
        <button type="button" onClick={onApprove}>
          Aprobar
        </button>
      )}
    </div>
  ),
}));

vi.mock('../components/studio/zones/DestinationZone', () => ({
  DestinationZone: ({ onDispatch }: any) => (
    <div data-testid="destination-zone">
      <span>Zona de Destino</span>
      {onDispatch && (
        <button type="button" onClick={() => onDispatch('save_draft')}>
          Despachar
        </button>
      )}
    </div>
  ),
}));

describe('WorkshopLine Component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  const baseSession: WorkshopSession = {
    id: 'sess-line-1',
    account_id: 1,
    workshop_type: 'rapid_reaction',
    stage: 'fabrication',
    status: 'running',
    trigger: 'manual',
    input: { topic: 'Tendencias' },
    substeps: [
      {
        id: 1,
        session_id: 'sess-line-1',
        step_key: 'extract',
        position: 1,
        status: 'done',
        payload: { summary: 'Tema extraído' },
        decision_ids: [101],
        created_at: '2026-10-26T10:00:00Z',
      },
      {
        id: 2,
        session_id: 'sess-line-1',
        step_key: 'angles',
        position: 2,
        status: 'running',
        payload: {},
        decision_ids: [],
        created_at: '2026-10-26T10:00:02Z',
      },
    ],
    metadata: {},
    created_at: '2026-10-26T10:00:00Z',
    updated_at: '2026-10-26T10:00:02Z',
  };

  test('carga la sesión inicial y muestra indicador de carga', async () => {
    vi.mocked(workshopsApi.getSession).mockResolvedValueOnce(baseSession);

    render(
      <WorkshopLine
        accountId={1}
        workshopType="rapid_reaction"
        sessionId="sess-line-1"
        onSessionChange={vi.fn()}
      />
    );

    expect(screen.getByText('Cargando sesión…')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText('Cargando sesión…')).not.toBeInTheDocument());
    expect(screen.getByText('Reacción Rápida')).toBeInTheDocument();
    expect(screen.getByTestId('fabrication-zone')).toBeInTheDocument();
  });

  test('polling cada 3 s mientras la sesión está en estado running', async () => {
    vi.useFakeTimers();
    vi.mocked(workshopsApi.getSession).mockResolvedValue(baseSession);

    render(
      <WorkshopLine
        accountId={1}
        workshopType="rapid_reaction"
        sessionId="sess-line-1"
        onSessionChange={vi.fn()}
      />
    );

    // Initial load
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10);
    });
    expect(workshopsApi.getSession).toHaveBeenCalledTimes(1);

    // After 3000ms: poll 2
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(workshopsApi.getSession).toHaveBeenCalledTimes(2);

    // After another 3000ms: poll 3
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(workshopsApi.getSession).toHaveBeenCalledTimes(3);

    vi.useRealTimers();
  });

  test('muestra banner de puerta activa con motivo y permite continuar', async () => {
    const pausedSession: WorkshopSession = {
      ...baseSession,
      status: 'paused',
      metadata: {
        gate: {
          step_key: 'panel',
          position: 3,
          reason: 'Elige el mejor ángulo según el panel de audiencia',
        },
      },
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(pausedSession);
    vi.mocked(workshopsApi.continueWorkshop).mockResolvedValue({
      ...pausedSession,
      status: 'running',
    });

    render(
      <WorkshopLine
        accountId={1}
        workshopType="rapid_reaction"
        sessionId="sess-line-1"
        onSessionChange={vi.fn()}
      />
    );

    await waitFor(() =>
      expect(screen.getByText(/Requiere tu decisión en/i)).toBeInTheDocument()
    );
    expect(
      screen.getByText(/Elige el mejor ángulo según el panel de audiencia/i)
    ).toBeInTheDocument();

    // Pulsa continuar desde la zona de fabricación
    fireEvent.click(screen.getByText('Continuar paso'));
    await waitFor(() =>
      expect(workshopsApi.continueWorkshop).toHaveBeenCalledWith('sess-line-1', {
        payload: { chosen_angle: 1 },
      })
    );
  });

  test('muestra aviso de stale cuando un subpaso ha quedado desactualizado', async () => {
    const staleSession: WorkshopSession = {
      ...baseSession,
      status: 'paused',
      substeps: [
        {
          id: 1,
          session_id: 'sess-line-1',
          step_key: 'extract',
          position: 1,
          status: 'done',
          payload: { stale: true },
          decision_ids: [],
          created_at: '2026-10-26T10:00:00Z',
        },
      ],
      metadata: {},
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(staleSession);

    render(
      <WorkshopLine
        accountId={1}
        workshopType="rapid_reaction"
        sessionId="sess-line-1"
        onSessionChange={vi.fn()}
      />
    );

    await waitFor(() =>
      expect(screen.getByText(/El concepto ha cambiado; pulsa refrescar para sincronizar/i)).toBeInTheDocument()
    );
  });

  test('muestra banner de fallo con mensaje, botón "Ver qué falló" y "Reintentar"', async () => {
    const failedSession: WorkshopSession = {
      ...baseSession,
      status: 'failed',
      metadata: {
        failure: {
          step_key: 'angles',
          position: 2,
          total: 4,
          message: 'Error en la llamada a Gemini Flash',
        },
      },
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(failedSession);
    vi.mocked(workshopsApi.runSubstep).mockResolvedValue({} as any);

    const onOpenDrawer = vi.fn();

    render(
      <WorkshopLine
        accountId={1}
        workshopType="rapid_reaction"
        sessionId="sess-line-1"
        onSessionChange={vi.fn()}
        onOpenDrawer={onOpenDrawer}
      />
    );

    await waitFor(() =>
      expect(screen.getByText(/Falló en el paso 2 de 4/i)).toBeInTheDocument()
    );

    // Botón "Ver qué falló" abre el drawer con la información del fallo
    fireEvent.click(screen.getByRole('button', { name: /Ver qué falló/i }));
    expect(onOpenDrawer).toHaveBeenCalledWith(
      expect.objectContaining({
        failure: expect.objectContaining({
          message: 'Error en la llamada a Gemini Flash',
        }),
      })
    );

    // Botón "Reintentar" regenera el paso fallido
    fireEvent.click(screen.getByRole('button', { name: /Reintentar/i }));
    await waitFor(() =>
      expect(workshopsApi.runSubstep).toHaveBeenCalledWith('sess-line-1', 'angles', {
        slot_index: null,
        custom_instructions: null,
      })
    );
  });

  test('descartar sesión llama a workshopsApi.discardWorkshop y notifica cambio a null', async () => {
    vi.mocked(workshopsApi.getSession).mockResolvedValue(baseSession);
    vi.mocked(workshopsApi.discardWorkshop).mockResolvedValue({ status: 'discarded' });
    const onSessionChange = vi.fn();

    render(
      <WorkshopLine
        accountId={1}
        workshopType="rapid_reaction"
        sessionId="sess-line-1"
        onSessionChange={onSessionChange}
      />
    );

    await waitFor(() => expect(screen.getByRole('button', { name: 'Descartar' })).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: 'Descartar' }));
    await waitFor(() =>
      expect(workshopsApi.discardWorkshop).toHaveBeenCalledWith('sess-line-1')
    );
    expect(onSessionChange).toHaveBeenCalledWith(null, 'rapid_reaction');
  });

  test('sin sessionId muestra Entrada e iniciar taller arranca nueva sesión', async () => {
    vi.mocked(workshopsApi.startWorkshop).mockResolvedValue(baseSession);
    const onSessionChange = vi.fn();

    render(
      <WorkshopLine
        accountId={1}
        workshopType="rapid_reaction"
        sessionId={null}
        onSessionChange={onSessionChange}
      />
    );

    expect(screen.getByTestId('input-zone')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Iniciar taller' }));

    await waitFor(() =>
      expect(workshopsApi.startWorkshop).toHaveBeenCalledWith({
        account_id: 1,
        workshop_type: 'rapid_reaction',
        input: { topic: 'Inteligencia Artificial' },
      })
    );
    expect(onSessionChange).toHaveBeenCalledWith('sess-line-1', 'rapid_reaction');
  });
  test('MEDIA_REQUIRED al despachar indica qué publicaciones necesitan imagen', async () => {
    const readySession: WorkshopSession = {
      ...baseSession,
      stage: 'destination',
      status: 'ready',
      metadata: { post_ids: [501, 502, 503] },
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(readySession);
    vi.mocked(workshopsApi.dispatchWorkshop).mockRejectedValue(
      new ApiError(422, 'Añade una imagen a las publicaciones antes de programarlas', {
        detail: 'Añade una imagen a las publicaciones antes de programarlas',
        code: 'MEDIA_REQUIRED',
        post_ids: [501, 503],
      })
    );

    render(
      <WorkshopLine
        accountId={1}
        workshopType="rapid_reaction"
        sessionId="sess-line-1"
        onSessionChange={vi.fn()}
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Despachar' }));

    const alert = await screen.findByText(/estas publicaciones necesitan imagen/i);
    expect(alert).toBeInTheDocument();
    expect(screen.getByText('Publicación 1 de 3 (borrador #501)')).toBeInTheDocument();
    expect(screen.getByText('Publicación 3 de 3 (borrador #503)')).toBeInTheDocument();
    expect(screen.queryByText(/borrador #502/)).not.toBeInTheDocument();
    expect(screen.getByText(/vuelve a enviarlas desde aquí, sin duplicarlas/i)).toBeInTheDocument();
  });

  test('otro error al despachar se muestra como error genérico', async () => {
    vi.mocked(workshopsApi.getSession).mockResolvedValue({
      ...baseSession,
      stage: 'destination',
      status: 'ready',
    });
    vi.mocked(workshopsApi.dispatchWorkshop).mockRejectedValue(
      new ApiError(429, 'Cupo de Instagram agotado', { detail: 'Cupo de Instagram agotado' })
    );

    render(
      <WorkshopLine
        accountId={1}
        workshopType="rapid_reaction"
        sessionId="sess-line-1"
        onSessionChange={vi.fn()}
      />
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Despachar' }));

    expect(await screen.findByText('Cupo de Instagram agotado')).toBeInTheDocument();
    expect(screen.queryByText(/necesitan imagen/i)).not.toBeInTheDocument();
  });
});
