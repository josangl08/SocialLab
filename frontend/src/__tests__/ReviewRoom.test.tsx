import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import type { WorkshopSession } from '../types';

vi.mock('../components/studio/PieceEditor', () => ({
  default: ({ caption, saveActions }: any) => (
    <div data-testid="piece-editor">
      <span>Editor de Pieza: {caption}</span>
      {saveActions}
    </div>
  ),
}));

vi.mock('../components/studio/StorySequence', () => ({
  default: ({ sequence }: any) => (
    <div data-testid="story-sequence">
      <span>Secuencia de Stories ({sequence.length} frames)</span>
    </div>
  ),
}));

describe('ReviewRoom Component', () => {
  const mockSession: WorkshopSession = {
    id: 'sess-review-1',
    account_id: 1,
    workshop_type: 'rapid_reaction',
    stage: 'review',
    status: 'review',
    trigger: 'manual',
    input: { topic: 'Noticia de última hora' },
    substeps: [
      {
        id: 9,
        session_id: 'sess-review-1',
        step_key: 'panel',
        position: 2,
        status: 'done',
        payload: {
          best: [
            {
              format: 'post',
              angle: 'Avance IA',
              panel: {
                score: 8,
                votes: [{ comment: 'Buen gancho y claridad' }],
              },
            },
          ],
        },
        decision_ids: [],
        created_at: '2026-10-26T10:00:00Z',
      },
      {
        id: 10,
        session_id: 'sess-review-1',
        step_key: 'piece',
        position: 3,
        status: 'done',
        payload: {
          format: 'post',
          angle: 'Avance IA',
          caption: 'Nuevo avance en IA revoluciona el sector.',
          piece: {
            title: 'Avance IA',
          },
        },
        decision_ids: [201],
        created_at: '2026-10-26T10:00:03Z',
      },
      {
        id: 11,
        session_id: 'sess-review-1',
        step_key: 'control',
        position: 4,
        status: 'done',
        payload: {
          passed: true,
          issues: ['Frase cliché detectada'],
          control: {
            lint: {
              hook: { score: 85 },
            },
          },
        },
        decision_ids: [],
        created_at: '2026-10-26T10:00:05Z',
      },
    ],
    review_comments: [
      {
        id: 50,
        session_id: 'sess-review-1',
        piece_ref: 'piece',
        body: 'Evitar tecnicismos en el cuerpo.',
        rule_id: 99,
        created_at: '2026-10-26T10:01:00Z',
      },
      {
        id: 51,
        session_id: 'sess-review-1',
        piece_ref: 'piece',
        body: 'Revisar ortografía de marcas.',
        rule_id: null,
        created_at: '2026-10-26T10:02:00Z',
      },
    ],
    metadata: {},
    created_at: '2026-10-26T10:00:00Z',
    updated_at: '2026-10-26T10:02:00Z',
  };

  test('renderiza piezas con control, panel y comentarios existentes con distintivo de regla', () => {
    render(<ReviewRoom session={mockSession} accountId={1} />);

    expect(screen.getByText('Sala de Revisión')).toBeInTheDocument();
    expect(screen.getByText('Avance IA')).toBeInTheDocument();
    expect(screen.getByText('Nuevo avance en IA revoluciona el sector.')).toBeInTheDocument();

    // Insignias de control y panel
    expect(screen.getByText('Gancho 85/100')).toBeInTheDocument();
    expect(screen.getByText(/Panel 8\/10: Buen gancho y claridad/i)).toBeInTheDocument();
    expect(screen.getByText('Frase cliché detectada')).toBeInTheDocument();

    // Comentarios y badge "Regla del taller"
    expect(screen.getByText('Evitar tecnicismos en el cuerpo.')).toBeInTheDocument();
    expect(screen.getByText('Regla del taller')).toBeInTheDocument();
    expect(screen.getByText('Revisar ortografía de marcas.')).toBeInTheDocument();
  });

  test('comentar sobre la pieza envía el comentario sin regenerar', async () => {
    const onAddComment = vi.fn().mockResolvedValue(undefined);

    render(
      <ReviewRoom
        session={mockSession}
        accountId={1}
        onAddComment={onAddComment}
      />
    );

    const textarea = screen.getByRole('textbox', { name: /Comentario sobre/i });
    fireEvent.change(textarea, { target: { value: 'Hacer el final más directo' } });

    const commentBtn = screen.getByRole('button', { name: 'Comentar' });
    fireEvent.click(commentBtn);

    await waitFor(() =>
      expect(onAddComment).toHaveBeenCalledWith(
        'piece',
        'Hacer el final más directo',
        false
      )
    );
  });

  test('regenerar con el comentario sin borradores previos llama directamente con regenerate=true', async () => {
    const onAddComment = vi.fn().mockResolvedValue(undefined);

    render(
      <ReviewRoom
        session={mockSession}
        accountId={1}
        onAddComment={onAddComment}
        draftCount={0}
      />
    );

    const textarea = screen.getByRole('textbox', { name: /Comentario sobre/i });
    fireEvent.change(textarea, { target: { value: 'Más entusiasmo' } });

    const regenBtn = screen.getByRole('button', { name: 'Regenerar con el comentario' });
    fireEvent.click(regenBtn);

    await waitFor(() =>
      expect(onAddComment).toHaveBeenCalledWith(
        'piece',
        'Más entusiasmo',
        true
      )
    );
  });

  test('regenerar con borradores previos (draftCount > 0) exige confirmación antes de llamar', async () => {
    const onAddComment = vi.fn().mockResolvedValue(undefined);

    render(
      <ReviewRoom
        session={mockSession}
        accountId={1}
        onAddComment={onAddComment}
        draftCount={2}
      />
    );

    const textarea = screen.getByRole('textbox', { name: /Comentario sobre/i });
    fireEvent.change(textarea, { target: { value: 'Cambiar enfoque' } });

    const regenBtn = screen.getByRole('button', { name: 'Regenerar con el comentario' });
    fireEvent.click(regenBtn);

    // No llama aún; muestra aviso y botón de confirmación
    expect(onAddComment).not.toHaveBeenCalled();
    expect(
      screen.getByText(/Esta sesión ya tiene 2 borrador\(es\) creado\(s\)/i)
    ).toBeInTheDocument();

    const confirmBtn = screen.getByRole('button', { name: 'Sí, regenerar con el comentario' });
    fireEvent.click(confirmBtn);

    await waitFor(() =>
      expect(onAddComment).toHaveBeenCalledWith(
        'piece',
        'Cambiar enfoque',
        true
      )
    );
  });

  test('cancelar confirmación de regenerar oculta la alerta', () => {
    render(
      <ReviewRoom
        session={mockSession}
        accountId={1}
        onAddComment={vi.fn()}
        draftCount={2}
      />
    );

    const textarea = screen.getByRole('textbox', { name: /Comentario sobre/i });
    fireEvent.change(textarea, { target: { value: 'Cambiar enfoque' } });

    fireEvent.click(screen.getByRole('button', { name: 'Regenerar con el comentario' }));
    expect(screen.getByText(/Esta sesión ya tiene 2 borrador\(es\) creado\(s\)/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
    expect(screen.queryByText(/Esta sesión ya tiene 2 borrador\(es\) creado\(s\)/i)).not.toBeInTheDocument();
  });

  test('botón Aprobar y pasar a Destino llama a onApprove', () => {
    const onApprove = vi.fn();
    render(
      <ReviewRoom
        session={mockSession}
        accountId={1}
        onApprove={onApprove}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Aprobar y pasar a Destino/i }));
    expect(onApprove).toHaveBeenCalledTimes(1);
  });

  test('botón Ver razón llama a onOpenDrawer con target de la pieza', () => {
    const onOpenDrawer = vi.fn();
    render(
      <ReviewRoom
        session={mockSession}
        accountId={1}
        onOpenDrawer={onOpenDrawer}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Ver razón/i }));
    expect(onOpenDrawer).toHaveBeenCalledWith(
      expect.objectContaining({
        stepKey: 'piece',
        decisionIds: [201],
        panelOpinion: expect.stringContaining('Panel 8/10'),
      })
    );
  });

  test('botón Editar abre PieceEditor', () => {
    render(
      <ReviewRoom
        session={mockSession}
        accountId={1}
        onSavePiece={vi.fn()}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: 'Editar' }));
    expect(screen.getByTestId('piece-editor')).toBeInTheDocument();
  });
});
