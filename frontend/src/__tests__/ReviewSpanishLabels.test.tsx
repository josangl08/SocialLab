import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { ReviewWeek } from '../components/studio/zones/ReviewWeek';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { workshopsApi } from '../api/workshops';
import { apiClient } from '../api/client';
import type { ReviewWeekPiece } from '../components/studio/zones/ReviewWeek';
import type { WorkshopHubItem, WorkshopSession } from '../types';

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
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

describe('ReviewSpanishLabels Tests (Spanish badges, date labels, Destination discard)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue({});
  });

  test('las insignias de formato de la semana y del detalle dicen "Post", "Carrusel", "Reel" y "Story" (nunca en minúsculas inglesas)', async () => {
    const pieces: ReviewWeekPiece[] = [
      {
        ref: 'produce:post-101',
        title: 'lun, 16 nov · Post 1',
        format: 'post',
        caption: 'Caption 1',
        day: 'Monday',
        slotIndex: 0,
        postId: 101,
        issues: [],
        stepKey: 'produce',
        piece: {},
      },
      {
        ref: 'produce:post-102',
        title: 'mar, 17 nov · Carrusel 2',
        format: 'carousel',
        caption: 'Caption 2',
        day: 'Tuesday',
        slotIndex: 1,
        postId: 102,
        issues: [],
        stepKey: 'produce',
        piece: {},
      },
      {
        ref: 'produce:post-103',
        title: 'mié, 18 nov · Reel 3',
        format: 'reel',
        caption: 'Caption 3',
        day: 'Wednesday',
        slotIndex: 2,
        postId: 103,
        issues: [],
        stepKey: 'produce',
        piece: {},
      },
      {
        ref: 'produce:post-104',
        title: 'jue, 19 nov · Story 4',
        format: 'story',
        caption: 'Caption 4',
        day: 'Thursday',
        slotIndex: 3,
        postId: 104,
        issues: [],
        stepKey: 'produce',
        piece: {},
      },
    ];

    render(
      <ReviewWeek
        pieces={pieces}
        selectedRef="produce:post-102"
        onSelectPiece={vi.fn()}
      />
    );

    // En las celdas de la semana, las insignias deben estar en español capitalizado
    expect(screen.getByText('Post')).toBeInTheDocument();
    expect(screen.getByText('Carrusel')).toBeInTheDocument();
    expect(screen.getByText('Reel')).toBeInTheDocument();
    expect(screen.getByText('Story')).toBeInTheDocument();

    // No deben existir insignias con el término en minúsculas inglés
    expect(screen.queryByText('carousel')).not.toBeInTheDocument();

    // Renderizar ahora en ReviewRoom para comprobar la insignia del detalle
    const session: WorkshopSession = {
      id: 'sess-spanish-format',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      metadata: { proposal_id: 'prop-spanish-1' },
      substeps: [
        {
          id: 1,
          session_id: 'sess-spanish-format',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              {
                day: 'Tuesday',
                post_id: 102,
                post_type: 'carousel',
                theme: 'Carrusel de prueba',
                caption: 'Texto del carrusel',
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
        {
          id: 2,
          session_id: 'sess-spanish-format',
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

    // En el detalle de la pieza seleccionada (carrusel), la insignia de formato debe ser "Carrusel" y no "carousel"
    const badges = screen.getAllByText('Carrusel');
    expect(badges.length).toBeGreaterThanOrEqual(2); // Una en la rejilla y una en el detalle
    expect(screen.queryByText('carousel')).not.toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/102'));
  });

  test('el alt de la miniatura de cada celda y los aria-label usan el día en español con fecha ("lun, 16 nov · …"), nunca "Monday"', async () => {
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path.includes('/api/posts/201')) {
        return {
          id: 201,
          account_id: 1,
          user_id: 'u1',
          status: 'draft',
          post_type: 'post',
          scheduled_at: '2026-11-16T18:00:00Z',
          content: 'Caption lunes',
          drive_file_id: 'drive-201',
        };
      }
      return {};
    });

    const session: WorkshopSession = {
      id: 'sess-spanish-dates',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      metadata: { proposal_id: 'prop-dates-1' },
      substeps: [
        {
          id: 1,
          session_id: 'sess-spanish-dates',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              {
                day: 'Monday',
                post_id: 201,
                post_type: 'post',
                theme: 'Sabores de temporada',
                caption: 'Caption lunes',
                drive_file_id: 'drive-201',
                image_id: 'drive-201',
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-13T10:00:00Z',
        },
        {
          id: 2,
          session_id: 'sess-spanish-dates',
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

    // El alt de la miniatura debe tener la fecha formateada en español
    const thumbImg = screen.getByRole('img', { name: /lun.*16.*nov/i });
    expect(thumbImg).toBeInTheDocument();
    expect(thumbImg.getAttribute('alt')).not.toContain('Monday');

    // Los aria-label de la pieza, panel de revisión y comentario deben usar el título en español
    expect(screen.getByRole('article', { name: /Pieza.*lun.*16.*nov/i })).toBeInTheDocument();
    expect(screen.getByRole('complementary', { name: /Revisión de.*lun.*16.*nov/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/Comentario sobre.*lun.*16.*nov/i)).toBeInTheDocument();

    expect(screen.queryByLabelText(/Monday/i)).not.toBeInTheDocument();
  });

  test('con FactoryDrawer real y una sesión ready en Destino: hay "Descartar sesión", pide confirmación y cancelar no descarta; con sesión cerrada no aparece', async () => {
    const item: WorkshopHubItem = {
      workshop_type: 'editorial_planner',
      state: 'ready',
      session_id: 'sess-dest-discard',
      stored_count: 0,
      summary: 'Listo para Destino',
      queue_count: 0,
      autorun: false,
    };

    const readySession: WorkshopSession = {
      id: 'sess-dest-discard',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'destination',
      status: 'ready',
      trigger: 'manual',
      input: {},
      metadata: {},
      substeps: [],
      created_at: '2026-11-13T10:00:00Z',
      updated_at: '2026-11-13T10:00:00Z',
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(readySession);

    const { rerender } = render(
      <FactoryDrawer
        item={item}
        onClose={vi.fn()}
        station="destination"
      />
    );

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Destino' })).toBeInTheDocument();
    });

    // En Destino debe haber un botón "Descartar sesión"
    const discardBtn = screen.getByRole('button', { name: /Descartar sesión/i });
    expect(discardBtn).toBeInTheDocument();

    // Al pulsarlo, debe pedir confirmación con el texto exacto de DestinationZone
    fireEvent.click(discardBtn);
    expect(screen.getByText(/¿Seguro que deseas descartar esta sesión\?/i)).toBeInTheDocument();

    // Cancelar no descarta
    const cancelBtn = screen.getByRole('button', { name: /Cancelar/i });
    fireEvent.click(cancelBtn);
    expect(workshopsApi.discardWorkshop).not.toHaveBeenCalled();

    // Confirmar sí descarta
    fireEvent.click(screen.getByRole('button', { name: /Descartar sesión/i }));
    const confirmBtn = screen.getByRole('button', { name: /Sí, descartar/i });
    fireEvent.click(confirmBtn);
    await waitFor(() => expect(workshopsApi.discardWorkshop).toHaveBeenCalledWith('sess-dest-discard'));

    // Con sesión cerrada (stored), "Descartar sesión" no debe aparecer
    const storedSession: WorkshopSession = {
      ...readySession,
      status: 'stored',
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(storedSession);

    rerender(
      <FactoryDrawer
        item={{ ...item, state: 'idle', session_id: undefined }}
        onClose={vi.fn()}
        station="destination"
      />
    );

    await waitFor(() => {
      expect(screen.queryByRole('button', { name: /Descartar sesión/i })).not.toBeInTheDocument();
    });
  });
});
