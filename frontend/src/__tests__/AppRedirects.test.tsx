import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import App from '../App';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ isAuthenticated: true, token: 'mock-token' }),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock('../components/layout/MainLayout', () => ({
  default: ({ children }: { children: React.ReactNode }) => <div data-testid="main-layout">{children}</div>,
}));

vi.mock('../components/studio/HermesStudioPage', () => ({
  default: (props: Record<string, unknown>) => (
    <div data-testid="hermes-studio-page">
      <span>Studio Page</span>
      <span data-testid="studio-props">{JSON.stringify(props)}</span>
    </div>
  ),
}));

vi.mock('../components/dashboard/Dashboard', () => ({
  default: () => <div data-testid="dashboard-page">Dashboard</div>,
}));

vi.mock('../components/planner/PlannerPage', () => ({
  default: () => <div data-testid="planner-page">Planner</div>,
}));

vi.mock('../components/analytics/Analytics', () => ({
  default: () => <div>Analytics</div>,
}));

vi.mock('../components/settings/SettingsPage', () => ({
  default: () => <div>Settings</div>,
}));

vi.mock('../components/hermes-mind/HermesMind', () => ({
  default: () => <div>HermesMind</div>,
}));

vi.mock('../components/strategy/StrategyPage', () => ({
  default: () => <div>StrategyPage</div>,
}));

vi.mock('../components/auth/Login', () => ({
  default: () => <div>Login</div>,
}));

vi.mock('../components/auth/Register', () => ({
  default: () => <div>Register</div>,
}));

describe('App Route Redirects', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('redirige /generate?date=2026-10-30 a /studio?mode=piece&date=2026-10-30 montando modo pieza', async () => {
    window.history.pushState({}, '', '/generate?date=2026-10-30');
    render(<App />);

    await waitFor(() => {
      expect(window.location.pathname).toBe('/studio');
      expect(window.location.search).toBe('?mode=piece&date=2026-10-30');
    });

    expect(screen.getByTestId('hermes-studio-page')).toBeInTheDocument();
    const props = JSON.parse(screen.getByTestId('studio-props').textContent || '{}');
    expect(props.initialMode).toBe('piece');
  });

  test('redirige /create-post?date=2026-10-30 a /studio?mode=piece&date=2026-10-30 conservando la fecha', async () => {
    window.history.pushState({}, '', '/create-post?date=2026-10-30');
    render(<App />);

    await waitFor(() => {
      expect(window.location.pathname).toBe('/studio');
      expect(window.location.search).toBe('?mode=piece&date=2026-10-30');
    });

    expect(screen.getByTestId('hermes-studio-page')).toBeInTheDocument();
    const props = JSON.parse(screen.getByTestId('studio-props').textContent || '{}');
    expect(props.initialMode).toBe('piece');
  });

  test('redirige /generate sin query a /studio?mode=piece', async () => {
    window.history.pushState({}, '', '/generate');
    render(<App />);

    await waitFor(() => {
      expect(window.location.pathname).toBe('/studio');
      expect(window.location.search).toBe('?mode=piece');
    });

    expect(screen.getByTestId('hermes-studio-page')).toBeInTheDocument();
    const props = JSON.parse(screen.getByTestId('studio-props').textContent || '{}');
    expect(props.initialMode).toBe('piece');
  });

  test('redirige /create-post sin query a /studio?mode=piece', async () => {
    window.history.pushState({}, '', '/create-post');
    render(<App />);

    await waitFor(() => {
      expect(window.location.pathname).toBe('/studio');
      expect(window.location.search).toBe('?mode=piece');
    });

    expect(screen.getByTestId('hermes-studio-page')).toBeInTheDocument();
  });

  test('redirige /hermes-mind a /studio', async () => {
    window.history.pushState({}, '', '/hermes-mind');
    render(<App />);

    await waitFor(() => {
      expect(window.location.pathname).toBe('/studio');
    });

    expect(screen.getByTestId('hermes-studio-page')).toBeInTheDocument();
  });
});
