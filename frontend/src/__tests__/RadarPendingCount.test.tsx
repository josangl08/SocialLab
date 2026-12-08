import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import HermesStudioPage from '../components/studio/HermesStudioPage';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import { telegramApi } from '../api/telegram';
import type { FactoryMindSummary, InstagramAccount, RadarRecommendation, WorkshopHubItem } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
  },
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    listWorkshops: vi.fn(),
    getPerformanceInsights: vi.fn(),
    getMind: vi.fn(),
    listMindDecisions: vi.fn(),
    listRules: vi.fn(),
    getSession: vi.fn(),
    startWorkshop: vi.fn(),
    continueWorkshop: vi.fn(),
    runSubstep: vi.fn(),
    patchSubstep: vi.fn(),
    createReviewComment: vi.fn(),
    dispatchWorkshop: vi.fn(),
    chainToWorkshop: vi.fn(),
    discardWorkshop: vi.fn(),
    setAutorun: vi.fn(),
    withdrawRadarRecommendation: vi.fn(),
    dismissPerformanceInsight: vi.fn(),
    revertAutoTuning: vi.fn(),
    overrideDecision: vi.fn(),
    deactivateRule: vi.fn(),
    refreshRadar: vi.fn(),
    getQueue: vi.fn(),
    patchQueue: vi.fn(),
    listRadarRecommendations: vi.fn(),
    approveRadarRecommendation: vi.fn(),
  },
}));

vi.mock('../api/telegram', () => ({
  telegramApi: {
    getSettings: vi.fn(),
    patchSettings: vi.fn(),
    generateLinkToken: vi.fn(),
    unlinkAccount: vi.fn(),
  },
}));

vi.mock('../components/studio/ContentStudio', () => ({
  default: () => <div data-testid="content-studio">Content Studio</div>,
}));

class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof ResizeObserverMock }).ResizeObserver = ResizeObserverMock;

describe('RadarPendingCount (spec: Recuento de recomendaciones pendientes del Radar)', () => {
  const mockItems: WorkshopHubItem[] = [
    {
      workshop_type: 'editorial_planner',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'rapid_reaction',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'daily_stories',
      state: 'idle',
      summary: 'Stories.',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'repurposing_evergreen',
      state: 'idle',
      summary: 'Reciclaje.',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'radar_intelligence',
      state: 'idle',
      summary: 'Directivas guardadas',
      session_id: null,
      queue_count: 0,
      stored_count: 3,
      autorun: true,
    },
  ];

  const account7: InstagramAccount = {
    id: 7,
    username: 'josangel08',
    account_name: 'José Ángel',
    profile_picture_url: '',
    is_active: true,
    expires_at: '',
  };

  const createMockRecommendation = (
    id: number,
    overrides?: Partial<RadarRecommendation>
  ): RadarRecommendation => ({
    id,
    account_id: 7,
    insight_type: 'algorithm_directive',
    insight_key: `rec-${id}`,
    title: `Recomendación ${id}`,
    summary: `Resumen de recomendación ${id}`,
    status: 'pending',
    category: 'formatos',
    fit: 'encaja',
    fit_reason: 'Encaja con la audiencia',
    action: { type: 'context' },
    created_at: '2026-11-01T10:00:00Z',
    ...overrides,
  });

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/instagram/accounts') {
        return Promise.resolve([account7]);
      }
      return Promise.resolve([]);
    });
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);
    vi.mocked(workshopsApi.getMind).mockResolvedValue({} as Record<string, FactoryMindSummary>);
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValue({
      data: [],
      meta: { total: 0, limit: 20 },
    });
    vi.mocked(workshopsApi.listRules).mockResolvedValue([]);
    vi.mocked(telegramApi.getSettings).mockResolvedValue({
      briefing: { enabled: true, hour: 9 },
      notify_status: true,
      notify_reconnect: true,
      review_mode: {},
    });
  });

  test('con N recomendaciones del Radar en pending (11), la estación de Revisión en la Planta dice "11 recomendaciones" y el bloque "¿Tienes algo que hacer?" del panel no dice "Nada pendiente"', async () => {
    const elevenPending = Array.from({ length: 11 }, (_, i) =>
      createMockRecommendation(i + 1)
    );
    vi.mocked(workshopsApi.listRadarRecommendations).mockResolvedValue(elevenPending);

    render(
      <MemoryRouter initialEntries={['/studio?workshop=radar_intelligence']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    // Debe pedir las recomendaciones pendientes del Radar para la cuenta activa
    await waitFor(() => {
      expect(workshopsApi.listRadarRecommendations).toHaveBeenCalledWith(7, 'pending');
    });

    // La estación de Revisión del Radar en la Planta dice "11 recomendaciones"
    const reviewStation = await screen.findByRole('button', {
      name: 'Estación Revisión de Radar',
    });
    expect(reviewStation).toHaveTextContent('11 recomendaciones');

    // El bloque "¿Tienes algo que hacer?" del panel del Radar NO dice "Nada pendiente"
    const todoSection = await screen.findByRole('region', {
      name: '¿Tienes algo que hacer?',
    });
    expect(todoSection).not.toHaveTextContent('Nada pendiente');
  });

  test('con 0 recomendaciones del Radar en pending, la estación de Revisión en la Planta dice "0 recomendaciones" y el bloque "¿Tienes algo que hacer?" del panel dice "Nada pendiente"', async () => {
    vi.mocked(workshopsApi.listRadarRecommendations).mockResolvedValue([]);

    render(
      <MemoryRouter initialEntries={['/studio?workshop=radar_intelligence']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.listRadarRecommendations).toHaveBeenCalledWith(7, 'pending');
    });

    // La estación de Revisión del Radar en la Planta dice "0 recomendaciones"
    const reviewStation = await screen.findByRole('button', {
      name: 'Estación Revisión de Radar',
    });
    expect(reviewStation).toHaveTextContent('0 recomendaciones');

    // El bloque "¿Tienes algo que hacer?" del panel del Radar dice "Nada pendiente"
    const todoSection = await screen.findByRole('region', {
      name: '¿Tienes algo que hacer?',
    });
    expect(todoSection).toHaveTextContent('Nada pendiente');
  });

  test('caso límite singular: con 1 recomendación del Radar en pending, la estación de Revisión dice "1 recomendación" y el bloque no dice "Nada pendiente"', async () => {
    const singlePending = [createMockRecommendation(1)];
    vi.mocked(workshopsApi.listRadarRecommendations).mockResolvedValue(singlePending);

    render(
      <MemoryRouter initialEntries={['/studio?workshop=radar_intelligence']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.listRadarRecommendations).toHaveBeenCalledWith(7, 'pending');
    });

    // La estación de Revisión del Radar en la Planta dice "1 recomendación" (singular)
    const reviewStation = await screen.findByRole('button', {
      name: 'Estación Revisión de Radar',
    });
    expect(reviewStation).toHaveTextContent('1 recomendación');

    // El bloque "¿Tienes algo que hacer?" del panel del Radar NO dice "Nada pendiente"
    const todoSection = await screen.findByRole('region', {
      name: '¿Tienes algo que hacer?',
    });
    expect(todoSection).not.toHaveTextContent('Nada pendiente');
  });

  test('adversarial: una única petición de recomendaciones por cuenta, sin repetirla por fila', async () => {
    vi.mocked(workshopsApi.listRadarRecommendations).mockResolvedValue([]);

    render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.listRadarRecommendations).toHaveBeenCalledWith(7, 'pending');
    });

    // No debe llamarse 5 veces (una por cada fila de mockItems)
    expect(workshopsApi.listRadarRecommendations).toHaveBeenCalledTimes(1);
  });
});
