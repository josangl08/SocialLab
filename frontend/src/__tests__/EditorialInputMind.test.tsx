import { render, screen, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { InputZone } from '../components/studio/zones/InputZone';
import { FactoryMind } from '../components/studio/mind/FactoryMind';
import { apiClient } from '../api/client';
import type { WorkshopSession } from '../types';
import type { DecisionSummary } from '../components/studio/mind/types';

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    putForm: vi.fn(),
    delete: vi.fn(),
    getUrl: (path: string) => path,
  },
  ApiError: class ApiError extends Error {},
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    getQueue: vi.fn().mockResolvedValue([]),
    patchQueue: vi.fn().mockResolvedValue({}),
  },
}));

describe('EditorialInputMind Tests (Input Zone preview/context, Mind grouping/confidence)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('Entrada del Editorial sin sesión: muestra semana ("16–22 nov"), piezas, mezcla, huecos y fotos candidatas; solo "Comenzar Fabricación" (sin botón oculto)', async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      week_start: '2026-11-16',
      week_end: '2026-11-22',
      pieces_per_week: 4,
      mix: '3 post, 1 reel',
      days: ['Lunes', 'Miércoles', 'Viernes', 'Domingo'],
      free_slots: 4,
      drive_candidates: 8,
    });

    render(
      <InputZone
        workshopType="editorial_planner"
        accountId={1}
        onStart={vi.fn()}
      />
    );

    // Debe mostrar la semana a planificar
    await waitFor(() => {
      expect(screen.getByText(/16.*22.*nov/i)).toBeInTheDocument();
    });

    // Piezas y mezcla
    expect(screen.getByText(/4 piezas/i)).toBeInTheDocument();
    expect(screen.getByText(/3 post.*1 reel/i)).toBeInTheDocument();

    // Fotos candidatas de Drive
    expect(screen.getByText(/8 fotos/i)).toBeInTheDocument();

    // Debe existir "Comenzar Fabricación"
    expect(screen.getByRole('button', { name: 'Comenzar Fabricación' })).toBeInTheDocument();

    // NO debe existir un segundo botón oculto "Comenzar"
    const buttons = screen.getAllByRole('button');
    const hiddenButtons = buttons.filter(
      (b) => b.textContent?.trim() === 'Comenzar' && b.classList.contains('visually-hidden')
    );
    expect(hiddenButtons.length).toBe(0);
  });

  test('Entrada del Editorial sin sesión y con Drive sin vincular: muestra "Drive sin conectar"', async () => {
    vi.mocked(apiClient.get).mockResolvedValue({
      week_start: '2026-11-16',
      week_end: '2026-11-22',
      pieces_per_week: 4,
      mix: '4 posts',
      days: ['Lunes', 'Miércoles'],
      free_slots: 2,
      drive_candidates: null,
    });

    render(
      <InputZone
        workshopType="editorial_planner"
        accountId={1}
        onStart={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Drive sin conectar/i)).toBeInTheDocument();
    });
  });

  test('Entrada con sesión: muestra lecciones, directivas y reglas por título y la semana del plan, nunca JSON en crudo', () => {
    const session: WorkshopSession = {
      id: 'sess-input-context',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      metadata: {},
      substeps: [
        {
          id: 1,
          session_id: 'sess-input-context',
          step_key: 'context',
          position: 0,
          status: 'done',
          payload: {
            lessons: [{ id: 1, title: 'Evitar publicar domingos de noche' }],
            directives: [{ id: 2, title: 'Priorizar ganchos con pregunta' }],
            rules: [{ id: 3, rule_text: 'Usar siempre tono profesional pero cercano' }],
          },
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
        {
          id: 2,
          session_id: 'sess-input-context',
          step_key: 'plan',
          position: 1,
          status: 'done',
          payload: {
            week_start: '2026-11-16',
            slots: [],
          },
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
      ],
      created_at: '2026-11-13T10:00:00Z',
      updated_at: '2026-11-13T10:00:00Z',
    };

    render(
      <InputZone
        workshopType="editorial_planner"
        session={session}
        accountId={1}
      />
    );

    // Debe mostrar los títulos de las lecciones, directivas y reglas
    expect(screen.getByText(/Evitar publicar domingos de noche/i)).toBeInTheDocument();
    expect(screen.getByText(/Priorizar ganchos con pregunta/i)).toBeInTheDocument();
    expect(screen.getByText(/Usar siempre tono profesional pero cercano/i)).toBeInTheDocument();

    // Debe mostrar la semana del plan obtenida del payload del paso Plan
    expect(screen.getByText(/16.*22.*nov/i)).toBeInTheDocument();

    // NUNCA debe mostrar JSON en crudo (<pre>)
    expect(screen.queryByText(/"lessons":/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/"week_start":/i)).not.toBeInTheDocument();
  });

  test('Mente del Editorial: decisiones agrupadas por semana, confianza baja (<60%) arriba y resaltadas, editorial_panel traducido y días en español', () => {
    const decisions: DecisionSummary[] = [
      {
        id: 1,
        decision_type: 'editorial_panel',
        confidence_score: 0.85,
        applied_rule_labels: [],
        status: 'active',
        rationale: 'Monday: Panel 8.0/10: Muy buen gancho',
        target_label: 'lun, 16 nov · Post · Novedades',
        related_proposal_id: 'prop-week-1',
        proposal_week_start: '2026-11-16',
        created_at: '2026-11-13T10:00:00Z',
      },
      {
        id: 2,
        decision_type: 'editorial_plan_slot',
        confidence_score: 0.45, // < 0.60 (confianza baja)
        applied_rule_labels: [],
        status: 'active',
        rationale: 'Confidence 45%',
        target_label: 'mié, 18 nov · Reel · Receta rápida',
        related_proposal_id: 'prop-week-1',
        proposal_week_start: '2026-11-16',
        created_at: '2026-11-13T10:01:00Z',
      },
    ];

    render(
      <FactoryMind
        factory="editorial_planner"
        accountId={1}
        decisions={decisions}
        rules={[]}
        influences={{ directives: [], lessons: [] }}
      />
    );

    // Agrupación por semana de la propuesta
    expect(screen.getByText(/Semana del 16 nov/i)).toBeInTheDocument();

    // target_label visible en cada tarjeta
    expect(screen.getByText(/lun, 16 nov · Post · Novedades/i)).toBeInTheDocument();
    expect(screen.getByText(/mié, 18 nov · Reel · Receta rápida/i)).toBeInTheDocument();

    // "editorial_panel" traducido a "Consultó al panel"
    expect(screen.getByText(/Consultó al panel/i)).toBeInTheDocument();

    // La razón del panel muestra el día en español y nota ("lun · 8/10 · …"), nunca "Monday"
    expect(screen.getByText(/lun.*8.*10/i)).toBeInTheDocument();
    expect(screen.queryByText(/Monday: Panel/i)).not.toBeInTheDocument();

    // La decisión de confianza baja (< 60%) debe aparecer arriba y resaltada
    const cards = screen.getAllByTestId('expediente-card');
    expect(cards.length).toBe(2);
    // La tarjeta de confianza baja (id 2) debe estar antes que la de confianza alta (id 1)
    expect(cards[0]).toHaveTextContent(/mié, 18 nov/i);
    expect(cards[0].className).toMatch(/low-confidence|warning|alert|resaltada/i);
  });
});
