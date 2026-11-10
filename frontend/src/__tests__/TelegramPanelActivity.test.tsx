/**
 * Tests desde spec ("Fábrica Telegram", "Actividad por chat", AD-17, AD-20):
 *
 * Escenarios de spec.md:
 * 1. Actividad por chat:
 *    - Con cuenta activa y estación "fabrication", la actividad se pide con
 *      workshopsApi.listMindDecisions(accountId, { factory: 'telegram' }) y se pinta.
 *    - Si falla la llamada, se muestra "No se pudo cargar la actividad de Telegram.".
 *    - Si la lista está vacía, se muestra "No hay actividad reciente por chat.".
 * 2. Invariante de aislamiento y compuerta de cuenta:
 *    - Sin cuenta activa (undefined), no se realiza ninguna petición a workshopsApi.
 *    - En estaciones distintas a "fabrication" (input, review, destination), no se piden decisiones.
 *    - Transición de cuenta: al pasar de undefined a un id activo, se pide la actividad.
 * 3. Robustez / Casos límite:
 *    - Decisiones con campos opcionales ausentes (sin origin ni created_at) no rompen el render.
 */

import { render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { TelegramPanel } from '../components/studio/TelegramPanel';
import { workshopsApi } from '../api/workshops';
import type { MindDecisionItem } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

vi.mock('../api/telegram', () => ({
  telegramApi: {
    getSettings: vi.fn(),
    generateLinkToken: vi.fn(),
    unlinkAccount: vi.fn(),
    patchSettings: vi.fn(),
  },
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    listMindDecisions: vi.fn(),
    getMind: vi.fn(),
    listRules: vi.fn(),
    getSession: vi.fn(),
  },
}));

describe('TelegramPanelActivity (spec: Actividad por chat con workshopsApi)', () => {
  const mockDecisions: MindDecisionItem[] = [
    {
      id: 101,
      decision_type: 'approve_proposal',
      confidence_score: 1.0,
      rationale: 'Aprobado desde chat',
      status: 'applied',
      factory: 'telegram',
      verb: 'Aprobó propuesta semanal',
      origin: 'telegram',
      created_at: '2026-11-08T10:00:00Z',
    },
    {
      id: 102,
      decision_type: 'edit_caption',
      confidence_score: 0.95,
      rationale: 'Caption ajustado por el usuario',
      status: 'applied',
      factory: 'telegram',
      verb: 'Editó caption del post #45',
      origin: 'telegram',
      created_at: '2026-11-08T11:30:00Z',
    },
  ];

  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('la actividad reciente por chat se pide con workshopsApi.listMindDecisions(accountId, { factory: "telegram" }) y se pinta', async () => {
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValueOnce({
      data: mockDecisions,
      meta: { total: 2, limit: 20 },
    });

    render(
      <TelegramPanel
        accountId={7}
        station="fabrication"
        isLinked={true}
      />
    );

    // Debe llamar a workshopsApi.listMindDecisions con la cuenta activa y el filtro factory: 'telegram'
    await waitFor(() => {
      expect(workshopsApi.listMindDecisions).toHaveBeenCalledWith(7, { factory: 'telegram' });
    });

    // Debe pintar las decisiones recibidas
    expect(await screen.findByText('Aprobó propuesta semanal')).toBeInTheDocument();
    expect(screen.getByText('Editó caption del post #45')).toBeInTheDocument();

    // Muestra los orígenes
    const origins = screen.getAllByText('telegram');
    expect(origins.length).toBeGreaterThanOrEqual(2);
  });

  test('si workshopsApi.listMindDecisions falla, se muestra "No se pudo cargar la actividad de Telegram."', async () => {
    vi.mocked(workshopsApi.listMindDecisions).mockRejectedValueOnce(
      new Error('Fallo de red al consultar decisiones')
    );

    render(
      <TelegramPanel
        accountId={7}
        station="fabrication"
        isLinked={true}
      />
    );

    await waitFor(() => {
      expect(workshopsApi.listMindDecisions).toHaveBeenCalledWith(7, { factory: 'telegram' });
    });

    // Muestra el mensaje de error especificado
    expect(
      await screen.findByText('No se pudo cargar la actividad de Telegram.')
    ).toBeInTheDocument();

    // No debe quedarse en estado de carga
    expect(screen.queryByText('Cargando actividad...')).not.toBeInTheDocument();
  });

  test('sin cuenta activa no se pide nada a workshopsApi', () => {
    render(
      <TelegramPanel
        accountId={undefined}
        station="fabrication"
        isLinked={true}
      />
    );

    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalled();
  });

  test('cuando workshopsApi.listMindDecisions devuelve lista vacía, muestra "No hay actividad reciente por chat."', async () => {
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValueOnce({
      data: [],
      meta: { total: 0, limit: 20 },
    });

    render(
      <TelegramPanel
        accountId={7}
        station="fabrication"
        isLinked={true}
      />
    );

    await waitFor(() => {
      expect(workshopsApi.listMindDecisions).toHaveBeenCalledWith(7, { factory: 'telegram' });
    });

    expect(await screen.findByText('No hay actividad reciente por chat.')).toBeInTheDocument();
  });

  test('en otras estaciones (input, review, destination) no se pide actividad de decisiones a workshopsApi', () => {
    const { rerender } = render(
      <TelegramPanel
        accountId={7}
        station="input"
        isLinked={true}
      />
    );

    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalled();

    rerender(
      <TelegramPanel
        accountId={7}
        station="review"
        isLinked={true}
      />
    );

    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalled();

    rerender(
      <TelegramPanel
        accountId={7}
        station="destination"
        isLinked={true}
      />
    );

    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalled();
  });

  test('soporta decisiones sin campos opcionales (sin origin ni created_at) sin lanzar error', async () => {
    const minimalDecision: MindDecisionItem = {
      id: 201,
      decision_type: 'quick_action',
      confidence_score: 0.8,
      rationale: 'Acción rápida',
      status: 'applied',
      factory: 'telegram',
      verb: 'Acción rápida sin metadatos',
    };

    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValueOnce({
      data: [minimalDecision],
      meta: { total: 1, limit: 20 },
    });

    render(
      <TelegramPanel
        accountId={7}
        station="fabrication"
        isLinked={true}
      />
    );

    await waitFor(() => {
      expect(workshopsApi.listMindDecisions).toHaveBeenCalledWith(7, { factory: 'telegram' });
    });

    expect(await screen.findByText('Acción rápida sin metadatos')).toBeInTheDocument();
  });

  test('al pasar de accountId undefined a accountId activo, solicita la actividad con la nueva cuenta', async () => {
    vi.mocked(workshopsApi.listMindDecisions).mockResolvedValueOnce({
      data: mockDecisions,
      meta: { total: 2, limit: 20 },
    });

    const { rerender } = render(
      <TelegramPanel
        accountId={undefined}
        station="fabrication"
        isLinked={true}
      />
    );

    expect(workshopsApi.listMindDecisions).not.toHaveBeenCalled();

    rerender(
      <TelegramPanel
        accountId={7}
        station="fabrication"
        isLinked={true}
      />
    );

    await waitFor(() => {
      expect(workshopsApi.listMindDecisions).toHaveBeenCalledWith(7, { factory: 'telegram' });
    });
  });
});
