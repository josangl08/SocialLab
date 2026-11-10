import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach, afterAll } from 'vitest';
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

const PreviousResizeObserver = globalThis.ResizeObserver;
class ResizeObserverMock {
  instance?: ResizeObserver;
  constructor(callback?: ResizeObserverCallback) {
    if (PreviousResizeObserver && (PreviousResizeObserver as unknown) !== ResizeObserverMock) {
      this.instance = new PreviousResizeObserver(callback!);
    }
  }
  observe(target: Element, options?: ResizeObserverOptions) {
    if (this.instance) this.instance.observe(target, options);
  }
  unobserve(target: Element) {
    if (this.instance) this.instance.unobserve(target);
  }
  disconnect() {
    if (this.instance) this.instance.disconnect();
  }
}
(globalThis as unknown as { ResizeObserver: typeof ResizeObserverMock }).ResizeObserver = ResizeObserverMock;

describe('WorkshopsHubLayoutModes (spec: Primera estación Materia prima, Conexiones sin carril, Cajas de Materia prima y Revisión, AD-22)', () => {
  afterAll(() => {
    if (PreviousResizeObserver) {
      globalThis.ResizeObserver = PreviousResizeObserver;
    }
  });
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
      summary: 'En espera',
      session_id: null,
      queue_count: 0,
      stored_count: 2,
      autorun: false,
    },
    {
      workshop_type: 'rapid_reaction',
      state: 'idle',
      summary: 'En espera',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'daily_stories',
      state: 'ready',
      summary: 'Lista',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'repurposing_evergreen',
      state: 'idle',
      summary: 'En espera',
      session_id: null,
      queue_count: 1,
      stored_count: 1,
      autorun: false,
    },
    {
      workshop_type: 'radar_intelligence',
      state: 'stored',
      summary: 'Directivas guardadas',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
  ];

  // Mind data where editorial_planner has Radar directive influences, while telegram has none
  const mockMindData: Record<string, FactoryMindSummary> = {
    editorial_planner: {
      latest: {
        decision_id: 101,
        verb: 'Creó una propuesta',
        decision_type: 'plan_week',
        confidence: 0.8,
        created_at: '2026-10-28T10:00:00Z',
      },
      influences: {
        directives: [1, 2],
        lessons: [],
        rules: [],
      },
      influence_counts: { directive: 5 },
      rule_count: 1,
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
      influences: { directives: [1], lessons: [], rules: [] },
      influence_counts: { directive: 3 },
      rule_count: 0,
      edited_posts_of: [],
    },
    radar_intelligence: {
      latest: {
        decision_id: 105,
        verb: 'Sintetizó directivas',
        decision_type: 'directives',
        confidence: 0.9,
        created_at: '2026-10-28T14:00:00Z',
      },
      influences: { directives: [], lessons: [], rules: [] },
      influence_counts: {},
      rule_count: 2,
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

  const renderStudio = () => {
    return render(
      <MemoryRouter initialEntries={['/studio?account=7']}>
        <HermesStudioPage />
      </MemoryRouter>
    );
  };

  test('(a) ninguna fila ni cabecera de columnas contiene «Lo que entra» y la primera estación/columna es «Materia prima»', async () => {
    const { container } = renderStudio();

    await waitFor(() => {
      expect(screen.getByText('Fábricas de Hermes')).toBeInTheDocument();
    });

    // 1. «Lo que entra» no debe aparecer en ninguna parte del DOM
    expect(screen.queryByText(/lo que entra/i)).toBeNull();
    expect(container.textContent).not.toMatch(/lo que entra/i);

    // 2. Cabecera de columnas: la primera columna debe ser «Materia prima»
    const colHeadInput = container.querySelector('.fab-col-head--input');
    expect(colHeadInput, 'Debe existir la cabecera de la primera columna .fab-col-head--input').toBeTruthy();
    expect(colHeadInput?.textContent).toMatch(/materia prima/i);

    // 3. Cada una de las 7 filas debe tener como primera estación «Materia prima»
    const rows = container.querySelectorAll('.fab-row');
    expect(rows.length).toBe(7);

    rows.forEach((row, index) => {
      const firstStation = row.querySelector('.fab-station--input, .st.in');
      expect(
        firstStation,
        `La fila ${index + 1} debe tener su primera estación de Materia prima (.fab-station--input)`
      ).toBeTruthy();

      const ariaLabel = firstStation?.getAttribute('aria-label') || '';
      expect(
        ariaLabel,
        `El aria-label de la primera estación en fila ${index + 1} no debe decir "Entrada" ni "Lo que entra"`
      ).not.toMatch(/lo que entra|estación entrada/i);

      expect(
        ariaLabel,
        `El aria-label de la primera estación en fila ${index + 1} debe referenciar «Materia prima»`
      ).toMatch(/materia prima/i);
    });
  });

  test('(b) cada .fab-arrow lleva el rótulo completo en title', async () => {
    const { container } = renderStudio();

    await waitFor(() => {
      expect(screen.getByText('Fábricas de Hermes')).toBeInTheDocument();
    });

    const arrows = container.querySelectorAll('.fab-arrow');
    // 7 filas * 3 flechas por fila (materia prima → fábrica, fábrica → revisión, revisión → destino)
    expect(arrows.length).toBeGreaterThanOrEqual(21);

    arrows.forEach((arrow, index) => {
      const title = arrow.getAttribute('title');
      const labelEl = arrow.querySelector('.fab-arrow__label');
      const labelText = labelEl?.textContent?.trim() || '';

      expect(
        title,
        `La flecha ${index + 1} debe tener atributo title con el rótulo completo`
      ).toBeTruthy();

      expect(
        title,
        `El atributo title de la flecha ${index + 1} debe coincidir con su texto ("${labelText}")`
      ).toBe(labelText);
    });
  });

  test('(c) con «Ver conexiones» activo, el Destino de una fábrica con origen Radar lleva la insignia «← Radar» y la tarjeta la clase fab-row--linked, y sin origen o con el interruptor apagado no hay insignia ni clase', async () => {
    const { container } = renderStudio();

    await waitFor(() => {
      expect(screen.getByText('Fábricas de Hermes')).toBeInTheDocument();
    });

    const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
    const telegramRow = container.querySelector('[data-testid="factory-row-telegram"]') as HTMLElement;
    expect(telegramRow, 'Debe existir la fila de Telegram').toBeTruthy();

    const getDestStation = (row: HTMLElement) => {
      const dest = row.querySelector('.fab-station--destination');
      expect(dest, 'Debe existir la estación de Destino').toBeTruthy();
      return dest as HTMLElement;
    };

    // 1. Con el interruptor apagado: ninguna fila tiene insignia de origen ni clase fab-row--linked
    expect(editorialRow).not.toHaveClass('fab-row--linked');
    expect(telegramRow).not.toHaveClass('fab-row--linked');
    expect(getDestStation(editorialRow)).not.toHaveTextContent(/←\s*Radar/i);
    expect(getDestStation(telegramRow)).not.toHaveTextContent(/←\s*Radar/i);

    // 2. Activar «Ver conexiones»
    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    // 3. Fábrica con origen Radar (Editorial tiene directivas de Radar):
    // La tarjeta lleva la clase fab-row--linked y el Destino lleva la insignia «← Radar»
    expect(
      editorialRow,
      'Editorial (con origen Radar) debe ganar la clase fab-row--linked al activar conexiones'
    ).toHaveClass('fab-row--linked');

    const destEditorial = getDestStation(editorialRow);
    expect(
      destEditorial,
      'El Destino de Editorial debe mostrar la insignia «← Radar» al activar conexiones'
    ).toHaveTextContent(/←\s*Radar/);

    const badgeEditorial = destEditorial.querySelector('.fab-station__origin-badge, .fab-origin-badge, .badge');
    expect(
      badgeEditorial,
      'Debe existir un elemento badge con la insignia de origen en Destino de Editorial'
    ).toBeTruthy();

    // 4. Fábrica sin origen Radar (Telegram no tiene directivas de Radar):
    // No debe tener fab-row--linked ni la insignia «← Radar»
    expect(telegramRow).not.toHaveClass('fab-row--linked');
    expect(getDestStation(telegramRow)).not.toHaveTextContent(/←\s*Radar/);

    // 5. Apagar el interruptor de nuevo: la insignia y la clase deben desaparecer
    fireEvent.click(toggle);
    expect(editorialRow).not.toHaveClass('fab-row--linked');
    expect(getDestStation(editorialRow)).not.toHaveTextContent(/←\s*Radar/);
  });

  test('(d) no existe ninguna línea de texto «Radar → …» bajo Destino', async () => {
    const { container } = renderStudio();

    await waitFor(() => {
      expect(screen.getByText('Fábricas de Hermes')).toBeInTheDocument();
    });

    // Activar «Ver conexiones» para comprobar si se generaría texto bajo Destino
    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    // En ninguna parte de la página ni de las filas debe haber una línea de texto "Radar → ..."
    expect(screen.queryByText(/Radar\s*→/i)).toBeNull();
    expect(container.textContent).not.toMatch(/Radar\s*→/i);

    const rows = container.querySelectorAll('.fab-row');
    rows.forEach((row, index) => {
      const destStation = row.querySelector('.fab-station--destination');
      expect(
        destStation?.textContent,
        `El Destino de la fila ${index + 1} no debe contener texto «Radar →»`
      ).not.toMatch(/Radar\s*→/i);

      // Comprobar también el contenedor o padre inmediato del destino
      const pipeline = row.querySelector('.fab-row__pipeline');
      expect(
        pipeline?.textContent,
        `La cadena de la fila ${index + 1} no debe contener líneas «Radar →» bajo destino`
      ).not.toMatch(/Radar\s*→/i);
    });
  });

  test('(e) el carril sigue en el DOM con el interruptor apagado (7.101 manda)', async () => {
    const { container } = renderStudio();

    await waitFor(() => {
      expect(screen.getByText('Fábricas de Hermes')).toBeInTheDocument();
    });

    // 1. Con interruptor apagado al inicio: el carril existe en el DOM con aria-hidden="true"
    const railsInitial = container.querySelectorAll('.fab-rail, .connections-rail');
    expect(
      railsInitial.length,
      'El carril debe estar en el DOM con el interruptor apagado para mantener el layout reservado'
    ).toBeGreaterThan(0);

    railsInitial.forEach((rail, index) => {
      expect(
        rail.getAttribute('aria-hidden'),
        `El carril ${index + 1} debe tener aria-hidden="true"`
      ).toBe('true');
    });

    // 2. Encender «Ver conexiones»: el carril sigue en el DOM
    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    const railsActive = container.querySelectorAll('.fab-rail, .connections-rail');
    expect(railsActive.length).toBeGreaterThan(0);

    // 3. Volver a apagar el interruptor: el carril sigue en el DOM
    fireEvent.click(toggle);

    const railsFinal = container.querySelectorAll('.fab-rail, .connections-rail');
    expect(
      railsFinal.length,
      'El carril debe permanecer en el DOM al apagar el interruptor'
    ).toBeGreaterThan(0);

    railsFinal.forEach((rail) => {
      expect(rail.getAttribute('aria-hidden')).toBe('true');
    });
  });
});
