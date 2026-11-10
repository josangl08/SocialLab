import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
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

let resizeObserverInstanceCount = 0;
let resizeObserverObserveCount = 0;

const PreviousResizeObserver = globalThis.ResizeObserver;

class CountingResizeObserver {
  callback?: ResizeObserverCallback;
  instance?: ResizeObserver;

  constructor(callback?: ResizeObserverCallback) {
    this.callback = callback;
    resizeObserverInstanceCount++;
    if (PreviousResizeObserver && (PreviousResizeObserver as unknown) !== CountingResizeObserver) {
      this.instance = new PreviousResizeObserver(callback!);
    }
  }

  observe = vi.fn((target: Element, options?: ResizeObserverOptions) => {
    resizeObserverObserveCount++;
    this.instance?.observe(target, options);
  });

  unobserve = vi.fn((target: Element) => {
    this.instance?.unobserve(target);
  });

  disconnect = vi.fn(() => {
    this.instance?.disconnect();
  });
}

(globalThis as unknown as { ResizeObserver: typeof CountingResizeObserver }).ResizeObserver = CountingResizeObserver;

describe('WorkshopsHubConnections (spec: Ver conexiones, Radar influye en sí mismo, Sin influencias, Conexiones en pantalla estrecha)', () => {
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

  // Forma de la cuenta 7: influence_counts con claves plurales ({directives: 8, rules: 12})
  const mockMindDataAccount7: Record<string, FactoryMindSummary> = {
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
      influences: { directives: [10], lessons: [20], rules: [] },
      influence_counts: { directives: 1, lessons: 1 },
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
      influences: { directives: [10], lessons: [], rules: [] },
      influence_counts: { directives: 8 },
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
    resizeObserverInstanceCount = 0;
    resizeObserverObserveCount = 0;
    window.innerWidth = 1200;

    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/instagram/accounts') {
        return Promise.resolve([account7]);
      }
      return Promise.resolve([]);
    });
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);
    vi.mocked(workshopsApi.getMind).mockResolvedValue(mockMindDataAccount7);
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

  // (a) Con directivas en las 5 fábricas (forma de la cuenta 7: influence_counts: {directives: 8, rules: 12})
  // cada fila muestra "← Radar · 8 decisiones" (nunca 1 por leer la clave equivocada) y "1 decisión" en singular;
  // Radar muestra su propio chip
  test('(a) chips en cabecera de grupo con plural correcto ("8 decisiones", "1 decisión") y Radar influye en sí mismo', async () => {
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

    // Fábricas con directives: 8 muestran "← Radar · 8 decisiones"
    const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
    expect(editorialRow).toHaveTextContent('← Radar · 8 decisiones');
    // Invariante adversarial: nunca "1 decisión" cuando la cuenta es 8 (fallaba al leer clave singular)
    expect(editorialRow).not.toHaveTextContent('← Radar · 1 decisión');

    const storiesRow = screen.getByRole('button', { name: 'Fábrica Stories Diarias' });
    expect(storiesRow).toHaveTextContent('← Radar · 8 decisiones');

    const recycleRow = screen.getByRole('button', { name: 'Fábrica Reciclaje' });
    expect(recycleRow).toHaveTextContent('← Radar · 8 decisiones');

    // Rapid Reaction tiene directives: 1 -> singular "← Radar · 1 decisión"
    const rapidRow = screen.getByRole('button', { name: 'Fábrica Reacción Rápida' });
    expect(rapidRow).toHaveTextContent('← Radar · 1 decisión');

    // Radar muestra su propio chip (spec: "Radar influye en sí mismo")
    const radarRow = screen.getByRole('button', { name: 'Fábrica Radar' });
    expect(radarRow).toHaveTextContent('← Radar · 8 decisiones');
  });

  // (b) El carril es aria-hidden, tiene un punto por origen y destino y el tramo solo del origen seleccionado
  test('(b) el carril es aria-hidden, tiene puntos de origen/destino y tramos activos de los orígenes con destinos', async () => {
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

    // El carril debe estar en el DOM con aria-hidden="true"
    const railElements = container.querySelectorAll('.connections-rail, [data-testid="connections-rail"], .fab-rail');
    expect(railElements.length).toBeGreaterThan(0);
    railElements.forEach((el) => {
      expect(el).toHaveAttribute('aria-hidden', 'true');
    });

    // Puntos de origen y destino en el carril
    const points = container.querySelectorAll('.rail-point, [data-testid*="rail-point"], .fab-rail__point');
    expect(points.length).toBeGreaterThan(0);

    // Con «Ver conexiones» activo, los orígenes con destinos ya tienen tramos activos (7.102)
    const activeSegmentsBefore = container.querySelectorAll('.rail-segment--active, .fab-rail__track--active');
    expect(activeSegmentsBefore.length).toBeGreaterThan(0);

    // Al seleccionar el origen Radar, los tramos siguen activos
    const radarOriginBtn = screen.getByRole('button', { name: /Radar/i, pressed: false });
    fireEvent.click(radarOriginBtn);

    const activeSegmentsAfter = container.querySelectorAll('.rail-segment--active, .fab-rail__track--active');
    expect(activeSegmentsAfter.length).toBeGreaterThan(0);
  });

  // (c) Los orígenes de la barra son botones con aria-pressed que atenúan filas no conectadas y se quitan al repetir
  test('(c) botones de origen en la barra con aria-pressed atenúan filas no conectadas y se desmarcan al repetir', async () => {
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

    // Botón de origen en la barra con aria-pressed="false"
    const radarBtn = screen.getByRole('button', { name: /Radar/i, pressed: false });
    expect(radarBtn).toHaveAttribute('aria-pressed', 'false');

    // Pulsar origen Radar -> aria-pressed="true"
    fireEvent.click(radarBtn);
    expect(radarBtn).toHaveAttribute('aria-pressed', 'true');

    // Las filas o tarjetas no conectadas a Radar (Learning y Telegram no reciben directivas) se atenúan
    const learningRow = screen.getByTestId('factory-row-learning');
    const dimmedCards = learningRow.querySelectorAll('.fab-card--dimmed, [data-dimmed="true"]');
    expect(dimmedCards.length).toBeGreaterThan(0);

    // Las filas conectadas (Editorial) no tienen tarjetas atenuadas
    const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
    const editorialDimmed = editorialRow.querySelectorAll('.fab-card--dimmed, [data-dimmed="true"]');
    expect(editorialDimmed.length).toBe(0);

    // Pulsar de nuevo -> se desmarca (aria-pressed="false") y desaparece el atenuado
    fireEvent.click(radarBtn);
    expect(radarBtn).toHaveAttribute('aria-pressed', 'false');
    const remainingDimmed = learningRow.querySelectorAll('.fab-card--dimmed, [data-dimmed="true"]');
    expect(remainingDimmed.length).toBe(0);
  });

  // (d) Pasar el ratón o enfocar una fila resalta sus orígenes
  test('(d) pasar el ratón o enfocar una fila resalta sus orígenes (sentido inverso)', async () => {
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

    const radarBtn = screen.getByRole('button', { name: /Radar/i, pressed: false });
    expect(radarBtn).not.toHaveClass('fab-origin-btn--highlighted');

    // Al pasar el ratón por la fila Editorial (influenciada por Radar), se resalta Radar
    const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
    fireEvent.mouseEnter(editorialRow);
    expect(radarBtn).toHaveClass('fab-origin-btn--highlighted');

    // Al salir el ratón, se quita el resaltado
    fireEvent.mouseLeave(editorialRow);
    expect(radarBtn).not.toHaveClass('fab-origin-btn--highlighted');

    // Al enfocar la fila, también se resalta el origen
    fireEvent.focus(editorialRow);
    expect(radarBtn).toHaveClass('fab-origin-btn--highlighted');
  });

  // (e) Pulsar un chip abre Mente de esa fábrica filtrada por la influencia
  test('(e) pulsar un chip abre Mente de esa fábrica filtrada por la influencia', async () => {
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

    // Pulsar el chip de influencia en la cabecera de Editorial
    const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
    const chip = within(editorialRow).getByRole('button', { name: '← Radar · 8 decisiones' });
    fireEvent.click(chip);

    // Se abre FactoryDrawer en la pestaña Mente filtrada por la influencia directive:10
    await waitFor(() => {
      expect(workshopsApi.listMindDecisions).toHaveBeenCalledWith(
        7,
        expect.objectContaining({
          factory: 'editorial_planner',
          influence: 'directive:10',
        })
      );
    });
  });

  // (f) Sin influencias el interruptor está desactivado y dice "Aún no hay influencias"
  test('(f) sin influencias el interruptor está desactivado y dice "Aún no hay influencias"', async () => {
    const emptyMindData: Record<string, FactoryMindSummary> = {
      editorial_planner: { influences: { directives: [], lessons: [], rules: [] }, influence_counts: {}, rule_count: 0, edited_posts_of: [] },
      rapid_reaction: { influences: { directives: [], lessons: [], rules: [] }, influence_counts: {}, rule_count: 0, edited_posts_of: [] },
      daily_stories: { influences: { directives: [], lessons: [], rules: [] }, influence_counts: {}, rule_count: 0, edited_posts_of: [] },
      repurposing_evergreen: { influences: { directives: [], lessons: [], rules: [] }, influence_counts: {}, rule_count: 0, edited_posts_of: [] },
      radar_intelligence: { influences: { directives: [], lessons: [], rules: [] }, influence_counts: {}, rule_count: 0, edited_posts_of: [] },
      learning: { influences: { directives: [], lessons: [], rules: [] }, influence_counts: {}, rule_count: 0, edited_posts_of: [] },
      telegram: { influences: { directives: [], lessons: [], rules: [] }, influence_counts: {}, rule_count: 0, edited_posts_of: [] },
    };
    vi.mocked(workshopsApi.getMind).mockResolvedValue(emptyMindData);

    render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    expect(toggle).toBeDisabled();
    expect(screen.getByText(/Aún no hay influencias/i)).toBeInTheDocument();
  });

  // (g) Con la cadena apilada o por debajo de 768 px no hay carril y la fila dice "N influencias"
  test('(g) con la cadena apilada o por debajo de 768 px no hay carril y la fila dice "N influencias"', async () => {
    window.innerWidth = 400;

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

    // No hay carril en pantalla estrecha
    const railElements = container.querySelectorAll('.connections-rail, [data-testid="connections-rail"], .fab-rail');
    expect(railElements.length).toBe(0);

    // La fila muestra el texto resumido "N influencias" (o botón desplegable "N influencias ▾")
    const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
    expect(editorialRow).toHaveTextContent(/8 influencias/i);

    // Invariante adversarial: se retira el bloque obsoleto "Usó: …"
    expect(container).not.toHaveTextContent(/Usó:/i);

    // Al seleccionar un origen en la barra, la fila muestra sus chips
    const radarOriginBtn = screen.getByRole('button', { name: /Radar/i, pressed: false });
    fireEvent.click(radarOriginBtn);
    expect(editorialRow).toHaveTextContent('← Radar · 8 decisiones');
  });

  // (h) Al activar el interruptor no hay svg, no se instancia ningún ResizeObserver y el número de renders se estabiliza
  test('(h) al activar el interruptor no hay svg, no se instancia ResizeObserver y no hay bucle de render', async () => {
    const { container } = render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    });

    // Resetear contador tras el montaje inicial
    resizeObserverInstanceCount = 0;
    resizeObserverObserveCount = 0;

    const toggle = await screen.findByRole('switch', { name: /ver conexiones/i });
    fireEvent.click(toggle);

    // No debe existir el SVG de conexiones
    expect(container.querySelector('svg.connections-overlay')).not.toBeInTheDocument();
    expect(container.querySelector('.connection-line')).not.toBeInTheDocument();

    // No se instancia ningún ResizeObserver para conexiones
    expect(resizeObserverInstanceCount).toBe(0);
    expect(resizeObserverObserveCount).toBe(0);
  });

  // (i) Las filas no llevan opacity inline ni la clase fab-row--connections-active
  test('(i) las filas no llevan opacity inline ni la clase fab-row--connections-active', async () => {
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

    const rows = container.querySelectorAll('.fab-row');
    expect(rows.length).toBeGreaterThan(0);

    rows.forEach((row) => {
      // Sin clase obsoleta
      expect(row).not.toHaveClass('fab-row--connections-active');
      // Sin opacidad inline en la fila (que crearía contexto de apilamiento)
      expect((row as HTMLElement).style.opacity).toBe('');
    });
  });

  afterAll(() => {
    if (PreviousResizeObserver) {
      globalThis.ResizeObserver = PreviousResizeObserver;
    }
  });
});
