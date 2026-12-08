import { renderHook, act } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { useWorkshopSession } from '../components/studio/useWorkshopSession';
import { workshopsApi } from '../api/workshops';
import { ApiError } from '../api/client';
import type { WorkshopSession, WorkshopSubstep } from '../types';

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

describe('useWorkshopSession Hook', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  const baseSession: WorkshopSession = {
    id: 'sess-hook-1',
    account_id: 1,
    workshop_type: 'rapid_reaction',
    stage: 'fabrication',
    status: 'running',
    trigger: 'manual',
    input: { topic: 'Tendencias' },
    substeps: [
      {
        id: 1,
        session_id: 'sess-hook-1',
        step_key: 'extract',
        position: 1,
        status: 'done',
        payload: { summary: 'Tema extraído' },
        decision_ids: [101],
        created_at: '2026-10-26T10:00:00Z',
      },
      {
        id: 2,
        session_id: 'sess-hook-1',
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

  test('carga la sesión inicial y expone loading y session', async () => {
    vi.mocked(workshopsApi.getSession).mockResolvedValueOnce(baseSession);

    const { result } = renderHook(() =>
      useWorkshopSession(1, 'rapid_reaction', 'sess-hook-1')
    );

    expect(result.current.loading).toBe(true);

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.loading).toBe(false);
    expect(result.current.session).toEqual(baseSession);
    expect(result.current.currentStage).toBe('fabrication');
  });

  test('polling de 3 s solo mientras la sesión está en estado running', async () => {
    vi.useFakeTimers();
    vi.mocked(workshopsApi.getSession).mockResolvedValue(baseSession);

    renderHook(() =>
      useWorkshopSession(1, 'rapid_reaction', 'sess-hook-1')
    );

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

  test('un GET de polling más lento que 3 s no se aborta y acaba actualizando el nuevo estado', async () => {
    vi.useFakeTimers();
    vi.mocked(workshopsApi.getSession)
      .mockResolvedValueOnce(baseSession)
      .mockImplementation(
        () => new Promise((resolve) => setTimeout(() => resolve({ ...baseSession, status: 'review' }), 5000))
      );

    const { result } = renderHook(() =>
      useWorkshopSession(1, 'rapid_reaction', 'sess-hook-1')
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10);
    });

    // Tick a los 3 s lanza un GET de 5 s; el tick de los 6 s no lo aborta ni lanza otro
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });
    expect(workshopsApi.getSession).toHaveBeenCalledTimes(2);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2100);
    });
    expect(result.current.session?.status).toBe('review');

    vi.useRealTimers();
  });

  test('puerta: expone gate activa y continueSession envía el payload a workshopsApi.continueWorkshop', async () => {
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

    const { result } = renderHook(() =>
      useWorkshopSession(1, 'rapid_reaction', 'sess-hook-1')
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.gate).toEqual({
      step_key: 'panel',
      position: 3,
      reason: 'Elige el mejor ángulo según el panel de audiencia',
    });

    await act(async () => {
      await result.current.continueSession({ chosen_angle: 1 });
    });

    expect(workshopsApi.continueWorkshop).toHaveBeenCalledWith('sess-hook-1', {
      payload: { chosen_angle: 1 },
    });
    expect(result.current.session?.status).toBe('running');
  });

  test('stale: detecta subpasos stale', async () => {
    const staleSession: WorkshopSession = {
      ...baseSession,
      status: 'paused',
      substeps: [
        {
          id: 1,
          session_id: 'sess-hook-1',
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

    const { result } = renderHook(() =>
      useWorkshopSession(1, 'rapid_reaction', 'sess-hook-1')
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.staleSteps).toHaveLength(1);
    expect(result.current.staleSteps[0].step_key).toBe('extract');
  });

  test('fallo + reintentar: expone failure y retry reejecuta el subpaso fallido', async () => {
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
    vi.mocked(workshopsApi.runSubstep).mockResolvedValue({} as unknown as WorkshopSubstep);

    const { result } = renderHook(() =>
      useWorkshopSession(1, 'rapid_reaction', 'sess-hook-1')
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current.failure).toEqual({
      step_key: 'angles',
      position: 2,
      total: 4,
      message: 'Error en la llamada a Gemini Flash',
    });

    await act(async () => {
      await result.current.retry();
    });

    expect(workshopsApi.runSubstep).toHaveBeenCalledWith('sess-hook-1', 'angles', {
      slot_index: null,
      custom_instructions: null,
    });
  });

  test('descartar sesión: llama a discardWorkshop y deja session en null', async () => {
    vi.mocked(workshopsApi.getSession).mockResolvedValue(baseSession);
    vi.mocked(workshopsApi.discardWorkshop).mockResolvedValue({ status: 'discarded' });

    const { result } = renderHook(() =>
      useWorkshopSession(1, 'rapid_reaction', 'sess-hook-1')
    );

    await act(async () => {
      await Promise.resolve();
    });

    await act(async () => {
      await result.current.discard();
    });

    expect(workshopsApi.discardWorkshop).toHaveBeenCalledWith('sess-hook-1');
    expect(result.current.session).toBeNull();
  });

  test('sin sessionId inicial: start arranca nueva sesión y devuelve la nueva sesión', async () => {
    vi.mocked(workshopsApi.startWorkshop).mockResolvedValue(baseSession);

    const { result } = renderHook(() =>
      useWorkshopSession(1, 'rapid_reaction', null)
    );

    expect(result.current.session).toBeNull();

    let startedSession: WorkshopSession | void = undefined;
    await act(async () => {
      startedSession = await result.current.start({ topic: 'Inteligencia Artificial' });
    });

    expect(workshopsApi.startWorkshop).toHaveBeenCalledWith({
      account_id: 1,
      workshop_type: 'rapid_reaction',
      input: { topic: 'Inteligencia Artificial' },
    });
    expect(startedSession).toEqual(baseSession);
    expect(result.current.session).toEqual(baseSession);
  });

  test('MEDIA_REQUIRED al despachar: guarda los post_ids en missingMedia', async () => {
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

    const { result } = renderHook(() =>
      useWorkshopSession(1, 'rapid_reaction', 'sess-hook-1')
    );

    await act(async () => {
      await Promise.resolve();
    });

    await act(async () => {
      await result.current.dispatch('schedule_optimal');
    });

    expect(result.current.missingMedia).toEqual([501, 503]);
  });

  test('otro error al despachar: se guarda en error y missingMedia queda en null', async () => {
    vi.mocked(workshopsApi.getSession).mockResolvedValue({
      ...baseSession,
      stage: 'destination',
      status: 'ready',
    });
    vi.mocked(workshopsApi.dispatchWorkshop).mockRejectedValue(
      new ApiError(429, 'Cupo de Instagram agotado', { detail: 'Cupo de Instagram agotado' })
    );

    const { result } = renderHook(() =>
      useWorkshopSession(1, 'rapid_reaction', 'sess-hook-1')
    );

    await act(async () => {
      await Promise.resolve();
    });

    await act(async () => {
      await result.current.dispatch('schedule_optimal');
    });

    expect(result.current.error).toBe('Cupo de Instagram agotado');
    expect(result.current.missingMedia).toBeNull();
  });

  test('arrancar y encadenar devuelven la sesión nueva sin navegar', async () => {
    const chainedSession: WorkshopSession = {
      ...baseSession,
      id: 'sess-chained-2',
      workshop_type: 'repurposing_evergreen',
      status: 'running',
    };
    vi.mocked(workshopsApi.startWorkshop).mockResolvedValue(baseSession);
    vi.mocked(workshopsApi.chainToWorkshop).mockResolvedValue(chainedSession);

    const { result } = renderHook(() =>
      useWorkshopSession(1, 'rapid_reaction', null)
    );

    // Arrancar devuelve la nueva sesión
    let started: WorkshopSession | void = undefined;
    await act(async () => {
      started = await result.current.start({ topic: 'Tema nuevo' });
    });
    expect(started).toEqual(baseSession);
    expect(result.current.session?.id).toBe('sess-hook-1');

    // Encadenar devuelve la sesión destino
    let chained: WorkshopSession | void = undefined;
    await act(async () => {
      chained = await result.current.chain('repurposing_evergreen', 0);
    });
    expect(chained).toEqual(chainedSession);
    expect(workshopsApi.chainToWorkshop).toHaveBeenCalledWith('sess-hook-1', 'repurposing_evergreen', 0);
  });
});
