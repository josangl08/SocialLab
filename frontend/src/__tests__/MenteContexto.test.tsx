import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryMind } from '../components/studio/mind/FactoryMind';
import { apiClient } from '../api/client';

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

interface ContextRefItem {
  id: string;
  title: string;
}

interface DecisionFixture {
  id: number;
  decision_type: string;
  confidence: number | null;
  confidence_score: number | null;
  confidence_source: 'measured' | 'model' | 'none' | null;
  outcome: 'good' | 'bad' | 'pending';
  thumbnail_url: string | null;
  applied_rule_labels: string[];
  rationale: string;
  status: 'active' | 'overridden' | 'suggested' | 'accepted' | 'dismissed' | 'auto_applied';
  created_at: string;
  target_label?: string | null;
  related_post_id?: number | null;
  drive_file_id?: string | null;
  media_url?: string | null;
  tool_args?: Record<string, unknown> | null;
  context: {
    recorded: boolean;
    groups: Record<string, ContextRefItem[]>;
  };
}

interface ContextStatFixture {
  id: string;
  group: 'invest' | 'leccion' | 'correccion';
  source_id?: string | null;
  title: string;
  text?: string;
  uses: number;
  good: number;
  bad: number;
  decision_ids: number[];
}

const DECISIONS: DecisionFixture[] = [
  {
    id: 101,
    decision_type: 'rapid_piece',
    confidence: null,
    confidence_score: null,
    confidence_source: 'none',
    outcome: 'good',
    thumbnail_url: 'https://mock.storage.test/storage/v1/object/public/thumbnails/user-1/decisions/101_160.webp',
    applied_rule_labels: ['Formato'],
    rationale: 'Carrusel de 6 láminas sobre la comparativa con las puntocom.',
    status: 'active',
    created_at: '2026-11-18T19:02:00Z',
    target_label: 'Carrusel · 6 láminas',
    context: {
      recorded: true,
      groups: {
        perfil: [{ id: 'blk-p1', title: 'Perfil de la cuenta' }],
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
        material: [{ id: 'blk-m1', title: 'Material de entrada' }],
      },
    },
  },
  {
    id: 104,
    decision_type: 'rapid_angles',
    confidence: null,
    confidence_score: null,
    confidence_source: 'none',
    outcome: 'bad',
    thumbnail_url: null,
    applied_rule_labels: [],
    rationale: 'Propuesta de 6 ángulos sobre el anuncio de Nvidia.',
    status: 'active',
    created_at: '2026-11-18T18:30:00Z',
    context: {
      recorded: true,
      groups: {
        correccion: [{ id: 'blk-c2', title: 'Cerrar siempre con una pregunta' }],
        material: [{ id: 'blk-m4', title: 'Extracto de entrada' }],
      },
    },
  },
  {
    id: 103,
    decision_type: 'rapid_extract',
    confidence: null,
    confidence_score: null,
    confidence_source: 'none',
    outcome: 'good',
    thumbnail_url: null,
    applied_rule_labels: [],
    rationale: 'Extracto elegido como base de la reacción rápida.',
    status: 'active',
    created_at: '2026-11-18T18:00:00Z',
    context: {
      recorded: true,
      groups: {
        material: [{ id: 'blk-m2', title: 'Material de entrada' }],
      },
    },
  },
  {
    id: 102,
    decision_type: 'rapid_panel',
    confidence: 0.82,
    confidence_score: 0.82,
    confidence_source: 'measured',
    outcome: 'good',
    thumbnail_url: null,
    applied_rule_labels: [],
    rationale: 'Opinión del panel sobre los tres formatos candidatos.',
    status: 'active',
    created_at: '2026-11-17T10:00:00Z',
    context: {
      recorded: false,
      groups: {},
    },
  },
];

const CONTEXT_DETAILS: Record<number, { recorded: boolean; sent_at: string; groups: Record<string, Array<{ id: string; title: string; text: string; source_kind: string; source_id: string | null }>> }> = {
  101: {
    recorded: true,
    sent_at: '2026-11-18T19:02:00Z',
    groups: {
      perfil: [
        {
          id: 'blk-p1',
          title: 'Perfil de la cuenta',
          text: 'Voz profesional, tono cercano y directo. Sin tecnicismos.',
          source_kind: 'profile',
          source_id: null,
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
        },
        {
          id: 'blk-c2',
          title: 'Cerrar siempre con una pregunta',
          text: 'Texto exacto corrección 2: cierra el caption con una pregunta abierta.',
          source_kind: 'brand_rule',
          source_id: '11',
        },
        {
          id: 'blk-c3',
          title: 'Sin emojis en el gancho',
          text: 'Texto exacto corrección 3: no uses emojis en la primera línea.',
          source_kind: 'brand_rule',
          source_id: '12',
        },
      ],
      material: [
        {
          id: 'blk-m1',
          title: 'Material de entrada',
          text: 'Tema: El escándalo de Nvidia y la burbuja de IA.',
          source_kind: 'input',
          source_id: null,
        },
      ],
    },
  },
  102: {
    recorded: false,
    sent_at: '2026-11-17T10:00:00Z',
    groups: {},
  },
};

const CONTEXT_STATS: ContextStatFixture[] = [
  {
    id: 'blk-i1',
    group: 'invest',
    source_id: '40',
    title: 'Reestructuración de la mezcla de formatos',
    text: 'Los carruseles de 6 láminas duplican el guardado frente a posts sueltos.',
    uses: 6,
    good: 5,
    bad: 1,
    decision_ids: [101],
  },
  {
    id: 'blk-l1',
    group: 'leccion',
    source_id: '30',
    title: 'Los reels de menos de 20 s retienen más',
    text: 'Texto exacto lección 1: los reels menores de 20 s retienen un 31 % más.',
    uses: 4,
    good: 2,
    bad: 2, // exactamente 0.5: NO debe marcar ▲ Acaba mal (> 0.5)
    decision_ids: [101],
  },
  {
    id: 'blk-c1',
    group: 'correccion',
    source_id: '10',
    title: 'Captions de dos frases como máximo',
    text: 'Texto exacto corrección 1: los captions no pasan de dos frases.',
    uses: 14,
    good: 12,
    bad: 2,
    decision_ids: [101],
  },
  {
    id: 'blk-c2',
    group: 'correccion',
    source_id: '11',
    title: 'Cerrar siempre con una pregunta',
    text: 'Texto exacto corrección 2: cierra el caption con una pregunta abierta.',
    uses: 9,
    good: 4,
    bad: 5,
    decision_ids: [101, 104],
  },
];

let writeTextMock: ReturnType<typeof vi.fn>;

function installApiMocks() {
  vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
    const detailMatch = path.match(/\/api\/workshops\/mind\/\d+\/decisions\/(\d+)\/context/);
    if (detailMatch) {
      const decId = Number(detailMatch[1]);
      return CONTEXT_DETAILS[decId] ?? { recorded: false, sent_at: '', groups: {} };
    }
    if (path.includes('/context-stats')) {
      return { data: CONTEXT_STATS };
    }
    if (path.includes('/decisions')) {
      return { data: DECISIONS, meta: { total: DECISIONS.length, limit: 20 } };
    }
    if (path.match(/\/api\/workshops\/mind\/\d+$/)) {
      return {
        rapid_reaction: {
          latest: null,
          influences: { directives: [], lessons: [], rules: [] },
          influence_counts: {},
          rule_count: 2,
          edited_posts_of: [],
          edited_counts: {},
        },
      };
    }
    if (path.includes('/api/workshops/rules/')) {
      return { data: [], meta: { total: 0 } };
    }
    return {};
  });

  vi.mocked(apiClient.post).mockResolvedValue({ overridden: true, learned_rule: 'Evitar preguntas forzadas' });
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

describe('Mente como registro de auditoría (spec decision-context / K2)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: writeTextMock },
      configurable: true,
      writable: true,
    });
    installApiMocks();
  });

  test('(a) «Ver por qué» muestra solo los grupos recibidos con el número delante y la línea «No recibió: …»', async () => {
    render(<FactoryMind accountId={1} factory="rapid_reaction" />);

    await screen.findByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    const card = cardForText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    openWhy(card);

    expect(within(card).getByRole('button', { name: /Perfil/i })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: /Investigación/i })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: /2 lecciones/i })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: /3 correcciones/i })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: /Materia prima/i })).toBeInTheDocument();

    expect(within(card).queryByRole('button', { name: /Campaña/i })).not.toBeInTheDocument();
    expect(within(card).queryByRole('button', { name: /Límite/i })).not.toBeInTheDocument();

    expect(within(card).getByText(/No recibió:.*Campaña.*Límite/i)).toBeInTheDocument();
  });

  test('(b) pulsar un chip abre el visor con pestañas por grupo recibido, texto exacto (primero abierto), Escape/scrim lo cierran y «Copiar texto» copia', async () => {
    render(<FactoryMind accountId={1} factory="rapid_reaction" />);

    await screen.findByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    const card = cardForText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    openWhy(card);

    fireEvent.click(within(card).getByRole('button', { name: /2 lecciones/i }));

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/Lo que recibió/i)).toBeInTheDocument();

    const tabs = within(dialog).getAllByRole('tab');
    expect(tabs.map((t) => t.textContent?.trim())).toEqual([
      expect.stringMatching(/Perfil/i),
      expect.stringMatching(/Investigación/i),
      expect.stringMatching(/2 lecciones/i),
      expect.stringMatching(/3 correcciones/i),
      expect.stringMatching(/Materia prima/i),
    ]);
    expect(within(dialog).getByRole('tab', { name: /2 lecciones/i })).toHaveAttribute('aria-selected', 'true');

    // Primer desplegable abierto y segundo cerrado, con texto exacto
    const details = dialog.querySelectorAll('details');
    expect(details.length).toBe(2);
    expect(details[0]).toHaveAttribute('open');
    expect(details[1]).not.toHaveAttribute('open');
    expect(within(dialog).getByText(/Texto exacto lección 1: los reels menores de 20 s retienen un 31 % más\./)).toBeInTheDocument();
    expect(within(dialog).getByText(/Texto exacto lección 2: martes de 18:00 a 21:00 consigue \+24 % alcance\./)).toBeInTheDocument();

    // Cambiar a la pestaña 3 correcciones
    fireEvent.click(within(dialog).getByRole('tab', { name: /3 correcciones/i }));
    await waitFor(() => {
      expect(within(dialog).getByRole('tab', { name: /3 correcciones/i })).toHaveAttribute('aria-selected', 'true');
    });
    expect(within(dialog).getByText(/Texto exacto corrección 1: los captions no pasan de dos frases\./)).toBeInTheDocument();

    // Copiar texto
    fireEvent.click(within(dialog).getByRole('button', { name: /Copiar texto/i }));
    await waitFor(() => {
      expect(writeTextMock).toHaveBeenCalledWith(
        expect.stringContaining('Texto exacto corrección 1: los captions no pasan de dos frases.')
      );
    });

    // Cerrar con Escape
    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    // Volver a abrir y cerrar pulsando el scrim
    fireEvent.click(within(card).getByRole('button', { name: /Perfil/i }));
    await screen.findByRole('dialog');
    const scrim = document.querySelector('.scrim, .context-viewer-scrim, [data-testid="context-viewer-scrim"]');
    expect(scrim).not.toBeNull();
    if (scrim) {
      fireEvent.click(scrim);
    }
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  });

  test('(c) decisión con context.recorded=false muestra «Contexto no registrado…» y no lista reglas vigentes', async () => {
    render(<FactoryMind accountId={1} factory="rapid_reaction" />);

    await screen.findByText('Opinión del panel sobre los tres formatos candidatos.');
    const legacyCard = cardForText('Opinión del panel sobre los tres formatos candidatos.');
    openWhy(legacyCard);

    expect(
      within(legacyCard).getByText(/Contexto no registrado: esta decisión es anterior al registro de lo recibido y no se puede reconstruir\./i)
    ).toBeInTheDocument();
    expect(within(legacyCard).queryByRole('button', { name: /correcciones|lecciones|Investigación/i })).not.toBeInTheDocument();
  });

  test('(d) anillo de confianza solo se pinta cuando confidence != null; si es null, un punto', async () => {
    render(<FactoryMind accountId={1} factory="rapid_reaction" />);

    await screen.findByText('Opinión del panel sobre los tres formatos candidatos.');

    const measuredCard = cardForText('Opinión del panel sobre los tres formatos candidatos.');
    const measuredSlot = measuredCard.querySelector('.exp-ring');
    expect(measuredSlot).not.toBeNull();
    expect(measuredSlot?.querySelector('.hm-ring')).not.toBeNull();
    expect(measuredSlot).toHaveTextContent(/82/);

    const unmeasuredCard = cardForText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    const unmeasuredSlot = unmeasuredCard.querySelector('.exp-ring');
    expect(unmeasuredSlot).not.toBeNull();
    expect(unmeasuredSlot?.querySelector('.hm-ring')).toBeNull();
    expect(unmeasuredSlot?.textContent?.trim()).toBe('');
  });

  test('(e) ficha de miniatura solo con thumbnail_url', async () => {
    render(<FactoryMind accountId={1} factory="rapid_reaction" />);

    await screen.findByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');

    const withThumbCard = cardForText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    const img = withThumbCard.querySelector('.exp-thumb img');
    expect(img).not.toBeNull();
    expect(img).toHaveAttribute(
      'src',
      'https://mock.storage.test/storage/v1/object/public/thumbnails/user-1/decisions/101_160.webp'
    );

    const noThumbCard = cardForText('Extracto elegido como base de la reacción rápida.');
    expect(noThumbCard.querySelector('.exp-thumb')).toBeNull();
  });

  test('(f) selector «Decisiones | Contexto», estadísticas, aviso ▲ (> 0.5) y filtrado combinado con filtro por tipo', async () => {
    render(<FactoryMind accountId={1} factory="rapid_reaction" />);

    await screen.findByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');

    const decTabBtn = screen.getByRole('button', { name: /^Decisiones$/i });
    const ctxTabBtn = screen.getByRole('button', { name: /^Contexto$/i });
    expect(decTabBtn).toHaveAttribute('aria-pressed', 'true');
    expect(ctxTabBtn).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(ctxTabBtn);

    await screen.findByText('Cerrar siempre con una pregunta');
    expect(screen.getByRole('heading', { name: /^Investigaciones$/i })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /^Lecciones$/i })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /^Correcciones$/i })).toBeInTheDocument();

    expect(screen.getByText(/Entró en 6 decisiones · 5 bien · 1 mal/i)).toBeInTheDocument();
    expect(screen.getByText(/Entró en 4 decisiones · 2 bien · 2 mal/i)).toBeInTheDocument();
    expect(screen.getByText(/Entró en 14 decisiones · 12 bien · 2 mal/i)).toBeInTheDocument();
    expect(screen.getByText(/Entró en 9 decisiones · 4 bien · 5 mal/i)).toBeInTheDocument();

    // Solo bad / uses > 0.5 muestra el aviso ▲
    const warnings = screen.getAllByText(/▲\s*Acaba mal más de la mitad de las veces/i);
    expect(warnings).toHaveLength(1);
    const badCard = screen.getByText('Cerrar siempre con una pregunta').closest('.item, article, section, div');
    expect(badCard).not.toBeNull();
    if (badCard instanceof HTMLElement) {
      expect(within(badCard).getByText(/▲\s*Acaba mal más de la mitad de las veces/i)).toBeInTheDocument();
    }

    // Pulsar Filtrar en "Cerrar siempre con una pregunta"
    const filterButtons = screen.getAllByRole('button', { name: /^Filtrar$/i });
    // El 4º item en CONTEXT_STATS es "Cerrar siempre con una pregunta"
    fireEvent.click(filterButtons[3]);

    // Vuelve a Decisiones con el filtro aplicado y el aviso con ×
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /^Decisiones$/i })).toHaveAttribute('aria-pressed', 'true');
    });
    expect(screen.getByText(/Solo decisiones que recibieron:/i)).toBeInTheDocument();
    expect(screen.getByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.')).toBeInTheDocument();
    expect(screen.getByText('Propuesta de 6 ángulos sobre el anuncio de Nvidia.')).toBeInTheDocument();
    expect(screen.queryByText('Extracto elegido como base de la reacción rápida.')).not.toBeInTheDocument();
    expect(screen.queryByText('Opinión del panel sobre los tres formatos candidatos.')).not.toBeInTheDocument();

    // Convive con el filtro por tipo de decisión ("Creó" deja solo la 101)
    fireEvent.click(screen.getByRole('button', { name: /Creó/i }));
    expect(screen.getByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.')).toBeInTheDocument();
    expect(screen.queryByText('Propuesta de 6 ángulos sobre el anuncio de Nvidia.')).not.toBeInTheDocument();

    // Quitar filtro por contexto mantiene el filtro por tipo ("Creó")
    fireEvent.click(screen.getByRole('button', { name: /Quitar filtro/i }));
    expect(screen.queryByText(/Solo decisiones que recibieron:/i)).not.toBeInTheDocument();
    expect(screen.getByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.')).toBeInTheDocument();
    expect(screen.queryByText('Extracto elegido como base de la reacción rápida.')).not.toBeInTheDocument();

    // Quitar filtro por tipo ("Todas") restaura toda la lista
    fireEvent.click(screen.getByRole('button', { name: /Todas/i }));
    expect(screen.getByText('Extracto elegido como base de la reacción rápida.')).toBeInTheDocument();
    expect(screen.getByText('Opinión del panel sobre los tres formatos candidatos.')).toBeInTheDocument();
  });

  test('(g) usa los nombres del glosario y prohíbe términos antiguos en pantalla', async () => {
    render(<FactoryMind accountId={1} factory="rapid_reaction" />);

    await screen.findByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');

    expect(screen.queryByText(/Qué le influye/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Reglas aprendidas aquí/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/\bdirectivas?\b/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/reglas? de marca/i)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Contexto$/i }));
    await screen.findByRole('heading', { name: /^Investigaciones$/i });

    expect(screen.queryByText(/Qué le influye/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/\bdirectivas?\b/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/reglas? de marca/i)).not.toBeInTheDocument();
  });

  test('(h) botón «Corregir a Billy» permite corregir una decisión', async () => {
    render(<FactoryMind accountId={1} factory="rapid_reaction" />);

    await screen.findByText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    const card = cardForText('Carrusel de 6 láminas sobre la comparativa con las puntocom.');
    openWhy(card);

    const correctBtn = within(card).getByRole('button', { name: /Corregir a Billy/i });
    expect(correctBtn).toBeInTheDocument();

    fireEvent.click(correctBtn);

    const input = await screen.findByPlaceholderText(/escribe qué corregir/i);
    fireEvent.change(input, { target: { value: 'No terminar con preguntas forzadas' } });

    const submitButtons = screen.getAllByRole('button', { name: /Corregir a Billy/i });
    fireEvent.click(submitButtons[submitButtons.length - 1]);

    await waitFor(() => {
      expect(vi.mocked(apiClient.post).mock.calls).toContainEqual(
        expect.arrayContaining([
          '/api/agent/decisions/101/override',
          expect.objectContaining({
            user_message: 'No terminar con preguntas forzadas',
            workshop_type: 'rapid_reaction',
          }),
        ])
      );
    });
  });
});
