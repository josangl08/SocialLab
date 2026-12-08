/**
 * Tests desde spec ("Radar sin referentes", "Radar con referentes", "Referentes sin Facebook Login", AD-18)
 * con adversarial-tests para el aviso de referentes en el panel del Radar (RadarTray):
 * - aviso "Sin referentes" con enlace a Estrategia → Referentes
 * - aviso de Facebook Login cuando login_type es Instagram Login (status: "unavailable")
 * - referentes fallidos listados cuando status es "partial"
 * - sin aviso cuando status es "ok"
 */
import { render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { RadarTray } from '../components/studio/RadarTray';
import { mockFetch } from './helpers/mockFetch';
import type { WorkshopSession } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

describe('Radar references notice in RadarTray (AD-18)', () => {
  beforeEach(() => {
    mockFetch([
      {
        url: '/api/workshops/radar/recommendations/7?status=pending',
        response: { data: [] },
      },
      {
        url: '/api/workshops/radar/recommendations/7?status=approved',
        response: { data: [] },
      },
    ]);
  });

  test('muestra aviso "Sin referentes" con enlace a Estrategia -> Referentes cuando status es none', async () => {
    render(
      <RadarTray
        accountId={7}
        station="review"
        referencesStatus="none"
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/sin referentes/i)).toBeInTheDocument();
    });

    const link = screen.getByRole('link', { name: /estrategia.*referentes/i });
    expect(link).toBeInTheDocument();
    expect(link.getAttribute('href')).toMatch(/strategy/i);
  });

  test('muestra aviso de Facebook Login cuando status es unavailable', async () => {
    render(
      <RadarTray
        accountId={7}
        station="review"
        referencesStatus="unavailable"
        referencesNote="Business Discovery necesita la cuenta conectada con Facebook Login"
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/facebook login/i)).toBeInTheDocument();
    });
  });

  test('muestra aviso con los referentes fallidos listados cuando status es partial', async () => {
    render(
      <RadarTray
        accountId={7}
        station="review"
        referencesStatus="partial"
        referencesNote="@competidor_invalido no es una cuenta profesional"
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/@competidor_invalido/i)).toBeInTheDocument();
      expect(screen.getByText(/no es una cuenta profesional/i)).toBeInTheDocument();
    });
  });

  test('no muestra ningún aviso de referentes cuando status es ok', async () => {
    render(
      <RadarTray
        accountId={7}
        station="review"
        referencesStatus="ok"
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/no hay recomendaciones pendientes/i)).toBeInTheDocument();
    });

    expect(screen.queryByText(/sin referentes/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/facebook login/i)).not.toBeInTheDocument();
  });

  test('lee el estado de los referentes desde la sesión si se proporciona', async () => {
    const mockSession: WorkshopSession = {
      id: 'session-radar-1',
      account_id: 7,
      workshop_type: 'radar_intelligence',
      trigger: 'manual',
      status: 'review',
      stage: 'review',
      input: {},
      metadata: {},
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
      substeps: [
        {
          id: 1,
          position: 1,
          step_key: 'search',
          status: 'done',
          payload: {
            references_status: 'none',
            references_note: null,
          },
          decision_ids: [],
        },
      ],
    };

    render(
      <RadarTray
        accountId={7}
        station="review"
        session={mockSession}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/sin referentes/i)).toBeInTheDocument();
    });
    const link = screen.getByRole('link', { name: /estrategia.*referentes/i });
    expect(link).toBeInTheDocument();
  });
});
