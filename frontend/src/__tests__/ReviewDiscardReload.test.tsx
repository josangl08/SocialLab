import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import { apiClient } from '../api/client';
import type { WorkshopSession } from '../types';

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    putForm: vi.fn(),
    delete: vi.fn(),
    getUrl: (path: string) => path,
  },
}));

vi.mock('../components/studio/PieceEditor', () => ({
  default: () => <div data-testid="piece-editor">Editor</div>,
}));

vi.mock('../components/studio/StorySequence', () => ({
  default: () => <div data-testid="story-sequence">StorySequence</div>,
}));

describe('ReviewRoom Discard Piece: Reload and Error Handling', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  const sessionFixture: WorkshopSession = {
    id: 'sess-discard-reload',
    account_id: 1,
    workshop_type: 'editorial_planner',
    stage: 'review',
    status: 'review',
    trigger: 'manual',
    input: {},
    substeps: [
      {
        id: 1,
        session_id: 'sess-discard-reload',
        step_key: 'produce',
        position: 3,
        status: 'done',
        payload: {
          slots: [
            {
              day: 'Monday',
              post_id: 501,
              post_type: 'post',
              caption: 'Pieza lunes a descartar',
              drive_file_id: 'drive-501',
              theme: 'Tema 1',
            },
            {
              day: 'Wednesday',
              post_id: 502,
              post_type: 'post',
              caption: 'Pieza miércoles a conservar',
              drive_file_id: 'drive-502',
              theme: 'Tema 2',
            },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-10T10:00:00Z',
      },
      {
        id: 2,
        session_id: 'sess-discard-reload',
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
    ],
    review_comments: [],
    metadata: { proposal_id: 'prop-reload-123' },
    created_at: '2026-11-10T10:00:00Z',
    updated_at: '2026-11-10T10:00:00Z',
  };

  test('tras confirmar descarte se llama por post_id y se recarga la sesión para que la pieza no reaparezca', async () => {
    vi.mocked(apiClient.delete).mockResolvedValueOnce({ remaining_slots: 1 });
    const onReloadSession = vi.fn();

    render(
      <ReviewRoom
        session={sessionFixture}
        accountId={1}
        onReloadSession={onReloadSession}
      />
    );

    // Seleccionar y pulsar "Descartar pieza"
    const discardBtn = screen.getByRole('button', { name: /Descartar pieza/i });
    fireEvent.click(discardBtn);

    // Debe mostrar la confirmación
    const confirmBtn = screen.getByRole('button', { name: /Confirmar descarte/i });
    fireEvent.click(confirmBtn);

    // Debe llamar al endpoint con post_id 501 (no con el índice de slot 0)
    await waitFor(() => {
      expect(apiClient.delete).toHaveBeenCalledWith(
        '/api/workshops/sessions/sess-discard-reload/posts/501'
      );
    });

    // Debe solicitar la recarga de la sesión a través de onReloadSession
    await waitFor(() => {
      expect(onReloadSession).toHaveBeenCalled();
    });
  });

  test('un fallo del descarte en backend (error HTTP o de red) se muestra al usuario en la UI', async () => {
    vi.mocked(apiClient.delete).mockRejectedValueOnce(new Error('Fallo al eliminar el borrador en base de datos'));
    const onReloadSession = vi.fn();

    render(
      <ReviewRoom
        session={sessionFixture}
        accountId={1}
        onReloadSession={onReloadSession}
      />
    );

    const discardBtn = screen.getByRole('button', { name: /Descartar pieza/i });
    fireEvent.click(discardBtn);

    const confirmBtn = screen.getByRole('button', { name: /Confirmar descarte/i });
    fireEvent.click(confirmBtn);

    // Debe llamar a DELETE por post_id
    await waitFor(() => {
      expect(apiClient.delete).toHaveBeenCalledWith(
        '/api/workshops/sessions/sess-discard-reload/posts/501'
      );
    });

    // NO debe llamar a onReloadSession tras error
    expect(onReloadSession).not.toHaveBeenCalled();

    // El error no se traga silenciosamente: se muestra al usuario en la UI
    await waitFor(() => {
      const errorMsg = screen.getByText(/no se pudo descartar|fallo al eliminar/i);
      expect(errorMsg).toBeInTheDocument();
    });
  });
});
