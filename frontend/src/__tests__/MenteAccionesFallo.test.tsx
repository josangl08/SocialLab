import { useState } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import { ApiError, apiClient } from '../api/client';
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
        leccion: [
          { id: 'blk-l1', title: 'Los reels de menos de 20 s retienen más' },
          { id: 'blk-l2', title: 'Las publicaciones del martes por la tarde rinden más' },
        ],
        correccion: [
          { id: 'blk-c1', title: 'Captions de dos frases como máximo' },
          { id: 'blk-c2', title: 'Cerrar siempre con una pregunta' },
          { id: 'blk-c3', title: 'Sin emojis en el gancho' },
        ],
      },
    },
  },
];

let rulesState: RuleState[] = [];

function resetFixtures() {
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
    },
  };
}

function getContextStatsPayload() {
  return [
    {
      block_id: 'blk-l1',
      group: 'leccion',
      source_kind: 'performance_insight',
      source_id: '30',
      title: 'Los reels de menos de 20 s retienen más',
      text: 'Texto exacto lección 1: los reels menores de 20 s retienen un 31 % más.',
      status: 'approved',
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

function installGetMocks() {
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

async function openViewerInGroup(groupChipPattern: RegExp): Promise<HTMLElement> {
  await screen.findByText('Mantengo 2 reglas que me habéis enseñado.');
  const cardText = screen.getByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
  const card = cardText.closest('[data-testid="expediente-card"]') ?? cardText.closest('article');
  if (!(card instanceof HTMLElement)) {
    throw new Error('No se encontró la tarjeta de decisión');
  }
  const whyBtn = within(card).getByText(/Ver por qué/i).closest('button') ?? within(card).getByText(/Ver por qué/i);
  if (whyBtn.getAttribute('aria-expanded') !== 'true') {
    fireEvent.click(whyBtn);
  }
  fireEvent.click(within(card).getByRole('button', { name: groupChipPattern }));
  return screen.findByRole('dialog');
}

function openDetails(dialog: HTMLElement, titleText: string): HTMLElement {
  const summary = within(dialog).getByText(titleText);
  const detailsEl = summary.closest('details');
  if (!detailsEl) {
    throw new Error(`No se encontró <details> para "${titleText}"`);
  }
  if (!detailsEl.hasAttribute('open')) {
    fireEvent.click(summary);
  }
  return detailsEl;
}

describe('Mente acciones sobre el contexto — manejo de fallos (spec decision-context / V1)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    resetFixtures();
    installGetMocks();
  });

  test('si deactivateRule rechaza, muestra el error, la regla sigue activa y el contador no cambia', async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(500, 'No se pudo desactivar la regla en el servidor.')
    );

    render(<MindWithCounter />);
    const dialog = await openViewerInGroup(/3 correcciones/i);
    const activeRuleBlock = openDetails(dialog, 'Captions de dos frases como máximo');

    const deactivateBtn = within(activeRuleBlock).getByRole('button', { name: /^Desactivar$/i });
    fireEvent.click(deactivateBtn);

    await waitFor(() => {
      expect(vi.mocked(apiClient.post)).toHaveBeenCalledWith(
        '/api/workshops/rules/10/deactivate',
        {},
        undefined
      );
    });

    const alert = await within(dialog).findByRole('alert');
    expect(alert).toHaveTextContent('No se pudo desactivar la regla en el servidor.');

    expect(within(activeRuleBlock).getByRole('button', { name: /^Desactivar$/i })).toBeInTheDocument();
    expect(within(activeRuleBlock).queryByRole('button', { name: /^Reactivar$/i })).not.toBeInTheDocument();
    expect(screen.getByTestId('billy-rules-counter')).toHaveTextContent(
      'Mantengo 2 reglas que me habéis enseñado.'
    );
  });

  test('si deactivateRule rechaza con error genérico sin detail, muestra aviso legible y conserva estado', async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(new Error('Network error'));

    render(<MindWithCounter />);
    const dialog = await openViewerInGroup(/3 correcciones/i);
    const activeRuleBlock = openDetails(dialog, 'Captions de dos frases como máximo');

    fireEvent.click(within(activeRuleBlock).getByRole('button', { name: /^Desactivar$/i }));

    const alert = await within(dialog).findByRole('alert');
    expect(alert.textContent?.trim().length).toBeGreaterThan(0);

    expect(within(activeRuleBlock).getByRole('button', { name: /^Desactivar$/i })).toBeInTheDocument();
    expect(screen.getByTestId('billy-rules-counter')).toHaveTextContent(
      'Mantengo 2 reglas que me habéis enseñado.'
    );
  });

  test('si activateRule rechaza, muestra el error, la regla sigue inactiva y el contador no cambia', async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(409, 'No se puede reactivar una versión anterior mientras su sucesora siga activa.')
    );

    render(<MindWithCounter />);
    const dialog = await openViewerInGroup(/3 correcciones/i);
    const inactiveRuleBlock = openDetails(dialog, 'Sin emojis en el gancho');

    const reactivateBtn = within(inactiveRuleBlock).getByRole('button', { name: /^Reactivar$/i });
    fireEvent.click(reactivateBtn);

    await waitFor(() => {
      expect(vi.mocked(apiClient.post)).toHaveBeenCalledWith(
        '/api/workshops/rules/12/activate',
        {},
        undefined
      );
    });

    const alert = await within(dialog).findByRole('alert');
    expect(alert).toHaveTextContent(
      'No se puede reactivar una versión anterior mientras su sucesora siga activa.'
    );

    expect(within(inactiveRuleBlock).getByRole('button', { name: /^Reactivar$/i })).toBeInTheDocument();
    expect(within(inactiveRuleBlock).queryByRole('button', { name: /^Desactivar$/i })).not.toBeInTheDocument();
    expect(screen.getByTestId('billy-rules-counter')).toHaveTextContent(
      'Mantengo 2 reglas que me habéis enseñado.'
    );
  });

  test('si dismissInsight rechaza, muestra el error, la lección no queda descartada y el contador no cambia', async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(500, 'No se ha podido descartar la lección ahora.')
    );

    render(<MindWithCounter />);
    const dialog = await openViewerInGroup(/2 lecciones/i);
    const lessonBlock = openDetails(dialog, 'Los reels de menos de 20 s retienen más');

    fireEvent.click(within(lessonBlock).getByRole('button', { name: /^Descartar$/i }));
    expect(
      await within(lessonBlock).findByText(/Si los datos cambian de tendencia, volverá a aparecer/i)
    ).toBeInTheDocument();

    fireEvent.click(within(lessonBlock).getByRole('button', { name: /Descartar lección|Confirmar/i }));

    await waitFor(() => {
      expect(vi.mocked(apiClient.post)).toHaveBeenCalledWith(
        '/api/agent/performance-insights/30/dismiss',
        {},
        undefined
      );
    });

    const alert = await within(dialog).findByRole('alert');
    expect(alert).toHaveTextContent('No se ha podido descartar la lección ahora.');

    expect(within(lessonBlock).queryByText(/Lección descartada/i)).not.toBeInTheDocument();
    expect(screen.getByTestId('billy-rules-counter')).toHaveTextContent(
      'Mantengo 2 reglas que me habéis enseñado.'
    );
  });

  test('si resolveRule rechaza desde el visor, muestra el error, el conflicto sigue pendiente y el contador no cambia', async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(500, 'No se ha podido resolver el conflicto ahora.')
    );

    render(<MindWithCounter />);
    const dialog = await openViewerInGroup(/3 correcciones/i);
    const conflictBlock = openDetails(dialog, 'Cerrar siempre con una pregunta');

    expect(
      within(conflictBlock).getByText(/Contradice a «Captions de dos frases como máximo»/i)
    ).toBeInTheDocument();

    fireEvent.click(within(conflictBlock).getByRole('button', { name: /^Resolver$/i }));
    fireEvent.click(within(conflictBlock).getByRole('button', { name: /^Sustituir$/i }));

    await waitFor(() => {
      expect(vi.mocked(apiClient.post)).toHaveBeenCalledWith(
        '/api/workshops/rules/11/resolve',
        { resolution: 'replaced' },
        undefined
      );
    });

    const alert = await within(dialog).findByRole('alert');
    expect(alert).toHaveTextContent('No se ha podido resolver el conflicto ahora.');

    expect(
      within(conflictBlock).getByText(/Contradice a «Captions de dos frases como máximo»/i)
    ).toBeInTheDocument();
    expect(within(conflictBlock).getByRole('button', { name: /^Desactivar$/i })).toBeInTheDocument();

    const oldRuleBlock = openDetails(dialog, 'Captions de dos frases como máximo');
    expect(within(oldRuleBlock).getByRole('button', { name: /^Desactivar$/i })).toBeInTheDocument();

    expect(screen.getByTestId('billy-rules-counter')).toHaveTextContent(
      'Mantengo 2 reglas que me habéis enseñado.'
    );
  });

  test('si resolveRule rechaza desde la vista Contexto, muestra el error, conserva el conflicto y no cambia el contador', async () => {
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new ApiError(500, 'Error al guardar la resolución en la vista Contexto.')
    );

    render(<MindWithCounter />);
    await screen.findByText('Mantengo 2 reglas que me habéis enseñado.');
    fireEvent.click(screen.getByRole('button', { name: /^Contexto$/i }));

    const conflictTitle = await screen.findByText('Cerrar siempre con una pregunta');
    const conflictRow = conflictTitle.closest('.factory-mind__cat-item, .item') as HTMLElement;
    expect(conflictRow).not.toBeNull();

    fireEvent.click(within(conflictRow).getByRole('button', { name: /^Resolver$/i }));
    fireEvent.click(within(conflictRow).getByRole('button', { name: /^Mantener las dos$/i }));

    await waitFor(() => {
      expect(vi.mocked(apiClient.post)).toHaveBeenCalledWith(
        '/api/workshops/rules/11/resolve',
        { resolution: 'kept_both' },
        undefined
      );
    });

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Error al guardar la resolución en la vista Contexto.');

    expect(
      within(conflictRow).getByText(/Contradice a «Captions de dos frases como máximo»/i)
    ).toBeInTheDocument();
    expect(screen.getByTestId('billy-rules-counter')).toHaveTextContent(
      'Mantengo 2 reglas que me habéis enseñado.'
    );
  });
});
