import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { ReviewWeek } from '../components/studio/zones/ReviewWeek';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import type { ReviewWeekPiece } from '../components/studio/zones/ReviewWeek';
import type { Post, WorkshopHubItem, WorkshopSession } from '../types';

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn().mockResolvedValue({}),
    post: vi.fn(),
    putForm: vi.fn(),
    delete: vi.fn(),
    getUrl: (path: string) => path,
  },
}));

vi.mock('../api/workshops', () => ({
  workshopsApi: {
    getSession: vi.fn(),
    startWorkshop: vi.fn(),
    continueWorkshop: vi.fn(),
    runSubstep: vi.fn(),
    patchSubstep: vi.fn(),
    createReviewComment: vi.fn(),
    dispatchWorkshop: vi.fn(),
    chainToWorkshop: vi.fn(),
    discardWorkshop: vi.fn().mockResolvedValue({}),
  },
}));

vi.mock('../components/studio/PieceEditor', () => ({
  default: () => <div data-testid="piece-editor">Editor</div>,
}));

vi.mock('../components/studio/StorySequence', () => ({
  default: () => <div data-testid="story-sequence">StorySequence</div>,
}));

describe('EditorialDrawerClarity Tests (Advice vs issues, publish time, compact drawer in review, collapsed panel)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue({});
  });

  test('celdas y detalle: un consejo (advice) no cuenta como incidencia ni pone la celda en rojo; el detalle lo enseña como consejo junto a "Gancho N/100"', async () => {
    const pieces: ReviewWeekPiece[] = [
      {
        ref: 'produce:post-801',
        title: 'lun, 16 nov · Post 1',
        format: 'post',
        caption: 'Caption con gancho débil pero sin incidencias bloqueantes',
        day: 'Monday',
        slotIndex: 0,
        postId: 801,
        issues: [],
        stepKey: 'produce',
        piece: { hook_score: 45, advice: ['Gancho por debajo de 70 (45/100)'] },
      },
    ];

    render(
      <ReviewWeek
        pieces={pieces}
        selectedRef="produce:post-801"
        onSelectPiece={vi.fn()}
      />
    );

    // En la celda no debe haber insignia de incidencia ni clase de error/issues
    expect(screen.queryByText(/incidencia/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/1 incidencia/i)).not.toBeInTheDocument();
    const cell = screen.getByTestId('rvw-cell');
    expect(cell.querySelector('.rvw-cell__badge--issues')).toBeNull();

    // Ahora en ReviewRoom (detalle):
    const session: WorkshopSession = {
      id: 'sess-advice-detail',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      metadata: { proposal_id: 'prop-advice-1' },
      substeps: [
        {
          id: 1,
          session_id: 'sess-advice-detail',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              {
                day: 'Monday',
                post_id: 801,
                post_type: 'post',
                caption: 'Caption de prueba',
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
        {
          id: 2,
          session_id: 'sess-advice-detail',
          step_key: 'control',
          position: 4,
          status: 'done',
          payload: {
            pieces: [
              {
                post_id: 801,
                hook_score: 45,
                issues: [],
                advice: ['Gancho por debajo de 70 (45/100)'],
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
      ],
      created_at: '2026-11-13T10:00:00Z',
      updated_at: '2026-11-13T10:00:00Z',
    };

    render(
      <ReviewRoom
        session={session}
        onApprove={vi.fn()}
        onDiscard={vi.fn()}
      />
    );

    // Muestra "Gancho 45/100"
    expect(screen.getByText(/Gancho 45\/100/i)).toBeInTheDocument();
    // Y muestra el consejo como consejo, no como incidencia
    expect(screen.getByText(/Gancho por debajo de 70/i)).toBeInTheDocument();
    expect(screen.queryByText(/1 incidencia/i)).not.toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/801'));
  });

  test('cada celda de la semana muestra la hora de publicación', () => {
    const pieces: ReviewWeekPiece[] = [
      {
        ref: 'produce:post-802',
        title: 'lun, 16 nov · Post 1',
        format: 'post',
        caption: 'Caption',
        day: 'Monday',
        slotIndex: 0,
        postId: 802,
        time: '18:30',
        issues: [],
        stepKey: 'produce',
        piece: {},
      },
    ];

    render(
      <ReviewWeek
        pieces={pieces}
        posts={{
          802: {
            id: 802,
            user_id: 'u1',
            status: 'draft',
            post_type: 'post',
            scheduled_at: '2026-11-16T18:30:00Z',
            content: 'Caption',
          } as Post,
        }}
        selectedRef="produce:post-802"
        onSelectPiece={vi.fn()}
      />
    );

    // La celda debe mostrar la hora (ej. 18:30 o 19:30 según timezone)
    expect(screen.getByText(/\d{1,2}:\d{2}/)).toBeInTheDocument();
  });

  test('en la estación Revisión, "¿Tienes algo que hacer?" no aparece; "Ahora" queda reducida a la barra de pasos terminada en "Revisión"', async () => {
    const item: WorkshopHubItem = {
      workshop_type: 'editorial_planner',
      state: 'working',
      session_id: 'sess-drawer-clarity-1',
      stored_count: 0,
      summary: '1 incidencia',
      queue_count: 0,
      autorun: false,
    };

    const reviewSession: WorkshopSession = {
      id: 'sess-drawer-clarity-1',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      metadata: { proposal_id: 'prop-rev-1' },
      substeps: [],
      created_at: '2026-11-13T10:00:00Z',
      updated_at: '2026-11-13T10:00:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(reviewSession);

    render(
      <FactoryDrawer
        item={item}
        onClose={vi.fn()}
        station="review"
      />
    );

    await waitFor(() => {
      expect(screen.getByRole('tab', { name: 'Revisión' })).toBeInTheDocument();
    });

    // En Revisión, "¿Tienes algo que hacer?" NO debe aparecer
    expect(screen.queryByLabelText(/¿Tienes algo que hacer\?/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/¿Tienes algo que hacer\?/i)).not.toBeInTheDocument();

    // "Ahora" no debe mostrar título ni detalle en Revisión (solo la barra discreta)
    const nowSection = screen.getByLabelText('Ahora');
    expect(nowSection.querySelector('.factory-drawer__now-title')).toBeNull();
    expect(nowSection.querySelector('.factory-drawer__now-detail')).toBeNull();

    // La barra de pasos debe incluir "Revisión" como paso actual/en curso
    expect(screen.getByTitle('Revisión')).toBeInTheDocument();
  });

  test('en Fábrica/Entrada del Editorial con sesión en revisión: tarea dice "Sí: revisar la semana (6 piezas)" y nombre es "Semana del 16 al 22 nov"', async () => {
    const item: WorkshopHubItem = {
      workshop_type: 'editorial_planner',
      state: 'working',
      session_id: 'sess-drawer-clarity-2',
      stored_count: 0,
      summary: '6 piezas',
      queue_count: 0,
      autorun: false,
    };

    const sessionInReview: WorkshopSession = {
      id: 'sess-drawer-clarity-2',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      metadata: {
        proposal_id: 'prop-clarity-2',
        week_start: '2026-11-16',
        week_end: '2026-11-22',
      },
      substeps: [
        {
          id: 1,
          session_id: 'sess-drawer-clarity-2',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              { post_id: 1 },
              { post_id: 2 },
              { post_id: 3 },
              { post_id: 4 },
              { post_id: 5 },
              { post_id: 6 },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
      ],
      created_at: '2026-11-13T10:00:00Z',
      updated_at: '2026-11-13T10:00:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(sessionInReview);

    render(
      <FactoryDrawer
        item={item}
        onClose={vi.fn()}
        station="fabrication"
      />
    );

    await waitFor(() => {
      expect(screen.getByRole('tab', { name: 'Fábrica' })).toBeInTheDocument();
    });

    // "¿Tienes algo que hacer?" debe decir "Sí: revisar la semana (6 piezas)"
    expect(screen.getByText(/Sí: revisar la semana \(6 piezas\)/i)).toBeInTheDocument();

    // El nombre de la sesión debe ser "Semana del 16 al 22 nov" (o con fecha en español) y nunca "1 pieza" ni "N incidencias"
    expect(screen.getByText(/Semana del 16 al 22 nov/i)).toBeInTheDocument();
    expect(screen.queryByText(/1 pieza/i)).not.toBeInTheDocument();
  });

  test('la opinión del panel se ve plegada como "Panel N/10" con "Ver opiniones" que la despliega', async () => {
    const session: WorkshopSession = {
      id: 'sess-panel-fold',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      metadata: { proposal_id: 'prop-panel-1' },
      substeps: [
        {
          id: 1,
          session_id: 'sess-panel-fold',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              {
                day: 'Monday',
                post_id: 901,
                post_type: 'post',
                caption: 'Caption con panel',
                image_id: 'drive-901',
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
        {
          id: 2,
          session_id: 'sess-panel-fold',
          step_key: 'panel',
          position: 2,
          status: 'done',
          payload: {
            slots: [
              {
                drive_file_id: 'drive-901',
                panel: {
                  score: 5,
                  evaluations: [
                    { persona: 'Carlos', verdict: 'keep', comment: 'Buen mensaje inicial' },
                  ],
                },
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
        {
          id: 3,
          session_id: 'sess-panel-fold',
          step_key: 'control',
          position: 4,
          status: 'done',
          payload: { pieces: [] },
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
      ],
      created_at: '2026-11-13T10:00:00Z',
      updated_at: '2026-11-13T10:00:00Z',
    };

    render(
      <ReviewRoom
        session={session}
        onApprove={vi.fn()}
        onDiscard={vi.fn()}
      />
    );

    // Debe mostrar "Panel 5/10" y el botón para desplegar "Ver opiniones"
    expect(screen.getByText(/Panel 5\/10/i)).toBeInTheDocument();
    const toggleBtn = screen.getByRole('button', { name: /Ver opiniones/i });
    expect(toggleBtn).toBeInTheDocument();

    // Las opiniones individuales de las personas deben estar plegadas inicialmente
    expect(screen.queryByText('Buen mensaje inicial')).not.toBeInTheDocument();

    // Al pulsar "Ver opiniones" se despliegan
    fireEvent.click(toggleBtn);
    expect(screen.getByText('Buen mensaje inicial')).toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/901'));
  });
});
