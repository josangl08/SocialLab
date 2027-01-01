import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { describe, test, expect, vi } from 'vitest';
import PlannerPage from '../components/planner/PlannerPage';
import { apiClient } from '../api/client';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock('../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn() },
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/content', () => ({
  contentApi: { generateStory: vi.fn() },
}));

// Vistas pesadas del Planner fuera del alcance de este test
vi.mock('../components/calendar/CalendarView', () => ({
  default: ({ onNewPost }: { onNewPost?: (date?: string) => void }) => (
    <div>
      <span>calendar</span>
      <button type="button" onClick={() => onNewPost?.('2026-10-31')}>
        Slot calendario con fecha
      </button>
    </div>
  ),
}));
vi.mock('../components/posts/PostList', () => ({ default: () => <div>post-list</div> }));
vi.mock('../components/planner/WeeklyProposalPanel', () => ({ default: () => null }));
vi.mock('../components/planner/MonthlyCampaignBlock', () => ({ MonthlyCampaignBlock: () => null }));

const StudioRouteProbe: React.FC = () => {
  const location = useLocation();
  return <div data-testid="studio-location">{location.pathname}{location.search}</div>;
};

describe('PlannerPage', () => {
  test('la pestaña "Stories" permanece dentro de /planner y no sale a /studio', async () => {
    vi.mocked(apiClient.get).mockResolvedValue([{ id: 5, username: 'cuenta' }]);
    render(
      <MemoryRouter initialEntries={['/planner']}>
        <Routes>
          <Route path="/planner" element={<PlannerPage />} />
          <Route path="/studio" element={<StudioRouteProbe />} />
        </Routes>
      </MemoryRouter>
    );

    const storiesTab = await screen.findByRole('tab', { name: /^Stories$/i });
    fireEvent.click(storiesTab);
    expect(storiesTab).toHaveAttribute('aria-selected', 'true');
    expect(screen.queryByTestId('studio-location')).not.toBeInTheDocument();
  });

  test('el botón "Nueva pieza" navega a /studio?mode=piece', async () => {
    vi.mocked(apiClient.get).mockResolvedValue([{ id: 5, username: 'cuenta' }]);
    render(
      <MemoryRouter initialEntries={['/planner']}>
        <Routes>
          <Route path="/planner" element={<PlannerPage />} />
          <Route path="/studio" element={<StudioRouteProbe />} />
        </Routes>
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /Nueva pieza/i }));
    expect(await screen.findByTestId('studio-location')).toHaveTextContent('/studio?mode=piece');
  });

  test('seleccionar un slot del calendario con fecha navega a /studio?mode=piece&date=...', async () => {
    vi.mocked(apiClient.get).mockResolvedValue([{ id: 5, username: 'cuenta' }]);
    render(
      <MemoryRouter initialEntries={['/planner']}>
        <Routes>
          <Route path="/planner" element={<PlannerPage />} />
          <Route path="/studio" element={<StudioRouteProbe />} />
        </Routes>
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: 'Slot calendario con fecha' }));
    expect(await screen.findByTestId('studio-location')).toHaveTextContent('/studio?mode=piece&date=2026-10-31');
  });

  test('reporta la zona del navegador como detected_timezone solo en las cuentas donde difiere', async () => {
    const spy = vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions')
      .mockReturnValue({ timeZone: 'America/New_York' } as Intl.ResolvedDateTimeFormatOptions);
    vi.mocked(apiClient.get).mockResolvedValue([
      { id: 5, username: 'desfasada', detected_timezone: 'Asia/Kuching' },
      { id: 6, username: 'al-dia', detected_timezone: 'America/New_York' },
    ]);
    vi.mocked(apiClient.put).mockResolvedValue({});

    render(
      <MemoryRouter>
        <PlannerPage />
      </MemoryRouter>
    );

    await waitFor(() => expect(apiClient.put).toHaveBeenCalled());
    expect(apiClient.put).toHaveBeenCalledTimes(1);
    expect(apiClient.put).toHaveBeenCalledWith('/instagram/accounts/5/config', { detected_timezone: 'America/New_York' });
    spy.mockRestore();
  });
});
