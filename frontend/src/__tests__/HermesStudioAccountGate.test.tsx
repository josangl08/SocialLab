import { render, screen, waitFor, act } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import HermesStudioPage from '../components/studio/HermesStudioPage';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import { telegramApi } from '../api/telegram';
import type { InstagramAccount, WorkshopHubItem, WorkshopSession } from '../types';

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

describe('HermesStudioAccountGate (adversarial: evitar account_id=1 por defecto antes de conocer la cuenta activa)', () => {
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
      state: 'review',
      summary: 'Revisión pendiente.',
      session_id: 'sess-rr-77',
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
  ];

  const mockSession: WorkshopSession = {
    id: 'sess-rr-77',
    account_id: 7,
    workshop_type: 'rapid_reaction',
    stage: 'fabrication',
    status: 'running',
    trigger: 'manual',
    input: {},
    metadata: {},
    substeps: [],
    created_at: '2026-11-07T10:00:00Z',
    updated_at: '2026-11-07T10:00:00Z',
  };

  const account7: InstagramAccount = {
    id: 7,
    username: 'josangel08',
    account_name: 'José Ángel',
    profile_picture_url: '',
    is_active: true,
    expires_at: '',
    telegram_chat_id: '123456',
  };

  const account42: InstagramAccount = {
    id: 42,
    username: 'cuenta_cuarentaydos',
    account_name: 'Cuenta 42',
    profile_picture_url: '',
    is_active: true,
    expires_at: '',
  };

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(workshopsApi.listWorkshops).mockResolvedValue(mockItems);
    vi.mocked(workshopsApi.getPerformanceInsights).mockResolvedValue([]);
    vi.mocked(workshopsApi.getMind).mockResolvedValue({});
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValue({
      data: [],
      meta: { total: 0, limit: 20 },
    });
    vi.mocked(workshopsApi.listRules).mockResolvedValue([]);
    vi.mocked(workshopsApi.getSession).mockResolvedValue(mockSession);
    vi.mocked(telegramApi.getSettings).mockResolvedValue({
      briefing: { enabled: true, hour: 9 },
      notify_status: true,
      notify_reconnect: true,
      review_mode: {},
    });
  });

  test('al entrar por enlace directo a Mente (/studio?workshop=rapid_reaction&station=mind&session=sess-rr-77) mientras la cuenta activa aún no se conoce, no se llama a ningún endpoint de /api/workshops con account_id 1 ni con otra cuenta; cuando llega la cuenta 7, se piden una sola vez con ella', async () => {
    let resolveAccounts!: (accounts: InstagramAccount[]) => void;
    const accountsPromise = new Promise<InstagramAccount[]>((resolve) => {
      resolveAccounts = resolve;
    });

    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/instagram/accounts') {
        return accountsPromise;
      }
      return Promise.resolve([]);
    });

    render(
      <MemoryRouter initialEntries={['/studio?workshop=rapid_reaction&station=mind&session=sess-rr-77']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    // Invariante 1: mientras la cuenta activa aún no se conoce, NO se llama a ningún endpoint con account_id 1
    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.getMind).not.toHaveBeenCalledWith(1);
    expect(workshopsApi.listRules).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.listWorkshops).not.toHaveBeenCalledWith(1);
    expect(workshopsApi.getPerformanceInsights).not.toHaveBeenCalledWith(1);

    // Invariante 2: cuando la cuenta llega (cuenta 7), se piden los datos con la cuenta 7
    await act(async () => {
      resolveAccounts([account7]);
    });

    await waitFor(() => {
      expect(workshopsApi.listMindDecisions).toHaveBeenCalledWith(
        7,
        expect.objectContaining({ factory: 'rapid_reaction' })
      );
    });

    expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    expect(workshopsApi.listRules).toHaveBeenCalledWith(7, 'rapid_reaction');
    expect(workshopsApi.listWorkshops).toHaveBeenCalledWith(7);

    // Se piden los datos una sola vez con la cuenta activa
    expect(workshopsApi.listMindDecisions).toHaveBeenCalledTimes(1);
    expect(workshopsApi.listRules).toHaveBeenCalledTimes(1);
    expect(workshopsApi.getMind).toHaveBeenCalledTimes(1);

    // Y jamás se llamaron con account_id 1
    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.getMind).not.toHaveBeenCalledWith(1);
    expect(workshopsApi.listRules).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.listWorkshops).not.toHaveBeenCalledWith(1);
  });

  test('al entrar por enlace directo a Mente de otra fábrica (editorial_planner) sin sesión, no se llama con account_id 1 y al llegar la cuenta 7 se piden una sola vez con 7', async () => {
    let resolveAccounts!: (accounts: InstagramAccount[]) => void;
    const accountsPromise = new Promise<InstagramAccount[]>((resolve) => {
      resolveAccounts = resolve;
    });

    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/instagram/accounts') {
        return accountsPromise;
      }
      return Promise.resolve([]);
    });

    render(
      <MemoryRouter initialEntries={['/studio?workshop=editorial_planner&station=mind']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    // Mientras la cuenta está pendiente, no debe haber peticiones con account_id 1
    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.getMind).not.toHaveBeenCalledWith(1);
    expect(workshopsApi.listRules).not.toHaveBeenCalledWith(1, expect.anything());

    // Al llegar la cuenta activa 7
    await act(async () => {
      resolveAccounts([account7]);
    });

    await waitFor(() => {
      expect(workshopsApi.listMindDecisions).toHaveBeenCalledWith(
        7,
        expect.objectContaining({ factory: 'editorial_planner' })
      );
    });

    expect(workshopsApi.getMind).toHaveBeenCalledWith(7);
    expect(workshopsApi.listRules).toHaveBeenCalledWith(7, 'editorial_planner');
    expect(workshopsApi.listMindDecisions).toHaveBeenCalledTimes(1);
    expect(workshopsApi.listRules).toHaveBeenCalledTimes(1);

    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.getMind).not.toHaveBeenCalledWith(1);
    expect(workshopsApi.listRules).not.toHaveBeenCalledWith(1, expect.anything());
  });

  test('al entrar por enlace directo a Telegram (/studio?workshop=telegram&station=review), no se piden ajustes con account_id 1 antes de conocer la cuenta activa', async () => {
    let resolveAccounts!: (accounts: InstagramAccount[]) => void;
    const accountsPromise = new Promise<InstagramAccount[]>((resolve) => {
      resolveAccounts = resolve;
    });

    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/instagram/accounts') {
        return accountsPromise;
      }
      return Promise.resolve([]);
    });

    render(
      <MemoryRouter initialEntries={['/studio?workshop=telegram&station=review']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    // Antes de que llegue la cuenta, TelegramPanel o el drawer no deben llamar a telegramApi con account_id 1
    expect(telegramApi.getSettings).not.toHaveBeenCalledWith(1);
    expect(workshopsApi.listWorkshops).not.toHaveBeenCalledWith(1);

    // Al llegar la cuenta
    await act(async () => {
      resolveAccounts([account7]);
    });

    await waitFor(() => {
      expect(telegramApi.getSettings).toHaveBeenCalledWith(7);
    });

    expect(telegramApi.getSettings).toHaveBeenCalledTimes(1);
    expect(telegramApi.getSettings).not.toHaveBeenCalledWith(1);
  });

  test('al entrar por enlace directo a Aprendizaje (/studio?workshop=learning&station=mind), no se piden decisiones ni reglas con account_id 1 antes de conocer la cuenta', async () => {
    let resolveAccounts!: (accounts: InstagramAccount[]) => void;
    const accountsPromise = new Promise<InstagramAccount[]>((resolve) => {
      resolveAccounts = resolve;
    });

    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/instagram/accounts') {
        return accountsPromise;
      }
      return Promise.resolve([]);
    });

    render(
      <MemoryRouter initialEntries={['/studio?workshop=learning&station=mind']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.getMind).not.toHaveBeenCalledWith(1);
    expect(workshopsApi.listRules).not.toHaveBeenCalledWith(1, expect.anything());

    await act(async () => {
      resolveAccounts([account7]);
    });

    await waitFor(() => {
      expect(workshopsApi.listMindDecisions).toHaveBeenCalledWith(
        7,
        expect.objectContaining({ factory: 'learning' })
      );
    });

    expect(workshopsApi.listMindDecisions).toHaveBeenCalledTimes(1);
    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.getMind).not.toHaveBeenCalledWith(1);
    expect(workshopsApi.listRules).not.toHaveBeenCalledWith(1, expect.anything());
  });

  test('si el usuario no tiene ninguna cuenta de Instagram (/instagram/accounts devuelve []), nunca se llama a /api/workshops con account_id 1', async () => {
    let resolveAccounts!: (accounts: InstagramAccount[]) => void;
    const accountsPromise = new Promise<InstagramAccount[]>((resolve) => {
      resolveAccounts = resolve;
    });

    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/instagram/accounts') {
        return accountsPromise;
      }
      return Promise.resolve([]);
    });

    render(
      <MemoryRouter initialEntries={['/studio?workshop=rapid_reaction&station=mind&session=sess-rr-77']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    // Resuelve sin cuentas
    await act(async () => {
      resolveAccounts([]);
    });

    await waitFor(() => {
      expect(screen.getByText('Conecta una cuenta de Instagram para usar el Studio.')).toBeInTheDocument();
    });

    // Jamás debe haberse llamado con account_id 1
    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.getMind).not.toHaveBeenCalledWith(1);
    expect(workshopsApi.listRules).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.listWorkshops).not.toHaveBeenCalledWith(1);
  });

  test('al entrar por enlace directo cuando la cuenta activa es la 42, nunca se llama con 1 ni con otra cuenta que no sea la 42', async () => {
    let resolveAccounts!: (accounts: InstagramAccount[]) => void;
    const accountsPromise = new Promise<InstagramAccount[]>((resolve) => {
      resolveAccounts = resolve;
    });

    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/instagram/accounts') {
        return accountsPromise;
      }
      return Promise.resolve([]);
    });

    render(
      <MemoryRouter initialEntries={['/studio?workshop=rapid_reaction&station=mind&session=sess-rr-77']}>
        <HermesStudioPage />
      </MemoryRouter>
    );

    // Mientras está pendiente
    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalledWith(42, expect.anything());

    // Llega cuenta 42
    await act(async () => {
      resolveAccounts([account42]);
    });

    await waitFor(() => {
      expect(workshopsApi.listMindDecisions).toHaveBeenCalledWith(
        42,
        expect.objectContaining({ factory: 'rapid_reaction' })
      );
    });

    expect(workshopsApi.getMind).toHaveBeenCalledWith(42);
    expect(workshopsApi.listRules).toHaveBeenCalledWith(42, 'rapid_reaction');
    expect(workshopsApi.listWorkshops).toHaveBeenCalledWith(42);

    expect(workshopsApi.listMindDecisions).toHaveBeenCalledTimes(1);
    expect(workshopsApi.listRules).toHaveBeenCalledTimes(1);
    expect(workshopsApi.getMind).toHaveBeenCalledTimes(1);

    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.getMind).not.toHaveBeenCalledWith(1);
    expect(workshopsApi.listRules).not.toHaveBeenCalledWith(1, expect.anything());
    expect(workshopsApi.listWorkshops).not.toHaveBeenCalledWith(1);
  });
});
