/**
 * Tests desde spec ("AD-10 Proactividad: talleres que arrancan solos") con adversarial-tests
 * para el interruptor de modo automático en Hermes Studio:
 * - El interruptor de modo automático de una fila llama a workshopsApi.setAutorun con la cuenta activa.
 * - Si workshopsApi.setAutorun falla, vuelve al estado anterior (rollback) y muestra "No se pudo cambiar el modo automático."
 * - Casos adversariales: fallo de red / rechazo de API al activar, fallo al desactivar, aislamiento entre talleres y cuenta activa.
 */
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { HermesStudioPage } from '../components/studio/HermesStudioPage';
import { apiClient } from '../api/client';
import { workshopsApi, type AutorunResponse } from '../api/workshops';
import type { InstagramAccount, WorkshopHubItem } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    patch: vi.fn(),
  },
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    listWorkshops: vi.fn(),
    getPerformanceInsights: vi.fn(),
    getMind: vi.fn(),
    setAutorun: vi.fn(),
    withdrawRadarRecommendation: vi.fn(),
    getSession: vi.fn(),
    startWorkshop: vi.fn(),
    chainToWorkshop: vi.fn(),
    discardWorkshop: vi.fn(),
  },
}));

vi.mock('../api/strategy', () => ({
  strategyApi: {
    patchConfig: vi.fn(),
  },
}));

vi.mock('../components/studio/ContentStudio', () => ({
  default: () => <div data-testid="content-studio">Content Studio Pieza Suelta</div>,
}));

describe('HermesStudioAutorun - Interruptor de modo automático (AD-10 spec)', () => {
  const mockAccounts: InstagramAccount[] = [
    {
      id: 1,
      username: 'cuenta_uno',
      account_name: 'Cuenta Uno',
      profile_picture_url: '',
      is_active: true,
      expires_at: '',
    },
    {
      id: 2,
      username: 'cuenta_dos',
      account_name: 'Cuenta Dos',
      profile_picture_url: '',
      is_active: true,
      expires_at: '',
    },
  ];

  const mockHubItems: WorkshopHubItem[] = [
    {
      workshop_type: 'editorial_planner',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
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
      autorun: false,
    },
    {
      workshop_type: 'repurposing_evergreen',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'radar_intelligence',
      state: 'idle',
      summary: null,
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    },
  ];

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockHubItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);
    vi.mocked(workshopsApi.getMind).mockResolvedValue({});
  });

  test('el interruptor de modo automático de una fila llama a workshopsApi.setAutorun con la cuenta activa y actualiza el estado', async () => {
    const successResponse: AutorunResponse = {
      workshop_type: 'daily_stories',
      enabled: true,
    };
    vi.mocked(workshopsApi.setAutorun).mockResolvedValueOnce(successResponse);

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    const storiesSwitch = await screen.findByRole('switch', { name: 'Automático Stories Diarias' });
    expect(storiesSwitch).not.toBeChecked();

    fireEvent.click(storiesSwitch);

    await waitFor(() => {
      expect(workshopsApi.setAutorun).toHaveBeenCalledTimes(1);
      expect(workshopsApi.setAutorun).toHaveBeenCalledWith({
        account_id: 1,
        workshop_type: 'daily_stories',
        enabled: true,
      });
    });

    expect(storiesSwitch).toBeChecked();
    expect(screen.queryByText('No se ha podido cambiar el modo automático. Vuelve a intentarlo.')).not.toBeInTheDocument();
  });

  test('si workshopsApi.setAutorun falla al activar, vuelve al estado desactivado y muestra "No se pudo cambiar el modo automático."', async () => {
    vi.mocked(workshopsApi.setAutorun).mockRejectedValueOnce(new Error('Network error'));

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    const storiesSwitch = await screen.findByRole('switch', { name: 'Automático Stories Diarias' });
    expect(storiesSwitch).not.toBeChecked();

    fireEvent.click(storiesSwitch);

    await waitFor(() => {
      expect(workshopsApi.setAutorun).toHaveBeenCalledWith({
        account_id: 1,
        workshop_type: 'daily_stories',
        enabled: true,
      });
    });

    // Vuelve al estado desactivado tras el fallo
    await waitFor(() => {
      expect(storiesSwitch).not.toBeChecked();
    });

    expect(await screen.findByText('No se ha podido cambiar el modo automático. Vuelve a intentarlo.')).toBeInTheDocument();
  });

  test('si workshopsApi.setAutorun falla al desactivar, vuelve al estado activado y muestra "No se pudo cambiar el modo automático."', async () => {
    vi.mocked(workshopsApi.setAutorun).mockRejectedValueOnce(new Error('500 Internal Server Error'));

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    const recycleSwitch = await screen.findByRole('switch', { name: 'Automático Reciclaje' });
    expect(recycleSwitch).toBeChecked();

    fireEvent.click(recycleSwitch);

    await waitFor(() => {
      expect(workshopsApi.setAutorun).toHaveBeenCalledWith({
        account_id: 1,
        workshop_type: 'repurposing_evergreen',
        enabled: false,
      });
    });

    // Vuelve al estado activado tras el fallo
    await waitFor(() => {
      expect(recycleSwitch).toBeChecked();
    });

    expect(await screen.findByText('No se ha podido cambiar el modo automático. Vuelve a intentarlo.')).toBeInTheDocument();
  });

  test('cambiar de cuenta activa propaga el nuevo account_id en la llamada a workshopsApi.setAutorun', async () => {
    const successResponse: AutorunResponse = {
      workshop_type: 'daily_stories',
      enabled: true,
    };
    vi.mocked(workshopsApi.setAutorun).mockResolvedValueOnce(successResponse);

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    const accountSelect = await screen.findByRole('combobox', { name: 'Cuenta de Instagram' });
    expect(accountSelect).toHaveValue('1');

    // Cambiar a cuenta 2
    fireEvent.change(accountSelect, { target: { value: '2' } });
    expect(accountSelect).toHaveValue('2');

    const storiesSwitch = await screen.findByRole('switch', { name: 'Automático Stories Diarias' });
    fireEvent.click(storiesSwitch);

    await waitFor(() => {
      expect(workshopsApi.setAutorun).toHaveBeenCalledWith({
        account_id: 2,
        workshop_type: 'daily_stories',
        enabled: true,
      });
    });
  });

  test('aislamiento: alternar el autorun de un taller no altera el estado de los demás talleres', async () => {
    vi.mocked(workshopsApi.setAutorun).mockResolvedValueOnce({
      workshop_type: 'radar_intelligence',
      enabled: true,
    });

    render(
      <MemoryRouter>
        <HermesStudioPage />
      </MemoryRouter>
    );

    const storiesSwitch = await screen.findByRole('switch', { name: 'Automático Stories Diarias' });
    const recycleSwitch = await screen.findByRole('switch', { name: 'Automático Reciclaje' });
    const radarSwitch = await screen.findByRole('switch', { name: 'Automático Radar' });

    expect(storiesSwitch).not.toBeChecked();
    expect(recycleSwitch).toBeChecked();
    expect(radarSwitch).not.toBeChecked();

    fireEvent.click(radarSwitch);

    await waitFor(() => {
      expect(workshopsApi.setAutorun).toHaveBeenCalledWith({
        account_id: 1,
        workshop_type: 'radar_intelligence',
        enabled: true,
      });
    });

    expect(radarSwitch).toBeChecked();
    // Los otros permanecen inalterados
    expect(storiesSwitch).not.toBeChecked();
    expect(recycleSwitch).toBeChecked();
  });
});
