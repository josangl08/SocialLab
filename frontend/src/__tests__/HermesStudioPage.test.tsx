import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import HermesStudioPage from '../components/studio/HermesStudioPage';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import type { InstagramAccount, WorkshopHubItem } from '../types';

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
  },
}));

vi.mock('../components/studio/WorkshopsHub', () => ({
  WorkshopsHub: ({ onSelectWorkshop, onOpenPieceMode, onToggleAutorun }: any) => (
    <div data-testid="workshops-hub">
      <span>Planta de Talleres Mock</span>
      <button type="button" onClick={() => onSelectWorkshop('editorial_planner')}>
        Abrir Editorial
      </button>
      <button type="button" onClick={onOpenPieceMode}>
        + Pieza suelta
      </button>
      <button type="button" onClick={() => onToggleAutorun('editorial_planner', true)}>
        Activar Autorun Editorial
      </button>
    </div>
  ),
}));

vi.mock('../components/studio/WorkshopLine', () => ({
  WorkshopLine: ({ workshopType, onBackToHub, onOpenDrawer }: any) => (
    <div data-testid="workshop-line">
      <span>Línea Mock: {workshopType}</span>
      <button type="button" onClick={onBackToHub}>
        ← Volver a la Planta
      </button>
      <button
        type="button"
        onClick={() =>
          onOpenDrawer({
            decisionIds: [999],
            workshopType,
          })
        }
      >
        Abrir Drawer
      </button>
    </div>
  ),
}));

vi.mock('../components/studio/ContentStudio', () => ({
  default: () => <div data-testid="content-studio">Content Studio Pieza Suelta</div>,
}));

vi.mock('../components/studio/HermesMindDrawer', () => ({
  HermesMindDrawer: ({ isOpen, onClose, target }: any) =>
    isOpen ? (
      <div data-testid="hermes-mind-drawer">
        <span>Drawer Abierto: {target?.workshopType}</span>
        <button type="button" onClick={onClose}>
          Cerrar Drawer
        </button>
      </div>
    ) : null,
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

    expect(screen.getByTestId('workshops-hub')).toBeInTheDocument();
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

  test('cambiar de modo a pieza suelta monta ContentStudio y volver regresa a la planta', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByTestId('workshops-hub')).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: '+ Pieza suelta' }));
    expect(screen.getByTestId('content-studio')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '← Volver a la Planta' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '← Volver a la Planta' }));
    expect(screen.getByTestId('workshops-hub')).toBeInTheDocument();
  });

  test('seleccionar un taller transiciona a la línea y permite volver a la planta', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByTestId('workshops-hub')).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: 'Abrir Editorial' }));
    expect(screen.getByTestId('workshop-line')).toHaveTextContent('Línea Mock: editorial_planner');

    fireEvent.click(screen.getByRole('button', { name: '← Volver a la Planta' }));
    expect(screen.getByTestId('workshops-hub')).toBeInTheDocument();
  });

  test('abrir drawer desde la línea abre HermesMindDrawer', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);

    render(
      <MemoryRouter>
        <HermesStudioPage initialWorkshop="editorial_planner" initialMode="line" />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByTestId('workshop-line')).toBeInTheDocument());

    expect(screen.queryByTestId('hermes-mind-drawer')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Abrir Drawer' }));

    expect(screen.getByTestId('hermes-mind-drawer')).toBeInTheDocument();
    expect(screen.getByText('Drawer Abierto: editorial_planner')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Cerrar Drawer' }));
    expect(screen.queryByTestId('hermes-mind-drawer')).not.toBeInTheDocument();
  });

  test('toggle autorun llama a workshopsApi.setAutorun con la cuenta activa', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);
    vi.mocked(workshopsApi.setAutorun).mockResolvedValue({
      workshop_type: 'editorial_planner',
      enabled: true,
    });

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByTestId('workshops-hub')).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: 'Activar Autorun Editorial' }));

    await waitFor(() =>
      expect(workshopsApi.setAutorun).toHaveBeenCalledWith({
        account_id: 1,
        workshop_type: 'editorial_planner',
        enabled: true,
      })
    );
  });
});
