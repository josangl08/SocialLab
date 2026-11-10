import { render, screen, waitFor, act, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import HermesStudioPage from '../components/studio/HermesStudioPage';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import { telegramApi } from '../api/telegram';
import type { FactoryMindSummary, InstagramAccount, WorkshopHubItem } from '../types';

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

describe('HermesStudioPagePlantMind (spec: Hermes Mind Contextual en la Planta)', () => {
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
      summary: 'Radar.',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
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

  const mockMindData: Record<string, FactoryMindSummary> = {
    editorial_planner: {
      latest: {
        decision_id: 101,
        verb: 'Planificó',
        decision_type: 'plan_week',
        confidence: 0.85,
        created_at: '2026-10-28T10:00:00Z',
      },
      influences: {
        directives: [10],
        lessons: [20],
        rules: [30],
      },
      influence_counts: { directive: 2, lesson: 1 },
      rule_count: 2,
      edited_posts_of: [],
    },
    rapid_reaction: {
      latest: null,
      influences: { directives: [], lessons: [], rules: [] },
      rule_count: 0,
      edited_posts_of: [],
    },
  };

  beforeEach(() => {
    vi.clearAllMocks();
    window.innerWidth = 1200;
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/instagram/accounts') {
        return Promise.resolve([account7]);
      }
      return Promise.resolve([]);
    });
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);
    vi.mocked(workshopsApi.getMind).mockResolvedValue(mockMindData);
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

  test('con getMind devolviendo una última decisión e influencias para una fábrica, su fila muestra la burbuja con verbo, confianza y "N influencias", mientras que la fábrica sin decisión no la muestra', async () => {
    render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    // Debe consultar getMind para la cuenta activa cargada
    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    // La fila de Editorial Planner debe mostrar la burbuja contextual
    const editorialBubble = await screen.findByTestId('mind-bubble-editorial_planner');
    expect(editorialBubble).toBeInTheDocument();
    expect(editorialBubble).toHaveTextContent('Planificó');
    expect(editorialBubble).toHaveTextContent('85 %');
    expect(editorialBubble).toHaveTextContent('3 influencias');

    // La fila de Rapid Reaction no tiene decisión -> no muestra burbuja
    expect(screen.queryByTestId('mind-bubble-rapid_reaction')).not.toBeInTheDocument();
  });

  test('al activar "Ver conexiones" aparece la etiqueta "N decisiones" en la conexión y el chip "N reglas" en la estación de Revisión', async () => {
    render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    // Antes de activar el interruptor, no debe aparecer el chip de reglas ni las etiquetas
    expect(screen.queryByText('2 reglas')).not.toBeInTheDocument();
    expect(screen.queryByText('2 decisiones')).not.toBeInTheDocument();

    // Activar "Ver conexiones"
    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    // Debe aparecer la etiqueta con el número de decisiones en la conexión SVG
    expect(await screen.findByText('2 decisiones')).toBeInTheDocument();

    // Debe aparecer el chip "2 reglas" en la estación de Revisión de la fábrica que las tiene
    expect(await screen.findByText('2 reglas')).toBeInTheDocument();
  });

  test('entrando por enlace directo a station=mind, getMind se sigue llamando una sola vez con la cuenta activa y la Planta muestra la burbuja', async () => {
    let resolveAccounts!: (accounts: InstagramAccount[]) => void;
    const accountsPromise = new Promise<InstagramAccount[]>((resolve) => {
      resolveAccounts = resolve;
    });

    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/instagram/accounts') {
        return accountsPromise;
      }
      return Promise.resolve([]);
    });

    render(
      <MemoryRouter initialEntries={['/studio?workshop=editorial_planner&station=mind']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    // Invariante de seguridad: antes de conocer la cuenta activa, no se llama con 1 ni con ninguna
    expect(workshopsApi.getMind).not.toHaveBeenCalledWith(1);
    expect(workshopsApi.getMind).not.toHaveBeenCalled();

    // Llega la cuenta activa
    await act(async () => {
      resolveAccounts([account7]);
    });

    // Se llama a getMind con la cuenta activa
    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    // Invariante: se llama UNA SOLA VEZ con la cuenta activa (compatible con HermesStudioAccountGate)
    expect(workshopsApi.getMind).toHaveBeenCalledTimes(1);
    expect(workshopsApi.getMind).not.toHaveBeenCalledWith(1);

    // Y la Planta muestra la burbuja para la fábrica
    const bubble = await screen.findByTestId('mind-bubble-editorial_planner');
    expect(bubble).toBeInTheDocument();
    expect(bubble).toHaveTextContent('Planificó');
  });

  test('adversarial: si getMind falla, la Planta no se rompe y carga sin burbujas', async () => {
    vi.mocked(workshopsApi.getMind).mockRejectedValue(new Error('Network error loading mind'));

    render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    // La planta carga las fábricas normalmente sin colapsar
    expect(await screen.findByRole('heading', { name: 'Fábricas de Hermes' })).toBeInTheDocument();
    expect(screen.queryByTestId('mind-bubble-editorial_planner')).not.toBeInTheDocument();
  });
});
