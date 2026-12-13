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

describe('ReviewPieceApproval Tests (Piece by piece approval, counter, confirmation)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue({});
  });

  const makeSession = (approvedList: number[] = []): WorkshopSession => ({
    id: 'sess-approval-1',
    account_id: 1,
    workshop_type: 'editorial_planner',
    stage: 'review',
    status: 'review',
    trigger: 'manual',
    input: {},
    metadata: {
      proposal_id: 'prop-appr-1',
      review_approved: approvedList,
    },
    substeps: [
      {
        id: 1,
        session_id: 'sess-approval-1',
        step_key: 'produce',
        position: 3,
        status: 'done',
        payload: {
          slots: [
            {
              day: 'Monday',
              post_id: 101,
              post_type: 'post',
              theme: 'Pieza Lunes',
              caption: 'Caption 1',
            },
            {
              day: 'Wednesday',
              post_id: 102,
              post_type: 'carousel',
              theme: 'Pieza Miércoles',
              caption: 'Caption 2',
            },
          ],
        },
        decision_ids: [],
        created_at: '2026-11-13T10:00:00Z',
      },
      {
        id: 2,
        session_id: 'sess-approval-1',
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
  });

  test('"Aprobar" de una pieza llama a la ruta de esa pieza y nunca a onApprove; la celda pasa a "Aprobado" y el botón a "Quitar aprobación"', async () => {
    const onApprove = vi.fn();
    vi.mocked(apiClient.post).mockResolvedValue({ approved: true, post_id: 101 });
    vi.mocked(apiClient.delete).mockResolvedValue({ approved: false, post_id: 101 });

    const session = makeSession([]);

    render(
      <ReviewRoom
        session={session}
        onApprove={onApprove}
        onDiscard={vi.fn()}
      />
    );

    // Botón Aprobar de la pieza seleccionada (101)
    const approveBtn = screen.getByRole('button', { name: /^Aprobar$/i });
    expect(approveBtn).toBeInTheDocument();

    fireEvent.click(approveBtn);

    // Debe llamar al endpoint por pieza (/review/pieces/101/approve)
    await waitFor(() => {
      expect(apiClient.post).toHaveBeenCalledWith(
        expect.stringContaining('/review/pieces/101/approve'),
        expect.anything()
      );
    });

    // NUNCA debe haber llamado a la aprobación de la propuesta completa
    expect(onApprove).not.toHaveBeenCalled();

    // El botón debe cambiar a "Quitar aprobación"
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Quitar aprobación/i })).toBeInTheDocument();
    });

    // La celda de la pieza debe reflejar estado "Aprobado"
    expect(screen.getByText('Aprobado')).toBeInTheDocument();

    // Pulsar "Quitar aprobación" debe llamar a DELETE /review/pieces/101/approve
    const unapproveBtn = screen.getByRole('button', { name: /Quitar aprobación/i });
    fireEvent.click(unapproveBtn);

    await waitFor(() => {
      expect(apiClient.delete).toHaveBeenCalledWith(
        expect.stringContaining('/review/pieces/101/approve')
      );
    });
  });

  test('junto a "Aprobar y pasar a Destino" se lee "N de M aprobadas"; con todas aprobadas aprueba directamente; si faltan, pide confirmación', async () => {
    const onApprove = vi.fn();
    // 1 de 2 aprobadas inicialmente
    const session = makeSession([101]);

    const { rerender } = render(
      <ReviewRoom
        session={session}
        onApprove={onApprove}
        onDiscard={vi.fn()}
      />
    );

    // Debe mostrar contador "1 de 2 aprobadas"
    expect(screen.getByText(/1 de 2 aprobadas/i)).toBeInTheDocument();

    // Al pulsar "Aprobar y pasar a Destino" faltando 1 pieza por aprobar, debe pedir confirmación
    const submitBtn = screen.getByRole('button', { name: /Aprobar y pasar a Destino/i });
    fireEvent.click(submitBtn);

    // No debe llamar a onApprove inmediatamente
    expect(onApprove).not.toHaveBeenCalled();

    // Debe mostrar diálogo de confirmación con concordancia singular ("la 1 restante")
    expect(screen.getByText(/Aprobar también la 1 restante|Aprobar también la restante/i)).toBeInTheDocument();

    // Cancelar no aprueba
    const cancelBtn = screen.getByRole('button', { name: /Cancelar/i });
    fireEvent.click(cancelBtn);
    expect(onApprove).not.toHaveBeenCalled();

    // Confirmar sí aprueba
    fireEvent.click(screen.getByRole('button', { name: /Aprobar y pasar a Destino/i }));
    const confirmBtn = screen.getByRole('button', { name: /Aprobar también|Sí, aprobar|Aprobar de todos modos|Confirmar/i });
    fireEvent.click(confirmBtn);
    expect(onApprove).toHaveBeenCalled();

    // Ahora simular que ambas piezas están aprobadas (2 de 2)
    onApprove.mockClear();
    const fullyApprovedSession = makeSession([101, 102]);
    rerender(
      <ReviewRoom
        session={fullyApprovedSession}
        onApprove={onApprove}
        onDiscard={vi.fn()}
      />
    );

    expect(screen.getByText(/2 de 2 aprobadas/i)).toBeInTheDocument();
    const submitBtnAll = screen.getByRole('button', { name: /Aprobar y pasar a Destino/i });
    fireEvent.click(submitBtnAll);

    // Con todas aprobadas, aprueba directamente sin confirmación de restantes
    expect(onApprove).toHaveBeenCalled();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/102'));
  });

  test('tras recargar la sesión las aprobaciones se conservan; un fallo de la ruta se muestra y la celda no cambia', async () => {
    vi.mocked(apiClient.post).mockRejectedValue(new Error('Fallo de red al aprobar'));

    const session = makeSession([]);

    render(
      <ReviewRoom
        session={session}
        onApprove={vi.fn()}
        onDiscard={vi.fn()}
      />
    );

    const approveBtn = screen.getByRole('button', { name: /^Aprobar$/i });
    fireEvent.click(approveBtn);

    // Debe mostrar el error en pantalla
    await waitFor(() => {
      expect(screen.getByText(/Fallo de red al aprobar/i)).toBeInTheDocument();
    });

    // La celda no debe haber cambiado a "Aprobado"
    expect(screen.queryByText('Aprobado')).not.toBeInTheDocument();

    // Si la sesión viene con [101] en metadata.review_approved, se conserva como aprobada
    const reloadedSession = makeSession([101]);
    render(
      <ReviewRoom
        session={reloadedSession}
        onApprove={vi.fn()}
        onDiscard={vi.fn()}
      />
    );

    expect(screen.getByRole('button', { name: /Quitar aprobación/i })).toBeInTheDocument();
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith('/api/posts/102'));
  });
});
