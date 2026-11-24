/**
 * Tests desde spec ("Fábrica Aprendizaje", performance-learning "Consultar lecciones" y "Aviso al activarlo", AD-19):
 * 1. WorkshopsHub:
 *    - Fila de la fábrica Aprendizaje con:
 *      - Entrada: "Métricas de tus publicaciones"
 *      - Fábrica: "Aprendizaje · aprende de lo que funciona en tu cuenta", "Sola, cada día a las 05:00"
 *      - Interruptor: auto_tuning_enabled
 *      - Revisión: "Aplica sola si es muy seguro" (auto-tuning on) / "Revisas tú" (auto-tuning off)
 *      - Destino: "Estrategia y fábricas"
 *    - Clic en la fábrica o estaciones abre Aprendizaje con onOpenFactory u onOpenStation ('learning')
 *    - Interruptor de auto-tuning: aviso explicativo antes de confirmar (horarios y mezcla, umbral 0.8, reversible).
 *      Cancelar no activa; confirmar llama a onToggleAutoTuning(true).
 *      Desactivar llama a onToggleAutoTuning(false) sin aviso.
 *    - La tarjeta "Lecciones" de Servicios ya no existe en la Planta.
 * 2. LearningPanel:
 *    - Entrada: posts analizados (publicados 72 h–90 d con métricas) y fecha del último cálculo.
 *    - Fábrica: lecciones vigentes con su confianza y caducidad.
 *    - Revisión: sugerencias de horarios y mezcla con Aceptar y Descartar.
 *    - Destino: ajustes aplicados con Revertir (explicando error 409 si la config cambió) y lecciones en uso.
 * 3. StrategyPublishingTab:
 *    - Enlaza al panel de Aprendizaje en Hermes Studio.
 */

import { render, screen, fireEvent, within, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { WorkshopsHub } from '../components/studio/WorkshopsHub';
import { LearningPanel } from '../components/studio/LearningPanel';
import { StrategyPublishingTab } from '../components/strategy/StrategyPublishingTab';
import { DEFAULT_CONFIG } from '../components/strategy/strategyOptions';
import { mockFetch, type RecordedCall } from './helpers/mockFetch';
import type { WorkshopHubItem } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'mock-token' }),
}));

describe('Fábrica Aprendizaje (AD-19)', () => {
  const mockItems: WorkshopHubItem[] = [
    {
      workshop_type: 'editorial_planner',
      state: 'working',
      summary: 'Planificando semana',
      substep_progress: 'paso 2 de 5',
      session_id: 'sess-123',
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'rapid_reaction',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 0,
      stored_count: 1,
      autorun: false,
    },
    {
      workshop_type: 'daily_stories',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 0,
      stored_count: 0,
      autorun: true,
    },
    {
      workshop_type: 'repurposing_evergreen',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 4,
      stored_count: 2,
      autorun: false,
    },
    {
      workshop_type: 'radar_intelligence',
      state: 'idle',
      summary: 'Sin ejecuciones activas.',
      session_id: null,
      queue_count: 0,
      stored_count: 3,
      autorun: true,
    },
  ];

  describe('WorkshopsHub - Fila de Aprendizaje', () => {
    test('renderiza la fila de Aprendizaje con entrada, fábrica, horario, revisión y destino cuando auto-tuning está desactivado', () => {
      render(
        <WorkshopsHub
          items={mockItems}
          autoTuningEnabled={false}
        />
      );

      // Fila de Aprendizaje
      const row = screen.getByTestId('factory-row-learning');
      expect(row).toBeInTheDocument();

      // Entrada
      expect(within(row).getByText(/Métricas de tus posts/i)).toBeInTheDocument();

      // Fábrica
      expect(within(row).getAllByText('Aprendizaje').length).toBeGreaterThanOrEqual(1);
      expect(within(row).getByText(/aprende de lo que funciona/i)).toBeInTheDocument();
      expect(within(row).getByText('05:00')).toBeInTheDocument();

      // Interruptor apagado
      const switchEl = within(row).getByRole('switch', { name: /Auto-tuning|Ajuste automático/i });
      expect(switchEl).not.toBeChecked();

      // Revisión con auto-tuning apagado
      expect(within(row).getByText('Revisas tú')).toBeInTheDocument();

      // Destino
      expect(within(row).getByText('Estrategia y fábricas')).toBeInTheDocument();
    });

    test('muestra "Aplica sola si es muy seguro" en Revisión cuando auto-tuning está activado', () => {
      render(
        <WorkshopsHub
          items={mockItems}
          autoTuningEnabled={true}
        />
      );

      const row = screen.getByTestId('factory-row-learning');
      const switchEl = within(row).getByRole('switch', { name: /Auto-tuning|Ajuste automático/i });
      expect(switchEl).toBeChecked();

      expect(within(row).getByText('Aplica sola si es muy seguro')).toBeInTheDocument();
    });

    test('pulsar en la fábrica o estaciones de Aprendizaje llama a los callbacks de navegación', () => {
      const onOpenFactory = vi.fn();
      const onOpenStation = vi.fn();

      render(
        <WorkshopsHub
          items={mockItems}
          autoTuningEnabled={false}
          onOpenFactory={onOpenFactory}
          onOpenStation={onOpenStation}
        />
      );

      const row = screen.getByTestId('factory-row-learning');

      // Click en fábrica
      const factoryBtn = within(row).getByRole('button', { name: /^Aprendizaje$/i });
      fireEvent.click(factoryBtn);
      expect(onOpenFactory).toHaveBeenCalledWith('learning');

      // Click en estación de Entrada
      const inputBtn = within(row).getByRole('button', { name: /Métricas de tus posts/i });
      fireEvent.click(inputBtn);
      expect(onOpenStation).toHaveBeenCalledWith('learning', 'input');

      // Click en estación de Revisión
      const reviewBtn = within(row).getByRole('button', { name: /Revisas tú/i });
      fireEvent.click(reviewBtn);
      expect(onOpenStation).toHaveBeenCalledWith('learning', 'review');

      // Click en estación de Destino
      const destBtn = within(row).getByRole('button', { name: /Estrategia y fábricas/i });
      fireEvent.click(destBtn);
      expect(onOpenStation).toHaveBeenCalledWith('learning', 'destination');
    });

    test('activar el interruptor muestra un aviso antes de confirmar (spec: Aviso al activarlo)', async () => {
      const onToggleAutoTuning = vi.fn();

      render(
        <WorkshopsHub
          items={mockItems}
          autoTuningEnabled={false}
          onToggleAutoTuning={onToggleAutoTuning}
        />
      );

      const row = screen.getByTestId('factory-row-learning');
      const switchEl = within(row).getByRole('switch', { name: /Auto-tuning|Ajuste automático/i });

      // Click para activar
      fireEvent.click(switchEl);

      // No debe llamar a activar de inmediato
      expect(onToggleAutoTuning).not.toHaveBeenCalled();

      // Debe aparecer el aviso con los 3 requisitos de la spec
      const warning = await screen.findByTestId('auto-tuning-warning');
      expect(warning).toBeInTheDocument();
      expect(warning).toHaveTextContent(/horarios/i);
      expect(warning).toHaveTextContent(/mezcla/i);
      expect(warning).toHaveTextContent(/0\.8/);
      expect(warning).toHaveTextContent(/revertir/i);

      // Si pulsa Cancelar, se cierra el aviso y no se activa
      const cancelBtn = within(warning).getByRole('button', { name: /Cancelar/i });
      fireEvent.click(cancelBtn);
      expect(screen.queryByTestId('auto-tuning-warning')).not.toBeInTheDocument();
      expect(onToggleAutoTuning).not.toHaveBeenCalled();

      // Si vuelve a pulsar y pulsa Activar, se llama a onToggleAutoTuning(true)
      fireEvent.click(switchEl);
      const warning2 = await screen.findByTestId('auto-tuning-warning');
      const confirmBtn = within(warning2).getByRole('button', { name: /Activar/i });
      fireEvent.click(confirmBtn);

      expect(onToggleAutoTuning).toHaveBeenCalledWith(true);
    });

    test('desactivar el interruptor de auto-tuning no requiere aviso previo', () => {
      const onToggleAutoTuning = vi.fn();

      render(
        <WorkshopsHub
          items={mockItems}
          autoTuningEnabled={true}
          onToggleAutoTuning={onToggleAutoTuning}
        />
      );

      const row = screen.getByTestId('factory-row-learning');
      const switchEl = within(row).getByRole('switch', { name: /Auto-tuning|Ajuste automático/i });

      fireEvent.click(switchEl);

      expect(screen.queryByTestId('auto-tuning-warning')).not.toBeInTheDocument();
      expect(onToggleAutoTuning).toHaveBeenCalledWith(false);
    });

    test('la tarjeta "Lecciones" de Servicios ya no existe en la Planta', () => {
      render(<WorkshopsHub items={mockItems} />);

      const services = within(screen.getByRole('region', { name: 'Servicios del Estudio' }));

      // Deben seguir existiendo Almacén y Cola de Reciclaje
      expect(services.getByText('Almacén')).toBeInTheDocument();
      expect(services.getByText('Cola de Reciclaje')).toBeInTheDocument();

      // Pero "Lecciones" ya NO debe estar en Servicios
      expect(services.queryByText('Lecciones')).toBeNull();
    });
  });

  describe('LearningPanel - Panel de la Fábrica Aprendizaje', () => {
    let calls: RecordedCall[] = [];

    const mockInsights = [
      {
        id: 1,
        account_id: 10,
        insight_type: 'format_traction',
        insight_key: 'reels-martes',
        title: 'Los Reels educativos rinden +45% los martes',
        summary: 'Mayor interacción en la franja de 19:00 a 21:00.',
        confidence_score: 0.85,
        metrics_payload: { sample_size: 28 },
        generated_at: '2026-10-27T05:00:00Z',
        expires_at: '2026-11-10T05:00:00Z',
      },
      {
        id: 2,
        account_id: 10,
        insight_type: 'hook_retention',
        insight_key: 'carruseles-retencion',
        title: 'Carruseles de 7+ láminas retienen el doble',
        summary: 'Los guardados aumentan un 60% frente a la media.',
        confidence_score: 0.72,
        metrics_payload: { sample_size: 15 },
        generated_at: '2026-10-26T05:00:00Z',
        expires_at: '2026-11-09T05:00:00Z',
      },
      {
        id: 3,
        account_id: 10,
        insight_type: 'algorithm_directive',
        insight_key: 'directiva-radar',
        title: 'Directiva del Radar en la misma respuesta',
        summary: 'No debe aparecer en la Fábrica Aprendizaje.',
        confidence_score: 0.95,
        metrics_payload: {},
        generated_at: '2026-10-25T05:00:00Z',
        expires_at: null,
      },
    ];

    const mockSuggestions = [
      {
        id: 201,
        account_id: 10,
        decision_type: 'suggest_schedule_change',
        confidence_score: 0.88,
        rationale: 'Tus publicaciones a las 19:00 superan la media.',
        status: 'suggested',
        tool_args: {
          suggested_best_times: ['19:00'],
        },
      },
      {
        id: 202,
        account_id: 10,
        decision_type: 'suggest_mix_change',
        confidence_score: 0.82,
        rationale: 'Aumentar carruseles educativos.',
        status: 'suggested',
        tool_args: {
          suggested_content_type_mix: { reels: 2, carousels: 3, static: 1 },
        },
      },
    ];

    const mockDecisions = [
      {
        id: 301,
        account_id: 10,
        decision_type: 'auto_tuning_adjustment',
        confidence_score: 0.9,
        rationale: 'Ajuste automático de horario a las 19:00 por alta confianza.',
        status: 'auto_applied',
        factory: 'learning',
        previous_value: ['10:00'],
        applied_rule_ids: ['rule-time'],
        created_at: '2026-10-28T05:00:00Z',
        tool_args: {
          suggested_best_times: ['19:00'],
          applied_value: ['19:00'],
          field: 'best_times',
        },
      },
      {
        id: 302,
        account_id: 10,
        decision_type: 'editorial_slot',
        confidence_score: 0.95,
        rationale: 'Decisión del editorial que no debe aparecer en Destino de Aprendizaje.',
        status: 'auto_applied',
        factory: 'editorial',
        created_at: '2026-10-28T05:00:00Z',
      },
    ];

    beforeEach(() => {
      localStorage.setItem('authToken', 'mock-token');
      calls = mockFetch([
        {
          url: '/api/agent/performance-insights',
          response: mockInsights,
        },
        {
          method: 'GET',
          url: '/api/agent/decisions',
          response: { data: mockSuggestions, meta: { total: 2, page: 1, per_page: 50 } },
        },
        {
          url: '/api/workshops/mind/10/decisions',
          response: { data: mockDecisions.filter(d => d.factory === 'learning'), meta: { total: 1, limit: 20 } },
        },
        {
          method: 'POST',
          url: '/api/agent/decisions/201/accept-suggestion',
          response: { accepted: true },
        },
        {
          method: 'POST',
          url: '/api/agent/decisions/202/dismiss-suggestion',
          response: { dismissed: true },
        },
        {
          method: 'POST',
          url: '/api/agent/performance-insights/1/dismiss',
          response: { dismissed: true },
        },
        {
          method: 'POST',
          url: '/api/agent/decisions/301/revert-auto-tuning',
          response: { reverted: true },
        },
      ]);
    });

    test('estación Entrada: muestra publicaciones analizadas desde metrics_payload.sample_size y fecha del último cálculo, con Authorization', async () => {
      render(<LearningPanel accountId={10} station="input" />);

      // Debe mostrar el conteo de posts analizados (de metrics_payload.sample_size)
      expect(await screen.findByText(/28 publicaciones analizadas|28 posts analizados/i)).toBeInTheDocument();

      // Debe mostrar la fecha del cálculo más reciente (max(generated_at))
      expect(screen.getByText(/Último cálculo|Calculado hace/i)).toBeInTheDocument();
      expect(screen.getByText(/27.*10.*2026|27\/10/i)).toBeInTheDocument();

      // Peticiones con Authorization (vía apiClient)
      const inputCall = calls.find(c => c.url.includes('/api/agent/performance-insights'));
      expect(inputCall).toBeDefined();
      expect((inputCall?.headers as Record<string, string>)?.['Authorization']).toBe('Bearer mock-token');
    });

    test('estación Fábrica: muestra solo lecciones (sin directivas del Radar, nunca "Caduca el 01/01/1970") con confianza, caducidad y Descartar que llama a /performance-insights/{id}/dismiss y la quita', async () => {
      render(<LearningPanel accountId={10} station="fabrication" />);

      expect(await screen.findByText('Los Reels educativos rinden +45% los martes')).toBeInTheDocument();
      expect(screen.getByText('Carruseles de 7+ láminas retienen el doble')).toBeInTheDocument();

      // La directiva del Radar NO debe aparecer en la Fábrica
      expect(screen.queryByText('Directiva del Radar en la misma respuesta')).not.toBeInTheDocument();

      // Nunca debe aparecer "Caduca el 01/01/1970"
      expect(screen.queryByText(/01\/01\/1970|1970/i)).not.toBeInTheDocument();

      // Confianza visible para cada lección
      expect(screen.getByText(/85%|0\.85/)).toBeInTheDocument();
      expect(screen.getByText(/72%|0\.72/)).toBeInTheDocument();

      // Caducidad visible
      expect(screen.getByText(/Caduca.*10.*11|10\/11|en 14 d/i)).toBeInTheDocument();
      expect(screen.getByText(/Caduca.*09.*11|09\/11|en 13 d/i)).toBeInTheDocument();

      // Botón "Descartar" por cada lección
      const dismissBtns = screen.getAllByRole('button', { name: /Descartar/i });
      expect(dismissBtns.length).toBeGreaterThanOrEqual(2);

      // Clic en Descartar la primera lección (id: 1)
      fireEvent.click(dismissBtns[0]);

      await waitFor(() => {
        const dismissCall = calls.find(
          c => c.method === 'POST' && c.url.includes('/api/agent/performance-insights/1/dismiss')
        );
        expect(dismissCall).toBeDefined();
        expect((dismissCall?.headers as Record<string, string>)?.['Authorization']).toBe('Bearer mock-token');
      });

      // La lección descartada se quita de la lista
      await waitFor(() => {
        expect(screen.queryByText('Los Reels educativos rinden +45% los martes')).not.toBeInTheDocument();
      });
      // La segunda lección sigue presente
      expect(screen.getByText('Carruseles de 7+ láminas retienen el doble')).toBeInTheDocument();
    });

    test('estación Revisión: muestra sugerencias desde GET /api/agent/decisions?status=suggested con botones Aceptar y Descartar', async () => {
      render(<LearningPanel accountId={10} station="review" />);

      expect(await screen.findByText(/Tus publicaciones a las 19:00 superan la media/i)).toBeInTheDocument();
      expect(screen.getByText(/Aumentar carruseles educativos/i)).toBeInTheDocument();

      // Verificamos que la petición a /api/agent/decisions llevó status=suggested y Authorization
      const listCall = calls.find(c => c.url.includes('/api/agent/decisions') && c.method === 'GET');
      expect(listCall).toBeDefined();
      expect(listCall?.url).toMatch(/status=suggested/);
      expect((listCall?.headers as Record<string, string>)?.['Authorization']).toBe('Bearer mock-token');

      const acceptButtons = screen.getAllByRole('button', { name: /Aceptar/i });
      const dismissButtons = screen.getAllByRole('button', { name: /Descartar/i });

      expect(acceptButtons.length).toBeGreaterThanOrEqual(2);
      expect(dismissButtons.length).toBeGreaterThanOrEqual(2);

      // Click en Aceptar la primera sugerencia (id: 201)
      fireEvent.click(acceptButtons[0]);

      await waitFor(() => {
        const acceptCall = calls.find(
          c => c.method === 'POST' && c.url.includes('/api/agent/decisions/201/accept-suggestion')
        );
        expect(acceptCall).toBeDefined();
        expect((acceptCall?.headers as Record<string, string>)?.['Authorization']).toBe('Bearer mock-token');
      });

      // Click en Descartar la segunda sugerencia (id: 202)
      fireEvent.click(dismissButtons[1]);

      await waitFor(() => {
        const dismissCall = calls.find(
          c => c.method === 'POST' && c.url.includes('/api/agent/decisions/202/dismiss-suggestion')
        );
        expect(dismissCall).toBeDefined();
        expect((dismissCall?.headers as Record<string, string>)?.['Authorization']).toBe('Bearer mock-token');
      });
    });

    test('estación Destino: lista solo decisiones auto_applied de la fábrica learning (/mind/{id}/decisions?factory=learning) con botón Revertir', async () => {
      render(<LearningPanel accountId={10} station="destination" />);

      // Debe consultar /api/workshops/mind/10/decisions con factory=learning
      await waitFor(() => {
        const mindCall = calls.find(c => c.url.includes('/api/workshops/mind/10/decisions'));
        expect(mindCall).toBeDefined();
        expect(mindCall?.url).toMatch(/factory=learning/);
        expect((mindCall?.headers as Record<string, string>)?.['Authorization']).toBe('Bearer mock-token');
      });

      // Muestra la decisión auto_applied de la fábrica learning
      expect(await screen.findByText(/Ajuste automático de horario a las 19:00/i)).toBeInTheDocument();
      // NO muestra la decisión del editorial
      expect(screen.queryByText(/Decisión del editorial/i)).not.toBeInTheDocument();

      const revertBtn = screen.getByRole('button', { name: /Revertir/i });
      expect(revertBtn).toBeInTheDocument();

      fireEvent.click(revertBtn);

      await waitFor(() => {
        const revertCall = calls.find(
          c => c.method === 'POST' && c.url.includes('/api/agent/decisions/301/revert-auto-tuning')
        );
        expect(revertCall).toBeDefined();
        expect((revertCall?.headers as Record<string, string>)?.['Authorization']).toBe('Bearer mock-token');
      });
    });

    test('estación Destino: revertir con error 409 muestra el motivo explicado al usuario', async () => {
      calls = mockFetch([
        {
          url: '/api/agent/performance-insights',
          response: mockInsights,
        },
        {
          url: '/api/workshops/mind/10/decisions',
          response: { data: mockDecisions.filter(d => d.factory === 'learning'), meta: { total: 1, limit: 20 } },
        },
        {
          method: 'POST',
          url: '/api/agent/decisions/301/revert-auto-tuning',
          status: 409,
          response: {
            detail: 'La configuración actual ha cambiado desde que se aplicó el ajuste.',
          },
        },
      ]);

      render(<LearningPanel accountId={10} station="destination" />);

      const revertBtn = await screen.findByRole('button', { name: /Revertir/i });
      fireEvent.click(revertBtn);

      // Debe mostrar el motivo del 409 explicado
      expect(
        await screen.findByText(/La configuración actual ha cambiado desde que se aplicó el ajuste/i)
      ).toBeInTheDocument();
    });
  });

  describe('StrategyPublishingTab - Enlace al panel de Aprendizaje', () => {
    test('enlaza a la Revisión de la fábrica Aprendizaje y no renderiza la lista local de sugerencias', async () => {
      render(
        <StrategyPublishingTab
          accountId={10}
          draft={DEFAULT_CONFIG}
          onChange={vi.fn()}
          onSuggestionAccepted={vi.fn()}
        />
      );

      // Debe mostrar un enlace hacia la Revisión de Aprendizaje en Hermes Studio
      const learningLink = await screen.findByRole('link', {
        name: /Aprendizaje|Revisión de Aprendizaje|Fábrica Aprendizaje/i,
      });
      expect(learningLink).toBeInTheDocument();
      expect(learningLink).toHaveAttribute(
        'href',
        expect.stringMatching(/\/studio\?(workshop|factory)=learning(&station=review)?/)
      );

      // Ya no debe existir la lista de sugerencias local en Publicación
      expect(screen.queryByTestId('pending-suggestions-list')).not.toBeInTheDocument();
    });
  });
});
