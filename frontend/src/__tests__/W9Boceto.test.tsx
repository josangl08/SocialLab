import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { apiClient } from '../api/client';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { FactoryMind } from '../components/studio/mind/FactoryMind';
import type { DecisionSummary } from '../components/studio/mind/types';
import type { WorkshopHubItem } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token', user: { id: 'test-user-1' } }),
}));

vi.mock('../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  ApiError: class ApiError extends Error {},
}));

class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof ResizeObserverMock }).ResizeObserver = ResizeObserverMock;

const TELEGRAM_ITEM: WorkshopHubItem = {
  workshop_type: 'telegram' as WorkshopHubItem['workshop_type'],
  state: 'idle',
  summary: null,
  session_id: null,
  queue_count: 0,
  stored_count: 0,
  autorun: false,
};

function decision(id: number, createdAt: string, weekStart?: string): DecisionSummary {
  return {
    id,
    decision_type: 'rapid_piece',
    confidence_score: 0.8,
    applied_rule_labels: [],
    status: 'active',
    rationale: 'Motivo',
    created_at: createdAt,
    ...(weekStart ? { proposal_week_start: weekStart } : {}),
  } as DecisionSummary;
}

describe('W9 — textos y agrupación según los bocetos cajon-buzon-ajustes y cajon-mente', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      if (url.startsWith('/api/telegram/settings/')) {
        return {
          briefing: { enabled: true, hour: 9 },
          notify_status: true,
          notify_reconnect: true,
          review_mode: {},
          destinations: {},
          notify_failures: {},
        };
      }
      if (url.includes('/context-stats')) return { data: [] };
      if (url.includes('/decisions')) return { data: [], meta: { total: 0, limit: 20 } };
      if (url.includes('/api/workshops/rules/')) return { data: [], meta: { total: 0 } };
      return {};
    });
  });
  afterEach(cleanup);

  test.each([
    [true, 'Estoy conectado a tu Telegram.', 'Te aviso allí y apruebas las piezas con botones.'],
    [false, 'Aún no estoy conectado a tu Telegram.', 'Vincúlalo para recibir avisos y aprobar desde el chat.'],
  ])('«Ahora» del Buzón con vinculado=%s usa el texto del boceto', async (linked, title, detail) => {
    render(
      <MemoryRouter>
        <FactoryDrawer item={TELEGRAM_ITEM} station="input" accountId={1} isTelegramLinked={linked} onClose={vi.fn()} />
      </MemoryRouter>,
    );
    await screen.findByRole('dialog');
    const ahora = screen.getByRole('region', { name: 'Ahora' });
    expect(ahora.textContent ?? '').toContain(title);
    expect(ahora.textContent ?? '').toContain(detail);
  });

  test('la Mente agrupa por «Semana del…» también las decisiones sin proposal_week_start (semana de created_at)', () => {
    const decisions = [
      decision(1, '2026-11-18T12:00:00', undefined), // miércoles → lunes 16 nov
      decision(2, '2026-11-20T12:00:00', undefined), // viernes → lunes 16 nov
      decision(3, '2026-11-10T12:00:00', undefined), // martes → lunes 9 nov
      decision(4, '2026-11-18T12:00:00', '2026-11-02'), // con semana de propuesta: manda esa
    ];
    render(
      <FactoryMind
        factory="rapid_reaction"
        accountId={1}
        decisions={decisions}
        rules={[]}
        influences={{ directives: [], lessons: [] }}
      />
    );

    expect(screen.getAllByRole('heading', { name: 'Semana del 16 nov' })).toHaveLength(1);
    expect(screen.getAllByRole('heading', { name: 'Semana del 9 nov' })).toHaveLength(1);
    expect(screen.getAllByRole('heading', { name: 'Semana del 2 nov' })).toHaveLength(1);
  });
});
