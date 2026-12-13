import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { FactoryDrawer } from '../components/studio/FactoryDrawer';
import { apiClient } from '../api/client';
import { workshopsApi } from '../api/workshops';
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
    discardWorkshop: vi.fn(),
  },
}));

vi.mock('../components/studio/PieceEditor', () => ({
  default: () => <div data-testid="piece-editor">Editor</div>,
}));

vi.mock('../components/studio/StorySequence', () => ({
  default: () => <div data-testid="story-sequence">StorySequence</div>,
}));

vi.mock('../components/studio/zones/ReviewRoom', () => ({
  ReviewRoom: () => <div data-testid="review-room">ReviewRoom Mock</div>,
}));

describe('Review Discard and Crop Actions', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  const mockSession: WorkshopSession = {
    id: 'sess-discard-crop',
    account_id: 1,
    workshop_type: 'editorial_planner',
    stage: 'review',
    status: 'review',
    trigger: 'manual',
    input: {},
    substeps: [
      {
        id: 1,
        session_id: 'sess-discard-crop',
        step_key: 'produce',
        position: 3,
        status: 'done',
        payload: {
          slots: [
            {
              day: 'Monday',
              post_id: 501,
              post_type: 'post',
              caption: 'Caption slot 1 sin incidencias',
              drive_file_id: 'drive-ok',
            },
            {
              day: 'Tuesday',
              post_id: 502,
              post_type: 'post',
              caption: 'Caption slot 2 con incidencia tamaño',
              drive_file_id: 'drive-tall',
            },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-10T10:00:00Z',
      },
      {
        id: 2,
        session_id: 'sess-discard-crop',
        step_key: 'control',
        position: 4,
        status: 'done',
        payload: {
          pieces: [
            { post_id: 501, issues: [] },
            { post_id: 502, issues: ['Foto fuera de proporción para el feed (requiere 4:5)'] },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-10T10:00:05Z',
      },
    ],
    review_comments: [],
    metadata: { proposal_id: 'prop-123' },
    created_at: '2026-11-10T10:00:00Z',
    updated_at: '2026-11-10T10:00:00Z',
  };

  test('en fase de revisión, el botón Descartar al final del cajón (footer) desaparece', async () => {
    const item: WorkshopHubItem = {
      workshop_type: 'editorial_planner',
      state: 'needs_review',
      session_id: 'sess-discard-crop',
      queue_count: 0,
      stored_count: 0,
      autorun: false,
    };
    vi.mocked(workshopsApi.getSession).mockResolvedValue(mockSession);

    render(
      <FactoryDrawer
        item={item}
        station="review"
        onClose={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByTestId('review-room')).toBeInTheDocument();
    });

    // En revisión, el botón Descartar del pie del cajón NO debe mostrarse (se traslada a la Sala de Revisión)
    const footerDiscardBtn = document.querySelector('.factory-drawer__footer button');
    expect(footerDiscardBtn).toBeNull();
  });
});

describe('ReviewRoom Discard and Crop Real Component Actions', () => {
  // En este bloque testeamos el componente real ReviewRoom
  const ActualReviewRoom = vi.importActual<typeof import('../components/studio/zones/ReviewRoom')>(
    '../components/studio/zones/ReviewRoom'
  );

  let RealReviewRoom: typeof import('../components/studio/zones/ReviewRoom').ReviewRoom;

  beforeEach(async () => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue({});
    const mod = await ActualReviewRoom;
    RealReviewRoom = mod.ReviewRoom;
  });

  const sessionWithIssues: WorkshopSession = {
    id: 'sess-discard-crop-real',
    account_id: 1,
    workshop_type: 'editorial_planner',
    stage: 'review',
    status: 'review',
    trigger: 'manual',
    input: {},
    substeps: [
      {
        id: 1,
        session_id: 'sess-discard-crop-real',
        step_key: 'produce',
        position: 3,
        status: 'done',
        payload: {
          slots: [
            {
              day: 'Monday',
              post_id: 501,
              post_type: 'post',
              caption: 'Caption slot 1 sin incidencias',
              drive_file_id: 'drive-ok',
            },
            {
              day: 'Tuesday',
              post_id: 502,
              post_type: 'post',
              caption: 'Caption slot 2 con incidencia tamaño',
              drive_file_id: 'drive-tall',
            },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-10T10:00:00Z',
      },
      {
        id: 2,
        session_id: 'sess-discard-crop-real',
        step_key: 'control',
        position: 4,
        status: 'done',
        payload: {
          pieces: [
            { post_id: 501, issues: [] },
            { post_id: 502, issues: ['Foto fuera de proporción para el feed (requiere 4:5)'] },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-10T10:00:05Z',
      },
    ],
    review_comments: [],
    metadata: { proposal_id: 'prop-123' },
    created_at: '2026-11-10T10:00:00Z',
    updated_at: '2026-11-10T10:00:00Z',
  };

  test('Descartar propuesta se sitúa junto a "Aprobar y pasar a Destino" y pide confirmación', async () => {
    render(
      <RealReviewRoom
        session={sessionWithIssues}
        accountId={1}
        onApprove={vi.fn()}
      />
    );

    // Botón Descartar en la cabecera de la propuesta, junto a Aprobar y pasar a Destino
    const discardProposalBtn = screen.getByRole('button', { name: /Descartar propuesta|Descartar todo/i });
    expect(discardProposalBtn).toBeInTheDocument();

    // Al pulsar pide confirmación
    fireEvent.click(discardProposalBtn);
    const confirmPrompt = screen.getByText(/¿Descartar esta propuesta|¿Seguro que deseas descartar la propuesta/i);
    expect(confirmPrompt).toBeInTheDocument();

    // Si cancela, no llama al descarte
    const cancelBtn = screen.getByRole('button', { name: /Cancelar/i });
    fireEvent.click(cancelBtn);
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/502'));
  });

  test('cada slot tiene un botón Descartar junto a Aprobar/Cambios que pide confirmación y llama a DELETE', async () => {
    vi.mocked(apiClient.delete).mockResolvedValueOnce({ remaining_slots: 1 });

    render(
      <RealReviewRoom
        session={sessionWithIssues}
        accountId={1}
      />
    );

    // Botón para descartar el slot individual
    const discardSlotBtns = screen.getAllByRole('button', { name: /Descartar pieza|Descartar slot|Descartar publicación/i });
    expect(discardSlotBtns.length).toBeGreaterThan(0);

    // Pulsar sobre el primer slot pide confirmación
    fireEvent.click(discardSlotBtns[0]);
    expect(screen.getByText(/¿Descartar esta publicación|¿Eliminar este slot/i)).toBeInTheDocument();

    // Confirmar descarte
    const confirmBtn = screen.getByRole('button', { name: /Confirmar descarte|Sí, descartar/i });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(apiClient.delete).toHaveBeenCalledWith(
        expect.stringMatching(/\/api\/workshops\/sessions\/sess-discard-crop-real\/posts\/501/)
      );
    });
  });

  test('botón "Recortar" aparece ÚNICAMENTE en slots con incidencia de tamaño', async () => {
    render(
      <RealReviewRoom
        session={sessionWithIssues}
        accountId={1}
      />
    );

    // El slot 1 no tiene incidencia de tamaño -> no muestra Recortar
    // El slot 2 sí tiene incidencia de tamaño -> sí muestra Recortar
    const cropButtons = screen.queryAllByRole('button', { name: /Recortar/i });
    expect(cropButtons).toHaveLength(1);
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/502'));
  });

  test('pulsar "Recortar" abre la interfaz de recorte con vista previa y encuadre', async () => {
    render(
      <RealReviewRoom
        session={sessionWithIssues}
        accountId={1}
      />
    );

    const cropBtn = screen.getByRole('button', { name: /Recortar/i });
    fireEvent.click(cropBtn);

    // Debe abrir el diálogo o vista de recorte
    expect(screen.getByRole('region', { name: /Recortar foto|Ajustar encuadre/i })).toBeInTheDocument();
    // Ofrece opciones de encuadre (arriba, centro, abajo o ajuste)
    expect(screen.getByRole('button', { name: /Aplicar recorte|Aceptar recorte/i })).toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/502'));
  });
});
