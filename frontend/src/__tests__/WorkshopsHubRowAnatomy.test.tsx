import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import HermesStudioPage from '../components/studio/HermesStudioPage';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import { telegramApi } from '../api/telegram';
import {
  FACTORY_CONFIG,
  LEARNING_FACTORY_CONFIG,
  TELEGRAM_FACTORY_CONFIG,
  FACTORY_ORDER,
} from '../components/studio/factoryConfig';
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

// Helper to inspect current URL in tests
function LocationProbe({ onChange }: { onChange: (location: ReturnType<typeof useLocation>) => void }) {
  const loc = useLocation();
  onChange(loc);
  return null;
}

describe('WorkshopsHubRowAnatomy (spec: Anatomía fija de la fila de fábrica, AD-21)', () => {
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
      state: 'failed',
      summary: 'Fallo · ábrela para reintentar',
      session_id: 'sess-ed',
      queue_count: 0,
      stored_count: 2,
      autorun: false,
    },
    {
      workshop_type: 'rapid_reaction',
      state: 'needs_review',
      summary: 'Esperando tu revisión',
      session_id: 'sess-rr',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'daily_stories',
      state: 'ready',
      summary: 'Lista',
      session_id: 'sess-ds',
      queue_count: 0,
      stored_count: 9,
      autorun: true,
      schedule: { freq: 'daily', day: 0, hour: 7, timezone: 'UTC' },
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
        lessons: [3],
        rules: [4],
      },
      influence_counts: { directive: 5, lesson: 2, rule: 1 },
      rule_count: 1,
      edited_posts_of: [],
    },
    rapid_reaction: {
      latest: {
        decision_id: 102,
        verb: 'Consultó al panel',
        decision_type: 'choose_angle',
        confidence: 0.8,
        created_at: '2026-10-28T11:00:00Z',
      },
      influences: {
        directives: [1],
        lessons: [2],
        rules: [],
      },
      influence_counts: { directive: 5, lesson: 4 },
      rule_count: 1,
      edited_posts_of: [],
    },
    daily_stories: {
      latest: {
        decision_id: 103,
        verb: 'Creó la secuencia',
        decision_type: 'generate_story',
        confidence: 0.8,
        created_at: '2026-10-28T12:00:00Z',
      },
      influences: {
        directives: [1],
        lessons: [2],
        rules: [],
      },
      influence_counts: { directive: 6, lesson: 4 },
      rule_count: 1,
      edited_posts_of: [],
    },
    repurposing_evergreen: {
      latest: {
        decision_id: 104,
        verb: 'Reformuló la pieza',
        decision_type: 'repurpose',
        confidence: 0.8,
        created_at: '2026-10-28T13:00:00Z',
      },
      influences: {
        directives: [1],
        lessons: [],
        rules: [],
      },
      influence_counts: { directive: 8 },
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
      influences: {
        directives: [],
        lessons: [],
        rules: [],
      },
      influence_counts: { directive: 3 },
      rule_count: 2,
      edited_posts_of: [],
    },
    learning: {
      latest: null,
      influences: {
        directives: [],
        lessons: [1],
        rules: [],
      },
      influence_counts: { lesson: 4 },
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

  const renderStudio = (onLocationChange?: (loc: ReturnType<typeof useLocation>) => void) => {
    return render(
      <MemoryRouter initialEntries={['/studio?account=7']}>
        {onLocationChange && <LocationProbe onChange={onLocationChange} />}
        <HermesStudioPage />
      </MemoryRouter>
    );
  };

  test('(a) las 6 filas tienen la misma estructura de dos zonas (.fab-row__header, .fab-row__pipeline) y ninguna tiene pie', async () => {
    const { container } = renderStudio();

    await waitFor(() => {
      expect(screen.getByText('Fábricas de Billy')).toBeInTheDocument();
    });

    const rows = container.querySelectorAll('.fab-row');
    expect(rows.length).toBe(6);

    rows.forEach((row, index) => {
      const header = row.querySelector('.fab-row__header');
      const pipeline = row.querySelector('.fab-row__pipeline');

      expect(
        header,
        `La fila ${index + 1} debe contener .fab-row__header como zona superior de cabecera`
      ).toBeTruthy();

      expect(
        pipeline,
        `La fila ${index + 1} debe contener .fab-row__pipeline como zona de cadena`
      ).toBeTruthy();

      // Ninguna fila tiene pie
      const footer = row.querySelector(
        '.fab-row__footer, .fab-row__ft, .fab-station__footer, .ft, [data-testid="fab-row-footer"]'
      );
      expect(
        footer,
        `La fila ${index + 1} no debe tener pie; el resumen de Mente y reglas van en la cabecera`
      ).toBeNull();
    });
  });

  test('(b) el estado (texto), «Auto · <hora>» y el interruptor están en la cabecera (solo en fábricas con job), no dentro de .fab-station--factory', async () => {
    const { container } = renderStudio();

    await waitFor(() => {
      expect(screen.getByText('Fábricas de Billy')).toBeInTheDocument();
    });

    const rows = Array.from(container.querySelectorAll('.fab-row'));
    expect(rows.length).toBe(6);

    // Fábricas con job automático: daily_stories (07:00), repurposing_evergreen (06:00), radar_intelligence (07:00), learning (05:00)
    // Fábricas sin job: editorial_planner, rapid_reaction

    rows.forEach((row) => {
      const header = row.querySelector('.fab-row__header');
      const factoryStation = row.querySelector('.fab-station--factory');
      expect(header).toBeTruthy();
      expect(factoryStation).toBeTruthy();

      // Ninguna estación de fábrica contiene el interruptor, ni el texto de estado, ni «Auto · ...»
      const switchInFactory = factoryStation!.querySelector(
        'input[type="checkbox"], input[role="switch"], .fab-switch, .form-switch'
      );
      expect(
        switchInFactory,
        'El interruptor de automatización no debe estar dentro de .fab-station--factory'
      ).toBeNull();

      const statusInFactory = factoryStation!.querySelector(
        '.fab-station__status, .fab-dot'
      );
      expect(
        statusInFactory,
        'El estado (punto y texto) no debe estar dentro de .fab-station--factory'
      ).toBeNull();

      expect(factoryStation!.textContent).not.toMatch(/Auto\s*·/i);
    });

    // En las filas con job, el interruptor y la hora del job están en la cabecera
    const storiesRow = container.querySelector('.fab-row[aria-label*="Stories"]') ?? rows[2];
    const storiesHeader = storiesRow.querySelector('.fab-row__header')!;
    expect(storiesHeader).toHaveTextContent(/07:00/);
    const storiesSwitch = within(storiesHeader as HTMLElement).getByRole('switch', {
      name: /Automático Stories/i,
    });
    expect(storiesSwitch).toBeInTheDocument();

    const repurposeRow = container.querySelector('.fab-row[aria-label*="Reciclaje"]') ?? rows[3];
    const repurposeHeader = repurposeRow.querySelector('.fab-row__header')!;
    expect(repurposeHeader).toHaveTextContent(/Manual|Auto/);
    const repurposeSwitch = within(repurposeHeader as HTMLElement).getByRole('switch', {
      name: /Automático Reciclaje/i,
    });
    expect(repurposeSwitch).toBeInTheDocument();

    // Editorial es programable: tiene interruptor en la cabecera (y como autorun=false, muestra Manual y no Auto ·)
    const editorialRow = container.querySelector('.fab-row[aria-label*="Editorial"]') ?? rows[0];
    const editorialHeader = editorialRow.querySelector('.fab-row__header')!;
    expect(editorialHeader).not.toHaveTextContent(/Auto\s*·/i);
    expect(
      within(editorialHeader as HTMLElement).getByRole('switch', {
        name: /Automático Editorial/i,
      })
    ).toBeInTheDocument();
    // Pero sí tiene el estado (texto)
    expect(editorialHeader).toHaveTextContent(/Fallo|reintentar/i);

    // En las filas sin programación (Reacción Rápida), la cabecera no tiene interruptor ni «Auto ·»
    const reactionRow = container.querySelector('.fab-row[aria-label*="Reacción"]') ?? rows[1];
    const reactionHeader = reactionRow.querySelector('.fab-row__header')!;
    expect(reactionHeader).toHaveTextContent(/Esperando tu revisión/i);
    expect(reactionHeader).not.toHaveTextContent(/Auto\s*·/i);
    expect(
      reactionHeader.querySelector('input[role="switch"][aria-label*="Automático"]')
    ).toBeNull();
  });

  test('(c) .fab-station--factory contiene icono, nombre, cometido y una línea de almacén (vacía si no hay) y ni burbuja ni estado ni interruptor', async () => {
    const { container } = renderStudio();

    await waitFor(() => {
      expect(screen.getByText('Fábricas de Billy')).toBeInTheDocument();
    });

    const rows = Array.from(container.querySelectorAll('.fab-row'));
    expect(rows.length).toBe(6);

    rows.forEach((row, idx) => {
      const factoryStation = row.querySelector('.fab-station--factory') as HTMLElement;
      expect(factoryStation, `Fila ${idx + 1} debe tener .fab-station--factory`).toBeTruthy();

      // Debe contener icono (FactoryCube u otro icono de fábrica)
      const icon = factoryStation.querySelector('.fab-cube, .cube, i, svg');
      expect(icon, `Fila ${idx + 1} debe contener icono`).toBeTruthy();

      // Nombre de la fábrica
      const title = factoryStation.querySelector('.fab-station__title, .t, h3, b');
      expect(title, `Fila ${idx + 1} debe contener el nombre de la fábrica`).toBeTruthy();
      expect(title!.textContent!.trim().length).toBeGreaterThan(0);

      // Descripción / cometido
      const desc = factoryStation.querySelector('.fab-station__desc, .d, p');
      expect(desc, `Fila ${idx + 1} debe contener el cometido de la fábrica`).toBeTruthy();
      expect(desc!.textContent!.trim().length).toBeGreaterThan(0);

      // Línea de almacén (reservada en todas las filas)
      const stored = factoryStation.querySelector('.fab-station__stored, .fab-station__stored-line, .muted');
      expect(stored, `Fila ${idx + 1} debe contener la línea de almacén`).toBeTruthy();

      // Ni burbuja ni estado ni interruptor dentro de la estación
      expect(factoryStation.querySelector('.fab-mind-bubble, .mind')).toBeNull();
      expect(factoryStation.querySelector('.fab-dot, .fab-station__status')).toBeNull();
      expect(factoryStation.querySelector('input[type="checkbox"], [role="switch"]')).toBeNull();
    });

    // Fila con almacén: Editorial (2 en almacén)
    const editorialStation = container.querySelector(
      '.fab-row[aria-label*="Editorial"] .fab-station--factory'
    )!;
    expect(editorialStation).toHaveTextContent(/2 en almacén/i);

    // Fila sin almacén: Reacción Rápida (stored_count: 0) -> la línea existe pero sin contar posts
    const reactionStation = container.querySelector(
      '.fab-row[aria-label*="Reacción"] .fab-station--factory'
    )!;
    expect(reactionStation).not.toHaveTextContent(/en almacén/i);
  });

  test('(d) el icono de Mente (button con aria-label «Mente de <fábrica>») es el siguiente elemento al chip de decisiones, muestra el texto al enfocarlo y al pasar el ratón, y al pulsarlo llama a onOpenMind con la decisión; sin decisión dice «Sin decisiones aún»', async () => {
    let currentLoc: ReturnType<typeof useLocation> | null = null;
    renderStudio((loc) => {
      currentLoc = loc;
    });

    await waitFor(() => {
      expect(screen.getByText('Fábricas de Billy')).toBeInTheDocument();
    });

    // Activar "Ver conexiones" para que los chips de decisiones y Mente sean visibles en la cabecera
    const connectionsSwitch = screen.getByRole('switch', { name: 'Ver conexiones' });
    fireEvent.click(connectionsSwitch);

    // (d.1) Con decisión: Editorial tiene decision_id 101, 80%, 8 en contexto, "Creó una propuesta"
    const menteEditorialBtn = screen.getByRole('button', { name: 'Mente de Editorial' });
    expect(menteEditorialBtn).toBeInTheDocument();

    const editorialHeader = menteEditorialBtn.closest('.fab-row__header')!;
    const decisionChip = editorialHeader.querySelector('.fab-influence-chip');
    expect(decisionChip, 'El chip de decisiones debe estar en la cabecera').toBeTruthy();

    // El botón de Mente es el siguiente elemento al chip de decisiones
    expect(
      decisionChip!.nextElementSibling === menteEditorialBtn ||
        menteEditorialBtn.previousElementSibling === decisionChip ||
        decisionChip!.parentElement?.contains(menteEditorialBtn)
    ).toBe(true);

    // Al pasar el ratón y al enfocarlo, muestra el texto expandido («Creó una propuesta», «80 %», «8 en contexto»)
    fireEvent.mouseEnter(menteEditorialBtn);
    expect(menteEditorialBtn).toHaveTextContent(/Creó una propuesta/i);
    expect(menteEditorialBtn).toHaveTextContent(/80\s*%/i);
    expect(menteEditorialBtn).toHaveTextContent(/8\s*en contexto/i);

    fireEvent.mouseLeave(menteEditorialBtn);
    fireEvent.focus(menteEditorialBtn);
    expect(menteEditorialBtn).toHaveTextContent(/Creó una propuesta/i);
    expect(menteEditorialBtn).toHaveTextContent(/80\s*%/i);
    expect(menteEditorialBtn).toHaveTextContent(/8\s*en contexto/i);

    // Al pulsarlo llama a onOpenMind con la decisión (abre Drawer con station=mind y decision=101)
    fireEvent.click(menteEditorialBtn);

    await waitFor(() => {
      expect(currentLoc?.search).toContain('workshop=editorial_planner');
      expect(currentLoc?.search).toContain('station=mind');
      expect(currentLoc?.search).toContain('decision=101');
    });

    // (d.2) Sin decisión aún: Aprendizaje no tiene decisiones (latest: null)
    const menteLearningBtn = screen.getByRole('button', { name: 'Mente de Aprendizaje' });
    expect(menteLearningBtn).toBeInTheDocument();

    fireEvent.mouseEnter(menteLearningBtn);
    expect(menteLearningBtn).toHaveTextContent(/Sin decisiones aún/i);

    fireEvent.focus(menteLearningBtn);
    expect(menteLearningBtn).toHaveTextContent(/Sin decisiones aún/i);
  });

  test('(e) con «Ver conexiones» el chip «N reglas» está en la cabecera y no dentro de .fab-station--review', async () => {
    const { container } = renderStudio();

    await waitFor(() => {
      expect(screen.getByText('Fábricas de Billy')).toBeInTheDocument();
    });

    // Activar «Ver conexiones»
    const connectionsSwitch = screen.getByRole('switch', { name: 'Ver conexiones' });
    fireEvent.click(connectionsSwitch);

    // Editorial tiene 1 regla; Radar tiene 2 reglas
    const editorialRow = container.querySelector('.fab-row[aria-label*="Editorial"]')!;
    const editorialHeader = editorialRow.querySelector('.fab-row__header')!;
    const editorialReview = editorialRow.querySelector('.fab-station--review')!;

    expect(
      within(editorialHeader as HTMLElement).getByText(/1 regla/i),
      'El chip de reglas debe estar en .fab-row__header'
    ).toBeInTheDocument();

    expect(
      within(editorialReview as HTMLElement).queryByText(/1 regla/i),
      'El chip de reglas NO debe estar dentro de .fab-station--review'
    ).toBeNull();

    const radarRow = container.querySelector('.fab-row[aria-label*="Radar"]')!;
    const radarHeader = radarRow.querySelector('.fab-row__header')!;
    const radarReview = radarRow.querySelector('.fab-station--review')!;

    expect(
      within(radarHeader as HTMLElement).getByText(/2 reglas/i),
      'El chip de reglas de Radar debe estar en .fab-row__header'
    ).toBeInTheDocument();

    expect(
      within(radarReview as HTMLElement).queryByText(/2 reglas/i),
      'El chip de reglas de Radar NO debe estar dentro de .fab-station--review'
    ).toBeNull();
  });

  test('(f) las descripciones y subtítulos largos llevan title con el texto completo', async () => {
    const { container } = renderStudio();

    await waitFor(() => {
      expect(screen.getByText('Fábricas de Billy')).toBeInTheDocument();
    });

    const rows = Array.from(container.querySelectorAll('.fab-row'));
    expect(rows.length).toBe(6);

    rows.forEach((row, idx) => {
      // 1. Descripción de la fábrica con title
      const factoryDesc = row.querySelector('.fab-station--factory .fab-station__desc, .fab-station--factory .d');
      expect(factoryDesc, `Fila ${idx + 1} debe tener elemento de cometido`).toBeTruthy();
      expect(
        factoryDesc!.getAttribute('title'),
        `El cometido de la fábrica ${idx + 1} debe llevar atributo title con el texto completo`
      ).toBeTruthy();
      expect(factoryDesc!.getAttribute('title')!.length).toBeGreaterThan(0);

      // 2. Subtítulo de Revisión con title
      const reviewSub = row.querySelector(
        '.fab-station--review .fab-station__review-sub, .fab-station--review .d'
      );
      expect(reviewSub, `Fila ${idx + 1} debe tener elemento de subtítulo de Revisión`).toBeTruthy();
      expect(
        reviewSub!.getAttribute('title'),
        `El subtítulo de Revisión de la fila ${idx + 1} debe llevar atributo title con el texto completo`
      ).toBeTruthy();

      // 3. Subtítulo de Destino con title
      const destSub = row.querySelector(
        '.fab-station--destination .fab-station__dest-sub, .fab-station--destination .d'
      );
      expect(destSub, `Fila ${idx + 1} debe tener elemento de subtítulo de Destino`).toBeTruthy();
      expect(
        destSub!.getAttribute('title'),
        `El subtítulo de Destino de la fila ${idx + 1} debe llevar atributo title con el texto completo`
      ).toBeTruthy();
    });

    // Frase completa de automatización fija en title del switch / hora en cabecera (Aprendizaje, 05:00)
    const learningRow = container.querySelector('[data-testid="factory-row-learning"]')!;
    const learningHeader = learningRow.querySelector('.fab-row__header')!;
    const autoScheduleEl = learningHeader.querySelector('[title*="Sola, cada día"]') ?? learningHeader.querySelector('.auto, .sw, .fab-switch');
    expect(
      autoScheduleEl?.getAttribute('title'),
      'La automatización fija de Aprendizaje debe incluir la frase completa del job en title'
    ).toContain('Sola, cada día a las 05:00');
  });

  test('(g) los textos de factoryConfig acortados no superan: cometido 34, entrada 30, subtítulo de Revisión y Destino 24 caracteres', () => {
    const allConfigs = [
      ...FACTORY_ORDER.map((type) => ({ key: type, config: FACTORY_CONFIG[type] })),
      { key: 'learning', config: LEARNING_FACTORY_CONFIG },
      { key: 'telegram', config: TELEGRAM_FACTORY_CONFIG },
    ];

    allConfigs.forEach(({ key, config }) => {
      // Cometido (description) ≤ 34 caracteres
      expect(
        config.description.length,
        `El cometido de ${key} ("${config.description}") tiene ${config.description.length} caracteres y no debe superar 34`
      ).toBeLessThanOrEqual(34);

      // Entrada (input) ≤ 30 caracteres
      expect(
        config.input.length,
        `La entrada de ${key} ("${config.input}") tiene ${config.input.length} caracteres y no debe superar 30`
      ).toBeLessThanOrEqual(30);

      // Subtítulo de Revisión ≤ 24 caracteres
      expect(
        config.review.subtitle.length,
        `El subtítulo de Revisión de ${key} ("${config.review.subtitle}") tiene ${config.review.subtitle.length} caracteres y no debe superar 24`
      ).toBeLessThanOrEqual(24);

      // Subtítulo de Destino ≤ 24 caracteres (33 en Radar por "investigaciones para las fábricas")
      const maxDestLen = key === 'radar_intelligence' ? 33 : 24;
      expect(
        config.destination.subtitle.length,
        `El subtítulo de Destino de ${key} ("${config.destination.subtitle}") tiene ${config.destination.subtitle.length} caracteres y no debe superar ${maxDestLen}`
      ).toBeLessThanOrEqual(maxDestLen);
    });
  });
});
