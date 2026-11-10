import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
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

let simulatedContainerWidth = 1200;
let registeredResizeObservers: Array<{
  callback: ResizeObserverCallback;
  target: Element | null;
}> = [];

class MockResizeObserver {
  callback: ResizeObserverCallback;

  constructor(callback: ResizeObserverCallback) {
    this.callback = callback;
    registeredResizeObservers.push({ callback, target: null });
  }

  observe = vi.fn((target: Element) => {
    const entry = registeredResizeObservers.find((r) => r.callback === this.callback);
    if (entry) entry.target = target;

    const width = (target as HTMLElement).clientWidth || simulatedContainerWidth;
    this.callback(
      [
        {
          target,
          contentRect: {
            width,
            height: 600,
            top: 0,
            left: 0,
            bottom: 600,
            right: width,
            x: 0,
            y: 0,
            toJSON: () => ({}),
          },
        } as unknown as ResizeObserverEntry,
      ],
      this as unknown as ResizeObserver
    );
  });

  unobserve = vi.fn();
  disconnect = vi.fn(() => {
    registeredResizeObservers = registeredResizeObservers.filter((r) => r.callback !== this.callback);
  });
}

(globalThis as unknown as { ResizeObserver: typeof MockResizeObserver }).ResizeObserver = MockResizeObserver;

describe('WorkshopsHubRailExtent (spec: Extensión del carril de un origen)', () => {
  const account7: InstagramAccount = {
    id: 7,
    username: 'josangel08',
    account_name: 'José Ángel',
    profile_picture_url: '',
    is_active: true,
    expires_at: '',
  };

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

  // Radar tiene destinos SOLO en las filas 1–3 (editorial, rapid, stories).
  // La 4ª (repurposing) y 5ª (radar) NO tienen influencia de Radar.
  const mockMindDataRadarTopThreeOnly: Record<string, FactoryMindSummary> = {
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
        lessons: [],
        rules: [],
      },
      influence_counts: { directives: 8 },
      rule_count: 0,
      edited_posts_of: [],
    },
    rapid_reaction: {
      latest: {
        decision_id: 102,
        verb: 'Reaccionó',
        confidence: 0.9,
        created_at: '2026-10-28T11:00:00Z',
      },
      influences: { directives: [10], lessons: [], rules: [] },
      influence_counts: { directives: 1 },
      rule_count: 0,
      edited_posts_of: [],
    },
    daily_stories: {
      latest: {
        decision_id: 103,
        verb: 'Narró',
        confidence: 0.8,
        created_at: '2026-10-28T12:00:00Z',
      },
      influences: { directives: [10], lessons: [], rules: [] },
      influence_counts: { directives: 8 },
      rule_count: 0,
      edited_posts_of: [],
    },
    repurposing_evergreen: {
      latest: {
        decision_id: 104,
        verb: 'Recicló',
        confidence: 0.88,
        created_at: '2026-10-28T13:00:00Z',
      },
      influences: { directives: [], lessons: [], rules: [] },
      influence_counts: {},
      rule_count: 0,
      edited_posts_of: [],
    },
    radar_intelligence: {
      latest: {
        decision_id: 105,
        verb: 'Sintetizó',
        confidence: 0.75,
        created_at: '2026-10-28T14:00:00Z',
      },
      influences: { directives: [], lessons: [], rules: [] },
      influence_counts: {},
      rule_count: 0,
      edited_posts_of: [],
    },
    learning: {
      latest: null,
      influences: { directives: [], lessons: [], rules: [] },
      influence_counts: {},
      rule_count: 0,
      edited_posts_of: [],
    },
    telegram: {
      latest: null,
      influences: { directives: [], lessons: [], rules: [] },
      influence_counts: {},
      rule_count: 0,
      edited_posts_of: [],
    },
  };

  // Origen en fila intermedia (Aprendizaje en fila 6, índice 5) con destino SOLO en Telegram (fila 7, índice 6).
  // Filas 1–5 no tienen influencias de Aprendizaje.
  const mockMindDataIntermediateOriginLearning: Record<string, FactoryMindSummary> = {
    editorial_planner: {
      latest: null,
      influences: { directives: [], lessons: [], rules: [] },
      influence_counts: {},
      rule_count: 0,
      edited_posts_of: [],
    },
    rapid_reaction: {
      latest: null,
      influences: { directives: [], lessons: [], rules: [] },
      influence_counts: {},
      rule_count: 0,
      edited_posts_of: [],
    },
    daily_stories: {
      latest: null,
      influences: { directives: [], lessons: [], rules: [] },
      influence_counts: {},
      rule_count: 0,
      edited_posts_of: [],
    },
    repurposing_evergreen: {
      latest: null,
      influences: { directives: [], lessons: [], rules: [] },
      influence_counts: {},
      rule_count: 0,
      edited_posts_of: [],
    },
    radar_intelligence: {
      latest: null,
      influences: { directives: [], lessons: [], rules: [] },
      influence_counts: {},
      rule_count: 0,
      edited_posts_of: [],
    },
    learning: {
      latest: {
        decision_id: 201,
        verb: 'Ajustó',
        confidence: 0.95,
        created_at: '2026-10-28T15:00:00Z',
      },
      influences: { directives: [], lessons: [], rules: [] },
      influence_counts: {},
      rule_count: 0,
      edited_posts_of: [],
    },
    telegram: {
      latest: null,
      influences: { directives: [], lessons: [50], rules: [] },
      influence_counts: { lessons: 2 },
      rule_count: 0,
      edited_posts_of: [],
    },
  };

  beforeEach(() => {
    vi.clearAllMocks();
    registeredResizeObservers = [];
    simulatedContainerWidth = 1200;
    window.innerWidth = 1200;

    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/instagram/accounts') {
        return Promise.resolve([account7]);
      }
      return Promise.resolve([]);
    });
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);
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

  test('con Radar seleccionado y destinos solo en filas 1–3, el subcarril tiene tramo activo hasta la 3ª y ninguno en filas posteriores a la última destino', async () => {
    vi.mocked(workshopsApi.getMind).mockResolvedValue(mockMindDataRadarTopThreeOnly);

    const { container } = render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    const toolbar = container.querySelector('.fab-origins-bar');
    expect(toolbar).not.toBeNull();
    const radarBtn = within(toolbar as HTMLElement).getByRole('button', { name: /Radar/i });
    fireEvent.click(radarBtn);

    const rowWrappers = container.querySelectorAll('.fab-row-wrapper');
    expect(rowWrappers.length).toBe(7);

    // Filas 1–3 (editorial, rapid, stories) tienen tramo activo en el subcarril de Radar
    for (let i = 0; i < 3; i++) {
      const radarTrack = rowWrappers[i].querySelector('.fab-rail__subrail--radar .fab-rail__track');
      expect(radarTrack).not.toBeNull();
      expect(radarTrack).toHaveClass('fab-rail__track--active');
      expect(radarTrack).toHaveClass('rail-segment--active');
    }

    // Filas posteriores a la última destino (Aprendizaje [5] y Telegram [6]) NO tienen tramo activo en el subcarril de Radar
    const learningRadarTrack = rowWrappers[5].querySelector('.fab-rail__subrail--radar .fab-rail__track');
    expect(learningRadarTrack).not.toHaveClass('fab-rail__track--active');
    expect(learningRadarTrack).not.toHaveClass('rail-segment--active');

    const telegramRadarTrack = rowWrappers[6].querySelector('.fab-rail__subrail--radar .fab-rail__track');
    expect(telegramRadarTrack).not.toHaveClass('fab-rail__track--active');
    expect(telegramRadarTrack).not.toHaveClass('rail-segment--active');
  });

  test('con el origen en una fila intermedia (Aprendizaje), no hay tramo antes de ella si no hay destinos antes', async () => {
    vi.mocked(workshopsApi.getMind).mockResolvedValue(mockMindDataIntermediateOriginLearning);

    const { container } = render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    const toolbar = container.querySelector('.fab-origins-bar');
    expect(toolbar).not.toBeNull();
    const learningBtn = within(toolbar as HTMLElement).getByRole('button', { name: /Aprendizaje/i });
    fireEvent.click(learningBtn);

    const rowWrappers = container.querySelectorAll('.fab-row-wrapper');
    expect(rowWrappers.length).toBe(7);

    // Filas 0–4 (antes del origen Aprendizaje en fila 5, sin destinos previos) NO deben tener tramo activo
    for (let i = 0; i < 5; i++) {
      const track = rowWrappers[i].querySelector('.fab-rail__subrail--learning .fab-rail__track');
      expect(track).not.toHaveClass('fab-rail__track--active');
      expect(track).not.toHaveClass('rail-segment--active');
    }

    // Fila 5 (Aprendizaje, origen) y fila 6 (Telegram, destino) sí tienen tramo activo
    const learningOriginTrack = rowWrappers[5].querySelector('.fab-rail__subrail--learning .fab-rail__track');
    expect(learningOriginTrack).toHaveClass('fab-rail__track--active');

    const telegramDestTrack = rowWrappers[6].querySelector('.fab-rail__subrail--learning .fab-rail__track');
    expect(telegramDestTrack).toHaveClass('fab-rail__track--active');
  });

  test('el punto de origen (cuadrado) y los de destino (círculo) siguen presentes', async () => {
    vi.mocked(workshopsApi.getMind).mockResolvedValue(mockMindDataRadarTopThreeOnly);

    const { container } = render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    const rowWrappers = container.querySelectorAll('.fab-row-wrapper');

    // Filas 1–3 son destinos de Radar -> punto de destino presente (circular)
    for (let i = 0; i < 3; i++) {
      const targetPoint = rowWrappers[i].querySelector('.fab-rail__subrail--radar .fab-rail__point--target');
      expect(targetPoint).not.toBeNull();
      expect(targetPoint).toBeInTheDocument();
    }

    // Fila 4 (Reciclaje) no es destino de Radar -> sin punto de Radar
    const repurposeRadarPoint = rowWrappers[3].querySelector('.fab-rail__subrail--radar .fab-rail__point');
    expect(repurposeRadarPoint).toBeNull();

    // Fila 5 (Radar) es la fila de origen de Radar -> punto de origen presente (cuadrado)
    const originPoint = rowWrappers[4].querySelector('.fab-rail__subrail--radar .fab-rail__point--origin');
    expect(originPoint).not.toBeNull();
    expect(originPoint).toBeInTheDocument();
  });
});
