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

describe('WorkshopsHubRailAlways (spec: Carril siempre visible y layout estable)', () => {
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

  // Configuración con múltiples orígenes con destinos:
  // - Radar (origen en fila 4) tiene destinos en filas 0 (editorial), 1 (rapid), 2 (stories) y 4 (radar)
  // - Aprendizaje (origen en fila 5) tiene destino en fila 6 (telegram)
  // - Telegram (origen en fila 6) NO tiene destinos (edited_posts_of vacío)
  const mockMindDataMultiOrigin: Record<string, FactoryMindSummary> = {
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
      influences: { directives: [10], lessons: [], rules: [] },
      influence_counts: { directives: 8 },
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
    vi.mocked(workshopsApi.getMind).mockResolvedValue(mockMindDataMultiOrigin);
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

  // (a) Con «Ver conexiones» activo y sin origen seleccionado ni hover, hay tramo activo para cada
  // origen con destinos (Radar, y Aprendizaje/Telegram si tienen), sin pasar el ratón
  test('(a) con «Ver conexiones» activo y sin origen seleccionado ni hover, hay tramo activo para cada origen con destinos, sin pasar el ratón', async () => {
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

    // Verificamos que ningún origen está seleccionado en la barra (aria-pressed="false")
    const originsToolbar = container.querySelector('.fab-origins-bar');
    expect(originsToolbar).not.toBeNull();
    const radarBtn = within(originsToolbar as HTMLElement).getByRole('button', { name: /Radar/i });
    const learningBtn = within(originsToolbar as HTMLElement).getByRole('button', { name: /Aprendizaje/i });
    expect(radarBtn).toHaveAttribute('aria-pressed', 'false');
    expect(learningBtn).toHaveAttribute('aria-pressed', 'false');

    // Sin hover ni foco en ninguna fila
    const rowWrappers = container.querySelectorAll('.fab-row-wrapper');
    expect(rowWrappers.length).toBe(7);

    // 1. Radar (origen en fila 4) con destinos en filas 0, 1, 2 y 4:
    // Su subcarril (--radar) DEBE tener tramo activo en las filas dentro de su extensión (filas 0–4)
    for (let r = 0; r <= 4; r++) {
      const radarTrack = rowWrappers[r].querySelector('.fab-rail__subrail--radar .fab-rail__track');
      expect(radarTrack).not.toBeNull();
      expect(radarTrack).toHaveClass('fab-rail__track--active');
    }
    // Y NO debe tener tramo activo en las filas posteriores a su último destino (filas 5 y 6)
    for (let r = 5; r <= 6; r++) {
      const radarTrack = rowWrappers[r].querySelector('.fab-rail__subrail--radar .fab-rail__track');
      expect(radarTrack).not.toBeNull();
      expect(radarTrack).not.toHaveClass('fab-rail__track--active');
    }

    // 2. Aprendizaje (origen en fila 5) con destino en fila 6 (Telegram):
    // Su subcarril (--learning) DEBE tener tramo activo en filas 5 y 6
    for (let r = 5; r <= 6; r++) {
      const learningTrack = rowWrappers[r].querySelector('.fab-rail__subrail--learning .fab-rail__track');
      expect(learningTrack).not.toBeNull();
      expect(learningTrack).toHaveClass('fab-rail__track--active');
    }
    // Y NO debe tener tramo activo en filas 0–4
    for (let r = 0; r <= 4; r++) {
      const learningTrack = rowWrappers[r].querySelector('.fab-rail__subrail--learning .fab-rail__track');
      expect(learningTrack).not.toBeNull();
      expect(learningTrack).not.toHaveClass('fab-rail__track--active');
    }

    // 3. Telegram (origen en fila 6) NO tiene destinos:
    // Su subcarril (--telegram) NO debe tener tramo activo en ninguna fila
    for (let r = 0; r < 7; r++) {
      const telegramTrack = rowWrappers[r].querySelector('.fab-rail__subrail--telegram .fab-rail__track');
      expect(telegramTrack).not.toBeNull();
      expect(telegramTrack).not.toHaveClass('fab-rail__track--active');
    }

    // Invariante: sin origen seleccionado, NINGÚN tramo activo está atenuado (--dim)
    const dimmedTracks = container.querySelectorAll('.fab-rail__track--dim');
    expect(dimmedTracks.length).toBe(0);
  });

  // (b) Al elegir un origen su tramo queda enfatizado y los de los demás atenuados, y al quitarlo vuelven todos
  test('(b) al elegir un origen su tramo queda enfatizado y los de los demás atenuados, y al quitarlo vuelven todos', async () => {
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

    const originsToolbar = container.querySelector('.fab-origins-bar') as HTMLElement;
    const radarBtn = within(originsToolbar).getByRole('button', { name: /Radar/i });
    const learningBtn = within(originsToolbar).getByRole('button', { name: /Aprendizaje/i });
    const rowWrappers = container.querySelectorAll('.fab-row-wrapper');

    // 1. Seleccionamos el origen Radar
    fireEvent.click(radarBtn);
    expect(radarBtn).toHaveAttribute('aria-pressed', 'true');

    // Los tramos activos de Radar quedan enfatizados (activos y sin --dim)
    const radarTrackRow0 = rowWrappers[0].querySelector('.fab-rail__subrail--radar .fab-rail__track');
    expect(radarTrackRow0).toHaveClass('fab-rail__track--active');
    expect(radarTrackRow0).not.toHaveClass('fab-rail__track--dim');

    // Los tramos de los demás orígenes con destinos (Aprendizaje en filas 5 y 6) quedan atenuados (--dim)
    const learningTrackRow5 = rowWrappers[5].querySelector('.fab-rail__subrail--learning .fab-rail__track');
    expect(learningTrackRow5).toHaveClass('fab-rail__track--dim');

    // 2. Al desmarcar Radar ("al quitarlo vuelven todos")
    fireEvent.click(radarBtn);
    expect(radarBtn).toHaveAttribute('aria-pressed', 'false');

    // Radar sigue activo y ya no hay nada atenuado
    expect(radarTrackRow0).toHaveClass('fab-rail__track--active');
    expect(radarTrackRow0).not.toHaveClass('fab-rail__track--dim');
    expect(learningTrackRow5).toHaveClass('fab-rail__track--active');
    expect(learningTrackRow5).not.toHaveClass('fab-rail__track--dim');

    // 3. Seleccionamos Aprendizaje
    fireEvent.click(learningBtn);
    expect(learningBtn).toHaveAttribute('aria-pressed', 'true');

    // Aprendizaje queda enfatizado (sin --dim) y Radar queda atenuado (--dim)
    expect(learningTrackRow5).toHaveClass('fab-rail__track--active');
    expect(learningTrackRow5).not.toHaveClass('fab-rail__track--dim');
    expect(radarTrackRow0).toHaveClass('fab-rail__track--dim');

    // 4. Desmarcamos Aprendizaje
    fireEvent.click(learningBtn);
    expect(learningBtn).toHaveAttribute('aria-pressed', 'false');
    expect(radarTrackRow0).not.toHaveClass('fab-rail__track--dim');
    expect(learningTrackRow5).not.toHaveClass('fab-rail__track--dim');
  });

  // (c) La columna del carril se renderiza con el interruptor apagado y encendido (mismo contenedor aria-hidden,
  // vacío al apagar) y las filas no cambian de clases ni de estructura entre ambos estados
  test('(c) la columna del carril se renderiza con el interruptor apagado y encendido (mismo contenedor aria-hidden, vacío al apagar) y las filas no cambian de clases ni de estructura entre ambos estados', async () => {
    const { container } = render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    expect(toggle).not.toBeChecked();

    const rowWrappersBefore = container.querySelectorAll('.fab-row-wrapper');
    expect(rowWrappersBefore.length).toBe(7);

    // Estado inicial (interruptor APAGADO):
    // Cada fila DEBE tener el contenedor del carril presente (.fab-rail / aria-hidden="true") pero VACÍO
    const recordedRowClasses: string[] = [];
    const recordedRowChildTags: string[][] = [];

    rowWrappersBefore.forEach((wrapper) => {
      const railEl = wrapper.querySelector('.fab-rail');
      expect(railEl).not.toBeNull();
      expect(railEl).toHaveAttribute('aria-hidden', 'true');
      // Vacío al apagar (sin subcarriles hijos)
      expect(railEl?.children.length).toBe(0);

      const rowEl = wrapper.querySelector('.fab-row');
      expect(rowEl).not.toBeNull();
      recordedRowClasses.push(rowEl?.className ?? '');
      recordedRowChildTags.push(Array.from(rowEl?.children ?? []).map((c) => c.tagName));
    });

    // Encendemos el interruptor (ENCENDIDO):
    fireEvent.click(toggle);
    expect(toggle).toBeChecked();

    const rowWrappersAfter = container.querySelectorAll('.fab-row-wrapper');
    expect(rowWrappersAfter.length).toBe(7);

    rowWrappersAfter.forEach((wrapper, idx) => {
      // Mismo contenedor aria-hidden, ahora poblado con subcarriles
      const railEl = wrapper.querySelector('.fab-rail');
      expect(railEl).not.toBeNull();
      expect(railEl).toHaveAttribute('aria-hidden', 'true');
      expect(railEl?.children.length).toBeGreaterThan(0);
      expect(railEl?.querySelector('.fab-rail__subrail')).not.toBeNull();

      // Las filas NO cambian de clases ni de estructura entre ambos estados (pueden ganar fab-row--linked según AD-22)
      const rowEl = wrapper.querySelector('.fab-row');
      expect(rowEl).not.toBeNull();
      const normalizedClass = (rowEl?.className ?? '').replace('fab-row--linked', '').trim();
      expect(normalizedClass).toBe(recordedRowClasses[idx].trim());
      const currentChildTags = Array.from(rowEl?.children ?? []).map((c) => c.tagName);
      expect(currentChildTags).toEqual(recordedRowChildTags[idx]);
    });

    // Apagamos de nuevo (APAGADO):
    fireEvent.click(toggle);
    expect(toggle).not.toBeChecked();

    rowWrappersAfter.forEach((wrapper, idx) => {
      const railEl = wrapper.querySelector('.fab-rail');
      expect(railEl).not.toBeNull();
      expect(railEl).toHaveAttribute('aria-hidden', 'true');
      // Vuelve a estar vacío
      expect(railEl?.children.length).toBe(0);

      const rowEl = wrapper.querySelector('.fab-row');
      expect(rowEl?.className).toBe(recordedRowClasses[idx]);
    });
  });

  test('(c bis) con la cadena apilada (< 1000 px de contenedor) no hay columna de carril', async () => {
    simulatedContainerWidth = 800; // Contenedor estrecho < 1000 px

    const { container } = render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    // Con cadena apilada (< 1000 px), no se renderiza columna de carril (.fab-rail)
    await waitFor(() => expect(container.querySelectorAll('.fab-rail').length).toBe(0));
    const railsOff = container.querySelectorAll('.fab-rail');
    expect(railsOff.length).toBe(0);

    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    // Ni con el interruptor encendido hay carril cuando la cadena está apilada
    const railsOn = container.querySelectorAll('.fab-rail');
    expect(railsOn.length).toBe(0);
  });
});
