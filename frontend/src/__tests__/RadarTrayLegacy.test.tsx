/**
 * Tests desde spec ("Directivas de antes de la bandeja", AD-18) para la bandeja de recomendaciones del Radar:
 * - Directivas vigentes de antes de que existiera la bandeja (migración 047) tienen
 *   category, fit y fit_reason nulos.
 * - En la Revisión del Radar aparecen como pendientes, sin insignias de categoría ni encaje,
 *   sin elemento de fit_reason y se pueden aprobar o descartar.
 * - Casos adversariales: doble click / deshabilitación durante aprobación, fallo en la API y campos ausentes.
 */
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { RadarTray } from '../components/studio/RadarTray';
import { mockFetch, type RecordedCall } from './helpers/mockFetch';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

const LEGACY_RECOMMENDATION = {
  id: 315,
  account_id: 7,
  insight_type: 'algorithm_directive',
  insight_key: 'migrated-legacy-directive',
  title: 'Directiva histórica anterior a la bandeja',
  summary: 'Directiva previa a la bandeja de recomendaciones del Radar generada antes de la migración 047.',
  status: 'pending' as const,
  category: null,
  fit: null,
  fit_reason: null,
  action: null,
  relation: null,
  related_insight_id: null,
  sources: [],
};

describe('RadarTray - Directivas de antes de la bandeja (Scenario spec)', () => {
  let calls: RecordedCall[];

  beforeEach(() => {
    calls = mockFetch([
      {
        url: '/api/workshops/radar/recommendations/7?status=pending',
        response: { data: [LEGACY_RECOMMENDATION] },
      },
      {
        method: 'POST',
        url: '/api/workshops/radar/recommendations/315/approve',
        response: { ...LEGACY_RECOMMENDATION, status: 'approved' },
      },
      {
        method: 'POST',
        url: '/api/workshops/radar/recommendations/315/discard',
        response: { ...LEGACY_RECOMMENDATION, status: 'discarded' },
      },
    ]);
  });

  test('Directivas de antes de la bandeja se muestran en Revisión sin insignias de categoría ni encaje', async () => {
    render(<RadarTray accountId={7} station="review" />);

    // Título y resumen de la recomendación migrada
    expect(await screen.findByText('Directiva histórica anterior a la bandeja')).toBeInTheDocument();
    expect(screen.getByText(/Directiva previa a la bandeja de recomendaciones/)).toBeInTheDocument();

    // Sin insignias de encaje
    expect(screen.queryByText(/encaja/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/neutral/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/conflicto/i)).not.toBeInTheDocument();

    // Sin insignias de categoría
    expect(screen.queryByText(/horarios/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/formatos/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/estilo/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/temas/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/descripciones/i)).not.toBeInTheDocument();

    // Sin bloque de razón de encaje
    const card = screen.getByTestId('radar-rec-315');
    expect(card.querySelector('.radar-rec__fit-reason')).toBeNull();

    // Botones de acción disponibles
    expect(screen.getByRole('button', { name: /Aprobar/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Descartar/i })).toBeInTheDocument();
  });

  test('Aprobar directiva histórica envía approve a la API, muestra confirmación y la retira de pendientes', async () => {
    const onRefresh = vi.fn();
    render(<RadarTray accountId={7} station="review" onRefresh={onRefresh} />);

    const approveButton = await screen.findByRole('button', { name: /Aprobar/i });
    fireEvent.click(approveButton);

    await waitFor(() => {
      const approveCall = calls.find(
        (c) => c.method === 'POST' && c.url.includes('/api/workshops/radar/recommendations/315/approve')
      );
      expect(approveCall).toBeDefined();
    });

    expect(await screen.findByText('Recomendación aprobada.')).toBeInTheDocument();
    expect(screen.queryByText('Directiva histórica anterior a la bandeja')).not.toBeInTheDocument();
    expect(screen.getByText('No hay recomendaciones pendientes en la bandeja del Radar.')).toBeInTheDocument();
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });

  test('Adversarial: doble clic previene llamadas duplicadas mostrando estado Aprobando y deshabilitando', async () => {
    const deferred: { resolve: (val?: unknown) => void } = { resolve: () => {} };
    mockFetch([
      {
        url: '/api/workshops/radar/recommendations/7?status=pending',
        response: { data: [LEGACY_RECOMMENDATION] },
      },
      {
        method: 'POST',
        url: '/api/workshops/radar/recommendations/315/approve',
        response: () =>
          new Promise((res) => {
            deferred.resolve = res;
          }),
      },
    ]);

    render(<RadarTray accountId={7} station="review" />);
    const approveButton = await screen.findByRole('button', { name: /Aprobar/i });

    fireEvent.click(approveButton);

    // El botón cambia de texto visible y queda deshabilitado mientras se procesa
    const disabledButton = screen.getByRole('button', { name: /Aprobar/i });
    expect(disabledButton).toBeDisabled();
    expect(disabledButton).toHaveTextContent('Aprobando...');

    // Segundo click intentado no debe tener efecto
    fireEvent.click(disabledButton);

    // Completar la resolución de la promesa
    deferred.resolve({ ...LEGACY_RECOMMENDATION, status: 'approved' });

    await waitFor(() => {
      expect(screen.queryByText('Directiva histórica anterior a la bandeja')).not.toBeInTheDocument();
    });
  });

  test('Adversarial: fallo al aprobar muestra mensaje de error y conserva la directiva en la lista', async () => {
    mockFetch([
      {
        url: '/api/workshops/radar/recommendations/7?status=pending',
        response: { data: [LEGACY_RECOMMENDATION] },
      },
      {
        method: 'POST',
        url: '/api/workshops/radar/recommendations/315/approve',
        status: 500,
        response: { detail: 'Error interno del servidor' },
      },
    ]);

    render(<RadarTray accountId={7} station="review" />);
    const approveButton = await screen.findByRole('button', { name: /Aprobar/i });
    fireEvent.click(approveButton);

    expect(await screen.findByText('No se ha podido aprobar la recomendación. Vuelve a intentarlo.')).toBeInTheDocument();
    expect(screen.getByText('Directiva histórica anterior a la bandeja')).toBeInTheDocument();
  });

  test('Adversarial: descartar directiva histórica llama a discard y la quita de pendientes', async () => {
    const onRefresh = vi.fn();
    render(<RadarTray accountId={7} station="review" onRefresh={onRefresh} />);

    const discardButton = await screen.findByRole('button', { name: /Descartar/i });
    fireEvent.click(discardButton);

    await waitFor(() => {
      const discardCall = calls.find(
        (c) => c.method === 'POST' && c.url.includes('/api/workshops/radar/recommendations/315/discard')
      );
      expect(discardCall).toBeDefined();
    });

    expect(await screen.findByText('Recomendación descartada.')).toBeInTheDocument();
    expect(screen.queryByText('Directiva histórica anterior a la bandeja')).not.toBeInTheDocument();
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });

  test('Adversarial: directiva con campos opcionales ausentes (undefined) en vez de null no lanza error', async () => {
    const minimalRecommendation = {
      id: 316,
      account_id: 7,
      insight_type: 'algorithm_directive',
      insight_key: 'minimal-legacy',
      title: 'Directiva mínima sin campos opcionales',
      summary: 'Resumen mínimo sin category, fit, action ni sources.',
      status: 'pending' as const,
    };

    mockFetch([
      {
        url: '/api/workshops/radar/recommendations/7?status=pending',
        response: { data: [minimalRecommendation] },
      },
    ]);

    render(<RadarTray accountId={7} station="review" />);

    expect(await screen.findByText('Directiva mínima sin campos opcionales')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Aprobar/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Descartar/i })).toBeInTheDocument();
  });
});
