import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest';
import { ApiError, apiClient } from '../api/client';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { FactoryMindBubble } from '../components/studio/FactoryMindBubble';
import HermesStudioPage from '../components/studio/HermesStudioPage';
import { WorkshopsHub } from '../components/studio/WorkshopsHub';
import { FactoryMind } from '../components/studio/mind/FactoryMind';
import { stepLabel } from '../components/studio/studioLabels';
import { DestinationZone } from '../components/studio/zones/DestinationZone';
import { InputZone } from '../components/studio/zones/InputZone';
import type {
  FactoryMindSummary,
  PerformanceInsight,
  WorkshopHubItem,
  WorkshopSession,
} from '../types';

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

interface RuleState {
  id: number;
  rule_type: string;
  rule_text: string;
  workshop_type: string | null;
  is_active: boolean;
  conflicts_with_id?: number | null;
  conflicts_with?: { id: number; rule_text: string } | null;
  conflict_status?: 'pending' | 'kept_both' | 'replaced' | null;
}

const DECISIONS = [
  {
    id: 101,
    decision_type: 'rapid_piece',
    confidence: null,
    confidence_score: null,
    confidence_source: 'none' as const,
    outcome: 'good' as const,
    thumbnail_url: null,
    applied_rule_labels: ['Formato'],
    rationale: 'Carrusel de 6 láminas sobre la comparativa con las puntocom.',
    status: 'active' as const,
    created_at: '2026-11-18T19:02:00Z',
    target_label: 'Carrusel · 6 láminas',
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

let rulesState: RuleState[] = [];

function resetRulesFixture(customRules?: RuleState[]) {
  rulesState = customRules ?? [
    {
      id: 10,
      rule_type: 'format',
      rule_text: 'Captions de dos frases como máximo',
      workshop_type: 'rapid_reaction',
      is_active: true,
      conflicts_with_id: null,
      conflicts_with: null,
      conflict_status: null,
    },
    {
      id: 11,
      rule_type: 'format',
      rule_text: 'Cerrar siempre con una pregunta',
      workshop_type: 'rapid_reaction',
      is_active: false,
      conflicts_with_id: 10,
      conflicts_with: { id: 10, rule_text: 'Captions de dos frases como máximo' },
      conflict_status: 'pending',
    },
  ];
}

function ruleFieldsFor(ruleId: number) {
  const rule = rulesState.find((r) => r.id === ruleId);
  if (!rule) return {};
  return {
    is_active: rule.is_active,
    conflicts_with_id: rule.conflicts_with_id ?? null,
    conflicts_with: rule.conflicts_with ?? null,
    conflict_status: rule.conflict_status ?? null,
  };
}

// Simula el comportamiento real de backend (mind_service.py): tras borrar la regla 11,
// el bloque histórico blk-c2 sigue en decision_context_blocks hasta que la vista local lo retire.
function buildDecisionContextPayload(decisionId: number) {
  if (decisionId !== 101) {
    return { recorded: false, sent_at: '', groups: {} };
  }
  return {
    recorded: true,
    sent_at: '2026-11-18T19:02:00Z',
    groups: {
      correccion: [
        {
          id: 'blk-c1',
          title: 'Captions de dos frases como máximo',
          text: 'Texto exacto corrección 1: los captions no pasan de dos frases.',
          source_kind: 'brand_rule',
          source_id: '10',
          ...ruleFieldsFor(10),
        },
        {
          id: 'blk-c2',
          title: 'Cerrar siempre con una pregunta',
          text: 'Texto exacto corrección 2: cierra el caption con una pregunta abierta.',
          source_kind: 'brand_rule',
          source_id: '11',
          ...ruleFieldsFor(11),
        },
      ],
    },
  };
}

function buildContextStatsPayload() {
  return [
    {
      block_id: 'blk-c1',
      group: 'correccion',
      source_kind: 'brand_rule',
      source_id: '10',
      title: 'Captions de dos frases como máximo',
      text: 'Texto exacto corrección 1: los captions no pasan de dos frases.',
      uses: 4,
      good: 3,
      bad: 1,
      decision_ids: [101],
      ...ruleFieldsFor(10),
    },
    {
      block_id: 'blk-c2',
      group: 'correccion',
      source_kind: 'brand_rule',
      source_id: '11',
      title: 'Cerrar siempre con una pregunta',
      text: 'Texto exacto corrección 2: cierra el caption con una pregunta abierta.',
      uses: 2,
      good: 1,
      bad: 1,
      decision_ids: [101],
      ...ruleFieldsFor(11),
    },
  ];
}

function installMindApiMocks() {
  vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
    const detailMatch = url.match(/\/api\/workshops\/mind\/\d+\/decisions\/(\d+)\/context/);
    if (detailMatch) {
      return buildDecisionContextPayload(Number(detailMatch[1]));
    }
    if (url.includes('/context-stats')) {
      return { data: buildContextStatsPayload() };
    }
    if (url.includes('/decisions')) {
      return { data: DECISIONS, meta: { total: DECISIONS.length, limit: 20 } };
    }
    if (url.includes('/api/workshops/rules/')) {
      return { data: rulesState.map((r) => ({ ...r })), meta: { total: rulesState.length } };
    }
    if (url.match(/\/api\/workshops\/mind\/\d+$/)) {
      return {
        rapid_reaction: {
          latest: null,
          influences: { directives: [], lessons: [], rules: [] },
          influence_counts: {},
          rule_count: rulesState.filter((r) => r.is_active).length,
          edited_posts_of: [],
          edited_counts: {},
        },
      };
    }
    return {};
  });

  vi.mocked(apiClient.post).mockImplementation(async (url: string, body?: unknown) => {
    const resolveMatch = url.match(/\/api\/workshops\/rules\/(\d+)\/resolve/);
    if (resolveMatch) {
      const id = Number(resolveMatch[1]);
      const resolution = (body as { resolution?: string } | undefined)?.resolution;
      if (resolution === 'cancelled') {
        rulesState = rulesState.filter((r) => r.id !== id);
        return { id, deleted: true };
      }
      if (resolution === 'replaced') {
        const target = rulesState.find((r) => r.id === id);
        rulesState = rulesState.map((r) => {
          if (r.id === id) return { ...r, is_active: true, conflict_status: 'replaced' };
          if (target?.conflicts_with_id && r.id === target.conflicts_with_id) {
            return { ...r, is_active: false };
          }
          return r;
        });
        return { resolved: true, resolution };
      }
      if (resolution === 'kept_both') {
        rulesState = rulesState.map((r) =>
          r.id === id ? { ...r, is_active: true, conflict_status: 'kept_both' } : r
        );
        return { resolved: true, resolution };
      }
    }
    return {};
  });
}

async function openCorrectionConflictInVisor(): Promise<{
  visor: HTMLElement;
  conflictBlock: HTMLElement;
}> {
  render(
    <MemoryRouter>
      <FactoryMind accountId={1} factory="rapid_reaction" />
    </MemoryRouter>
  );

  const cardText = await screen.findByText(
    'Carrusel de 6 láminas sobre la comparativa con las puntocom.'
  );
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

  fireEvent.click(within(card).getByRole('button', { name: /2 correcciones/i }));
  const visor = await screen.findByRole('dialog', { name: /Lo que recibió/i });

  const summary = await within(visor).findByText('Cerrar siempre con una pregunta');
  const conflictBlock = summary.closest('details');
  if (!conflictBlock) {
    throw new Error('No se encontró el bloque desplegable de la corrección en conflicto');
  }
  if (!conflictBlock.hasAttribute('open')) {
    fireEvent.click(summary);
  }

  return { visor, conflictBlock };
}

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
    state: 'needs_review',
    summary: 'Elige ángulo para continuar.',
    session_id: null,
    queue_count: 0,
    stored_count: 1,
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

describe('V6Arreglos — especificación de conflictos, glosario, chip y burbuja de la Mente (W2)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    resetRulesFixture();
    installMindApiMocks();
  });

  afterEach(() => {
    cleanup();
  });

  describe('(a) conflicto: confirmación al pulsar «Cancelar» y limpieza de estado', () => {
    test('«Cancelar» no va en rojo relleno, abre «¿Descartar esta corrección?» con «Conservar» a la izquierda y con foco; «Conservar» y Escape cancelan sin llamar al servidor', async () => {
      const { visor, conflictBlock } = await openCorrectionConflictInVisor();

      fireEvent.click(within(conflictBlock).getByRole('button', { name: /^Resolver$/i }));

      const cancelBtn = within(conflictBlock).getByRole('button', { name: /^Cancelar$/i });
      expect(cancelBtn).not.toHaveClass('factory-mind__cat-btn--danger');
      expect(cancelBtn).not.toHaveClass('btn-danger');

      fireEvent.click(cancelBtn);

      // No llama al servidor antes de confirmar
      expect(
        vi.mocked(apiClient.post).mock.calls.some(([url]) => String(url).includes('/resolve'))
      ).toBe(false);

      expect(await screen.findByText(/¿Descartar esta corrección\?/i)).toBeInTheDocument();

      const conservarBtn = screen.getByRole('button', { name: /^Conservar$/i });
      const descartarBtn = screen.getByRole('button', { name: /^Descartar corrección$/i });

      // «Conservar» a la izquierda (antes en el DOM) y con foco inicial
      expect(
        Boolean(
          conservarBtn.compareDocumentPosition(descartarBtn) & Node.DOCUMENT_POSITION_FOLLOWING
        )
      ).toBe(true);
      expect(conservarBtn).toHaveFocus();

      // «Conservar» cierra la confirmación sin llamar al servidor y deja el conflicto pendiente
      fireEvent.click(conservarBtn);
      expect(screen.queryByText(/¿Descartar esta corrección\?/i)).not.toBeInTheDocument();
      expect(
        vi.mocked(apiClient.post).mock.calls.some(([url]) => String(url).includes('/resolve'))
      ).toBe(false);
      expect(within(conflictBlock).getByRole('button', { name: /^Resolver$/i })).toBeInTheDocument();

      // Reabrir y probar Escape: cierra solo la confirmación, mantiene el visor abierto y no llama al servidor
      fireEvent.click(within(conflictBlock).getByRole('button', { name: /^Resolver$/i }));
      fireEvent.click(within(conflictBlock).getByRole('button', { name: /^Cancelar$/i }));
      expect(await screen.findByText(/¿Descartar esta corrección\?/i)).toBeInTheDocument();

      const focused = document.activeElement ?? document;
      fireEvent.keyDown(focused, { key: 'Escape', bubbles: true });

      expect(screen.queryByText(/¿Descartar esta corrección\?/i)).not.toBeInTheDocument();
      expect(visor).toBeInTheDocument();
      expect(
        vi.mocked(apiClient.post).mock.calls.some(([url]) => String(url).includes('/resolve'))
      ).toBe(false);
      expect(within(conflictBlock).getByRole('button', { name: /^Resolver$/i })).toBeInTheDocument();
    });

    test('«Descartar corrección» llama a resolveRule(id, "cancelled") y elimina la corrección del visor y de «Contexto» sin recargar', async () => {
      const { visor, conflictBlock } = await openCorrectionConflictInVisor();

      fireEvent.click(within(conflictBlock).getByRole('button', { name: /^Resolver$/i }));
      fireEvent.click(within(conflictBlock).getByRole('button', { name: /^Cancelar$/i }));

      const descartarBtn = await screen.findByRole('button', { name: /^Descartar corrección$/i });
      fireEvent.click(descartarBtn);

      await waitFor(() => {
        const resolveCall = vi.mocked(apiClient.post).mock.calls.find(
          ([url]) => url === '/api/workshops/rules/11/resolve'
        );
        expect(resolveCall).toBeDefined();
        expect(resolveCall?.[1]).toEqual({ resolution: 'cancelled' });
      });

      // Desaparece del visor sin recargar (ni rastro de botón Reactivar)
      await waitFor(() => {
        expect(within(visor).queryByText('Cerrar siempre con una pregunta')).not.toBeInTheDocument();
      });
      expect(within(visor).queryByRole('button', { name: /^Reactivar$/i })).not.toBeInTheDocument();
      expect(within(visor).getByText('Captions de dos frases como máximo')).toBeInTheDocument();

      // Cerrar visor y pasar a vista «Contexto»: tampoco aparece allí
      fireEvent.click(within(visor).getByRole('button', { name: /Cerrar/i }));
      fireEvent.click(screen.getByRole('button', { name: /^Contexto$/i }));

      await screen.findByText('Captions de dos frases como máximo');
      expect(screen.queryByText('Cerrar siempre con una pregunta')).not.toBeInTheDocument();
    });

    test('si resolveRule rechaza al confirmar «Descartar corrección», muestra el error y la corrección sigue pendiente', async () => {
      const { visor, conflictBlock } = await openCorrectionConflictInVisor();

      vi.mocked(apiClient.post).mockRejectedValueOnce(
        new ApiError(500, 'No se ha podido descartar la corrección. Vuelve a intentarlo.')
      );

      fireEvent.click(within(conflictBlock).getByRole('button', { name: /^Resolver$/i }));
      fireEvent.click(within(conflictBlock).getByRole('button', { name: /^Cancelar$/i }));

      const descartarBtn = await screen.findByRole('button', { name: /^Descartar corrección$/i });
      fireEvent.click(descartarBtn);

      await waitFor(() => {
        expect(vi.mocked(apiClient.post)).toHaveBeenCalledWith(
          '/api/workshops/rules/11/resolve',
          { resolution: 'cancelled' },
          undefined
        );
      });

      const alert = await screen.findByRole('alert');
      expect(alert).toHaveTextContent(
        'No se ha podido descartar la corrección. Vuelve a intentarlo.'
      );

      // La corrección y su conflicto siguen visibles y pendientes
      expect(within(visor).getByText('Cerrar siempre con una pregunta')).toBeInTheDocument();
      expect(
        within(conflictBlock).getByText(/Contradice a «Captions de dos frases como máximo»/i)
      ).toBeInTheDocument();
    });
  });

  describe('(b) glosario (§4): «investigación(es)» en lugar de «directiva(s)» y «correcciones» con tuteo en «Ahora» de la Mente', () => {
    test('WorkshopsHub y fila de Radar usan «investigación(es)» y no «directiva(s)»', () => {
      const insights: PerformanceInsight[] = [
        {
          id: 10,
          account_id: 1,
          insight_type: 'algorithm_directive',
          insight_key: 'dir-1',
          title: 'Priorizar carruseles cortos',
          summary: 'Aumentan el guardado frente a piezas sueltas.',
          metrics_payload: {},
          confidence_score: 0.9,
          generated_at: '2026-11-18T00:00:00Z',
          expires_at: '2026-11-25T00:00:00Z',
        },
      ];

      const mindData: Record<string, FactoryMindSummary> = {
        radar_intelligence: {
          latest: {
            decision_id: 201,
            verb: 'radar_synthesis',
            confidence: 0.88,
            created_at: '2026-11-18T10:00:00Z',
          },
          influences: { directives: [], lessons: [], rules: [] },
          influence_counts: {},
          rule_count: 0,
          edited_posts_of: [],
        },
      };

      const { container: hubContainer } = render(
        <WorkshopsHub
          items={HUB_ITEMS}
          mindData={mindData}
          insights={insights}
          activeAccountId={1}
          onDismissInsight={vi.fn()}
        />
      );

      const radarRow = screen.getByRole('button', { name: 'Fábrica Radar' });
      expect(radarRow).toHaveTextContent(/investiga el algoritmo y el nicho/i);
      expect(radarRow).toHaveTextContent(/investigaciones/i);
      expect(radarRow).toHaveTextContent(/investigaciones para las fábricas/i);
      expect(radarRow.textContent).not.toMatch(/directiva/i);

      expect(screen.getByLabelText('Investigaciones vigentes')).toBeInTheDocument();
      expect(screen.getByText('Investigaciones vigentes')).toBeInTheDocument();
      expect(hubContainer.textContent).not.toMatch(/directiva/i);
    });

    test('stepper de Radar, InputZone y DestinationZone usan «Investigaciones» / «Investigación»', () => {
      expect(stepLabel('directives')).toBe('Investigaciones');

      const editorialSession: WorkshopSession = {
        id: 'sess-ed-1',
        workshop_type: 'editorial_planner',
        status: 'paused',
        stage: 'input',
        trigger: 'manual',
        account_id: 1,
        input: {},
        metadata: {},
        substeps: [
          {
            id: 1,
            session_id: 'sess-ed-1',
            step_key: 'context',
            position: 1,
            status: 'done',
            payload: { directives: [{ id: 10, title: 'Priorizar carruseles cortos' }] },
            decision_ids: [],
            created_at: '2026-11-18T09:00:00Z',
          },
        ],
        created_at: '2026-11-18T09:00:00Z',
        updated_at: '2026-11-18T09:00:00Z',
      };
      const { container: inputContainer } = render(
        <InputZone workshopType="editorial_planner" session={editorialSession} />
      );
      expect(within(inputContainer).getByText('Investigaciones:')).toBeInTheDocument();
      expect(inputContainer.textContent).not.toMatch(/directiva/i);
      cleanup();

      const radarSession: WorkshopSession = {
        id: 'sess-radar-1',
        workshop_type: 'radar_intelligence',
        status: 'ready',
        stage: 'destination',
        trigger: 'manual',
        account_id: 1,
        input: {},
        metadata: {},
        substeps: [
          {
            id: 2,
            session_id: 'sess-radar-1',
            step_key: 'synthesis',
            position: 2,
            status: 'done',
            payload: { directives: [{ title: 'Gancho en 3 segundos' }, {}] },
            decision_ids: [],
            created_at: '2026-11-18T09:00:00Z',
          },
        ],
        created_at: '2026-11-18T09:00:00Z',
        updated_at: '2026-11-18T09:00:00Z',
      };
      const { container: destContainer } = render(
        <DestinationZone session={radarSession} onChain={vi.fn()} />
      );
      const select = within(destContainer).getByLabelText(/Investigación elegida/i);
      expect(select).toHaveTextContent('Gancho en 3 segundos');
      expect(select).toHaveTextContent('Investigación 2');
      expect(destContainer.textContent).not.toMatch(/directiva/i);
    });

    test('HermesStudioPage muestra «No se ha podido retirar la investigación» al fallar la retirada', async () => {
      const insights: PerformanceInsight[] = [
        {
          id: 10,
          account_id: 1,
          insight_type: 'algorithm_directive',
          insight_key: 'dir-1',
          title: 'Priorizar carruseles cortos',
          summary: 'Aumentan el guardado frente a piezas sueltas.',
          metrics_payload: {},
          confidence_score: 0.9,
          generated_at: '2026-11-18T00:00:00Z',
          expires_at: '2026-11-25T00:00:00Z',
        },
      ];

      vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
        if (url === '/instagram/accounts') {
          return [{ id: 1, account_name: 'Cuenta Demo', username: 'demo' }];
        }
        if (url.startsWith('/api/workshops?account_id=')) {
          return HUB_ITEMS;
        }
        if (url.startsWith('/api/agent/performance-insights')) {
          return insights;
        }
        if (url.match(/\/api\/workshops\/mind\/\d+$/)) {
          return {};
        }
        if (url.includes('/api/workshops/radar/recommendations')) {
          return [];
        }
        return {};
      });
      vi.mocked(apiClient.post).mockRejectedValueOnce(new ApiError(500, 'Fallo de prueba'));

      render(
        <MemoryRouter>
          <HermesStudioPage accountId={1} />
        </MemoryRouter>
      );

      const dismissChipBtn = await screen.findByRole('button', {
        name: 'Descartar Priorizar carruseles cortos',
      });
      fireEvent.click(dismissChipBtn);

      await waitFor(() => {
        expect(
          screen.getByText('No se ha podido retirar la investigación. Vuelve a intentarlo.')
        ).toBeInTheDocument();
      });
    });

    test('el «Ahora» de la Mente usa «correcciones» y tuteo en 0, 1 y N correcciones activas', async () => {
      const counts: Array<{ activeCount: number; expected: string }> = [
        { activeCount: 0, expected: 'Todavía no me has enseñado correcciones.' },
        { activeCount: 1, expected: 'Mantengo 1 corrección que me has enseñado.' },
        { activeCount: 3, expected: 'Mantengo 3 correcciones que me has enseñado.' },
      ];

      for (const { activeCount, expected } of counts) {
        cleanup();
        vi.clearAllMocks();
        resetRulesFixture(
          Array.from({ length: activeCount }, (_, idx) => ({
            id: idx + 1,
            rule_type: 'format',
            rule_text: `Corrección ${idx + 1}`,
            workshop_type: 'rapid_reaction',
            is_active: true,
          }))
        );
        installMindApiMocks();

        render(
          <MemoryRouter>
            <FactoryDrawer
              item={{ ...HUB_ITEMS[1], session_id: null }}
              station="mind"
              accountId={1}
              onClose={vi.fn()}
            />
          </MemoryRouter>
        );

        const ahora = screen.getByRole('region', { name: 'Ahora' });
        await within(ahora).findByText(expected);
        expect(ahora.textContent).not.toMatch(/regla|habéis/i);
      }
    });
  });

  describe('(c) chip de la Mente de una fábrica', () => {
    test('traduce decision_type crudo al verbo legible y sustituye el emoji 🧠 por un icono Bootstrap', () => {
      const rawTypes: Array<{ raw: string; expected: string }> = [
        { raw: 'rapid_piece', expected: 'Creó la pieza' },
        { raw: 'rapid_angles', expected: 'Propuso ángulos' },
        { raw: 'editorial_plan_slot', expected: 'Planificó una pieza' },
        { raw: 'repurposing_thesis', expected: 'Extrajo la tesis' },
        { raw: 'radar_synthesis', expected: 'Sintetizó hallazgos' },
      ];

      for (const { raw, expected } of rawTypes) {
        cleanup();
        render(
          <FactoryMindBubble
            workshopType="rapid_reaction"
            factoryTitle="Reacción Rápida"
            verb={raw}
            confidence={0.9}
            influenceCount={2}
            decisionId={101}
          />
        );

        const bubble = screen.getByRole('button', { name: 'Mente de Reacción Rápida' });
        expect(bubble).toHaveTextContent(expected);
        expect(bubble.textContent).not.toContain(raw);
        expect(bubble.textContent).not.toContain('_');
        expect(bubble.getAttribute('title') ?? '').not.toContain(raw);
        expect(bubble.textContent).not.toContain('🧠');
        expect(/\p{Extended_Pictographic}/u.test(bubble.textContent ?? '')).toBe(false);
        expect(bubble.querySelector('i.bi')).not.toBeNull();
      }

      // También integrado dentro de WorkshopsHub
      cleanup();
      render(
        <WorkshopsHub
          items={HUB_ITEMS}
          mindData={{
            rapid_reaction: {
              latest: {
                decision_id: 55,
                verb: 'rapid_piece',
                confidence: 0.92,
                created_at: '2026-11-18T12:00:00Z',
              },
              influences: { directives: [], lessons: [], rules: [] },
              influence_counts: {},
              rule_count: 1,
              edited_posts_of: [],
            },
          }}
        />
      );
      const hubChip = screen.getByTestId('mind-bubble-rapid_reaction');
      expect(hubChip).toHaveTextContent('Creó la pieza');
      expect(hubChip.textContent).not.toContain('rapid_piece');
      expect(hubChip.textContent).not.toContain('🧠');
      expect(hubChip.querySelector('i.bi')).not.toBeNull();
    });
  });

  describe('(d) burbuja «Ahora» de la Mente neutral cuando solo informa', () => {
    test('no lleva la clase de «te toca a ti» en la pestaña Mente aunque la fábrica espere revisión', async () => {
      const pendingFactory: WorkshopHubItem = {
        ...HUB_ITEMS[1],
        state: 'needs_review',
        session_id: null,
      };

      const { rerender } = render(
        <MemoryRouter>
          <FactoryDrawer
            item={pendingFactory}
            station="input"
            accountId={1}
            onClose={vi.fn()}
          />
        </MemoryRouter>
      );

      expect(screen.getByRole('region', { name: 'Ahora' })).toHaveClass('factory-drawer__now--amber');

      rerender(
        <MemoryRouter>
          <FactoryDrawer
            item={pendingFactory}
            station="mind"
            accountId={1}
            onClose={vi.fn()}
          />
        </MemoryRouter>
      );

      const ahoraMind = screen.getByRole('region', { name: 'Ahora' });
      await within(ahoraMind).findByText(/He tomado|Aún no he tomado/i);
      expect(ahoraMind).not.toHaveClass('factory-drawer__now--amber');
      expect(ahoraMind).not.toHaveClass('factory-drawer__now--red');
      const bubble = ahoraMind.querySelector('.factory-drawer__bubble');
      expect(bubble).not.toBeNull();
      expect(bubble?.className ?? '').not.toMatch(/--amber|--attn/);
    });
  });
});
