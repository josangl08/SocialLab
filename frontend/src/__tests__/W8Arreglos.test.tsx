import fs from 'node:fs';
import path from 'node:path';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { apiClient } from '../api/client';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { ExpedienteCard } from '../components/studio/mind/ExpedienteCard';
import type { DecisionSummary } from '../components/studio/mind/types';
import { RadarTray } from '../components/studio/RadarTray';
import type { WorkshopHubItem } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token', user: { id: 'test-user-1' } }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
  },
  ApiError: class ApiError extends Error {
    status: number;
    detail: string;
    data: Record<string, unknown>;
    constructor(status: number, detail: string, data: Record<string, unknown> = {}) {
      super(detail);
      this.name = 'ApiError';
      this.status = status;
      this.detail = detail;
      this.data = data;
    }
  },
}));

class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof ResizeObserverMock }).ResizeObserver =
  ResizeObserverMock;

const TELEGRAM_ITEM: WorkshopHubItem = {
  workshop_type: 'telegram' as WorkshopHubItem['workshop_type'],
  state: 'idle',
  summary: null,
  session_id: null,
  queue_count: 0,
  stored_count: 0,
  autorun: false,
};

const RAPID_ITEM: WorkshopHubItem = {
  workshop_type: 'rapid_reaction',
  state: 'idle',
  summary: null,
  session_id: null,
  queue_count: 0,
  stored_count: 0,
  autorun: false,
};

const RAPID_DECISIONS: DecisionSummary[] = [
  {
    id: 101,
    decision_type: 'rapid_piece',
    confidence: null,
    confidence_score: null,
    confidence_source: 'none',
    outcome: 'good',
    thumbnail_url: null,
    applied_rule_labels: ['Formato'],
    rationale: 'Carrusel sobre automatizaciones con ejemplo real.',
    status: 'active',
    created_at: '2026-11-18T19:02:00Z',
    target_label: 'Carrusel · 5 láminas',
    context: {
      recorded: true,
      groups: {
        correccion: [
          { id: 'blk-c1', title: 'Captions de dos frases como máximo' },
          { id: 'blk-c2', title: 'Cerrar siempre con una pregunta' },
        ],
      },
    },
  },
];

const CONTEXT_STATS_FIXTURE = [
  {
    id: 'blk-c1',
    block_id: 'blk-c1',
    group: 'correccion',
    source_id: '10',
    source_kind: 'brand_rule',
    title: 'Captions de dos frases como máximo',
    text: 'Los captions no pasan de dos frases.',
    uses: 4,
    good: 3,
    bad: 1,
    decision_ids: [101],
    is_active: true,
  },
];

function installMindApiMocks() {
  vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
    if (url.includes('/decisions/101/context')) {
      return {
        recorded: true,
        sent_at: '2026-11-18T19:02:00Z',
        groups: {
          correccion: [
            {
              id: 'blk-c1',
              title: 'Captions de dos frases como máximo',
              text: 'Los captions no pasan de dos frases.',
              source_kind: 'brand_rule',
              source_id: '10',
            },
            {
              id: 'blk-c2',
              title: 'Cerrar siempre con una pregunta',
              text: 'Cierra el caption con una pregunta abierta.',
              source_kind: 'brand_rule',
              source_id: '11',
            },
          ],
        },
      };
    }
    if (url.includes('/context-stats')) {
      return { data: CONTEXT_STATS_FIXTURE };
    }
    if (url.includes('/decisions')) {
      return { data: RAPID_DECISIONS, meta: { total: RAPID_DECISIONS.length, limit: 20 } };
    }
    if (url.includes('/api/workshops/rules/')) {
      return { data: [], meta: { total: 0 } };
    }
    if (url.includes('/content/swipe-file/')) {
      return { items: [], by_formula: [] };
    }
    return {};
  });
}

function installTelegramApiMocks() {
  vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
    if (url.startsWith('/api/telegram/settings/')) {
      return {
        briefing: { enabled: true, hour: 9 },
        notify_status: true,
        notify_reconnect: true,
        review_mode: { editorial: 'review', rapid_reaction: 'notify' },
        destinations: {},
        notify_failures: {},
      };
    }
    if (url.includes('/context-stats')) {
      return { data: [] };
    }
    if (url.includes('/decisions')) {
      return { data: [], meta: { total: 0, limit: 20 } };
    }
    if (url.includes('/api/workshops/rules/')) {
      return { data: [], meta: { total: 0 } };
    }
    if (url.includes('/content/swipe-file/')) {
      return { items: [], by_formula: [] };
    }
    return {};
  });
}

describe('W8Arreglos — accesibilidad, clases de guía y textos del Buzón y cajón (W9.2)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  describe('(a) nombre accesible del cajón de un servicio frente a fábricas', () => {
    test('el cajón del Buzón tiene nombre accesible «Buzón» sin «Fábrica»', async () => {
      installTelegramApiMocks();

      render(
        <MemoryRouter>
          <FactoryDrawer
            item={TELEGRAM_ITEM}
            station="input"
            accountId={1}
            isTelegramLinked={true}
            onClose={vi.fn()}
          />
        </MemoryRouter>
      );

      const dialog = await screen.findByRole('dialog');
      expect(dialog).toHaveAccessibleName('Buzón');
      expect(dialog.getAttribute('aria-label') ?? '').not.toMatch(/fábrica/i);
    });

    test('una fábrica real conserva «Fábrica» en su nombre accesible', async () => {
      installMindApiMocks();

      render(
        <MemoryRouter>
          <FactoryDrawer
            item={RAPID_ITEM}
            station="input"
            accountId={1}
            onClose={vi.fn()}
          />
        </MemoryRouter>
      );

      const dialog = await screen.findByRole('dialog');
      expect(dialog).toHaveAccessibleName(/Fábrica Reacción Rápida/i);
    });
  });

  describe('(b) retorno del foco al cerrar el visor de la Mente con Escape', () => {
    test('al cerrar el visor desde un chip de «Ver por qué» con Escape, el foco vuelve al chip', async () => {
      installMindApiMocks();

      render(
        <MemoryRouter>
          <FactoryDrawer item={RAPID_ITEM} station="mind" accountId={1} onClose={vi.fn()} />
        </MemoryRouter>
      );

      const drawer = await screen.findByRole('dialog', { name: /Reacción Rápida/i });
      const cardText = await within(drawer).findByText('Carrusel sobre automatizaciones con ejemplo real.');
      const card = cardText.closest('[data-testid="expediente-card"]');
      if (!(card instanceof HTMLElement)) {
        throw new Error('No se encontró la tarjeta de decisión');
      }

      const whyBtn = within(card).getByText(/Ver por qué/i).closest('button');
      if (!whyBtn) throw new Error('No se encontró el botón Ver por qué');
      if (whyBtn.getAttribute('aria-expanded') !== 'true') {
        fireEvent.click(whyBtn);
      }

      // Simula clic de ratón (WebKit): el foco estaba en el cajón (<aside>), no en el chip
      drawer.focus();
      expect(drawer).toHaveFocus();

      const chipBtn = within(card).getByRole('button', { name: /2 correcciones/i });
      fireEvent.click(chipBtn);

      const visor = await screen.findByRole('dialog', { name: /Lo que recibió/i });
      await waitFor(() => {
        expect(visor.contains(document.activeElement)).toBe(true);
      });

      fireEvent.keyDown(document.activeElement ?? visor, { key: 'Escape', bubbles: true });

      await waitFor(() => {
        expect(screen.queryByRole('dialog', { name: /Lo que recibió/i })).not.toBeInTheDocument();
        expect(drawer).toBeInTheDocument();
        expect(chipBtn).toHaveFocus();
      });
    });

    test('al cerrar el visor desde «Ver texto» en «Contexto» con Escape, el foco vuelve a «Ver texto»', async () => {
      installMindApiMocks();

      render(
        <MemoryRouter>
          <FactoryDrawer item={RAPID_ITEM} station="mind" accountId={1} onClose={vi.fn()} />
        </MemoryRouter>
      );

      const drawer = await screen.findByRole('dialog', { name: /Reacción Rápida/i });
      await within(drawer).findByText('Carrusel sobre automatizaciones con ejemplo real.');
      fireEvent.click(within(drawer).getByRole('button', { name: /^Contexto$/i }));

      const verTextoBtn = await within(drawer).findByRole('button', { name: /^Ver texto$/i });

      // Simula clic de ratón (WebKit): el foco estaba en el cajón (<aside>), no en «Ver texto»
      drawer.focus();
      expect(drawer).toHaveFocus();

      fireEvent.click(verTextoBtn);

      const visor = await screen.findByRole('dialog', { name: /Lo que recibió/i });
      await waitFor(() => {
        expect(visor.contains(document.activeElement)).toBe(true);
      });

      fireEvent.keyDown(document.activeElement ?? visor, { key: 'Escape', bubbles: true });

      await waitFor(() => {
        expect(screen.queryByRole('dialog', { name: /Lo que recibió/i })).not.toBeInTheDocument();
        expect(drawer).toBeInTheDocument();
        expect(verTextoBtn).toHaveFocus();
      });
    });
  });

  describe('(c) Radar → Destino: tarjetas sin bg-light ni text-uppercase y chip «Conflicto» sin relleno', () => {
    test('las tarjetas de recomendación en Destino no usan bg-light ni text-uppercase y «Conflicto» no va relleno', async () => {
      vi.mocked(apiClient.get).mockResolvedValueOnce([
        {
          id: 1,
          account_id: 1,
          insight_type: 'algorithm_directive',
          insight_key: 'formatos_carrusel',
          title: 'Priorizar carruseles educativos',
          summary: 'Aumentan el guardado respecto a imagen única.',
          status: 'approved',
          category: 'formatos',
          fit: 'choca',
          fit_reason: 'Choca con tu frecuencia actual de reels.',
        },
      ]);

      render(
        <MemoryRouter>
          <RadarTray accountId={1} station="destination" />
        </MemoryRouter>
      );

      const card = await screen.findByTestId('radar-rec-1');
      expect(card).not.toHaveClass('bg-light');
      expect(card).not.toHaveClass('text-uppercase');
      expect(card.querySelector('.bg-light')).toBeNull();
      expect(card.querySelector('.text-uppercase')).toBeNull();

      const conflictChip = within(card).getByText('Conflicto');
      expect(conflictChip.className).not.toMatch(/\bbg-(?:danger|warning|success|primary|secondary|dark)\b/);
      expect(conflictChip.className).not.toMatch(/\btext-bg-danger\b/);

      const radarCssPath = path.resolve(__dirname, '../components/studio/RadarTray.css');
      try {
        const radarCss = fs.readFileSync(radarCssPath, 'utf-8');
        expect(radarCss).not.toMatch(/background(?:-color)?\s*:\s*var\(--sl-(?:fail|key-danger)\)\s*;/);
      } catch {
        // Sin CSS propio aún
      }
    });

    test('el estado vacío en Destino tampoco usa bg-light', async () => {
      vi.mocked(apiClient.get).mockResolvedValueOnce([]);

      const { container } = render(
        <MemoryRouter>
          <RadarTray accountId={1} station="destination" />
        </MemoryRouter>
      );

      await screen.findByText(/No hay recomendaciones aprobadas/i);
      expect(container.querySelector('.bg-light')).toBeNull();
    });
  });

  describe('(e) textos del Buzón, estados del cajón y estados de la Mente', () => {
    test('el Buzón muestra «Qué te cuenta cada fábrica» y «Resumen diario y avisos», sin «Briefing» ni «Matriz de enrutamiento»', async () => {
      installTelegramApiMocks();

      render(
        <MemoryRouter>
          <FactoryDrawer
            item={TELEGRAM_ITEM}
            station="input"
            accountId={1}
            isTelegramLinked={true}
            onClose={vi.fn()}
          />
        </MemoryRouter>
      );

      const dialog = await screen.findByRole('dialog');
      expect(within(dialog).getByRole('heading', { name: 'Qué te cuenta cada fábrica' })).toBeInTheDocument();
      expect(within(dialog).getByRole('heading', { name: 'Resumen diario y avisos' })).toBeInTheDocument();
      expect(dialog.textContent ?? '').not.toMatch(/\bbriefing\b/i);
      expect(dialog.textContent ?? '').not.toMatch(/matriz de enrutamiento/i);
    });

    test('en el «Ahora» del Buzón habla Billy en primera persona (vinculado y sin vincular)', async () => {
      installTelegramApiMocks();

      const { rerender } = render(
        <MemoryRouter>
          <FactoryDrawer
            item={TELEGRAM_ITEM}
            station="input"
            accountId={1}
            isTelegramLinked={true}
            onClose={vi.fn()}
          />
        </MemoryRouter>
      );

      await screen.findByRole('dialog');
      const ahoraLinked = screen.getByRole('region', { name: 'Ahora' });
      const linkedText = ahoraLinked.textContent ?? '';
      expect(linkedText).not.toMatch(/Billy en el chat/i);
      expect(linkedText).not.toMatch(/Avisos y aprobaciones por Telegram/i);
      expect(linkedText).toMatch(
        /\b(te\s+aviso|aviso|te\s+escribo|escribo|te\s+envío|envío|te\s+mando|mando|te\s+cuento|cuento|estoy|tengo|puedo|me)\b/i
      );

      rerender(
        <MemoryRouter>
          <FactoryDrawer
            item={TELEGRAM_ITEM}
            station="input"
            accountId={1}
            isTelegramLinked={false}
            onClose={vi.fn()}
          />
        </MemoryRouter>
      );

      const ahoraUnlinked = screen.getByRole('region', { name: 'Ahora' });
      const unlinkedText = ahoraUnlinked.textContent ?? '';
      expect(unlinkedText).not.toMatch(/Billy en el chat/i);
      expect(unlinkedText).not.toMatch(/Avisos y aprobaciones por Telegram/i);
      expect(unlinkedText).toMatch(
        /\b(no\s+puedo|puedo|aviso|avisarte|escribirte|necesito|estoy|tengo|me)\b/i
      );
      expect(unlinkedText).not.toContain('!');
      expect(unlinkedText).not.toMatch(/\b(liado|ojo)\b/i);
    });

    test('estados del cajón («Por revisar», «Con fallo», «En espera») sin «Parada» ni horario repetido', async () => {
      installMindApiMocks();

      const reviewItem: WorkshopHubItem = {
        workshop_type: 'editorial_planner',
        state: 'needs_review',
        summary: 'Propuesta semanal lista para revisar.',
        session_id: null,
        queue_count: 1,
        stored_count: 0,
        autorun: false,
      };
      const { container, rerender } = render(
        <MemoryRouter>
          <FactoryDrawer item={reviewItem} station="input" accountId={1} onClose={vi.fn()} />
        </MemoryRouter>
      );

      let nowTitle = container.querySelector('.factory-drawer__now-title');
      expect(nowTitle?.textContent ?? '').toMatch(/Por revisar/i);
      expect(nowTitle?.textContent ?? '').not.toMatch(/Parada/i);

      const failedItem: WorkshopHubItem = {
        workshop_type: 'daily_stories',
        state: 'failed',
        summary: 'Gemini no tiene cuota disponible ahora.',
        failure_code: 'quota',
        session_id: null,
        queue_count: 0,
        stored_count: 0,
        autorun: true,
      };
      rerender(
        <MemoryRouter>
          <FactoryDrawer item={failedItem} station="input" accountId={1} onClose={vi.fn()} />
        </MemoryRouter>
      );

      nowTitle = container.querySelector('.factory-drawer__now-title');
      expect(nowTitle?.textContent ?? '').toMatch(/Con fallo/i);
      expect(nowTitle?.textContent ?? '').not.toMatch(/Parada/i);

      const idleStoriesItem: WorkshopHubItem = {
        workshop_type: 'daily_stories',
        state: 'idle',
        summary: null,
        session_id: null,
        queue_count: 0,
        stored_count: 2,
        autorun: true,
        schedule: { freq: 'daily', day: 0, hour: 7, timezone: 'UTC' },
      };
      rerender(
        <MemoryRouter>
          <FactoryDrawer item={idleStoriesItem} station="input" accountId={1} onClose={vi.fn()} />
        </MemoryRouter>
      );

      const ahoraStories = screen.getByRole('region', { name: 'Ahora' });
      nowTitle = container.querySelector('.factory-drawer__now-title');
      expect(nowTitle?.textContent ?? '').toMatch(/En espera/i);
      expect(nowTitle?.textContent ?? '').not.toMatch(/la próxima/i);
      expect((ahoraStories.textContent ?? '').match(/07:00/g) ?? []).toHaveLength(1);

      const idleRepurposingItem: WorkshopHubItem = {
        workshop_type: 'repurposing_evergreen',
        state: 'idle',
        summary: null,
        session_id: null,
        queue_count: 0,
        stored_count: 0,
        autorun: true,
        schedule: { freq: 'weekly', day: 0, hour: 6, timezone: 'UTC' },
      };
      rerender(
        <MemoryRouter>
          <FactoryDrawer item={idleRepurposingItem} station="input" accountId={1} onClose={vi.fn()} />
        </MemoryRouter>
      );

      const ahoraRepurposing = screen.getByRole('region', { name: 'Ahora' });
      nowTitle = container.querySelector('.factory-drawer__now-title');
      expect(nowTitle?.textContent ?? '').toMatch(/En espera/i);
      expect(nowTitle?.textContent ?? '').not.toMatch(/la próxima/i);
      expect((ahoraRepurposing.textContent ?? '').match(/06:00/g) ?? []).toHaveLength(1);
      await waitFor(() =>
        expect(apiClient.get).toHaveBeenCalledWith('/api/workshops/queue/1', undefined)
      );
    });

    test('los estados de la Mente conservan su texto en minúscula en el DOM (mayúscula por CSS)', () => {
      const statuses: Array<{ status: DecisionSummary['status']; expected: string }> = [
        { status: 'active', expected: 'registrada' },
        { status: 'accepted', expected: 'aceptada' },
        { status: 'overridden', expected: 'anulada' },
        { status: 'suggested', expected: 'sugerencia' },
        { status: 'dismissed', expected: 'descartada' },
        { status: 'auto_applied', expected: 'auto-aplicada' },
      ];

      const decisions: DecisionSummary[] = statuses.map((item, idx) => ({
        id: 300 + idx,
        decision_type: 'rapid_piece',
        confidence: null,
        confidence_score: null,
        confidence_source: 'none',
        outcome: 'good',
        thumbnail_url: null,
        applied_rule_labels: [],
        rationale: `Decisión ${item.expected}`,
        status: item.status,
        created_at: '2026-11-18T19:02:00Z',
      }));

      const { container } = render(
        <div>
          {decisions.map((decision) => (
            <ExpedienteCard key={decision.id} decision={decision} />
          ))}
        </div>
      );

      const badgeTexts = Array.from(container.querySelectorAll('.hm-badge-text')).map(
        (el) => el.textContent
      );
      expect(badgeTexts).toEqual(statuses.map((s) => s.expected));
    });
  });
});
