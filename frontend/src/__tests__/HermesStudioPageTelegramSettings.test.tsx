import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import HermesStudioPage from '../components/studio/HermesStudioPage';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import { telegramApi } from '../api/telegram';
import type { InstagramAccount, TelegramSettings, WorkshopHubItem } from '../types';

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

vi.mock('../api/telegram', () => ({
  telegramApi: {
    getSettings: vi.fn(),
  },
}));

vi.mock('../components/studio/ContentStudio', () => ({
  default: () => <div data-testid="content-studio">Content Studio Pieza Suelta</div>,
}));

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
    id: 42,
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

const mockSettings: TelegramSettings = {
  briefing: { enabled: true, hour: 9 },
  notify_status: true,
  notify_reconnect: true,
  review_mode: { editorial_planner: 'review' },
};

describe('HermesStudioPage Telegram Settings (AD-9)', () => {
  let fetchSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    vi.clearAllMocks();
    fetchSpy = vi.spyOn(window, 'fetch');
    vi.mocked(apiClient.get).mockResolvedValue(mockAccounts);
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);
  });

  afterEach(() => {
    fetchSpy.mockRestore();
  });

  test('carga ajustes vía telegramApi.getSettings con el id de cuenta y AbortSignal sin llamar a window.fetch', async () => {
    vi.mocked(telegramApi.getSettings).mockResolvedValue(mockSettings);

    const { unmount } = render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage accountId={42} />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(telegramApi.getSettings).toHaveBeenCalledWith(
        42,
        expect.objectContaining({ signal: expect.any(AbortSignal) })
      );
    });

    const settingsFetchCalls = fetchSpy.mock.calls.filter((call: unknown[]) =>
      String(call[0]).includes('/api/telegram/settings/')
    );
    expect(settingsFetchCalls).toHaveLength(0);

    const lastCall = vi.mocked(telegramApi.getSettings).mock.calls.at(-1);
    const signal = lastCall?.[1]?.signal;
    expect(signal).toBeDefined();
    expect(signal?.aborted).toBe(false);

    unmount();
    expect(signal?.aborted).toBe(true);
  });

  test('si telegramApi.getSettings rechaza, la página se renderiza sin error visible', async () => {
    vi.mocked(telegramApi.getSettings).mockRejectedValue(new Error('Network down'));

    render(
      <MemoryRouter initialEntries={['/studio']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(telegramApi.getSettings).toHaveBeenCalled();
    });

    expect(screen.getByRole('heading', { name: 'Fábricas de Billy' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    const settingsFetchCalls = fetchSpy.mock.calls.filter((call: unknown[]) =>
      String(call[0]).includes('/api/telegram/settings/')
    );
    expect(settingsFetchCalls).toHaveLength(0);
  });
});
