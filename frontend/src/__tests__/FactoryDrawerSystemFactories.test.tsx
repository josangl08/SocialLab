import { render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { stepLabel } from '../components/studio/studioLabels';
import { workshopsApi } from '../api/workshops';
import type { WorkshopHubItem, WorkshopSession } from '../types';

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

describe('FactoryDrawerSystemFactories - spec 7.59 (stepper en español e icono en cabecera)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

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

  test('Aprendizaje: el stepper de "Ahora" muestra etiquetas en español y nunca las claves metrics, lessons, suggestions ni adjustments', () => {
    const { container } = render(
      <FactoryDrawer item={learningItem} onClose={vi.fn()} />
    );

    const nowSection = screen.getByLabelText('Ahora');
    expect(nowSection).toBeInTheDocument();

    const stepper = container.querySelector('.factory-drawer__stepper');
    expect(stepper).toBeInTheDocument();

    const stepLabelElements = Array.from(
      stepper!.querySelectorAll('.factory-drawer__step-label')
    );
    const stepLabels = stepLabelElements.map((el) => el.textContent?.trim());

    expect(stepLabels).toHaveLength(4);

    // Nunca debe mostrar las claves técnicas en inglés
    const forbiddenKeys = ['metrics', 'lessons', 'suggestions', 'adjustments'];
    for (const key of forbiddenKeys) {
      expect(stepLabels).not.toContain(key);
      expect(stepper).not.toHaveTextContent(new RegExp(`^${key}$`, 'i'));
    }

    // Etiquetas legibles en español
    expect(stepLabels).toEqual(['Métricas', 'Lecciones', 'Sugerencias', 'Ajustes']);

    // stepLabel helper tampoco debe devolver las claves crudas
    expect(stepLabel('metrics')).toBe('Métricas');
    expect(stepLabel('lessons')).toBe('Lecciones');
    expect(stepLabel('suggestions')).toBe('Sugerencias');
    expect(stepLabel('adjustments')).toBe('Ajustes');
  });

  test('Telegram: el stepper de "Ahora" muestra etiquetas en español y nunca las claves link, activity, review ni destination', () => {
    const { container } = render(
      <FactoryDrawer item={telegramItem} onClose={vi.fn()} />
    );

    const nowSection = screen.getByLabelText('Ahora');
    expect(nowSection).toBeInTheDocument();

    const stepper = container.querySelector('.factory-drawer__stepper');
    expect(stepper).toBeInTheDocument();

    const stepLabelElements = Array.from(
      stepper!.querySelectorAll('.factory-drawer__step-label')
    );
    const stepLabels = stepLabelElements.map((el) => el.textContent?.trim());

    expect(stepLabels).toHaveLength(4);

    // Nunca debe mostrar las claves técnicas en inglés
    const forbiddenKeys = ['link', 'activity', 'review', 'destination'];
    for (const key of forbiddenKeys) {
      expect(stepLabels).not.toContain(key);
    }

    // Etiquetas legibles en español
    expect(stepLabels[0]).toMatch(/^(vinculación|enlace)$/i);
    expect(stepLabels[1]).toBe('Actividad');
    expect(stepLabels[2]).toBe('Revisión');
    expect(stepLabels[3]).toBe('Destino');

    // stepLabel helper tampoco debe devolver las claves crudas
    expect(stepLabel('link')).toMatch(/^(vinculación|enlace)$/i);
    expect(stepLabel('activity')).toBe('Actividad');
    expect(stepLabel('review')).toBe('Revisión');
    expect(stepLabel('destination')).toBe('Destino');
  });

  test('Aprendizaje con sesión cargada: el stepper conserva las etiquetas en español en cada subpaso', async () => {
    const mockSession: WorkshopSession = {
      id: 'sess-learn-1',
      account_id: 1,
      workshop_type: 'learning' as unknown as WorkshopHubItem['workshop_type'],
      status: 'running',
      stage: 'fabrication',
      substeps: [
        { id: 1, position: 0, step_key: 'metrics', status: 'done', payload: {} },
        { id: 2, position: 1, step_key: 'lessons', status: 'running', payload: {} },
        { id: 3, position: 2, step_key: 'suggestions', status: 'pending', payload: {} },
        { id: 4, position: 3, step_key: 'adjustments', status: 'pending', payload: {} },
      ],
      input: {},
      metadata: {},
      created_at: '2026-11-07T10:00:00Z',
      updated_at: '2026-11-07T10:00:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(mockSession);

    const itemWithSession: WorkshopHubItem = {
      ...learningItem,
      session_id: 'sess-learn-1',
      state: 'working',
    };

    const { container } = render(
      <FactoryDrawer item={itemWithSession} accountId={1} onClose={vi.fn()} />
    );

    await waitFor(() => {
      expect(workshopsApi.getSession).toHaveBeenCalled();
    });

    const stepLabelElements = Array.from(
      container.querySelectorAll('.factory-drawer__stepper .factory-drawer__step-label')
    );
    const stepLabels = stepLabelElements.map((el) => el.textContent?.trim());

    for (const key of ['metrics', 'lessons', 'suggestions', 'adjustments']) {
      expect(stepLabels).not.toContain(key);
    }
    expect(stepLabels).toEqual(['Métricas', 'Lecciones', 'Sugerencias', 'Ajustes']);
  });

  test('Cabecera de Aprendizaje: lleva el modificador de icono factory-drawer__icon--learning y fondo propio en CSS', () => {
    const { container } = render(
      <FactoryDrawer item={learningItem} onClose={vi.fn()} />
    );

    const header = container.querySelector('.factory-drawer__header');
    expect(header).toBeInTheDocument();

    const icon = header?.querySelector('.factory-drawer__icon');
    expect(icon).toBeInTheDocument();
    expect(icon).toHaveClass('factory-drawer__icon--learning');

    // Comprobar que FactoryDrawer.css define el fondo para evitar icono blanco sobre fondo blanco
    const cssPath = path.resolve(__dirname, '../components/studio/FactoryDrawer.css');
    const cssContent = fs.readFileSync(cssPath, 'utf-8');
    expect(cssContent).toMatch(/\.factory-drawer__icon--learning\s*\{[^}]*background/);
  });

  test('Cabecera de Telegram: lleva el modificador de icono factory-drawer__icon--telegram y fondo propio en CSS', () => {
    const { container } = render(
      <FactoryDrawer item={telegramItem} onClose={vi.fn()} />
    );

    const header = container.querySelector('.factory-drawer__header');
    expect(header).toBeInTheDocument();

    const icon = header?.querySelector('.factory-drawer__icon');
    expect(icon).toBeInTheDocument();
    expect(icon).toHaveClass('factory-drawer__icon--telegram');

    // Comprobar que FactoryDrawer.css define el fondo para evitar icono blanco sobre fondo blanco
    const cssPath = path.resolve(__dirname, '../components/studio/FactoryDrawer.css');
    const cssContent = fs.readFileSync(cssPath, 'utf-8');
    expect(cssContent).toMatch(/\.factory-drawer__icon--telegram\s*\{[^}]*background/);
  });
});
