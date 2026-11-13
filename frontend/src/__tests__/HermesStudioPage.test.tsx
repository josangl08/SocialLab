import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import HermesStudioPage from '../components/studio/HermesStudioPage';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import type { InstagramAccount, WorkshopHubItem, WorkshopSession } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
  },
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    listWorkshops: vi.fn(),
    getPerformanceInsights: vi.fn(),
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

describe('HermesStudioPage Component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  const mockAccounts: InstagramAccount[] = [
    {
      id: 1,
      username: 'cuenta_principal',
      account_name: 'Cuenta Principal',
      profile_picture_url: '',
      is_active: true,
      expires_at: '',
    },
    {
      id: 2,
      username: 'cuenta_secundaria',
      account_name: 'Cuenta Secundaria',
      profile_picture_url: '',
      is_active: true,
      expires_at: '',
    },
  ];

  const mockItems: WorkshopHubItem[] = [
    {
      workshop_type: 'editorial_planner',
      state: 'idle',
      summary: 'Sin ejecuciones',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'rapid_reaction',
      state: 'needs_review',
      summary: 'Revisión pendiente',
      session_id: 'sess-rr-1',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
    {
      workshop_type: 'repurposing_evergreen',
      state: 'idle',
      summary: 'Sin ejecuciones',
      session_id: null,
      queue_count: 3,
      stored_count: 0,
      autorun: false,
    },
  ];

  test('conecta y carga cuentas y estado de la planta', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValueOnce(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValueOnce([]);

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(apiClient.get).toHaveBeenCalledWith('/instagram/accounts')
    );
    await waitFor(() =>
      expect(workshopsApi.listWorkshops).toHaveBeenCalledWith(1)
    );

    expect(screen.getByRole('heading', { name: 'Fábricas de Hermes' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Cuenta de Instagram' })).toBeInTheDocument();
  });

  test('muestra aviso si no hay cuentas conectadas', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce([]);

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(
        screen.getByText('Conecta una cuenta de Instagram para usar el Studio.')
      ).toBeInTheDocument()
    );
  });

  test('no muestra el aviso de cuenta mientras las cuentas se están cargando', () => {
    vi.mocked(apiClient.get).mockReturnValueOnce(new Promise(() => {}));

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    expect(screen.queryByText('Conecta una cuenta de Instagram para usar el Studio.')).not.toBeInTheDocument();
  });

  test('cambiar de modo a pieza suelta monta ContentStudio y volver regresa a la planta', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByRole('heading', { name: 'Fábricas de Hermes' })).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: '+ Pieza suelta' }));
    expect(screen.getByTestId('content-studio')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '← Volver a la Planta' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '← Volver a la Planta' }));
    expect(screen.getByRole('heading', { name: 'Fábricas de Hermes' })).toBeInTheDocument();
  });

  test('no existe "Línea de Fabricación": nunca se monta una pantalla aparte y la Planta permanece a la vista', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);

    render(
      <MemoryRouter initialEntries={['/studio?workshop=editorial_planner']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByRole('heading', { name: 'Fábricas de Hermes' })).toBeInTheDocument());
    expect(screen.queryByLabelText('Línea de Fabricación')).not.toBeInTheDocument();
    expect(screen.queryByTestId('workshop-line')).not.toBeInTheDocument();
  });

  test('pulsar la estación Destino de una fila abre el panel en Destino y pulsar la fila sin sesión lo abre en Entrada', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByRole('heading', { name: 'Fábricas de Hermes' })).toBeInTheDocument());

    // Pulsar estación Destino de Reacción Rápida abre el panel en Destino
    const destButton = screen.getByRole('button', { name: /estación destino de reacción rápida/i });
    fireEvent.click(destButton);

    const drawer = await screen.findByRole('complementary', { name: /fábrica reacción rápida/i });
    expect(drawer).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /destino/i })).toHaveAttribute('aria-selected', 'true');

    // Cerrar panel
    fireEvent.click(screen.getByRole('button', { name: 'Cerrar fábrica' }));

    // Pulsar fila sin sesión (Editorial) lo abre en Entrada
    const editorialRow = screen.getByRole('button', { name: 'Fábrica Editorial' });
    fireEvent.click(editorialRow);

    await waitFor(() => {
      expect(screen.getByRole('complementary', { name: /fábrica editorial/i })).toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: /entrada/i })).toHaveAttribute('aria-selected', 'true');
  });

  test('?workshop=&station= reabre el panel y cerrarlo limpia la query', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);

    render(
      <MemoryRouter initialEntries={['/studio?workshop=editorial_planner&station=fabrication']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByRole('complementary', { name: /fábrica editorial/i })).toBeInTheDocument()
    );
    expect(screen.getByRole('tab', { name: /fábrica/i })).toHaveAttribute('aria-selected', 'true');

    // Cerrar limpia la query
    fireEvent.click(screen.getByRole('button', { name: 'Cerrar fábrica' }));
    await waitFor(() =>
      expect(screen.queryByRole('complementary', { name: /fábrica editorial/i })).not.toBeInTheDocument()
    );
  });

  test('"Comenzar Fabricación" deja la Planta visible y la recarga', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);
    vi.mocked(workshopsApi.startWorkshop).mockResolvedValue({
      id: 'sess-new-1',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'fabrication',
      status: 'running',
      trigger: 'manual',
      input: {},
      substeps: [],
      metadata: {},
      created_at: '',
      updated_at: '',
    });

    render(
      <MemoryRouter initialEntries={['/studio?workshop=editorial_planner&station=input']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByRole('complementary', { name: /fábrica editorial/i })).toBeInTheDocument()
    );
    expect(screen.getByRole('heading', { name: 'Fábricas de Hermes' })).toBeInTheDocument();

    const initialCallCount = vi.mocked(workshopsApi.listWorkshops).mock.calls.length;

    // Pulsar Comenzar en la zona de entrada
    const comenzarBtn = screen.getByRole('button', { name: 'Comenzar Fabricación' });
    fireEvent.click(comenzarBtn);

    await waitFor(() => {
      expect(workshopsApi.startWorkshop).toHaveBeenCalled();
      expect(workshopsApi.listWorkshops).toHaveBeenCalledTimes(initialCallCount + 1);
    });
    // La Planta sigue en el DOM
    expect(screen.getByRole('heading', { name: 'Fábricas de Hermes' })).toBeInTheDocument();
  });

  test('encadenar abre el panel del taller destino', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);
    vi.mocked(workshopsApi.getSession).mockResolvedValue({
      id: 'sess-rr-1',
      account_id: 1,
      workshop_type: 'rapid_reaction',
      stage: 'destination',
      status: 'ready',
      trigger: 'manual',
      input: {},
      substeps: [],
      metadata: {},
      created_at: '',
      updated_at: '',
    });
    vi.mocked(workshopsApi.chainToWorkshop).mockResolvedValue({
      id: 'sess-chained-stories',
      account_id: 1,
      workshop_type: 'daily_stories',
      stage: 'input',
      status: 'paused',
      trigger: 'manual',
      input: {},
      substeps: [],
      metadata: {},
      created_at: '',
      updated_at: '',
    });

    render(
      <MemoryRouter initialEntries={['/studio?workshop=rapid_reaction&station=destination&session=sess-rr-1']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByRole('complementary', { name: /fábrica reacción rápida/i })).toBeInTheDocument()
    );

    const encadenarBtn = screen.getByRole('button', { name: 'Encadenar' });
    fireEvent.click(encadenarBtn);

    // Debe abrir el panel del taller destino (daily_stories)
    await waitFor(() => {
      expect(screen.getByRole('complementary', { name: /fábrica stories diarias/i })).toBeInTheDocument();
    });
  });

  test('"Ver razón" y "Ver qué falló" abren Mente con "← Volver a <fase>"', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);

    const mockSession: WorkshopSession = {
      id: 'sess-rr-1',
      account_id: 1,
      workshop_type: 'rapid_reaction',
      stage: 'fabrication',
      status: 'paused',
      trigger: 'manual',
      input: { topic: 'Tema' },
      substeps: [
        { id: 1, session_id: 'sess-rr-1', step_key: 'extract', position: 1, status: 'done', payload: {}, decision_ids: [501], created_at: '' },
        { session_id: 'sess-rr-1', step_key: 'angles', position: 2, status: 'review', payload: {}, decision_ids: [], created_at: '' },
      ],
      metadata: {},
      created_at: '',
      updated_at: '',
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(mockSession);

    render(
      <MemoryRouter initialEntries={['/studio?workshop=rapid_reaction&station=fabrication&session=sess-rr-1']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    const factoryDrawer = await screen.findByRole('complementary', { name: /fábrica reacción rápida/i });
    expect(factoryDrawer).toBeInTheDocument();

    // 1. "Ver razón" abre pestaña Mente con botón para volver
    fireEvent.click(screen.getByRole('button', { name: /ver razón/i }));

    // Debe mostrar la pestaña Mente activa y el botón de regreso a la fase previa
    const backBtn = await screen.findByRole('button', { name: /← Volver a fabricación/i });
    expect(backBtn).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /mente/i })).toHaveAttribute('aria-selected', 'true');

    // Pulsar botón de regreso vuelve a la fase previa (Fabricación)
    fireEvent.click(backBtn);
    await waitFor(() => {
      expect(screen.getByRole('tab', { name: /fábrica/i })).toHaveAttribute('aria-selected', 'true');
    });

    // 2. "Ver qué falló" en sesión fallida abre Mente con el fallo y botón para volver
    const failedSession = {
      ...mockSession,
      status: 'failed',
      metadata: { failure: { step: 'angles', message: 'Error de conexión con Gemini' } },
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(failedSession as never);

    // Re-render en la sesión fallida
    fireEvent.click(screen.getByRole('button', { name: /ver qué falló/i }));

    const backFromFailBtn = await screen.findByRole('button', { name: /← Volver a fabricación/i });
    expect(backFromFailBtn).toBeInTheDocument();
    expect(screen.getByText(/Error de conexión con Gemini/i)).toBeInTheDocument();
  });

  test('"Sala de Revisión" y "Cola de Reciclaje" de Servicios abren su panel', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByRole('heading', { name: 'Fábricas de Hermes' })).toBeInTheDocument());

    // Sala de Revisión abre la primera fábrica pendiente en Revisión
    fireEvent.click(screen.getByRole('button', { name: /Sala de Revisión/i }));
    await waitFor(() => {
      expect(screen.getByRole('complementary', { name: /fábrica reacción rápida/i })).toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: /revisión/i })).toHaveAttribute('aria-selected', 'true');

    // Cerrar
    fireEvent.click(screen.getByRole('button', { name: 'Cerrar fábrica' }));

    // Cola de Reciclaje abre la Entrada de Reciclaje
    fireEvent.click(screen.getByRole('button', { name: /Cola de Reciclaje/i }));
    await waitFor(() => {
      expect(screen.getByRole('complementary', { name: /fábrica reciclaje/i })).toBeInTheDocument();
    });
    expect(screen.getByRole('tab', { name: /entrada/i })).toHaveAttribute('aria-selected', 'true');
  });

  test('el "×" de una directiva de la Planta llama a withdrawRadarRecommendation y no a dismissPerformanceInsight; si falla, la píldora sigue', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    const mockDirectives = [
      {
        id: 42,
        account_id: 1,
        insight_type: 'algorithm_directive' as const,
        insight_key: 'dir-42',
        title: 'Directiva del Radar en Planta',
        summary: 'Resumen directiva',
        metrics_payload: {},
        confidence_score: 0.9,
        status: 'approved' as const,
        generated_at: '2026-10-27T10:00:00Z',
      },
    ];
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue(mockDirectives);
    vi.mocked(workshopsApi.withdrawRadarRecommendation).mockResolvedValueOnce({ withdrawn: true });

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    expect(await screen.findByText('Directiva del Radar en Planta')).toBeInTheDocument();

    const dismissBtn = screen.getByRole('button', { name: /Descartar Directiva del Radar en Planta/i });
    fireEvent.click(dismissBtn);

    // Debe llamar a withdrawRadarRecommendation(42) y NO a dismissPerformanceInsight
    await waitFor(() => {
      expect(workshopsApi.withdrawRadarRecommendation).toHaveBeenCalledWith(42);
    });
    expect(workshopsApi.dismissPerformanceInsight).not.toHaveBeenCalled();

    // La píldora se elimina
    await waitFor(() => {
      expect(screen.queryByText('Directiva del Radar en Planta')).not.toBeInTheDocument();
    });
  });

  test('si withdrawRadarRecommendation falla al descartar una directiva de la Planta, la píldora sigue visible y muestra error', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    const mockDirectives = [
      {
        id: 42,
        account_id: 1,
        insight_type: 'algorithm_directive' as const,
        insight_key: 'dir-42',
        title: 'Directiva del Radar en Planta',
        summary: 'Resumen directiva',
        metrics_payload: {},
        confidence_score: 0.9,
        status: 'approved' as const,
        generated_at: '2026-10-27T10:00:00Z',
      },
    ];
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue(mockDirectives);
    vi.mocked(workshopsApi.withdrawRadarRecommendation).mockRejectedValueOnce(new Error('Network error'));

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    expect(await screen.findByText('Directiva del Radar en Planta')).toBeInTheDocument();

    const dismissBtn = screen.getByRole('button', { name: /Descartar Directiva del Radar en Planta/i });
    fireEvent.click(dismissBtn);

    await waitFor(() => {
      expect(workshopsApi.withdrawRadarRecommendation).toHaveBeenCalledWith(42);
    });

    // La píldora sigue en pantalla y muestra error
    expect(screen.getByText('Directiva del Radar en Planta')).toBeInTheDocument();
    expect(await screen.findByText(/No se pudo retirar la directiva|No se pudo descartar la directiva/i)).toBeInTheDocument();
  });
});
