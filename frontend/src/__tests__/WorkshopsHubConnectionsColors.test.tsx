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

function setContainerWidth(width: number) {
  simulatedContainerWidth = width;
  registeredResizeObservers.forEach(({ callback, target }) => {
    const t = target || document.body;
    Object.defineProperty(t, 'clientWidth', { configurable: true, value: width });
    callback(
      [
        {
          target: t,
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
      {} as unknown as ResizeObserver
    );
  });
}

describe('WorkshopsHubConnectionsColors (spec: Color de cada origen, Conexiones en pantalla estrecha)', () => {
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

  // MindData con los 3 orígenes representados:
  // - Radar influye en Editorial y en Radar
  // - Aprendizaje influye en Reacción Rápida
  // - Telegram influye en Stories
  const mockMindDataThreeOrigins: Record<string, FactoryMindSummary> = {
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
        rules: [30],
      },
      influence_counts: { directives: 8, rules: 12 },
      rule_count: 2,
      edited_posts_of: [],
    },
    rapid_reaction: {
      latest: {
        decision_id: 102,
        verb: 'Reaccionó',
        confidence: 0.9,
        created_at: '2026-10-28T11:00:00Z',
      },
      influences: { directives: [], lessons: [20], rules: [] },
      influence_counts: { lessons: 3 },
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
      influences: { directives: [], lessons: [], rules: [] },
      influence_counts: {},
      rule_count: 0,
      edited_posts_of: ['daily_stories'],
      edited_counts: { daily_stories: 2 },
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
    vi.mocked(workshopsApi.getMind).mockResolvedValue(mockMindDataThreeOrigins);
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

  // 1. Botón de cada origen lleva su clase de origen (radar, learning, telegram)
  test('botón de cada origen en la barra lleva su clase de origen (radar, learning, telegram)', async () => {
    render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    const toolbar = screen.getByRole('toolbar', { name: /orígenes/i });
    const radarBtn = within(toolbar).getByRole('button', { name: /Radar/i });
    const learningBtn = within(toolbar).getByRole('button', { name: /Aprendizaje/i });
    const telegramBtn = within(toolbar).getByRole('button', { name: /Telegram/i });

    // Cada botón lleva la clase de su origen y no la de otros orígenes
    expect(radarBtn.className).toMatch(/(^|\s)fab-origin-btn--radar(\s|$)/);
    expect(radarBtn.className).not.toMatch(/learning|telegram/i);

    expect(learningBtn.className).toMatch(/(^|\s)fab-origin-btn--learning(\s|$)/);
    expect(learningBtn.className).not.toMatch(/radar|telegram/i);

    expect(telegramBtn.className).toMatch(/(^|\s)fab-origin-btn--telegram(\s|$)/);
    expect(telegramBtn.className).not.toMatch(/radar|learning/i);
  });

  // 2. El botón activo muestra "✕" y aria-pressed en cada origen
  test('el botón activo muestra "✕" y aria-pressed en cada origen y recupera su estado al desmarcar', async () => {
    render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    const toolbar = screen.getByRole('toolbar', { name: /orígenes/i });

    // Radar
    const radarBtn = within(toolbar).getByRole('button', { name: /Radar/i });
    expect(radarBtn).toHaveAttribute('aria-pressed', 'false');
    expect(radarBtn).not.toHaveTextContent('✕');

    fireEvent.click(radarBtn);
    expect(radarBtn).toHaveAttribute('aria-pressed', 'true');
    expect(radarBtn).toHaveTextContent('✕');
    expect(radarBtn).toHaveTextContent(/Radar/i);

    fireEvent.click(radarBtn);
    expect(radarBtn).toHaveAttribute('aria-pressed', 'false');
    expect(radarBtn).not.toHaveTextContent('✕');

    // Aprendizaje
    const learningBtn = within(toolbar).getByRole('button', { name: /Aprendizaje/i });
    expect(learningBtn).toHaveAttribute('aria-pressed', 'false');
    expect(learningBtn).not.toHaveTextContent('✕');

    fireEvent.click(learningBtn);
    expect(learningBtn).toHaveAttribute('aria-pressed', 'true');
    expect(learningBtn).toHaveTextContent('✕');
    expect(learningBtn).toHaveTextContent(/Aprendizaje/i);

    fireEvent.click(learningBtn);
    expect(learningBtn).toHaveAttribute('aria-pressed', 'false');
    expect(learningBtn).not.toHaveTextContent('✕');

    // Telegram
    const telegramBtn = within(toolbar).getByRole('button', { name: /Telegram/i });
    expect(telegramBtn).toHaveAttribute('aria-pressed', 'false');
    expect(telegramBtn).not.toHaveTextContent('✕');

    fireEvent.click(telegramBtn);
    expect(telegramBtn).toHaveAttribute('aria-pressed', 'true');
    expect(telegramBtn).toHaveTextContent('✕');
    expect(telegramBtn).toHaveTextContent(/Telegram/i);

    fireEvent.click(telegramBtn);
    expect(telegramBtn).toHaveAttribute('aria-pressed', 'false');
    expect(telegramBtn).not.toHaveTextContent('✕');
  });

  // 3. Chip de cada origen lleva su clase de origen (radar, learning, telegram)
  test('chip de cada origen en cabecera de fila lleva su clase de origen (radar, learning, telegram)', async () => {
    render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    // Chip de Radar en Editorial
    const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
    const radarChip = within(editorialRow).getByRole('button', { name: /← Radar/i });
    expect(radarChip.className).toMatch(/(^|\s)fab-influence-chip--radar(\s|$)/);
    expect(radarChip.className).not.toMatch(/learning|telegram/i);

    // Chip de Aprendizaje en Reacción Rápida
    const rapidRow = screen.getByRole('button', { name: 'Fábrica Reacción Rápida' });
    const learningChip = within(rapidRow).getByRole('button', { name: /← Aprendizaje/i });
    expect(learningChip.className).toMatch(/(^|\s)fab-influence-chip--learning(\s|$)/);
    expect(learningChip.className).not.toMatch(/radar|telegram/i);

    // Chip de Telegram en Stories
    const storiesRow = screen.getByRole('button', { name: 'Fábrica Stories Diarias' });
    const telegramChip = within(storiesRow).getByRole('button', { name: /← Telegram/i });
    expect(telegramChip.className).toMatch(/(^|\s)fab-influence-chip--telegram(\s|$)/);
    expect(telegramChip.className).not.toMatch(/radar|learning/i);
  });

  // 4. Subcarril de cada origen lleva su clase de origen (radar, learning, telegram)
  test('subcarril de cada origen en el carril lleva su clase de origen (radar, learning, telegram)', async () => {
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

    const subrails = container.querySelectorAll('.fab-rail__subrail');
    expect(subrails.length).toBeGreaterThan(0);

    const radarSubrails = container.querySelectorAll('.fab-rail__subrail--radar');
    expect(radarSubrails.length).toBeGreaterThan(0);
    radarSubrails.forEach((el) => {
      expect(el.className).not.toMatch(/learning|telegram/i);
    });

    const learningSubrails = container.querySelectorAll('.fab-rail__subrail--learning');
    expect(learningSubrails.length).toBeGreaterThan(0);
    learningSubrails.forEach((el) => {
      expect(el.className).not.toMatch(/telegram/i);
    });

    const telegramSubrails = container.querySelectorAll('.fab-rail__subrail--telegram');
    expect(telegramSubrails.length).toBeGreaterThan(0);
    telegramSubrails.forEach((el) => {
      expect(el.className).not.toMatch(/learning/i);
    });
  });

  // 5. Con el contenedor de la Planta < 1000 px y ventana ≥ 768 px no hay carril y la fila dice "N influencias"
  test('con el contenedor de la Planta < 1000 px y ventana ≥ 768 px no hay carril y la fila dice "N influencias"', async () => {
    window.innerWidth = 1000; // ≥ 768 px (ventana amplia)
    simulatedContainerWidth = 900; // < 1000 px (contenedor estrecho / apilado)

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

    // Con contenedor < 1000 px no se dibuja carril lateral
    const railElements = container.querySelectorAll('.connections-rail, .fab-rail');
    expect(railElements.length).toBe(0);

    // La fila muestra el texto resumido "N influencias"
    const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
    expect(editorialRow).toHaveTextContent(/8 influencias/i);

    // No muestra los chips directamente antes de elegir un origen
    expect(within(editorialRow).queryByRole('button', { name: /← Radar/i })).not.toBeInTheDocument();

    // Al elegir el origen Radar en la barra, la fila muestra sus chips
    const toolbar = screen.getByRole('toolbar', { name: /orígenes/i });
    const radarBtn = within(toolbar).getByRole('button', { name: /Radar/i });
    fireEvent.click(radarBtn);
    expect(editorialRow).toHaveTextContent('← Radar · 8 decisiones');
  });

  // 6. Con contenedor ≥ 1000 px y ventana ≥ 768 px sí hay carril y la fila muestra los chips directamente
  test('con el contenedor de la Planta ≥ 1000 px y ventana ≥ 768 px sí hay carril y la fila muestra los chips directamente', async () => {
    window.innerWidth = 1000;
    setContainerWidth(1200);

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

    // Carril presente
    const railElements = container.querySelectorAll('.connections-rail, .fab-rail');
    expect(railElements.length).toBeGreaterThan(0);

    // Fila muestra chips directamente
    const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
    expect(editorialRow).toHaveTextContent('← Radar · 8 decisiones');
    expect(editorialRow).not.toHaveTextContent(/8 influencias/i);
  });

  // 7. Invariante adversarial: el color de origen no se usa para indicar estado de la fábrica
  test('invariante: el color del origen no se usa para indicar estado de la fábrica', async () => {
    render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    const statusDots = document.querySelectorAll('.fab-dot');
    expect(statusDots.length).toBeGreaterThan(0);
    statusDots.forEach((dot) => {
      expect(dot.className).not.toMatch(/fab-origin|origin-radar|origin-learning|origin-telegram/i);
    });
  });
});
