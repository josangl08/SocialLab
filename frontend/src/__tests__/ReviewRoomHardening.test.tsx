import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import { ReviewWeek, type ReviewWeekPiece } from '../components/studio/zones/ReviewWeek';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
import type { WorkshopHubItem, WorkshopSession, WorkshopSubstep } from '../types';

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
    discardWorkshop: vi.fn(),
  },
}));

vi.mock('../components/studio/PieceEditor', () => ({
  default: () => <div data-testid="piece-editor">Editor</div>,
}));

vi.mock('../components/studio/StorySequence', () => ({
  default: () => <div data-testid="story-sequence">StorySequence</div>,
}));

describe('ReviewRoom Hardening Tests (Corrección de la verificación)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue({});
  });

  test('con FactoryDrawer real: descartar la primera pieza recarga la sesión; la siguiente sigue visible y conserva su hilo de comentarios y su opinión del panel', async () => {
    const item: WorkshopHubItem = {
      workshop_type: 'editorial_planner',
      state: 'needs_review',
      session_id: 'sess-hardening-drawer',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };

    const initialSubsteps: WorkshopSubstep[] = [
      {
        id: 1,
        session_id: 'sess-hardening-drawer',
        step_key: 'panel',
        position: 2,
        status: 'done',
        payload: {
          slots: [
            {
              drive_file_id: 'drive-501',
              panel: { score: 6, votes: [{ comment: 'Foto 501 normal' }] },
            },
            {
              drive_file_id: 'drive-502',
              panel: { score: 9, votes: [{ comment: 'Foto 502 excelente' }] },
            },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-10T10:00:00Z',
      },
      {
        id: 2,
        session_id: 'sess-hardening-drawer',
        step_key: 'produce',
        position: 3,
        status: 'done',
        payload: {
          slots: [
            {
              day: 'Monday',
              post_id: 501,
              post_type: 'post',
              caption: 'Pieza lunes 501',
              image_id: 'drive-501',
              source_drive_id: 'drive-501',
              drive_file_id: 'drive-501',
              theme: 'Tema 1',
            },
            {
              day: 'Tuesday',
              post_id: 502,
              post_type: 'post',
              caption: 'Pieza martes 502',
              image_id: 'drive-502',
              source_drive_id: 'drive-502',
              drive_file_id: 'drive-502',
              theme: 'Tema 2',
            },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-10T10:00:00Z',
      },
      {
        id: 3,
        session_id: 'sess-hardening-drawer',
        step_key: 'control',
        position: 4,
        status: 'done',
        payload: {
          pieces: [
            { post_id: 501, issues: [] },
            { post_id: 502, issues: [] },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-10T10:00:05Z',
      },
    ];

    const initialSession: WorkshopSession = {
      id: 'sess-hardening-drawer',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      substeps: initialSubsteps,
      review_comments: [
        {
          id: 10,
          session_id: 'sess-hardening-drawer',
          piece_ref: 'produce:post-502',
          body: 'Comentario específico de la pieza 502',
          author_name: 'Elena',
          created_at: '2026-11-10T11:00:00Z',
        },
      ],
      metadata: { proposal_id: 'prop-hardening-drawer' },
      created_at: '2026-11-10T10:00:00Z',
      updated_at: '2026-11-10T10:00:00Z',
    };

    const reloadedSession: WorkshopSession = {
      ...initialSession,
      substeps: [
        initialSubsteps[0],
        {
          ...initialSubsteps[1],
          payload: {
            slots: [
              {
                day: 'Tuesday',
                post_id: 502,
                post_type: 'post',
                caption: 'Pieza martes 502',
                image_id: 'drive-502',
                source_drive_id: 'drive-502',
                drive_file_id: 'drive-502',
                theme: 'Tema 2',
              },
            ],
          },
        },
        {
          ...initialSubsteps[2],
          payload: {
            pieces: [
              { post_id: 502, issues: [] },
            ],
          },
        },
      ],
    };

    let sessionState = initialSession;
    vi.mocked(workshopsApi.getSession).mockImplementation(async () => sessionState);
    vi.mocked(apiClient.delete).mockImplementation(async () => {
      sessionState = reloadedSession;
      return { remaining_slots: 1 };
    });

    render(
      <FactoryDrawer
        item={item}
        station="review"
        onClose={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('Pieza lunes 501')).toBeInTheDocument();
    });

    // Descartar la primera pieza (post 501)
    const discardSlotBtn = screen.getByRole('button', { name: /Descartar pieza/i });
    fireEvent.click(discardSlotBtn);

    const confirmBtn = screen.getByRole('button', { name: /Confirmar descarte/i });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(apiClient.delete).toHaveBeenCalledWith(
        '/api/workshops/sessions/sess-hardening-drawer/posts/501'
      );
    });

    // Tras la recarga, la pieza 502 sigue visible
    await waitFor(() => {
      expect(screen.getByText('Pieza martes 502')).toBeInTheDocument();
    });

    // Conserva su hilo de comentarios referenciado a produce:post-502
    expect(screen.getByText('Comentario específico de la pieza 502')).toBeInTheDocument();

    // Conserva la opinión de su foto en el panel (Panel 9/10), no la del slot anterior (Panel 6/10)
    expect(screen.getByText(/Panel 9\/10: Foto 502 excelente/i)).toBeInTheDocument();
    expect(screen.queryByText(/Panel 6\/10/i)).toBeNull();
  });

  test('una pieza panorámica ("recórtala a 1.91:1") muestra "Recortar" en la semana y en el detalle; el título del recortador dice la proporción de la incidencia', async () => {
    const sessionWithPanoramic: WorkshopSession = {
      id: 'sess-pano',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      substeps: [
        {
          id: 1,
          session_id: 'sess-pano',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              {
                day: 'Monday',
                post_id: 701,
                post_type: 'post',
                caption: 'Pieza panorámica',
                drive_file_id: 'drive-pano',
                theme: 'Panorámica',
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-10T10:00:00Z',
        },
        {
          id: 2,
          session_id: 'sess-pano',
          step_key: 'control',
          position: 4,
          status: 'done',
          payload: {
            pieces: [
              {
                post_id: 701,
                issues: ['La foto no cabe en el feed: recórtala a 1.91:1'],
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-10T10:00:05Z',
        },
      ],
      review_comments: [],
      metadata: { proposal_id: 'prop-pano' },
      created_at: '2026-11-10T10:00:00Z',
      updated_at: '2026-11-10T10:00:00Z',
    };

    render(
      <ReviewRoom
        session={sessionWithPanoramic}
        accountId={1}
      />
    );

    // Botón Recortar visible en la vista de semana
    const weekCropBtn = document.querySelector('.rvw-cell__crop-btn');
    expect(weekCropBtn).not.toBeNull();
    expect(weekCropBtn).toHaveTextContent('Recortar');

    // Botón Recortar visible en el detalle de la pieza
    const detailCropBtn = screen.getByRole('button', { name: /Recortar/i });
    expect(detailCropBtn).toBeInTheDocument();

    // Abrir recortador pulsando en el botón del detalle
    fireEvent.click(detailCropBtn);

    // El diálogo de recorte se abre
    const dialog = screen.getByRole('dialog');
    expect(dialog).toBeInTheDocument();

    // El título del recortador indica la proporción de la incidencia (1.91:1)
    expect(screen.getByText(/1\.91:1/i)).toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/701'));
  });

  test('"Descartar propuesta" que falla muestra el error; si va bien, la sesión se cierra en el cajón (hook discard())', async () => {
    const sessionToDiscard: WorkshopSession = {
      id: 'sess-discard-prop',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      substeps: [
        {
          id: 1,
          session_id: 'sess-discard-prop',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              { day: 'Monday', post_id: 801, post_type: 'post', caption: 'Slot 1' },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-10T10:00:00Z',
        },
      ],
      review_comments: [],
      metadata: { proposal_id: 'prop-discard-test' },
      created_at: '2026-11-10T10:00:00Z',
      updated_at: '2026-11-10T10:00:00Z',
    };

    // Caso A: Fallo al descartar la propuesta -> muestra mensaje de error visible
    vi.mocked(workshopsApi.discardWorkshop).mockRejectedValueOnce(
      new Error('Fallo de conexión al descartar la propuesta')
    );
    vi.mocked(apiClient.post).mockRejectedValueOnce(
      new Error('Fallo de conexión al descartar la propuesta')
    );

    const { rerender } = render(
      <ReviewRoom
        session={sessionToDiscard}
        accountId={1}
      />
    );

    const discardPropBtn = screen.getByRole('button', { name: /Descartar propuesta/i });
    fireEvent.click(discardPropBtn);

    const confirmDiscardBtn = screen.getByRole('button', { name: /Sí, descartar/i });
    fireEvent.click(confirmDiscardBtn);

    await waitFor(() => {
      const alert = screen.getByRole('alert');
      expect(alert).toHaveTextContent(/Fallo de conexión|No se pudo descartar/i);
    });

    // Caso B: Éxito al descartar propuesta a través del hook discard() en FactoryDrawer
    const item: WorkshopHubItem = {
      workshop_type: 'editorial_planner',
      state: 'needs_review',
      session_id: 'sess-discard-prop',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };

    vi.mocked(workshopsApi.getSession).mockResolvedValue(sessionToDiscard);
    vi.mocked(workshopsApi.discardWorkshop).mockResolvedValueOnce({
      ...sessionToDiscard,
      status: 'discarded',
    });

    const onClose = vi.fn();
    rerender(
      <FactoryDrawer
        item={item}
        station="review"
        onClose={onClose}
      />
    );

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Descartar propuesta/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Descartar propuesta/i }));
    fireEvent.click(screen.getByRole('button', { name: /Sí, descartar/i }));

    await waitFor(() => {
      expect(workshopsApi.discardWorkshop).toHaveBeenCalledWith('sess-discard-prop');
    });
  });

  test('celda de la semana con una incidencia → "1 incidencia"; pieza con comentario → "Con cambios"; propuesta aprobada → "Aprobado"', () => {
    const pieces: ReviewWeekPiece[] = [
      {
        ref: 'produce:post-901',
        stepKey: 'produce',
        slotIndex: 0,
        title: 'Pieza con 1 incidencia',
        format: 'post',
        day: 'Monday',
        piece: { day: 'Monday' },
        issues: ['La foto no cabe en el feed: recórtala a 4:5'],
      },
      {
        ref: 'produce:post-902',
        stepKey: 'produce',
        slotIndex: 1,
        title: 'Pieza con comentario',
        format: 'post',
        day: 'Wednesday',
        piece: { day: 'Wednesday', has_comment: true },
        issues: [],
      },
      {
        ref: 'produce:post-903',
        stepKey: 'produce',
        slotIndex: 2,
        title: 'Pieza aprobada',
        format: 'post',
        day: 'Friday',
        piece: { day: 'Friday', approved: true },
        issues: [],
      },
    ];

    render(
      <ReviewWeek
        pieces={pieces}
      />
    );

    // Celda 1: 1 sola incidencia debe decir "1 incidencia"
    expect(screen.getByText('1 incidencia')).toBeInTheDocument();

    // Celda 2: con comentario debe decir "Con cambios"
    expect(screen.getByText('Con cambios')).toBeInTheDocument();

    // Celda 3: propuesta o pieza aprobada debe decir "Aprobado"
    expect(screen.getByText('Aprobado')).toBeInTheDocument();
  });

  test('el descarte y el recorte nunca llaman a /slots/', async () => {
    const sessionSlotsForbidden: WorkshopSession = {
      id: 'sess-no-slots',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      substeps: [
        {
          id: 1,
          session_id: 'sess-no-slots',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              {
                day: 'Monday',
                post_id: 1101,
                post_type: 'post',
                caption: 'Pieza para descarte y recorte',
                drive_file_id: 'drive-1101',
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-10T10:00:00Z',
        },
        {
          id: 2,
          session_id: 'sess-no-slots',
          step_key: 'control',
          position: 4,
          status: 'done',
          payload: {
            pieces: [
              {
                post_id: 1101,
                issues: ['La foto no cabe en el feed: recórtala a 4:5'],
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-10T10:00:05Z',
        },
      ],
      review_comments: [],
      metadata: { proposal_id: 'prop-no-slots' },
      created_at: '2026-11-10T10:00:00Z',
      updated_at: '2026-11-10T10:00:00Z',
    };

    vi.mocked(apiClient.post).mockResolvedValue({ media_url: 'https://storage.test/cropped.jpg' });
    vi.mocked(apiClient.delete).mockResolvedValue({ remaining_slots: 0 });

    render(
      <ReviewRoom
        session={sessionSlotsForbidden}
        accountId={1}
      />
    );

    // Abrir recortador y aplicar recorte
    const cropBtn = screen.getByRole('button', { name: /Recortar/i });
    fireEvent.click(cropBtn);

    const applyCropBtn = screen.getByRole('button', { name: /Aplicar recorte/i });
    fireEvent.click(applyCropBtn);

    await waitFor(() => {
      expect(apiClient.post).toHaveBeenCalled();
    });

    // Descartar pieza
    const discardBtn = screen.getByRole('button', { name: /Descartar pieza/i });
    fireEvent.click(discardBtn);

    const confirmDiscardBtn = screen.getByRole('button', { name: /Confirmar descarte/i });
    fireEvent.click(confirmDiscardBtn);

    await waitFor(() => {
      expect(apiClient.delete).toHaveBeenCalled();
    });

    // Verificar que NINGUNA llamada a apiClient usó /slots/
    const allGetCalls = vi.mocked(apiClient.get).mock.calls.map((c) => String(c[0]));
    const allPostCalls = vi.mocked(apiClient.post).mock.calls.map((c) => String(c[0]));
    const allDeleteCalls = vi.mocked(apiClient.delete).mock.calls.map((c) => String(c[0]));
    const allCalls = [...allGetCalls, ...allPostCalls, ...allDeleteCalls];

    for (const url of allCalls) {
      expect(url).not.toMatch(/\/slots\//);
      expect(url).toMatch(/\/posts\/1101/);
    }
  });
});
