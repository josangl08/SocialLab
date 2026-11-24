/**
 * Tests desde spec ("AD-20 Revisión por Telegram", SUGGESTION 1 de /opsx-verify Fase 7 quater)
 * con adversarial-tests para el manejo de fallos al cambiar el modo de revisión en FactoryDrawer:
 * - Si telegramApi.patchSettings falla al cambiar el modo de revisión en el panel de una fábrica:
 *   - el selector vuelve al modo anterior (rollback).
 *   - se muestra un error accesible al usuario.
 * - Casos adversariales:
 *   - Control / Happy path: cambio exitoso actualiza el selector sin error y envía los parámetros exactos.
 *   - Fallo al activar (none -> review): rollback a 'none' + visualización de error.
 *   - Fallo al desactivar (review -> none): rollback a 'review' + visualización de error.
 *   - Recuperación tras fallo: un cambio exitoso posterior actualiza el selector y limpia el error.
 *   - Aislamiento: el parche se envía con el accountId y workshop_type del panel activo.
 */

import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { telegramApi, type TelegramSettings } from '../api/telegram';
import type { WorkshopHubItem } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

vi.mock('../api/telegram', () => ({
  telegramApi: {
    getSettings: vi.fn(),
    patchSettings: vi.fn(),
    generateLinkToken: vi.fn(),
    unlinkAccount: vi.fn(),
  },
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    getSession: vi.fn(),
    startWorkshop: vi.fn(),
    continueWorkshop: vi.fn(),
    runSubstep: vi.fn(),
    patchSubstep: vi.fn(),
    createReviewComment: vi.fn(),
    dispatchWorkshop: vi.fn(),
    chainToWorkshop: vi.fn(),
    discardWorkshop: vi.fn(),
    listMindDecisions: vi.fn(),
    getMind: vi.fn(),
    listRules: vi.fn(),
  },
}));

vi.mock('../components/studio/zones/InputZone', () => ({
  InputZone: () => <div data-testid="input-zone">Zona de Entrada</div>,
}));

vi.mock('../components/studio/zones/FabricationZone', () => ({
  FabricationZone: () => <div data-testid="fabrication-zone">Zona de Fabricación</div>,
}));

vi.mock('../components/studio/zones/ReviewRoom', () => ({
  ReviewRoom: () => <div data-testid="review-room">Sala de Revisión</div>,
}));

vi.mock('../components/studio/zones/DestinationZone', () => ({
  DestinationZone: () => <div data-testid="destination-zone">Zona de Destino</div>,
}));

vi.mock('../components/studio/mind/FactoryMind', () => ({
  FactoryMind: () => <div data-testid="factory-mind">Mente</div>,
}));

describe('TelegramReviewModeError - Fallo al cambiar modo de revisión en FactoryDrawer (SUGGESTION 1)', () => {
  const mockItem: WorkshopHubItem = {
    workshop_type: 'rapid_reaction',
    state: 'idle',
    session_id: null,
    queue_count: 0,
    stored_count: 0,
    autorun: false,
  };

  const defaultSettings: TelegramSettings = {
    briefing: { enabled: true, hour: 9 },
    notify_status: true,
    notify_reconnect: true,
    review_mode: { rapid_reaction: 'none' },
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  const openVerMas = async (): Promise<HTMLElement> => {
    const verMasBtn = screen.getByRole('button', { name: /ver más/i });
    fireEvent.click(verMasBtn);
    const selector = await screen.findByRole('radiogroup', { name: /cuando necesite revisión/i });
    await waitFor(() => {
      expect(selector.querySelector('button')).not.toBeDisabled();
    });
    return selector;
  };

  test('control: al cambiar el modo con éxito, llama a telegramApi.patchSettings y actualiza el selector sin error', async () => {
    vi.mocked(telegramApi.getSettings).mockResolvedValueOnce(defaultSettings);
    vi.mocked(telegramApi.patchSettings).mockResolvedValueOnce({
      ...defaultSettings,
      review_mode: { rapid_reaction: 'review' },
    });

    render(
      <FactoryDrawer
        item={mockItem}
        accountId={10}
        isTelegramLinked={true}
        onClose={vi.fn()}
      />
    );

    const selector = await openVerMas();
    expect(selector.querySelector('[aria-checked=\"true\"]')?.getAttribute('data-value')).toBe('none');

    fireEvent.click(selector.querySelector('[data-value=\"review\"]') as HTMLElement);

    await waitFor(() => {
      expect(telegramApi.patchSettings).toHaveBeenCalledWith(10, {
        review_mode: { rapid_reaction: 'review' },
      });
    });

    expect(selector.querySelector('[aria-checked=\"true\"]')?.getAttribute('data-value')).toBe('review');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  test('si telegramApi.patchSettings falla al cambiar de "none" a "review", el selector vuelve a "none" y se muestra un error', async () => {
    vi.mocked(telegramApi.getSettings).mockResolvedValueOnce(defaultSettings);
    vi.mocked(telegramApi.patchSettings).mockRejectedValueOnce(new Error('Network error'));

    render(
      <FactoryDrawer
        item={mockItem}
        accountId={10}
        isTelegramLinked={true}
        onClose={vi.fn()}
      />
    );

    const selector = await openVerMas();
    expect(selector.querySelector('[aria-checked=\"true\"]')?.getAttribute('data-value')).toBe('none');

    fireEvent.click(selector.querySelector('[data-value=\"review\"]') as HTMLElement);

    await waitFor(() => {
      expect(telegramApi.patchSettings).toHaveBeenCalledWith(10, {
        review_mode: { rapid_reaction: 'review' },
      });
    });

    // Rollback: debe volver al valor anterior ('none')
    await waitFor(() => {
      expect(selector.querySelector('[aria-checked=\"true\"]')?.getAttribute('data-value')).toBe('none');
    });

    // Debe mostrar un mensaje de error accesible
    const alertEl = await screen.findByRole('alert');
    expect(alertEl).toBeInTheDocument();
    expect(alertEl).toHaveTextContent(/no se ha podido/i);
  });

  test('si telegramApi.patchSettings falla al cambiar de "review" a "none", el selector vuelve a "review" y se muestra un error', async () => {
    vi.mocked(telegramApi.getSettings).mockResolvedValueOnce({
      ...defaultSettings,
      review_mode: { rapid_reaction: 'review' },
    });
    vi.mocked(telegramApi.patchSettings).mockRejectedValueOnce(new Error('500 Server error'));

    render(
      <FactoryDrawer
        item={mockItem}
        accountId={10}
        isTelegramLinked={true}
        onClose={vi.fn()}
      />
    );

    const selector = await openVerMas();
    expect(selector.querySelector('[aria-checked=\"true\"]')?.getAttribute('data-value')).toBe('review');

    fireEvent.click(selector.querySelector('[data-value=\"none\"]') as HTMLElement);

    await waitFor(() => {
      expect(telegramApi.patchSettings).toHaveBeenCalledWith(10, {
        review_mode: { rapid_reaction: 'none' },
      });
    });

    // Rollback: debe volver al valor anterior ('review')
    await waitFor(() => {
      expect(selector.querySelector('[aria-checked=\"true\"]')?.getAttribute('data-value')).toBe('review');
    });

    // Debe mostrar un mensaje de error accesible
    const alertEl = await screen.findByRole('alert');
    expect(alertEl).toBeInTheDocument();
    expect(alertEl).toHaveTextContent(/no se ha podido/i);
  });

  test('si una llamada posterior tiene éxito tras un fallo previo, el selector actualiza y el error se limpia', async () => {
    vi.mocked(telegramApi.getSettings).mockResolvedValueOnce(defaultSettings);
    vi.mocked(telegramApi.patchSettings)
      .mockRejectedValueOnce(new Error('Fallo transitorio'))
      .mockResolvedValueOnce({
        ...defaultSettings,
        review_mode: { rapid_reaction: 'notify' },
      });

    render(
      <FactoryDrawer
        item={mockItem}
        accountId={10}
        isTelegramLinked={true}
        onClose={vi.fn()}
      />
    );

    const selector = await openVerMas();
    expect(selector.querySelector('[aria-checked=\"true\"]')?.getAttribute('data-value')).toBe('none');

    // 1er intento: falla
    fireEvent.click(selector.querySelector('[data-value=\"review\"]') as HTMLElement);
    await waitFor(() => {
      expect(selector.querySelector('[aria-checked=\"true\"]')?.getAttribute('data-value')).toBe('none');
    });
    const alertEl = await screen.findByRole('alert');
    expect(alertEl).toBeInTheDocument();

    // 2do intento: éxito al cambiar a 'notify'
    fireEvent.click(selector.querySelector('[data-value=\"notify\"]') as HTMLElement);
    await waitFor(() => {
      expect(selector.querySelector('[aria-checked=\"true\"]')?.getAttribute('data-value')).toBe('notify');
    });

    // El error debe desaparecer
    await waitFor(() => {
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
  });

  test('aislamiento: el parche de configuración se envía con el taller y cuenta activa correspondientes', async () => {
    const storiesItem: WorkshopHubItem = {
      ...mockItem,
      workshop_type: 'daily_stories',
    };

    vi.mocked(telegramApi.getSettings).mockResolvedValueOnce({
      ...defaultSettings,
      review_mode: { daily_stories: 'none' },
    });
    vi.mocked(telegramApi.patchSettings).mockResolvedValueOnce({
      ...defaultSettings,
      review_mode: { daily_stories: 'notify' },
    });

    render(
      <FactoryDrawer
        item={storiesItem}
        accountId={42}
        isTelegramLinked={true}
        onClose={vi.fn()}
      />
    );

    const selector = await openVerMas();
    fireEvent.click(selector.querySelector('[data-value=\"notify\"]') as HTMLElement);

    await waitFor(() => {
      expect(telegramApi.patchSettings).toHaveBeenCalledWith(42, {
        review_mode: { daily_stories: 'notify' },
      });
    });
    expect(selector.querySelector('[aria-checked=\"true\"]')?.getAttribute('data-value')).toBe('notify');
  });
});
