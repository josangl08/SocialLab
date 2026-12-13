import { cleanup, render, screen, fireEvent } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import type { WorkshopHubItem } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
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
    overrideDecision: vi.fn(),
    revertAutoTuning: vi.fn(),
  },
}));

vi.mock('../api/telegram', () => ({
  telegramApi: {
    getSettings: vi.fn().mockResolvedValue({ is_linked: true, bot_username: 'bot', review_mode: 'manual' }),
    patchSettings: vi.fn().mockResolvedValue({ is_linked: true, bot_username: 'bot', review_mode: 'manual' }),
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

vi.mock('../components/studio/LearningPanel', () => ({
  LearningPanel: () => <div data-testid="learning-panel">Panel de Aprendizaje</div>,
}));

vi.mock('../components/studio/TelegramPanel', () => ({
  TelegramPanel: () => <div data-testid="telegram-panel">Panel de Telegram</div>,
}));

const idleStories: WorkshopHubItem = {
  workshop_type: 'daily_stories',
  state: 'idle',
  session_id: null,
  queue_count: 0,
  stored_count: 2,
  autorun: true,
};

const learningItem: WorkshopHubItem = {
  workshop_type: 'learning' as unknown as WorkshopHubItem['workshop_type'],
  state: 'idle',
  session_id: null,
  queue_count: 0,
  stored_count: 0,
  autorun: true,
};

const telegramItem: WorkshopHubItem = {
  workshop_type: 'telegram' as unknown as WorkshopHubItem['workshop_type'],
  state: 'idle',
  session_id: null,
  queue_count: 0,
  stored_count: 0,
  autorun: false,
};

describe('FactoryDrawerMobile - spec Móvil (tirador del bottom sheet por debajo de 768 px)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
    window.innerWidth = 1024;
    window.dispatchEvent(new Event('resize'));
  });

  test('por debajo de 768 px el panel muestra un tirador y pulsarlo cierra el panel', () => {
    window.innerWidth = 400;
    const onClose = vi.fn();

    render(<FactoryDrawer item={idleStories} onClose={onClose} />);

    const tirador = screen.getByRole('button', { name: /tirador/i });
    expect(tirador).toBeInTheDocument();

    fireEvent.click(tirador);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  test('por encima o igual a 768 px (escritorio/tablet) no se muestra el tirador', () => {
    window.innerWidth = 1024;
    const onClose = vi.fn();

    render(<FactoryDrawer item={idleStories} onClose={onClose} />);

    expect(screen.queryByRole('button', { name: /tirador/i })).not.toBeInTheDocument();
  });

  test('límite exacto de resolución: a 767 px muestra tirador y a 768 px no lo muestra', () => {
    const onClose = vi.fn();

    // Límite móvil: 767 px
    window.innerWidth = 767;
    const { unmount } = render(<FactoryDrawer item={idleStories} onClose={onClose} />);
    expect(screen.getByRole('button', { name: /tirador/i })).toBeInTheDocument();
    unmount();

    // Límite superior: 768 px
    window.innerWidth = 768;
    render(<FactoryDrawer item={idleStories} onClose={onClose} />);
    expect(screen.queryByRole('button', { name: /tirador/i })).not.toBeInTheDocument();
  });

  test('transición dinámica: redimensionar de escritorio a móvil muestra el tirador y cerrarlo funciona', () => {
    window.innerWidth = 1024;
    const onClose = vi.fn();

    render(<FactoryDrawer item={idleStories} onClose={onClose} />);

    expect(screen.queryByRole('button', { name: /tirador/i })).not.toBeInTheDocument();

    // Redimensionar a móvil (< 768 px)
    window.innerWidth = 390;
    fireEvent(window, new Event('resize'));

    const tirador = screen.getByRole('button', { name: /tirador/i });
    expect(tirador).toBeInTheDocument();

    fireEvent.click(tirador);
    expect(onClose).toHaveBeenCalledTimes(1);

    // Redimensionar de vuelta a escritorio
    window.innerWidth = 1024;
    fireEvent(window, new Event('resize'));
    expect(screen.queryByRole('button', { name: /tirador/i })).not.toBeInTheDocument();
  });

  test('con el panel cerrado (item = null) en móvil no se muestra el tirador', () => {
    window.innerWidth = 400;
    const onClose = vi.fn();

    render(<FactoryDrawer item={null} onClose={onClose} />);

    expect(screen.queryByRole('button', { name: /tirador/i })).not.toBeInTheDocument();
  });

  test('funciona para otras fábricas especiales en móvil: Aprendizaje y Telegram', () => {
    window.innerWidth = 400;
    const onClose = vi.fn();

    const { unmount } = render(<FactoryDrawer item={learningItem} onClose={onClose} />);
    const tiradorLearning = screen.getByRole('button', { name: /tirador/i });
    expect(tiradorLearning).toBeInTheDocument();
    fireEvent.click(tiradorLearning);
    expect(onClose).toHaveBeenCalledTimes(1);
    unmount();

    render(<FactoryDrawer item={telegramItem} onClose={onClose} />);
    const tiradorTelegram = screen.getByRole('button', { name: /tirador/i });
    expect(tiradorTelegram).toBeInTheDocument();
    fireEvent.click(tiradorTelegram);
    expect(onClose).toHaveBeenCalledTimes(2);
  });
});
