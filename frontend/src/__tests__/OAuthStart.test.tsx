/**
 * Tests desde spec (`specs/session-token-protection` § OAuth Connections Start Without Token in the URL)
 * y design.md (AD-4): inicio de OAuth en AccountsPage y Dashboard por POST sin JWT en URLs.
 */
import { render, screen, fireEvent, waitFor, within, act } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import AccountsPage from '../components/accounts/AccountsPage';
import Dashboard from '../components/dashboard/Dashboard';

let mockIsInstagramConnected = false;

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    token: 'jwt-session-oauth',
    isInstagramConnected: mockIsInstagramConnected,
    setInstagramConnected: vi.fn(),
    isSyncing: false,
    setSyncing: vi.fn(),
    lastSync: null,
    setLastSync: vi.fn(),
    setSyncCompleted: vi.fn(),
  }),
}));

vi.mock('../features/agent/AgentStatusCard', () => ({
  AgentStatusCard: () => <div />,
}));

vi.mock('../features/agent/CalendarProposalView', () => ({
  CalendarProposalView: () => <div />,
}));

vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: any) => <div>{children}</div>,
  LineChart: ({ children }: any) => <div>{children}</div>,
  Line: () => <div />,
}));

describe('Inicio de OAuth sin JWT en la URL (AD-4)', () => {
  const originalLocation = window.location;
  let fakeLocation: { href: string };

  beforeEach(() => {
    vi.clearAllMocks();
    mockIsInstagramConnected = false;
    localStorage.clear();
    localStorage.setItem('authToken', 'jwt-session-oauth');
    window.alert = vi.fn();

    fakeLocation = { href: 'http://localhost:5173/accounts' };
    Object.defineProperty(window, 'location', {
      value: fakeLocation,
      writable: true,
      configurable: true,
    });
  });

  afterEach(() => {
    Object.defineProperty(window, 'location', {
      value: originalLocation,
      writable: true,
      configurable: true,
    });
  });

  function setupAccountsFetch(overrides: Record<string, { ok: boolean; status?: number; body: unknown }> = {}) {
    const accounts = [
      {
        id: 7,
        username: 'cuenta_demo',
        account_name: 'Cuenta Demo',
        profile_picture_url: null,
        followers_count: 100,
        expires_at: new Date(Date.now() + 86400_000 * 30).toISOString(),
        is_active: true,
        login_type: 'facebook',
      },
    ];

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      const method = (init?.method ?? 'GET').toUpperCase();
      for (const [pattern, cfg] of Object.entries(overrides)) {
        if (url.includes(pattern) && method === 'POST') {
          return Promise.resolve({
            ok: cfg.ok,
            status: cfg.status ?? (cfg.ok ? 200 : 500),
            json: () => Promise.resolve(cfg.body),
          });
        }
      }
      if (url.includes('/instagram/accounts')) {
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(accounts) });
      }
      if (url.includes('/api/drive/status')) {
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ connected: false }) });
      }
      if (url.includes('/instagram/login-url') && method === 'POST') {
        const body = init?.body ? JSON.parse(String(init.body)) : {};
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve({
            url: `https://oauth.meta.test/authorize?method=${body.method}&state=signed-ig-state`,
          }),
        });
      }
      if (url.includes('/api/drive/auth-url') && method === 'POST') {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve({
            url: 'https://accounts.google.com/o/oauth2/auth?state=signed-drive-state',
          }),
        });
      }
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) });
    }) as any;
  }

  test('AccountsPage conecta Instagram con Facebook e Instagram vía POST /instagram/login-url', async () => {
    setupAccountsFetch();
    render(<MemoryRouter><AccountsPage /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText('@cuenta_demo')).toBeInTheDocument());

    // Método Facebook (nueva cuenta, sin account_id)
    fireEvent.click(screen.getByRole('button', { name: /Conectar cuenta/i }));
    const dialog = screen.getByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: /Conectar con Facebook/i }));

    await waitFor(() => {
      expect(fakeLocation.href).toBe('https://oauth.meta.test/authorize?method=facebook&state=signed-ig-state');
    });
    const fbCall = vi.mocked(globalThis.fetch).mock.calls.find(([u]) => String(u).includes('/instagram/login-url'));
    expect(fbCall).toBeDefined();
    expect(fbCall![1]?.method).toBe('POST');
    expect(JSON.parse(String(fbCall![1]?.body))).toEqual({ method: 'facebook' });
    expect(String(fbCall![0])).not.toContain('token=');
    expect(fakeLocation.href).not.toContain('token=');

    // Método Instagram (Cambiar en tarjeta -> lleva account_id=7)
    fakeLocation.href = 'http://localhost:5173/accounts';
    const card = screen.getByText('@cuenta_demo').closest('.st-account-card') as HTMLElement;
    fireEvent.click(within(card).getByRole('button', { name: 'Cambiar' }));
    const dialog2 = screen.getByRole('dialog');
    fireEvent.click(within(dialog2).getByRole('button', { name: /Conectar con Instagram/i }));

    await waitFor(() => {
      expect(fakeLocation.href).toBe('https://oauth.meta.test/authorize?method=instagram&state=signed-ig-state');
    });
    const igCalls = vi.mocked(globalThis.fetch).mock.calls.filter(([u]) => String(u).includes('/instagram/login-url'));
    expect(JSON.parse(String(igCalls[1][1]?.body))).toEqual({ account_id: '7', method: 'instagram' });
  });

  test('AccountsPage conecta Drive mediante botón + POST /api/drive/auth-url', async () => {
    setupAccountsFetch();
    render(<MemoryRouter><AccountsPage /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText('@cuenta_demo')).toBeInTheDocument());

    const driveBtn = screen.getByRole('button', { name: /Conectar Drive/i });
    expect(driveBtn.closest('a')).toBeNull();
    fireEvent.click(driveBtn);

    await waitFor(() => {
      expect(fakeLocation.href).toBe('https://accounts.google.com/o/oauth2/auth?state=signed-drive-state');
    });
    const driveCall = vi.mocked(globalThis.fetch).mock.calls.find(([u]) => String(u).includes('/api/drive/auth-url'));
    expect(driveCall).toBeDefined();
    expect(driveCall![1]?.method).toBe('POST');
    expect(JSON.parse(String(driveCall![1]?.body))).toEqual({ account_id: 7 });
    expect(fakeLocation.href).not.toContain('token=');
  });

  test('AccountsPage no navega si falla el POST de login-url o auth-url', async () => {
    setupAccountsFetch({
      '/instagram/login-url': { ok: false, status: 500, body: { detail: 'OAuth error' } },
      '/api/drive/auth-url': { ok: false, status: 400, body: { detail: 'Google missing' } },
    });
    render(<MemoryRouter><AccountsPage /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText('@cuenta_demo')).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: /Conectar Drive/i }));
    await waitFor(() => expect(vi.mocked(globalThis.fetch).mock.calls.some(([u]) => String(u).includes('/api/drive/auth-url'))).toBe(true));
    await act(async () => {});
    expect(fakeLocation.href).toBe('http://localhost:5173/accounts');

    fireEvent.click(screen.getByRole('button', { name: /Conectar cuenta/i }));
    const dialog = screen.getByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: /Conectar con Facebook/i }));
    await waitFor(() => expect(vi.mocked(globalThis.fetch).mock.calls.some(([u]) => String(u).includes('/instagram/login-url'))).toBe(true));
    await act(async () => {});
    expect(fakeLocation.href).toBe('http://localhost:5173/accounts');
  });

  test('Dashboard conecta Instagram vía POST /instagram/login-url y no navega si falla', async () => {
    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/instagram/status')) {
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve([]) });
      }
      if (url.includes('/instagram/login-url') && init?.method === 'POST') {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve({ url: 'https://oauth.meta.test/authorize?state=dash-state' }),
        });
      }
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({}) });
    }) as any;

    render(<MemoryRouter><Dashboard /></MemoryRouter>);
    const connectBtn = await screen.findByRole('button', { name: /Conectar Instagram/i });
    fireEvent.click(connectBtn);

    await waitFor(() => {
      expect(fakeLocation.href).toBe('https://oauth.meta.test/authorize?state=dash-state');
    });
    const call = vi.mocked(globalThis.fetch).mock.calls.find(([u]) => String(u).includes('/instagram/login-url'));
    expect(call).toBeDefined();
    expect(String(call![0])).not.toContain('token=');
    expect(fakeLocation.href).not.toContain('token=');

    // Si el POST falla, no navega y avisa con alert
    fakeLocation.href = 'http://localhost:5173/';
    globalThis.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/instagram/login-url')) {
        return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({ detail: 'Error' }) });
      }
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve([]) });
    }) as any;
    fireEvent.click(connectBtn);
    await waitFor(() => {
      expect(window.alert).toHaveBeenCalled();
    });
    expect(fakeLocation.href).toBe('http://localhost:5173/');
  });
});
