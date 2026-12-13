import fs from 'node:fs';
import path from 'node:path';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { apiClient } from '../api/client';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import HermesStudioPage from '../components/studio/HermesStudioPage';
import { FactoryMind } from '../components/studio/mind/FactoryMind';
import type { WorkshopHubItem, WorkshopSession } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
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

vi.mock('../components/studio/ContentStudio', () => ({
  default: () => <div data-testid="content-studio">Content Studio</div>,
}));

class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: typeof ResizeObserverMock }).ResizeObserver =
  ResizeObserverMock;

const HUB_ITEMS: WorkshopHubItem[] = [
  {
    workshop_type: 'editorial_planner',
    state: 'idle',
    summary: null,
    session_id: null,
    queue_count: 0,
    stored_count: 0,
    autorun: false,
  },
  {
    workshop_type: 'rapid_reaction',
    state: 'idle',
    summary: null,
    session_id: null,
    queue_count: 0,
    stored_count: 0,
    autorun: false,
  },
  {
    workshop_type: 'daily_stories',
    state: 'idle',
    summary: null,
    session_id: null,
    queue_count: 0,
    stored_count: 0,
    autorun: true,
  },
  {
    workshop_type: 'repurposing_evergreen',
    state: 'idle',
    summary: null,
    session_id: null,
    queue_count: 0,
    stored_count: 0,
    autorun: false,
  },
  {
    workshop_type: 'radar_intelligence',
    state: 'idle',
    summary: null,
    session_id: null,
    queue_count: 0,
    stored_count: 0,
    autorun: true,
  },
];

const RAPID_DECISIONS = [
  {
    id: 101,
    decision_type: 'rapid_piece',
    confidence: null,
    confidence_score: null,
    confidence_source: 'none' as const,
    outcome: 'good' as const,
    thumbnail_url: null,
    applied_rule_labels: ['Formato'],
    rationale: 'Carrusel sobre automatizaciones con ejemplo real.',
    status: 'active' as const,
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

const EDITORIAL_DECISIONS = [
  {
    id: 201,
    decision_type: 'supabase_create_proposal',
    confidence: 0.9,
    confidence_score: 0.9,
    confidence_source: 'model' as const,
    outcome: 'good' as const,
    thumbnail_url: null,
    applied_rule_labels: [],
    rationale: 'Propuesta semanal de noviembre.',
    status: 'active' as const,
    created_at: '2026-11-10T10:00:00Z',
    target_label: 'Propuesta semanal',
    context: {
      recorded: false,
      groups: {},
    },
  },
];

const EDITORIAL_RULES = [
  {
    id: 1,
    account_id: 1,
    rule_type: 'format',
    rule_text: 'En carrusel, máximo 6 láminas',
    workshop_type: 'editorial_planner',
    is_active: true,
    times_applied: 2,
    confidence: 0.9,
    created_at: '2026-11-12T09:00:00Z',
  },
  {
    id: 2,
    account_id: 1,
    rule_type: 'tone',
    rule_text: 'Evitar anglicismos innecesarios',
    workshop_type: null,
    is_active: true,
    times_applied: 5,
    confidence: 0.95,
    created_at: '2026-11-11T09:00:00Z',
  },
];

function getFocusableElements(container: HTMLElement): HTMLElement[] {
  return Array.from(
    container.querySelectorAll<HTMLElement>(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )
  ).filter(
    (el) =>
      !el.hasAttribute('hidden') &&
      el.getAttribute('aria-hidden') !== 'true' &&
      !el.closest('[hidden], [aria-hidden="true"]')
  );
}

function hasWhiteSpaceNowrapForButton(cssText: string, buttonClasses: string[]): boolean {
  const blockPattern = /([^{}]+)\{([^{}]+)\}/g;
  for (const match of cssText.matchAll(blockPattern)) {
    const selector = match[1];
    const body = match[2];
    if (!/white-space\s*:\s*nowrap\b/.test(body)) continue;
    if (
      /\.factory-drawer__now/.test(selector) ||
      /\.factory-drawer\s+\.btn\b/.test(selector) ||
      buttonClasses.some((cls) => new RegExp(`\\.${cls}(?![\\w-])`).test(selector))
    ) {
      return true;
    }
  }
  return false;
}

describe('W7Arreglos — accesibilidad del cajón y visor, reglas de Editorial y aviso de fallo (W8.1)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  describe('(a) cajón abierto como diálogo accesible con foco inicial, trampa de foco y retorno', () => {
    test('tiene role="dialog", aria-modal="true" y nombre de la fábrica; entra el foco al abrir, atrapa Tab y vuelve a la fila al cerrar', async () => {
      vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
        if (url === '/instagram/accounts') {
          return [{ id: 1, account_name: 'Cuenta Demo', username: 'demo' }];
        }
        if (url.startsWith('/api/workshops?account_id=')) {
          return HUB_ITEMS;
        }
        if (url.startsWith('/api/agent/performance-insights')) {
          return [];
        }
        if (url.match(/\/api\/workshops\/mind\/\d+$/)) {
          return {};
        }
        if (url.includes('/api/workshops/radar/recommendations')) {
          return [];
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
        return [];
      });

      render(
        <MemoryRouter>
          <HermesStudioPage accountId={1} />
        </MemoryRouter>
      );

      const row = await screen.findByRole('button', { name: 'Fábrica Reacción Rápida' });
      await waitFor(() =>
        expect(
          vi.mocked(apiClient.get).mock.calls.filter(([url]) => url === '/api/workshops?account_id=1').length
        ).toBeGreaterThanOrEqual(2)
      );
      await waitFor(() => {
        row.focus();
        expect(row).toHaveFocus();
      });

      fireEvent.click(row);

      const dialog = await screen.findByRole('dialog', { name: /Reacción Rápida/i });
      expect(dialog).toHaveAttribute('aria-modal', 'true');

      // Al abrir, el foco entra en el cajón
      await waitFor(() => {
        expect(dialog.contains(document.activeElement)).toBe(true);
        expect(document.activeElement).not.toBe(row);
      });

      // Tab desde el último elemento enfocable vuelve al primero (sin salir tras el scrim)
      const focusables = getFocusableElements(dialog);
      expect(focusables.length).toBeGreaterThan(1);
      const firstFocusable = focusables[0];
      const lastFocusable = focusables[focusables.length - 1];

      lastFocusable.focus();
      expect(lastFocusable).toHaveFocus();
      fireEvent.keyDown(lastFocusable, { key: 'Tab', bubbles: true });
      expect(firstFocusable).toHaveFocus();
      expect(dialog.contains(document.activeElement)).toBe(true);

      // Shift+Tab desde el primero vuelve al último
      firstFocusable.focus();
      fireEvent.keyDown(firstFocusable, { key: 'Tab', shiftKey: true, bubbles: true });
      expect(lastFocusable).toHaveFocus();
      expect(dialog.contains(document.activeElement)).toBe(true);

      // Al cerrar, el foco vuelve a la fila que lo abrió
      fireEvent.click(within(dialog).getByRole('button', { name: /Cerrar fábrica/i }));
      await waitFor(() => {
        expect(screen.queryByRole('dialog', { name: /Reacción Rápida/i })).not.toBeInTheDocument();
        expect(row).toHaveFocus();
      });
      await waitFor(() =>
        expect(
          vi.mocked(apiClient.get).mock.calls.filter(([url]) => String(url).includes('/api/telegram/settings/1')).length
        ).toBeGreaterThanOrEqual(3)
      );
    });
  });

  describe('(b) el visor de la Mente mueve el foco a su primer control al abrir', () => {
    test('al pulsar un chip de «Ver por qué», el foco entra al primer elemento enfocable del visor', async () => {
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
          return { data: [] };
        }
        if (url.includes('/decisions')) {
          return { data: RAPID_DECISIONS, meta: { total: RAPID_DECISIONS.length, limit: 20 } };
        }
        if (url.includes('/api/workshops/rules/')) {
          return { data: [], meta: { total: 0 } };
        }
        return {};
      });

      render(
        <MemoryRouter>
          <FactoryMind accountId={1} factory="rapid_reaction" />
        </MemoryRouter>
      );

      const cardText = await screen.findByText('Carrusel sobre automatizaciones con ejemplo real.');
      const card =
        cardText.closest('[data-testid="expediente-card"]') ?? cardText.closest('article');
      if (!(card instanceof HTMLElement)) {
        throw new Error('No se encontró la tarjeta de decisión');
      }

      const whyBtn = within(card).getByText(/Ver por qué/i).closest('button');
      if (!whyBtn) throw new Error('No se encontró el botón Ver por qué');
      if (whyBtn.getAttribute('aria-expanded') !== 'true') {
        fireEvent.click(whyBtn);
      }

      const chipBtn = within(card).getByRole('button', { name: /2 correcciones/i });
      chipBtn.focus();
      fireEvent.click(chipBtn);

      const visor = await screen.findByRole('dialog', { name: /Lo que recibió/i });
      const firstControl = getFocusableElements(visor)[0];
      expect(firstControl).toBeDefined();

      await waitFor(() => {
        expect(firstControl).toHaveFocus();
      });
    });
  });

  describe('(d) coherencia entre «Mantengo N correcciones» del «Ahora» y «Contexto» → Correcciones en Editorial', () => {
    test('el número del «Ahora» coincide con las correcciones listadas en la sección «Correcciones» de «Contexto»', async () => {
      vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
        if (url.includes('/api/workshops/rules/1')) {
          return { data: EDITORIAL_RULES, meta: { total: EDITORIAL_RULES.length } };
        }
        if (url.includes('/decisions')) {
          return {
            data: EDITORIAL_DECISIONS,
            meta: { total: EDITORIAL_DECISIONS.length, limit: 20 },
          };
        }
        if (url.includes('/context-stats')) {
          // Decisiones históricas de Editorial aún sin context_refs
          return { data: [] };
        }
        return {};
      });

      render(
        <MemoryRouter>
          <FactoryDrawer
            item={HUB_ITEMS[0]}
            station="mind"
            accountId={1}
            onClose={vi.fn()}
          />
        </MemoryRouter>
      );

      const ahora = screen.getByRole('region', { name: 'Ahora' });
      const ahoraRuleMsg = await within(ahora).findByText(
        /Mantengo \d+ correcci(?:ón|ones) que me has enseñado\./i
      );
      const countMatch = ahoraRuleMsg.textContent?.match(/Mantengo (\d+) correcci/);
      const ahoraCount = countMatch ? Number(countMatch[1]) : 0;
      expect(ahoraCount).toBeGreaterThan(0);

      fireEvent.click(screen.getByRole('button', { name: /^Contexto$/i }));

      const corrHeading = await screen.findByRole('heading', { name: /^Correcciones$/i });
      const corrSection = corrHeading.closest('section');
      if (!corrSection) {
        throw new Error('No se encontró la sección de Correcciones en Contexto');
      }

      expect(corrSection).not.toHaveTextContent(/Sin correcciones registradas/i);
      const corrItems = corrSection.querySelectorAll('.factory-mind__cat-item');
      expect(corrItems).toHaveLength(ahoraCount);
    });
  });

  describe('(e) aviso de fallo del «Ahora» (Stories), botón «Ver qué falló» y causa genérica en fallo histórico', () => {
    test('sin humor ni tamaño de título, botón con white-space: nowrap y mensaje histórico "Error..." sustituido por causa genérica AD-11', async () => {
      const legacyFailedSession: WorkshopSession = {
        id: 'sess-stories-fail-legacy',
        account_id: 1,
        workshop_type: 'daily_stories',
        stage: 'fabrication',
        status: 'failed',
        trigger: 'manual',
        input: { topic: 'Novedades de la semana' },
        substeps: [
          {
            id: 1,
            session_id: 'sess-stories-fail-legacy',
            step_key: 'context',
            position: 1,
            status: 'done',
            payload: {},
            decision_ids: [],
            created_at: '2026-10-30T10:00:00Z',
          },
          {
            id: 2,
            session_id: 'sess-stories-fail-legacy',
            step_key: 'story',
            position: 2,
            status: 'error',
            payload: { error: 'Error inesperado al fabricar este paso' },
            decision_ids: [],
            created_at: '2026-10-30T10:01:00Z',
          },
          {
            id: 3,
            session_id: 'sess-stories-fail-legacy',
            step_key: 'control',
            position: 3,
            status: 'pending',
            payload: {},
            decision_ids: [],
            created_at: '2026-10-30T10:02:00Z',
          },
        ],
        metadata: {
          failure: {
            step_key: 'story',
            position: 2,
            total: 3,
            message: 'Error inesperado al fabricar este paso',
          },
        },
        created_at: '2026-10-30T10:00:00Z',
        updated_at: '2026-10-30T10:01:00Z',
      };

      vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
        if (url === '/api/workshops/sess-stories-fail-legacy') {
          return legacyFailedSession;
        }
        if (url.includes('/decisions')) {
          return { data: [], meta: { total: 0, limit: 20 } };
        }
        if (url.includes('/api/workshops/rules/')) {
          return { data: [], meta: { total: 0 } };
        }
        if (url.includes('/context-stats')) {
          return { data: [] };
        }
        return {};
      });

      const failedStoriesItem: WorkshopHubItem = {
        workshop_type: 'daily_stories',
        state: 'failed',
        summary: 'Ha fallado algo que no esperaba.',
        failure_code: 'unexpected',
        step_key: 'story',
        session_id: 'sess-stories-fail-legacy',
        queue_count: 0,
        stored_count: 0,
        autorun: true,
      };

      render(
        <MemoryRouter>
          <FactoryDrawer
            item={failedStoriesItem}
            station="fabrication"
            accountId={1}
            onClose={vi.fn()}
          />
        </MemoryRouter>
      );

      await screen.findByText(/Paso 2:\s*Secuencia/i);

      const ahora = screen.getByRole('region', { name: 'Ahora' });
      const nowAlert = ahora.querySelector('.factory-drawer__now-alert');
      expect(nowAlert).not.toBeNull();
      // Sin humor de error («Ojo»)
      expect(nowAlert?.textContent ?? '').not.toMatch(/\bojo\b/i);

      // Escala de letra pequeña/base para el aviso, no tamaño de título
      const drawerCss = fs.readFileSync(
        path.resolve(__dirname, '../components/studio/FactoryDrawer.css'),
        'utf-8'
      );
      const nowAlertRule = drawerCss.match(/\.factory-drawer__now-alert\s*\{[^}]*\}/s);
      expect(nowAlertRule).not.toBeNull();
      expect(nowAlertRule?.[0]).toMatch(
        /font-size\s*:\s*(?:var\(--sl-fs-(?:xs|sm|md)\)|0\.(?:75|8|8125|875)rem)/
      );
      expect(nowAlertRule?.[0]).not.toMatch(
        /font-size\s*:\s*(?:var\(--sl-fs-(?:lg|xl|2xl)\)|(?:1|1\.25|1\.75)rem)/
      );

      // Botón «Ver qué falló» con clase de botón de la guía y white-space: nowrap
      const failBtn = within(ahora).getByRole('button', { name: /Ver qué falló/i });
      expect(failBtn.className).toMatch(/\bbtn\b/);
      const buttonsCss = fs.readFileSync(
        path.resolve(__dirname, '../components/studio/StudioButtons.css'),
        'utf-8'
      );
      expect(
        hasWhiteSpaceNowrapForButton(`${drawerCss}\n${buttonsCss}`, Array.from(failBtn.classList))
      ).toBe(true);

      // Fallo histórico que empieza por «Error» no se muestra; se muestra la causa genérica de AD-11
      expect(document.body.textContent).not.toContain('Error inesperado al fabricar este paso');
      expect(screen.getByText('Ha fallado algo que no esperaba.')).toBeInTheDocument();

      // Al pulsar «Ver qué falló», la Mente también muestra la causa genérica de AD-11
      fireEvent.click(failBtn);
      const mindAlert = await screen.findByRole('alert');
      expect(mindAlert).toHaveTextContent('Ha fallado algo que no esperaba.');
      expect(mindAlert.textContent ?? '').not.toContain('Error inesperado al fabricar este paso');
      expect(mindAlert.textContent ?? '').not.toMatch(/^Error\b/i);
    });
  });
});
