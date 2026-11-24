import fs from 'node:fs';
import path from 'node:path';
import { useState } from 'react';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { apiClient } from '../api/client';
import { FactoryMind } from '../components/studio/mind/FactoryMind';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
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
(globalThis as unknown as { ResizeObserver: typeof ResizeObserverMock }).ResizeObserver = ResizeObserverMock;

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
        perfil: [{ id: 'blk-p1', title: 'Perfil de la cuenta' }],
        campana: [{ id: 'blk-ca1', title: 'Campaña de noviembre · semana 3' }],
        invest: [{ id: 'blk-i1', title: 'Reestructuración de la mezcla de formatos' }],
        leccion: [
          { id: 'blk-l1', title: 'Los reels de menos de 20 s retienen más' },
          { id: 'blk-l2', title: 'Las publicaciones del martes por la tarde rinden más' },
        ],
        correccion: [
          { id: 'blk-c1', title: 'Captions de dos frases como máximo' },
          { id: 'blk-c2', title: 'Cerrar siempre con una pregunta' },
          { id: 'blk-c3', title: 'Sin emojis en el gancho' },
        ],
        limite: [{ id: 'blk-lim1', title: 'Límites' }],
        material: [{ id: 'blk-m1', title: 'Material de entrada' }],
      },
    },
  },
];

let rulesState: RuleState[] = [];
let dismissedInsights = new Set<number>();

function resetMutableFixtures() {
  rulesState = [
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
      is_active: true,
      conflicts_with_id: 10,
      conflicts_with: { id: 10, rule_text: 'Captions de dos frases como máximo' },
      conflict_status: null,
    },
    {
      id: 12,
      rule_type: 'format',
      rule_text: 'Sin emojis en el gancho',
      workshop_type: 'rapid_reaction',
      is_active: false,
      conflicts_with_id: null,
      conflicts_with: null,
      conflict_status: null,
    },
  ];
  dismissedInsights = new Set<number>();
}

function buildRuleBlockFields(ruleId: number) {
  const rule = rulesState.find((r) => r.id === ruleId);
  if (!rule) return {};
  return {
    is_active: rule.is_active,
    conflicts_with_id: rule.conflicts_with_id ?? null,
    conflicts_with: rule.conflicts_with ?? null,
    conflict_status: rule.conflict_status ?? null,
  };
}

function getDecisionContextPayload(decisionId: number) {
  if (decisionId !== 101) {
    return { recorded: false, sent_at: '', groups: {} };
  }
  return {
    recorded: true,
    sent_at: '2026-11-18T19:02:00Z',
    groups: {
      perfil: [
        {
          id: 'blk-p1',
          title: 'Perfil de la cuenta',
          text: 'Voz profesional, tono cercano y directo.',
          source_kind: 'profile',
          source_id: null,
        },
      ],
      campana: [
        {
          id: 'blk-ca1',
          title: 'Campaña de noviembre · semana 3',
          text: 'Foco semanal: casos reales.',
          source_kind: 'campaign',
          source_id: 'camp-1',
        },
      ],
      invest: [
        {
          id: 'blk-i1',
          title: 'Reestructuración de la mezcla de formatos',
          text: 'Los carruseles de 6 láminas duplican el guardado frente a posts sueltos.',
          source_kind: 'algorithm_directive',
          source_id: '40',
        },
      ],
      leccion: [
        {
          id: 'blk-l1',
          title: 'Los reels de menos de 20 s retienen más',
          text: 'Texto exacto lección 1: los reels menores de 20 s retienen un 31 % más.',
          source_kind: 'performance_insight',
          source_id: '30',
        },
        {
          id: 'blk-l2',
          title: 'Las publicaciones del martes por la tarde rinden más',
          text: 'Texto exacto lección 2: martes de 18:00 a 21:00 consigue +24 % alcance.',
          source_kind: 'performance_insight',
          source_id: '31',
        },
      ],
      correccion: [
        {
          id: 'blk-c1',
          title: 'Captions de dos frases como máximo',
          text: 'Texto exacto corrección 1: los captions no pasan de dos frases.',
          source_kind: 'brand_rule',
          source_id: '10',
          ...buildRuleBlockFields(10),
        },
        {
          id: 'blk-c2',
          title: 'Cerrar siempre con una pregunta',
          text: 'Texto exacto corrección 2: cierra el caption con una pregunta abierta.',
          source_kind: 'brand_rule',
          source_id: '11',
          ...buildRuleBlockFields(11),
        },
        {
          id: 'blk-c3',
          title: 'Sin emojis en el gancho',
          text: 'Texto exacto corrección 3: no uses emojis en la primera línea.',
          source_kind: 'brand_rule',
          source_id: '12',
          ...buildRuleBlockFields(12),
        },
      ],
      limite: [
        {
          id: 'blk-lim1',
          title: 'Límites',
          text: 'Términos vetados: «game changer». Máximo 5 hashtags.',
          source_kind: 'guardrail',
          source_id: null,
        },
      ],
      material: [
        {
          id: 'blk-m1',
          title: 'Material de entrada',
          text: 'Tema: El escándalo de Nvidia.',
          source_kind: 'input',
          source_id: null,
        },
      ],
    },
  };
}

function getContextStatsPayload() {
  return [
    {
      block_id: 'blk-p1',
      group: 'perfil',
      source_kind: 'profile',
      source_id: null,
      title: 'Perfil de la cuenta',
      text: 'Voz profesional, tono cercano y directo.',
      uses: 1,
      good: 1,
      bad: 0,
      decision_ids: [101],
    },
    {
      block_id: 'blk-ca1',
      group: 'campana',
      source_kind: 'campaign',
      source_id: 'camp-1',
      title: 'Campaña de noviembre · semana 3',
      text: 'Foco semanal: casos reales.',
      uses: 1,
      good: 1,
      bad: 0,
      decision_ids: [101],
    },
    {
      block_id: 'blk-lim1',
      group: 'limite',
      source_kind: 'guardrail',
      source_id: null,
      title: 'Límites',
      text: 'Términos vetados: «game changer». Máximo 5 hashtags.',
      uses: 1,
      good: 1,
      bad: 0,
      decision_ids: [101],
    },
    {
      block_id: 'blk-i1',
      group: 'invest',
      source_kind: 'algorithm_directive',
      source_id: '40',
      title: 'Reestructuración de la mezcla de formatos',
      text: 'Los carruseles de 6 láminas duplican el guardado frente a posts sueltos.',
      uses: 6,
      good: 5,
      bad: 1,
      decision_ids: [101],
    },
    {
      block_id: 'blk-l1',
      group: 'leccion',
      source_kind: 'performance_insight',
      source_id: '30',
      title: 'Los reels de menos de 20 s retienen más',
      text: 'Texto exacto lección 1: los reels menores de 20 s retienen un 31 % más.',
      status: dismissedInsights.has(30) ? 'discarded' : 'approved',
      uses: 4,
      good: 3,
      bad: 1,
      decision_ids: [101],
    },
    {
      block_id: 'blk-c1',
      group: 'correccion',
      source_kind: 'brand_rule',
      source_id: '10',
      title: 'Captions de dos frases como máximo',
      text: 'Texto exacto corrección 1: los captions no pasan de dos frases.',
      uses: 14,
      good: 12,
      bad: 2,
      decision_ids: [101],
      ...buildRuleBlockFields(10),
    },
    {
      block_id: 'blk-c2',
      group: 'correccion',
      source_kind: 'brand_rule',
      source_id: '11',
      title: 'Cerrar siempre con una pregunta',
      text: 'Texto exacto corrección 2: cierra el caption con una pregunta abierta.',
      uses: 9,
      good: 4,
      bad: 5,
      decision_ids: [101],
      ...buildRuleBlockFields(11),
    },
    {
      block_id: 'blk-c3',
      group: 'correccion',
      source_kind: 'brand_rule',
      source_id: '12',
      title: 'Sin emojis en el gancho',
      text: 'Texto exacto corrección 3: no uses emojis en la primera línea.',
      uses: 2,
      good: 2,
      bad: 0,
      decision_ids: [101],
      ...buildRuleBlockFields(12),
    },
  ];
}

function installApiMocks(options?: { conflictOnOverride?: boolean }) {
  vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
    const detailMatch = url.match(/\/api\/workshops\/mind\/\d+\/decisions\/(\d+)\/context/);
    if (detailMatch) {
      return getDecisionContextPayload(Number(detailMatch[1]));
    }
    if (url.includes('/context-stats')) {
      return { data: getContextStatsPayload() };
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
    const deactivateMatch = url.match(/\/api\/workshops\/rules\/(\d+)\/deactivate/);
    if (deactivateMatch) {
      const id = Number(deactivateMatch[1]);
      rulesState = rulesState.map((r) => (r.id === id ? { ...r, is_active: false } : r));
      return { id, is_active: false };
    }
    const activateMatch = url.match(/\/api\/workshops\/rules\/(\d+)\/activate/);
    if (activateMatch) {
      const id = Number(activateMatch[1]);
      rulesState = rulesState.map((r) => (r.id === id ? { ...r, is_active: true } : r));
      return { id, is_active: true };
    }
    const resolveMatch = url.match(/\/api\/workshops\/rules\/(\d+)\/resolve/);
    if (resolveMatch) {
      const id = Number(resolveMatch[1]);
      const resolution = (body as { resolution?: string } | undefined)?.resolution;
      if (resolution === 'cancelled') {
        rulesState = rulesState.filter((r) => r.id !== id);
      } else if (resolution === 'replaced') {
        const target = rulesState.find((r) => r.id === id);
        rulesState = rulesState.map((r) => {
          if (r.id === id) return { ...r, is_active: true, conflict_status: 'replaced' };
          if (target?.conflicts_with_id && r.id === target.conflicts_with_id) {
            return { ...r, is_active: false };
          }
          return r;
        });
      } else if (resolution === 'kept_both') {
        rulesState = rulesState.map((r) =>
          r.id === id ? { ...r, is_active: true, conflict_status: 'kept_both' } : r
        );
      }
      return { resolved: true, resolution };
    }
    const dismissMatch = url.match(/\/api\/agent\/performance-insights\/(\d+)\/dismiss/);
    if (dismissMatch) {
      dismissedInsights.add(Number(dismissMatch[1]));
      return { dismissed: true };
    }
    if (url.includes('/override')) {
      if (options?.conflictOnOverride) {
        return {
          overridden: true,
          correction_id: 77,
          conflict: {
            id: 15,
            rule_id: 15,
            rule_type: 'format',
            rule_text: 'Usa 3 emojis en el gancho',
            conflict_status: 'pending',
            conflicts_with_id: 10,
            conflicts_with: {
              id: 10,
              rule_text: 'Captions de dos frases como máximo',
            },
          },
        };
      }
      return { overridden: true, correction_id: 76, learned_rule: 'Evitar preguntas forzadas' };
    }
    return {};
  });
}

function cardForText(text: string): HTMLElement {
  const node = screen.getByText(text);
  const card = node.closest('[data-testid="expediente-card"]') ?? node.closest('article');
  if (!(card instanceof HTMLElement)) {
    throw new Error(`No se encontró tarjeta para "${text}"`);
  }
  return card;
}

function openWhy(card: HTMLElement) {
  const trigger = within(card).getByText(/Ver por qué/i);
  const button = trigger.closest('button') ?? trigger;
  if (button.getAttribute('aria-expanded') !== 'true' && !within(card).queryByText(/No recibió:|Contexto no registrado/i)) {
    fireEvent.click(button);
  }
}

function getActionControl(container: HTMLElement, name: RegExp): HTMLElement {
  const button = within(container).queryByRole('button', { name });
  if (button) return button;
  const link = within(container).queryByRole('link', { name });
  if (link) return link;
  throw new Error(`No se encontró botón ni enlace con texto ${name}`);
}

function openDetailsContaining(dialog: HTMLElement, titleText: string): HTMLElement {
  const summary = within(dialog).getByText(titleText);
  const detailsEl = summary.closest('details');
  if (detailsEl && !detailsEl.hasAttribute('open')) {
    fireEvent.click(summary);
  }
  return detailsEl ?? dialog;
}

function findTextAcrossElements(container: HTMLElement, pattern: RegExp): Promise<HTMLElement> {
  return within(container).findByText((_, node) => {
    if (!node || !pattern.test(node.textContent ?? '')) return false;
    return Array.from(node.children).every((child) => !pattern.test(child.textContent ?? ''));
  });
}

function queryTextAcrossElements(container: HTMLElement, pattern: RegExp): HTMLElement | null {
  return within(container).queryByText((_, node) => {
    if (!node || !pattern.test(node.textContent ?? '')) return false;
    return Array.from(node.children).every((child) => !pattern.test(child.textContent ?? ''));
  });
}

function MindWithCounter() {
  const [stats, setStats] = useState<{ decisions: number; rules: number } | null>(null);
  return (
    <MemoryRouter>
      <div>
        {stats && (
          <p data-testid="billy-rules-counter">
            {stats.rules === 0
              ? 'Todavía no me habéis enseñado reglas.'
              : `Mantengo ${stats.rules} ${stats.rules === 1 ? 'regla' : 'reglas'} que me habéis enseñado.`}
          </p>
        )}
        <FactoryMind accountId={1} factory="rapid_reaction" onStats={setStats} />
      </div>
    </MemoryRouter>
  );
}

describe('Mente acciones sobre el contexto y conflictos (spec decision-context / K12)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    resetMutableFixtures();
    installApiMocks();
  });

  test('(a) el visor muestra acciones según el grupo: Corrección → Desactivar/Reactivar; Lección → Descartar con confirmación y aviso; Investigación → Abrir en el Radar; Perfil, Campaña y Límite → Editar en Estrategia', async () => {
    render(
      <MemoryRouter>
        <FactoryMind accountId={1} factory="rapid_reaction" />
      </MemoryRouter>
    );

    await screen.findByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    const card = cardForText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    openWhy(card);

    // Abrir visor en Correcciones
    fireEvent.click(within(card).getByRole('button', { name: /3 correcciones/i }));
    const dialog = await screen.findByRole('dialog');

    // Corrección activa (regla 10) -> Desactivar
    const firstCorr = openDetailsContaining(dialog, 'Captions de dos frases como máximo');
    const deactivateButtons =
      within(firstCorr).queryAllByRole('button', { name: /Desactivar/i }).length > 0
        ? within(firstCorr).getAllByRole('button', { name: /Desactivar/i })
        : within(dialog).getAllByRole('button', { name: /Desactivar/i });
    expect(deactivateButtons.length).toBeGreaterThanOrEqual(1);

    // Corrección inactiva (regla 12) -> Reactivar y llamada a activate
    const inactiveCorr = openDetailsContaining(dialog, 'Sin emojis en el gancho');
    const reactivateBtn =
      within(inactiveCorr).queryByRole('button', { name: /Reactivar/i }) ??
      within(dialog).getByRole('button', { name: /Reactivar/i });
    fireEvent.click(reactivateBtn);
    await waitFor(() => {
      expect(vi.mocked(apiClient.post).mock.calls).toContainEqual(
        expect.arrayContaining(['/api/workshops/rules/12/activate'])
      );
    });

    // Cambiar a Lecciones -> Descartar pide confirmación con el aviso antes de llamar al endpoint
    fireEvent.click(within(dialog).getByRole('tab', { name: /2 lecciones/i }));
    const firstLesson = openDetailsContaining(dialog, 'Los reels de menos de 20 s retienen más');
    const firstDismissBtn =
      within(firstLesson).queryByRole('button', { name: /Descartar/i }) ??
      within(dialog).getAllByRole('button', { name: /Descartar/i })[0];
    fireEvent.click(firstDismissBtn);

    expect(
      vi.mocked(apiClient.post).mock.calls.some(([url]) => String(url).includes('/dismiss'))
    ).toBe(false);
    expect(
      await within(dialog).findByText(/Si los datos cambian de tendencia, volverá a aparecer/i)
    ).toBeInTheDocument();

    const confirmBtn = within(dialog).getByRole('button', { name: /Descartar lección|Confirmar/i });
    fireEvent.click(confirmBtn);
    await waitFor(() => {
      expect(vi.mocked(apiClient.post).mock.calls).toContainEqual(
        expect.arrayContaining(['/api/agent/performance-insights/30/dismiss'])
      );
    });

    // Cambiar a Investigación -> Abrir en el Radar
    fireEvent.click(within(dialog).getByRole('tab', { name: /^Investigación$/i }));
    expect(getActionControl(dialog, /Abrir en el Radar/i)).toBeInTheDocument();

    // Cambiar a Perfil, Campaña y Límite -> Editar en Estrategia
    for (const tabRegex of [/^Perfil$/i, /^Campaña$/i, /^Límite$/i]) {
      fireEvent.click(within(dialog).getByRole('tab', { name: tabRegex }));
      expect(getActionControl(dialog, /Editar en Estrategia/i)).toBeInTheDocument();
    }
  });

  test('(b) tras desactivar o descartar se refresca la Mente y el contador «Mantengo N reglas»; la decisión antigua sigue mostrando el texto que recibió', async () => {
    render(<MindWithCounter />);

    await screen.findByText('Mantengo 2 reglas que me habéis enseñado.');
    const card = cardForText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    openWhy(card);
    fireEvent.click(within(card).getByRole('button', { name: /3 correcciones/i }));

    let dialog = await screen.findByRole('dialog');
    const firstCorr = openDetailsContaining(dialog, 'Captions de dos frases como máximo');
    expect(
      within(firstCorr).getByText(/Texto exacto corrección 1: los captions no pasan de dos frases\./)
    ).toBeInTheDocument();

    const deactivateBtn =
      within(firstCorr).queryByRole('button', { name: /Desactivar/i }) ??
      within(dialog).getAllByRole('button', { name: /Desactivar/i })[0];
    fireEvent.click(deactivateBtn);

    await waitFor(() => {
      expect(vi.mocked(apiClient.post).mock.calls).toContainEqual(
        expect.arrayContaining(['/api/workshops/rules/10/deactivate'])
      );
    });
    await screen.findByText('Mantengo 1 regla que me habéis enseñado.');

    // La decisión antigua sigue conservando el texto exacto que recibió
    if (!screen.queryByRole('dialog')) {
      fireEvent.click(within(cardForText('Carrusel de 6 láminas sobre la comparativa con las puntocom.')).getByRole('button', { name: /3 correcciones/i }));
      dialog = await screen.findByRole('dialog');
    }
    const corrAfterDeactivate = openDetailsContaining(dialog, 'Captions de dos frases como máximo');
    expect(
      within(corrAfterDeactivate).getByText(/Texto exacto corrección 1: los captions no pasan de dos frases\./)
    ).toBeInTheDocument();

    // Descartar lección refresca la Mente y conserva el texto recibido en la decisión antigua
    const statsCallsBeforeDismiss = vi
      .mocked(apiClient.get)
      .mock.calls.filter(([url]) => String(url).includes('/context-stats')).length;

    fireEvent.click(within(dialog).getByRole('tab', { name: /2 lecciones/i }));
    const lessonBlock = openDetailsContaining(dialog, 'Los reels de menos de 20 s retienen más');
    const dismissBtn =
      within(lessonBlock).queryByRole('button', { name: /Descartar/i }) ??
      within(dialog).getAllByRole('button', { name: /Descartar/i })[0];
    fireEvent.click(dismissBtn);
    fireEvent.click(within(dialog).getByRole('button', { name: /Descartar lección|Confirmar/i }));

    await waitFor(() => {
      expect(vi.mocked(apiClient.post).mock.calls).toContainEqual(
        expect.arrayContaining(['/api/agent/performance-insights/30/dismiss'])
      );
      const statsCallsAfterDismiss = vi
        .mocked(apiClient.get)
        .mock.calls.filter(([url]) => String(url).includes('/context-stats')).length;
      expect(statsCallsAfterDismiss).toBeGreaterThan(statsCallsBeforeDismiss);
    });

    if (!screen.queryByRole('dialog')) {
      fireEvent.click(within(cardForText('Carrusel de 6 láminas sobre la comparativa con las puntocom.')).getByRole('button', { name: /2 lecciones/i }));
      dialog = await screen.findByRole('dialog');
    }
    const lessonAfterDismiss = openDetailsContaining(dialog, 'Los reels de menos de 20 s retienen más');
    expect(
      within(lessonAfterDismiss).getByText(/Texto exacto lección 1: los reels menores de 20 s retienen un 31 % más\./)
    ).toBeInTheDocument();
  });

  test('(c) «Corregir a Billy» con respuesta conflict muestra «Esta corrección contradice: …» con «Sustituir», «Mantener las dos» y «Cancelar», y cada botón llama a resolve con su valor', async () => {
    installApiMocks({ conflictOnOverride: true });

    const cases: Array<{ label: RegExp; expectedResolution: 'replaced' | 'kept_both' | 'cancelled' }> = [
      { label: /^Sustituir$/i, expectedResolution: 'replaced' },
      { label: /^Mantener las dos$/i, expectedResolution: 'kept_both' },
      { label: /^Cancelar$/i, expectedResolution: 'cancelled' },
    ];

    for (const { label, expectedResolution } of cases) {
      cleanup();
      vi.clearAllMocks();
      resetMutableFixtures();
      installApiMocks({ conflictOnOverride: true });

      render(
        <MemoryRouter>
          <FactoryMind accountId={1} factory="rapid_reaction" />
        </MemoryRouter>
      );

      await screen.findByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
      const card = cardForText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
      openWhy(card);
      fireEvent.click(within(card).getByRole('button', { name: /Corregir a Billy/i }));

      const input = await screen.findByPlaceholderText(/escribe qué corregir/i);
      fireEvent.change(input, { target: { value: 'Usa 3 emojis en el gancho' } });
      const submitButtons = screen.getAllByRole('button', { name: /Corregir a Billy/i });
      fireEvent.click(submitButtons[submitButtons.length - 1]);

      expect(
        await findTextAcrossElements(
          document.body,
          /Esta corrección contradice:.*Captions de dos frases como máximo/i
        )
      ).toBeInTheDocument();

      const replaceBtn = screen.getByRole('button', { name: /^Sustituir$/i });
      const keepBtn = screen.getByRole('button', { name: /^Mantener las dos$/i });
      const cancelBtn = screen.getByRole('button', { name: /^Cancelar$/i });
      expect(replaceBtn).toBeInTheDocument();
      expect(keepBtn).toBeInTheDocument();
      expect(cancelBtn).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: label }));
      if (expectedResolution === 'cancelled') {
        // «Cancelar» borra la corrección nueva: primero pide confirmación y no llama al servidor.
        const confirmBtn = await screen.findByRole('button', { name: /^Descartar corrección$/i });
        expect(screen.getByRole('button', { name: /^Conservar$/i })).toBeInTheDocument();
        expect(
          vi.mocked(apiClient.post).mock.calls.find(([url]) => url === '/api/workshops/rules/15/resolve')
        ).toBeUndefined();
        fireEvent.click(confirmBtn);
      }
      await waitFor(() => {
        const resolveCall = vi.mocked(apiClient.post).mock.calls.find(
          ([url]) => url === '/api/workshops/rules/15/resolve'
        );
        expect(resolveCall).toBeDefined();
        expect(resolveCall?.[1]).toEqual(expect.objectContaining({ resolution: expectedResolution }));
      });
    }
  });

  test('(d) una corrección con conflicts_with_id sin resolver muestra «Contradice a …» y «Resolver» en el visor y en la vista «Contexto»', async () => {
    render(
      <MemoryRouter>
        <FactoryMind accountId={1} factory="rapid_reaction" />
      </MemoryRouter>
    );

    await screen.findByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    const card = cardForText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    openWhy(card);
    fireEvent.click(within(card).getByRole('button', { name: /3 correcciones/i }));

    const dialog = await screen.findByRole('dialog');
    const conflictBlock = openDetailsContaining(dialog, 'Cerrar siempre con una pregunta');
    const conflictBadge =
      queryTextAcrossElements(conflictBlock, /Contradice a.*Captions de dos frases como máximo/i) ??
      queryTextAcrossElements(dialog, /Contradice a.*Captions de dos frases como máximo/i);
    expect(conflictBadge).not.toBeNull();
    const viewerResolveBtn =
      within(conflictBlock).queryByRole('button', { name: /^Resolver$/i }) ??
      within(dialog).getByRole('button', { name: /^Resolver$/i });
    expect(viewerResolveBtn).toBeInTheDocument();

    // Cerrar visor y verificar en vista Contexto
    fireEvent.click(within(dialog).getByRole('button', { name: /Cerrar/i }));
    fireEvent.click(screen.getByRole('button', { name: /^Contexto$/i }));

    const conflictTitle = await screen.findByText('Cerrar siempre con una pregunta');
    const conflictRow = conflictTitle.closest('.factory-mind__cat-item, .item');
    expect(conflictRow).not.toBeNull();
    if (conflictRow instanceof HTMLElement) {
      expect(
        queryTextAcrossElements(conflictRow, /Contradice a.*Captions de dos frases como máximo/i)
      ).not.toBeNull();
      const resolveBtn = within(conflictRow).getByRole('button', { name: /^Resolver$/i });
      expect(resolveBtn).toBeInTheDocument();

      fireEvent.click(resolveBtn);
      const replaceOption = await screen.findByRole('button', { name: /^Sustituir$/i });
      fireEvent.click(replaceOption);

      await waitFor(() => {
        const resolveCall = vi.mocked(apiClient.post).mock.calls.find(
          ([url]) => url === '/api/workshops/rules/11/resolve'
        );
        expect(resolveCall).toBeDefined();
        expect(resolveCall?.[1]).toEqual(expect.objectContaining({ resolution: 'replaced' }));
      });
    }
  });

  test('(e) las filas del catálogo «Contexto» llevan las mismas acciones', async () => {
    render(
      <MemoryRouter>
        <FactoryMind accountId={1} factory="rapid_reaction" />
      </MemoryRouter>
    );

    await screen.findByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    fireEvent.click(screen.getByRole('button', { name: /^Contexto$/i }));

    // Investigación -> Abrir en el Radar
    const investTitle = await screen.findByText('Reestructuración de la mezcla de formatos');
    const investRow = investTitle.closest('.factory-mind__cat-item, .item') as HTMLElement;
    expect(investRow).not.toBeNull();
    expect(getActionControl(investRow, /Abrir en el Radar/i)).toBeInTheDocument();

    // Lección -> Descartar con confirmación y aviso
    const lessonRow = screen
      .getByText('Los reels de menos de 20 s retienen más')
      .closest('.factory-mind__cat-item, .item') as HTMLElement;
    expect(lessonRow).not.toBeNull();
    fireEvent.click(within(lessonRow).getByRole('button', { name: /Descartar/i }));
    expect(
      await screen.findByText(/Si los datos cambian de tendencia, volverá a aparecer/i)
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Descartar lección|Confirmar/i }));
    await waitFor(() => {
      expect(vi.mocked(apiClient.post).mock.calls).toContainEqual(
        expect.arrayContaining(['/api/agent/performance-insights/30/dismiss'])
      );
    });

    // Corrección activa -> Desactivar
    const corrActiveRow = screen
      .getByText('Captions de dos frases como máximo')
      .closest('.factory-mind__cat-item, .item') as HTMLElement;
    expect(corrActiveRow).not.toBeNull();
    fireEvent.click(within(corrActiveRow).getByRole('button', { name: /Desactivar/i }));
    await waitFor(() => {
      expect(vi.mocked(apiClient.post).mock.calls).toContainEqual(
        expect.arrayContaining(['/api/workshops/rules/10/deactivate'])
      );
    });

    // Siempre presentes (Perfil / Campaña / Límite) -> Editar en Estrategia (directo o al abrir su visor)
    const alwaysHeading = screen.getByRole('heading', { name: /Siempre presentes/i });
    const alwaysSection = alwaysHeading.closest('section') as HTMLElement;
    expect(alwaysSection).not.toBeNull();
    const directStrategyAction =
      within(alwaysSection).queryByRole('button', { name: /Editar en Estrategia/i }) ??
      within(alwaysSection).queryByRole('link', { name: /Editar en Estrategia/i });
    if (!directStrategyAction) {
      fireEvent.click(within(alwaysSection).getByRole('button', { name: /Perfil/i }));
      const dialog = await screen.findByRole('dialog');
      expect(getActionControl(dialog, /Editar en Estrategia/i)).toBeInTheDocument();
    } else {
      expect(directStrategyAction).toBeInTheDocument();
    }
  });

  test('(f) en móvil las acciones caben sin desbordar', async () => {
    Object.defineProperty(window, 'innerWidth', { value: 390, writable: true, configurable: true });
    window.dispatchEvent(new Event('resize'));

    render(
      <MemoryRouter>
        <FactoryMind accountId={1} factory="rapid_reaction" />
      </MemoryRouter>
    );

    await screen.findByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    const card = cardForText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    openWhy(card);
    fireEvent.click(within(card).getByRole('button', { name: /3 correcciones/i }));

    const dialog = await screen.findByRole('dialog');
    const inlineWidth = dialog.style.width ? Number.parseFloat(dialog.style.width) : 0;
    expect(inlineWidth).toBeLessThanOrEqual(390);
    expect(within(dialog).getByRole('button', { name: /Desactivar/i })).toBeInTheDocument();

    const cssPath = path.resolve(__dirname, '../components/studio/mind/FactoryMind.css');
    const cssText = fs.readFileSync(cssPath, 'utf8');

    const viewerActsMatch = cssText.match(/\.factory-mind__viewer-acts\s*\{[^}]*\}/s);
    expect(viewerActsMatch).not.toBeNull();
    expect(viewerActsMatch?.[0]).toMatch(/flex-wrap\s*:\s*wrap\b/);
    expect(viewerActsMatch?.[0]).not.toMatch(/flex-wrap\s*:\s*nowrap\b/);

    const catActsMatch = cssText.match(/\.factory-mind__cat-acts\s*\{[^}]*\}/s);
    expect(catActsMatch).not.toBeNull();
    expect(catActsMatch?.[0]).toMatch(/flex-wrap\s*:\s*wrap\b/);
    expect(catActsMatch?.[0]).not.toMatch(/flex-wrap\s*:\s*nowrap\b/);
  });
});
