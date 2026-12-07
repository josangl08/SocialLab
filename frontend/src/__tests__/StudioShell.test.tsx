import { render, screen, fireEvent, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import HermesStudioPage from '../components/studio/HermesStudioPage';
import { WorkshopsHub } from '../components/studio/WorkshopsHub';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import type { FactoryMindSummary, InstagramAccount, WorkshopHubItem } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
  },
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    listWorkshops: vi.fn(),
    getPerformanceInsights: vi.fn(),
    getMind: vi.fn(),
    listRadarRecommendations: vi.fn(),
    setAutorun: vi.fn(),
    dismissPerformanceInsight: vi.fn(),
    withdrawRadarRecommendation: vi.fn(),
    getSession: vi.fn(),
    startWorkshop: vi.fn(),
    chainToWorkshop: vi.fn(),
    discardWorkshop: vi.fn(),
  },
}));

vi.mock('../components/studio/ContentStudio', () => ({
  default: () => <div data-testid="content-studio">Content Studio Pieza Suelta</div>,
}));

class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof ResizeObserverMock }).ResizeObserver = ResizeObserverMock;

const makeItems = (overrides: Partial<Record<WorkshopHubItem['workshop_type'], Partial<WorkshopHubItem>>> = {}): WorkshopHubItem[] => {
  const base: WorkshopHubItem[] = [
    {
      workshop_type: 'editorial_planner',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
      schedule: { freq: 'weekly', day: 6, hour: 22, timezone: 'UTC' },
    },
    {
      workshop_type: 'rapid_reaction',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'daily_stories',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
      schedule: { freq: 'daily', day: 0, hour: 7, timezone: 'UTC' },
    },
    {
      workshop_type: 'repurposing_evergreen',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
      schedule: { freq: 'weekly', day: 0, hour: 6, timezone: 'UTC' },
    },
    {
      workshop_type: 'radar_intelligence',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
      schedule: { freq: 'weekly', day: 0, hour: 7, timezone: 'UTC' },
    },
  ];
  return base.map((item) => ({
    ...item,
    ...(overrides[item.workshop_type] ?? {}),
  }));
};

const mockMindData: Record<string, FactoryMindSummary> = {
  editorial_planner: {
    latest: null,
    influences: { directives: ['dir-1'], lessons: [], rules: [] },
    rule_count: 0,
    edited_posts_of: [],
  },
  radar_intelligence: {
    latest: null,
    influences: { directives: [], lessons: [], rules: [] },
    rule_count: 0,
    edited_posts_of: [],
  },
};

const findReportCard = (reportText: HTMLElement, expectedBillyState: string): HTMLElement => {
  const nonHeaderAvatars = screen
    .getAllByRole('img', { name: `Billy: ${expectedBillyState}` })
    .filter((el) => !el.closest('header'));
  expect(nonHeaderAvatars.length).toBeGreaterThanOrEqual(1);
  const reportAvatar = nonHeaderAvatars[0];

  let node: HTMLElement | null = reportText;
  while (node && !node.contains(reportAvatar)) {
    node = node.parentElement;
  }
  expect(node).not.toBeNull();
  expect(node?.tagName).not.toBe('HEADER');
  expect(node?.classList.contains('workshops-hub')).toBe(false);
  return node as HTMLElement;
};

describe('StudioShell (specs/studio-shell/spec.md)', () => {
  const originalScrollIntoView = Element.prototype.scrollIntoView;

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);
    vi.mocked(workshopsApi.getMind).mockResolvedValue({});
    vi.mocked(workshopsApi.listRadarRecommendations).mockResolvedValue([]);
  });

  afterEach(() => {
    Element.prototype.scrollIntoView = originalScrollIntoView;
  });

  test('cabecera única y opaca, sin banner duplicado ni bg-white, con título "Fábricas de Billy", avatar de Billy y sin botón de Buzón', async () => {
    const accounts: InstagramAccount[] = [
      {
        id: 1,
        username: 'tu_cuenta',
        account_name: 'Tu Cuenta',
        telegram_chat_id: '123456',
        is_active: true,
        expires_at: '',
      },
    ];
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      if (url.includes('/instagram/accounts')) return accounts;
      if (url.includes('/api/telegram/settings')) {
        return {
          briefing: { enabled: true, hour: 9 },
          notify_status: true,
          notify_reconnect: true,
          review_mode: {},
        };
      }
      return {};
    });
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(makeItems());

    const { container } = render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    const title = await screen.findByRole('heading', { name: 'Fábricas de Billy' });
    const headers = container.querySelectorAll('header');
    expect(headers).toHaveLength(1);

    const header = headers[0];
    expect(container.querySelector('.hermes-studio-page__header')).not.toBeInTheDocument();
    expect(header.className).not.toMatch(/\bbg-white\b/);
    expect(header.querySelector('.bg-white')).toBeNull();
    expect(screen.queryByRole('heading', { name: /Hermes Studio/i })).not.toBeInTheDocument();
    expect(within(header).getByRole('heading', { name: 'Fábricas de Billy' })).toBe(title);
    expect(within(header).getByRole('img', { name: /^Billy:/i })).toBeInTheDocument();
    expect(within(header).queryByRole('button', { name: /buzón|telegram|móvil|connect/i })).not.toBeInTheDocument();
  });

  test('un único énfasis primario en la barra ("+ Pieza suelta" primario y "Ver conexiones" secundario, sin clases prohibidas)', () => {
    render(<WorkshopsHub items={makeItems()} mindData={mockMindData} onOpenPieceMode={vi.fn()} />);

    const title = screen.getByRole('heading', { name: 'Fábricas de Billy' });
    const header = title.closest('header');
    expect(header).not.toBeNull();
    const headerEl = header as HTMLElement;

    const pieceBtn = within(headerEl).getByRole('button', { name: /pieza suelta/i });
    expect(pieceBtn).toBeInTheDocument();

    const connectionsCtrl =
      within(headerEl).queryByRole('switch', { name: /ver conexiones/i }) ??
      within(headerEl).queryByRole('button', { name: /ver conexiones/i }) ??
      within(headerEl).getByLabelText(/ver conexiones/i);
    expect(connectionsCtrl).toBeInTheDocument();
    expect(connectionsCtrl.className).not.toMatch(/primary/i);
    expect(connectionsCtrl.closest('button, .btn, .fab-header__connections')?.className ?? '').not.toMatch(/primary/i);

    expect(headerEl.className).not.toMatch(/\b(btn-primary|btn-outline-primary|bg-white|bg-light)\b/);
    expect(headerEl.querySelectorAll('.btn-primary, .btn-outline-primary, .bg-white, .bg-light')).toHaveLength(0);
  });

  test('chips de estado con glifo SVG distinto por estado, cifras en 0 sin desaparecer y pausada en gris (nunca ámbar)', () => {
    const mixedItems = makeItems({
      rapid_reaction: { state: 'needs_review', stage: 'review' },
      repurposing_evergreen: { state: 'idle', autorun: false },
    });

    render(<WorkshopsHub items={mixedItems} />);

    const header = screen.getByRole('heading', { name: 'Fábricas de Billy' }).closest('header') as HTMLElement;
    expect(header).not.toBeNull();

    const chipPatterns = [
      /\b0\s*en marcha\b/i,
      /\b3\s*en espera\b/i,
      /\b1\s*por revisar\b/i,
      /\b1\s*pausad[ao]s?\b/i,
      /\b0\s*con fallo\b/i,
    ];

    const shapes = chipPatterns.map((pattern) => {
      const textMatch = within(header).getByText(pattern);
      const chip = textMatch.closest('button, span, [class*="chip"], [class*="badge"]') as HTMLElement | null;
      expect(chip).not.toBeNull();
      const svg = chip?.querySelector('svg');
      expect(svg).not.toBeNull();
      return (svg as SVGSVGElement).innerHTML.trim();
    });

    expect(new Set(shapes).size).toBe(5);

    const pausedChip = within(header).getByText(/\b1\s*pausad[ao]s?\b/i).closest('button, span, [class*="chip"], [class*="badge"]') as HTMLElement;
    expect(pausedChip.innerHTML).not.toMatch(/fab-dot--amber|--sl-attn|#f59e0b|\bamber\b/i);

    const pausedRow = screen.getByRole('button', { name: 'Fábrica Reciclaje' });
    expect(pausedRow.innerHTML).not.toMatch(/fab-dot--amber|--sl-attn|#f59e0b/i);
  });

  test('atajo desde los chips "por revisar" y "en almacén" desplaza la vista al servicio correspondiente', () => {
    const scrolledElements: Element[] = [];
    Element.prototype.scrollIntoView = function (this: Element) {
      scrolledElements.push(this);
    };

    const items = makeItems({
      rapid_reaction: { state: 'needs_review', stage: 'review', stored_count: 5 },
    });

    render(<WorkshopsHub items={items} />);

    const header = screen.getByRole('heading', { name: 'Fábricas de Billy' }).closest('header') as HTMLElement;
    expect(header).not.toBeNull();

    const reviewChipBtn = within(header).getByRole('button', { name: /por revisar/i });
    fireEvent.click(reviewChipBtn);
    expect(scrolledElements.some((el) => /Sala de Revisión/i.test(el.textContent ?? ''))).toBe(true);

    scrolledElements.length = 0;
    const storeChipBtn = within(header).getByRole('button', { name: /en (el )?almacén/i });
    fireEvent.click(storeChipBtn);
    expect(scrolledElements.some((el) => /Almacén/i.test(el.textContent ?? ''))).toBe(true);
  });

  test('servicio Buzón en "Servicios del estudio" muestra "Vinculado" cuando Telegram está vinculado y abre el panel', async () => {
    const accounts: InstagramAccount[] = [
      {
        id: 1,
        username: 'tu_cuenta',
        account_name: 'Tu Cuenta',
        telegram_chat_id: '123456',
        is_active: true,
        expires_at: '',
      },
    ];
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      if (url.includes('/instagram/accounts')) return accounts;
      if (url.includes('/api/telegram/settings')) {
        return {
          briefing: { enabled: true, hour: 9 },
          notify_status: true,
          notify_reconnect: true,
          review_mode: {},
        };
      }
      return {};
    });
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(makeItems());

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    const services = await screen.findByRole('region', { name: /Servicios del estudio/i });
    const buzonBtn = within(services).getByRole('button', { name: /Buzón/i });
    expect(buzonBtn).toHaveTextContent(/Vinculado/i);
    expect(buzonBtn).not.toHaveTextContent(/Sin vincular/i);

    fireEvent.click(buzonBtn);
    expect(await screen.findByTestId('telegram-panel')).toBeInTheDocument();
  });

  test('servicio Buzón en "Servicios del estudio" muestra "Sin vincular" sin Telegram y abre el panel con opción de vincular', async () => {
    const accounts: InstagramAccount[] = [
      {
        id: 1,
        username: 'tu_cuenta',
        account_name: 'Tu Cuenta',
        telegram_chat_id: null,
        is_active: true,
        expires_at: '',
      },
    ];
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      if (url.includes('/instagram/accounts')) return accounts;
      if (url.includes('/api/telegram/settings')) {
        return {
          briefing: { enabled: true, hour: 9 },
          notify_status: true,
          notify_reconnect: true,
          review_mode: {},
        };
      }
      return {};
    });
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(makeItems());

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    const services = await screen.findByRole('region', { name: /Servicios del estudio/i });
    const buzonBtn = within(services).getByRole('button', { name: /Buzón/i });
    expect(buzonBtn).toHaveTextContent(/Sin vincular/i);

    fireEvent.click(buzonBtn);
    const panel = await screen.findByTestId('telegram-panel');
    expect(within(panel).getByRole('button', { name: /vincular|generar código/i })).toBeInTheDocument();
  });

  test('parte de Billy en situación "por revisar" (waiting): cuenta decisiones y piezas, nombra fábrica con 1 elemento y no muestra aviso "Tienes … pendiente"', () => {
    const onOpenStation = vi.fn();
    const itemsMixedPending = makeItems({
      rapid_reaction: { state: 'needs_review', stage: 'fabrication', session_id: 'sess-rr' },
      editorial_planner: { state: 'needs_review', stage: 'review', session_id: 'sess-ed' },
    });

    const { rerender } = render(<WorkshopsHub items={itemsMixedPending} onOpenStation={onOpenStation} />);

    expect(screen.queryByText(/Tienes\s+\d+.*(?:pendiente|para revisar)/i)).not.toBeInTheDocument();

    const reportText = screen.getByText('Tengo 1 decisión y 1 pieza esperándote.');
    const reportCard = findReportCard(reportText, 'esperando');

    const pendingBtn = within(reportCard).getByRole('button', { name: /Ver pendientes/i });
    fireEvent.click(pendingBtn);
    expect(onOpenStation).toHaveBeenCalledTimes(1);

    const singlePieceItems = makeItems({
      rapid_reaction: { state: 'needs_review', stage: 'review', session_id: 'sess-rr' },
    });
    rerender(<WorkshopsHub items={singlePieceItems} onOpenStation={onOpenStation} />);

    const singleText = screen.getByText('Tengo 1 pieza de Reacción Rápida esperándote.');
    findReportCard(singleText, 'esperando');
  });

  test('parte de Billy en situación "con fallo" (failed): nombra fábrica, paso legible y causa para failure_code conocidos', () => {
    const onOpenFactory = vi.fn();
    const onOpenStation = vi.fn();

    const quotaItems = makeItems({
      rapid_reaction: {
        state: 'failed',
        step_key: 'angles',
        failure_code: 'quota',
        summary: 'Gemini no tiene cuota disponible ahora.',
        session_id: 'sess-fail-1',
      },
    });

    const { rerender } = render(
      <WorkshopsHub items={quotaItems} onOpenFactory={onOpenFactory} onOpenStation={onOpenStation} />
    );

    const quotaText = screen.getByText(
      'No he podido terminar Reacción Rápida: me he quedado en «Ángulos». Gemini no tiene cuota disponible ahora. Ábrela y lo reintento.'
    );
    const reportCard = findReportCard(quotaText, 'fallo');
    expect(reportCard.textContent).not.toMatch(/\bangles\b/);

    const openBtn = within(reportCard).getByRole('button', { name: /Abrir Reacción Rápida/i });
    fireEvent.click(openBtn);
    expect(onOpenFactory.mock.calls.length + onOpenStation.mock.calls.length).toBeGreaterThanOrEqual(1);
    if (onOpenFactory.mock.calls.length > 0) {
      expect(onOpenFactory).toHaveBeenCalledWith('rapid_reaction');
    } else {
      expect(onOpenStation).toHaveBeenCalledWith('rapid_reaction', expect.any(String));
    }

    const otherCauses: Array<{ code: string; summary: string }> = [
      { code: 'timeout', summary: 'Gemini ha tardado demasiado en responder.' },
      { code: 'missing_input', summary: 'No hay fotos nuevas en la carpeta de Drive.' },
      { code: 'unreadable', summary: 'La respuesta no traía ángulos legibles.' },
      { code: 'drive_disconnected', summary: 'Drive está desconectado.' },
    ];

    for (const { code, summary } of otherCauses) {
      rerender(
        <WorkshopsHub
          items={makeItems({
            rapid_reaction: {
              state: 'failed',
              step_key: 'angles',
              failure_code: code,
              summary,
              session_id: 'sess-fail-1',
            },
          })}
          onOpenFactory={onOpenFactory}
        />
      );
      const causeText = screen.getByText(
        `No he podido terminar Reacción Rápida: me he quedado en «Ángulos». ${summary} Ábrela y lo reintento.`
      );
      findReportCard(causeText, 'fallo');
    }
  });

  test('parte de Billy con causa desconocida (unexpected o fallo antiguo sin failure_code) no muestra mensaje interno ni texto antiguo', () => {
    const unexpectedItems = makeItems({
      rapid_reaction: {
        state: 'failed',
        step_key: 'angles',
        failure_code: 'unexpected',
        summary: 'KeyError: internal_trace_secret',
        session_id: 'sess-fail-unexpected',
      },
    });

    const { rerender } = render(<WorkshopsHub items={unexpectedItems} />);

    const unexpectedText = screen.getByText(
      'No he podido terminar Reacción Rápida: me he quedado en «Ángulos». No sé qué ha pasado. Ábrela y lo reintento.'
    );
    findReportCard(unexpectedText, 'fallo');
    expect(screen.queryByText(/KeyError|internal_trace_secret/)).not.toBeInTheDocument();

    const legacyItems = makeItems({
      rapid_reaction: {
        state: 'failed',
        step_key: 'angles',
        failure_code: null,
        summary: 'Hermes no devolvió ángulos legibles; reintenta',
        session_id: 'sess-fail-legacy',
      },
    });
    rerender(<WorkshopsHub items={legacyItems} />);

    const legacyText = screen.getByText(
      'No he podido terminar Reacción Rápida: me he quedado en «Ángulos». No sé qué ha pasado. Ábrela y lo reintento.'
    );
    findReportCard(legacyText, 'fallo');
    expect(screen.queryByText(/Hermes no devolvió/i)).not.toBeInTheDocument();
  });

  test('parte de Billy en situación "en marcha" (working) sin nada pendiente ni en fallo no muestra botón primario', () => {
    const workingItems = makeItems({
      editorial_planner: {
        state: 'working',
        step_key: 'produce',
        substep_progress: 'paso 3 de 5',
        session_id: 'sess-work-1',
      },
    });

    render(<WorkshopsHub items={workingItems} />);

    const workingText = screen.getByText(
      'Estoy liado con Editorial: voy por «Producción», paso 3 de 5. En cuanto esté, lo tienes aquí.'
    );
    const reportCard = findReportCard(workingText, 'trabajando');
    expect(within(reportCard).queryAllByRole('button')).toHaveLength(0);
  });

  test('parte de Billy en situación "sin trabajo" (idle): sin botón primario y sin datos que la app no tiene', () => {
    const idleItems = makeItems({
      radar_intelligence: { state: 'stored', stored_count: 3 },
    });

    render(<WorkshopsHub items={idleItems} />);

    const idleText = screen.getByText('Todo recogido por aquí. No hay nada en marcha.');
    const reportCard = findReportCard(idleText, 'en reposo');
    expect(within(reportCard).queryAllByRole('button')).toHaveLength(0);
    expect(reportCard.textContent).not.toMatch(/plazo|hora límite|\d+\s*de\s*\d+\s*piezas|publicación en instagram/i);
  });

  test('parte de Billy respeta prioridad fallo > por revisar > en marcha > reposo', () => {
    const allActiveItems = makeItems({
      daily_stories: {
        state: 'failed',
        step_key: 'story',
        failure_code: 'timeout',
        summary: 'Gemini ha tardado demasiado en responder.',
        session_id: 'sess-fail-stories',
      },
      rapid_reaction: {
        state: 'needs_review',
        stage: 'review',
        session_id: 'sess-rr-review',
      },
      editorial_planner: {
        state: 'working',
        step_key: 'produce',
        substep_progress: 'paso 2 de 5',
        session_id: 'sess-ed-work',
      },
    });

    const { rerender } = render(<WorkshopsHub items={allActiveItems} />);

    const failText = screen.getByText(/No he podido terminar Stories Diarias: me he quedado en «Secuencia»\./);
    const failCard = findReportCard(failText, 'fallo');
    expect(within(failCard).getByRole('button', { name: /Abrir Stories Diarias/i })).toBeInTheDocument();
    expect(screen.queryByText(/Tengo 1/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Estoy liado/)).not.toBeInTheDocument();

    const reviewAndWorkingItems = makeItems({
      rapid_reaction: {
        state: 'needs_review',
        stage: 'review',
        session_id: 'sess-rr-review',
      },
      editorial_planner: {
        state: 'working',
        step_key: 'produce',
        substep_progress: 'paso 2 de 5',
        session_id: 'sess-ed-work',
      },
    });
    rerender(<WorkshopsHub items={reviewAndWorkingItems} />);

    const reviewText = screen.getByText('Tengo 1 pieza de Reacción Rápida esperándote.');
    const reviewCard = findReportCard(reviewText, 'esperando');
    expect(within(reviewCard).getByRole('button', { name: /Ver pendientes/i })).toBeInTheDocument();
    expect(screen.queryByText(/Estoy liado/)).not.toBeInTheDocument();
  });
});
