/**
 * Tests desde spec ("Taller de Radar", AD-18) para la bandeja de recomendaciones del Radar:
 * - Revisión: lista recomendaciones pendientes con categoría, encaje ("encaja", "neutral", "choca"),
 *   razón del encaje, acción prevista, fuentes y relaciones ("Sustituye a …", "Se suma a …").
 *   Permite Aprobar y Descartar.
 * - Destino: lista recomendaciones aprobadas con Retirar, Revertir en las de estrategia
 *   y "Fabricar" en las de tipo idea.
 * - Estrategia -> Referentes enlaza a la Revisión del Radar (sin PendingSuggestionsList fromReferences).
 */
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { RadarTray } from '../components/studio/RadarTray';
import { StrategyReferencesTab } from '../components/strategy/StrategyReferencesTab';
import { DEFAULT_CONFIG } from '../components/strategy/strategyOptions';
import { mockFetch, type RecordedCall } from './helpers/mockFetch';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

const PENDING_RECOMMENDATIONS = [
  {
    id: 101,
    account_id: 7,
    insight_type: 'algorithm_directive',
    insight_key: 'priorizar-carruseles-educativos',
    title: 'Priorizar carruseles educativos los martes',
    summary: 'El formato rinde un 40% más en retención en cuentas de tu nicho.',
    status: 'pending',
    category: 'formatos',
    fit: 'encaja',
    fit_reason: 'Alineado con tu público profesional y formato estrella.',
    action: {
      type: 'context',
      workshops: ['editorial_planner', 'rapid_reaction'],
    },
    relation: 'sustituye',
    related_insight_id: 99,
    related_title: 'Publicar imágenes simples',
    sources: [
      {
        title: 'Instagram Creators Blog',
        domain: 'creators.instagram.com',
        url: 'https://creators.instagram.com/carousel-study',
      },
    ],
  },
  {
    id: 102,
    account_id: 7,
    insight_type: 'algorithm_directive',
    insight_key: 'adelantar-publicacion-18-00',
    title: 'Adelantar publicación a las 18:00',
    summary: 'Pico de audiencia detectado en competidores a esa franja.',
    status: 'pending',
    category: 'horarios',
    fit: 'neutral',
    fit_reason: 'No hay métricas suficientes en esa hora exacta en tu cuenta.',
    action: {
      type: 'strategy',
      patch: { best_times: ['18:00'] },
    },
    relation: 'suma',
    related_insight_id: 88,
    related_title: 'Mantener franja de las 20:00',
    sources: [
      {
        title: 'Later Audience Study',
        domain: 'later.com',
        url: 'https://later.com/timing',
      },
    ],
  },
  {
    id: 103,
    account_id: 7,
    insight_type: 'algorithm_directive',
    insight_key: 'nueva-ia-en-reels',
    title: 'Tendencia: Nueva IA en Reels virales',
    summary: 'Uso de transiciones generadas por IA en Reels cortos.',
    status: 'pending',
    category: 'temas',
    fit: 'choca',
    fit_reason: 'Choca con tu estilo sobrio y artesanal según las reglas de marca.',
    action: {
      type: 'idea',
    },
    relation: null,
    related_insight_id: null,
    sources: [
      {
        title: 'TechCrunch Trends',
        domain: 'techcrunch.com',
        url: 'https://techcrunch.com/article',
      },
    ],
  },
];

const APPROVED_RECOMMENDATIONS = [
  {
    id: 201,
    account_id: 7,
    insight_type: 'algorithm_directive',
    insight_key: 'estilo-directo-en-ganchos',
    title: 'Ganchos con primera línea directa sin rodeos',
    summary: 'Aumenta un 25% la tasa de lectura completa.',
    status: 'approved',
    category: 'estilo',
    fit: 'encaja',
    fit_reason: 'Coincide con tus mejores publicaciones de los últimos 90 días.',
    action: {
      type: 'context',
    },
    sources: [],
  },
  {
    id: 202,
    account_id: 7,
    insight_type: 'algorithm_directive',
    insight_key: 'ajuste-mix-formato-reels',
    title: 'Subir mix de reels al 60%',
    summary: 'Ajuste empírico de la mezcla de formatos según referentes.',
    status: 'approved',
    category: 'formatos',
    action: {
      type: 'strategy',
      patch: { content_type_mix: { reels: 60, carousels: 25, static: 15 } },
    },
    decision_id: 45,
    sources: [],
  },
  {
    id: 203,
    account_id: 7,
    insight_type: 'algorithm_directive',
    insight_key: 'idea-guia-rapida-prompting',
    title: 'Idea: Guía rápida de 3 pasos para prompt engineering',
    summary: 'Tema con alto guardado en el sector educativo.',
    status: 'approved',
    category: 'temas',
    action: {
      type: 'idea',
    },
    sources: [],
  },
];

describe('RadarTray Component (AD-18)', () => {
  let calls: RecordedCall[];

  beforeEach(() => {
    calls = mockFetch([
      {
        url: '/api/workshops/radar/recommendations/7?status=pending',
        response: { data: PENDING_RECOMMENDATIONS },
      },
      {
        url: '/api/workshops/radar/recommendations/7?status=approved',
        response: { data: APPROVED_RECOMMENDATIONS },
      },
      {
        method: 'POST',
        url: '/api/workshops/radar/recommendations/101/approve',
        response: { ...PENDING_RECOMMENDATIONS[0], status: 'approved' },
      },
      {
        method: 'POST',
        url: '/api/workshops/radar/recommendations/103/discard',
        response: { ...PENDING_RECOMMENDATIONS[2], status: 'discarded' },
      },
      {
        method: 'POST',
        url: '/api/workshops/radar/recommendations/201/withdraw',
        response: { ...APPROVED_RECOMMENDATIONS[0], status: 'discarded' },
      },
      {
        method: 'POST',
        url: '/api/agent/decisions/45/revert-auto-tuning',
        response: { reverted: true, restored_value: { content_type_mix: { reels: 40, carousels: 40, static: 20 } } },
      },
      {
        url: '/api/agent/reference-accounts/7',
        response: {
          refreshed: false,
          summary: '',
          references: [{ username: 'ref_pro', status: 'ok', followers: 10000, posts_per_week: 3 }],
        },
      },
    ]);
  });

  test('station=review lista recomendaciones pendientes con encaje, razón, acción, relaciones y botones Aprobar/Descartar', async () => {
    render(<RadarTray accountId={7} station="review" />);

    // Títulos de las recomendaciones pendientes
    expect(await screen.findByText('Priorizar carruseles educativos los martes')).toBeInTheDocument();
    expect(screen.getByText('Adelantar publicación a las 18:00')).toBeInTheDocument();
    expect(screen.getByText('Tendencia: Nueva IA en Reels virales')).toBeInTheDocument();

    // Encaje y razón de encaje
    expect(screen.getByText(/encaja/i)).toBeInTheDocument();
    expect(screen.getByText('Alineado con tu público profesional y formato estrella.')).toBeInTheDocument();
    expect(screen.getByText(/neutral/i)).toBeInTheDocument();
    expect(screen.getByText('No hay métricas suficientes en esa hora exacta en tu cuenta.')).toBeInTheDocument();
    expect(screen.getByText(/choca/i)).toBeInTheDocument();
    expect(screen.getByText('Choca con tu estilo sobrio y artesanal según las reglas de marca.')).toBeInTheDocument();

    // Relaciones
    expect(screen.getByText(/Sustituye a/i)).toBeInTheDocument();
    expect(screen.getByText(/Publicar imágenes simples/i)).toBeInTheDocument();
    expect(screen.getByText(/Se suma a/i)).toBeInTheDocument();
    expect(screen.getByText(/Mantener franja de las 20:00/i)).toBeInTheDocument();

    // Fuentes
    expect(screen.getByText(/creators\.instagram\.com/i)).toBeInTheDocument();

    // Acción: Aprobar
    const approveButtons = screen.getAllByRole('button', { name: /Aprobar/i });
    expect(approveButtons.length).toBeGreaterThanOrEqual(1);
    fireEvent.click(approveButtons[0]);

    await waitFor(() => {
      const approveCall = calls.find(c => c.url.includes('/api/workshops/radar/recommendations/101/approve'));
      expect(approveCall).toBeDefined();
    });

    // Acción: Descartar
    const discardButtons = screen.getAllByRole('button', { name: /Descartar/i });
    expect(discardButtons.length).toBeGreaterThanOrEqual(1);
    fireEvent.click(discardButtons[discardButtons.length - 1]);

    await waitFor(() => {
      const discardCall = calls.find(c => c.url.includes('/api/workshops/radar/recommendations/103/discard'));
      expect(discardCall).toBeDefined();
    });
  });

  test('station=destination lista aprobadas con Retirar, Revertir en estrategia y Fabricar en ideas', async () => {
    const onChainMock = vi.fn();
    render(<RadarTray accountId={7} station="destination" onChain={onChainMock} />);

    // Títulos de las aprobadas
    expect(await screen.findByText('Ganchos con primera línea directa sin rodeos')).toBeInTheDocument();
    expect(screen.getByText('Subir mix de reels al 60%')).toBeInTheDocument();
    expect(screen.getByText('Idea: Guía rápida de 3 pasos para prompt engineering')).toBeInTheDocument();

    // Botón Retirar en recomendación de contexto aprobada
    const withdrawButtons = screen.getAllByRole('button', { name: /Retirar/i });
    expect(withdrawButtons.length).toBeGreaterThanOrEqual(1);
    fireEvent.click(withdrawButtons[0]);

    await waitFor(() => {
      const withdrawCall = calls.find(c => c.url.includes('/api/workshops/radar/recommendations/201/withdraw'));
      expect(withdrawCall).toBeDefined();
    });

    // Botón Revertir en recomendación de estrategia
    const revertButton = screen.getByRole('button', { name: /Revertir/i });
    expect(revertButton).toBeInTheDocument();
    fireEvent.click(revertButton);

    await waitFor(() => {
      const revertCall = calls.find(c => c.url.includes('/api/agent/decisions/45/revert-auto-tuning'));
      expect(revertCall).toBeDefined();
    });

    // Botón Fabricar en recomendación de idea
    const fabricarButton = screen.getByRole('button', { name: /Fabricar/i });
    expect(fabricarButton).toBeInTheDocument();
    fireEvent.click(fabricarButton);

    expect(onChainMock).toHaveBeenCalledWith(
      expect.stringMatching(/rapid_reaction|editorial_planner/),
      203
    );
  });

  test('Estrategia -> Referentes enlaza a la Revisión del Radar y no usa PendingSuggestionsList', async () => {
    render(
      <StrategyReferencesTab
        accountId={7}
        draft={{ ...DEFAULT_CONFIG, reference_accounts: ['ref_pro'] }}
        savedReferences={['ref_pro']}
        onChange={vi.fn()}
        onSuggestionAccepted={vi.fn()}
      />
    );

    // Debe mostrar un enlace hacia la Revisión del Radar en Hermes Studio
    const radarLink = await screen.findByRole('link', { name: /Radar|Revisión del Radar/i });
    expect(radarLink).toBeInTheDocument();
    expect(radarLink).toHaveAttribute(
      'href',
      expect.stringContaining('/studio?workshop=radar_intelligence&station=review')
    );

    // Ya no debe existir la lista de decisiones/sugerencias local en Referentes
    expect(screen.queryByTestId('pending-suggestions-list')).not.toBeInTheDocument();
  });
});
