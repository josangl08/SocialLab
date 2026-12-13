import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi } from 'vitest';
import { ReviewRoom } from '../components/studio/zones/ReviewRoom';
import { apiClient } from '../api/client';
import type { WorkshopSession } from '../types';

vi.mock('../api/client', () => ({
  apiClient: {
    get: vi.fn(),
    putForm: vi.fn(),
  },
}));

vi.mock('../components/studio/PieceEditor', () => ({
  default: ({ caption, saveActions }: { caption?: string; saveActions?: React.ReactNode }) => (
    <div data-testid="piece-editor">
      <span>Editor de Pieza: {caption}</span>
      {saveActions}
    </div>
  ),
}));

vi.mock('../components/studio/StorySequence', () => ({
  default: ({ sequence }: { sequence: unknown[] }) => (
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
        author_user_id: 'user-1',
        author_name: 'jose.angel',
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

    // Comentarios y badge "Regla de la fábrica"
    expect(screen.getByText('Evitar tecnicismos en el cuerpo.')).toBeInTheDocument();
    expect(screen.getByText('Regla de la fábrica')).toBeInTheDocument();
    expect(screen.getByText('Revisar ortografía de marcas.')).toBeInTheDocument();
  });

  test('cada comentario muestra el avatar con iniciales, el autor y la hora; sin autor, un avatar genérico', () => {
    const { container } = render(<ReviewRoom session={mockSession} accountId={1} />);

    const items = container.querySelectorAll('.studio-review-room__comment');
    expect(items).toHaveLength(2);
    const [withAuthor, legacy] = Array.from(items);
    expect(withAuthor.querySelector('.studio-review-room__avatar')).toHaveTextContent('JA');
    expect(withAuthor).toHaveTextContent('jose.angel');
    expect(withAuthor.querySelector('time')).toHaveAttribute('datetime', '2026-10-26T10:01:00Z');
    expect(legacy.querySelector('.studio-review-room__avatar .bi-person-fill')).toBeInTheDocument();
    expect(legacy.querySelector('.studio-review-room__comment-author')).toBeNull();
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
    // Sin piezas aprobadas pide confirmación antes de aprobar la propuesta
    expect(onApprove).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Sí, aprobar' }));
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

  test('pulsar Enter en el campo guarda el comentario sin regenerar', async () => {
    const onAddComment = vi.fn().mockResolvedValue(undefined);
    render(
      <ReviewRoom
        session={mockSession}
        accountId={1}
        onAddComment={onAddComment}
      />
    );

    const textarea = screen.getByRole('textbox', { name: /Comentario sobre/i });
    fireEvent.change(textarea, { target: { value: 'Comentario guardado con Enter' } });
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false });

    await waitFor(() =>
      expect(onAddComment).toHaveBeenCalledWith(
        'piece',
        'Comentario guardado con Enter',
        false
      )
    );
  });

  test('pulsar Mayús+Enter en el campo no guarda el comentario', () => {
    const onAddComment = vi.fn().mockResolvedValue(undefined);
    render(
      <ReviewRoom
        session={mockSession}
        accountId={1}
        onAddComment={onAddComment}
      />
    );

    const textarea = screen.getByRole('textbox', { name: /Comentario sobre/i });
    fireEvent.change(textarea, { target: { value: 'Comentario con salto de línea' } });
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: true });

    expect(onAddComment).not.toHaveBeenCalled();
  });

  test('botón Cambios enfoca el campo de comentario de esa pieza', () => {
    const mockEditorialSession: WorkshopSession = {
      id: 'sess-review-editorial',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      substeps: [
        {
          id: 20,
          session_id: 'sess-review-editorial',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              { day: 'Lunes', theme: 'Consejo', post_type: 'post', caption: 'Post 1' },
              { day: 'Miércoles', theme: 'Tutorial', post_type: 'carousel', caption: 'Post 2' },
            ],
          },
          decision_ids: [],
          created_at: '2026-10-26T10:00:00Z',
        },
      ],
      review_comments: [],
      metadata: {},
      created_at: '2026-10-26T10:00:00Z',
      updated_at: '2026-10-26T10:00:00Z',
    };

    render(
      <ReviewRoom
        session={mockEditorialSession}
        accountId={1}
        onAddComment={vi.fn()}
      />
    );

    // La Revisión muestra una sola pieza (la seleccionada en la vista de semana).
    fireEvent.click(screen.getByRole('button', { name: 'Cambios' }));
    expect(screen.getByRole('textbox', { name: /Comentario sobre/i })).toHaveFocus();

    fireEvent.click(screen.getByRole('button', { name: /Siguiente|siguiente →|→/i }));
    const secondTextarea = screen.getByRole('textbox', { name: /Comentario sobre/i });
    expect(secondTextarea).not.toHaveFocus();

    fireEvent.click(screen.getByRole('button', { name: 'Cambios' }));
    expect(secondTextarea).toHaveFocus();
  });

  test('botón Aprobar del panel de revisión llama a onApprove', () => {
    const onApprove = vi.fn();
    render(
      <ReviewRoom
        session={mockSession}
        accountId={1}
        onApprove={onApprove}
      />
    );

    const approveBtn = screen.getByRole('button', { name: 'Aprobar' });
    fireEvent.click(approveBtn);

    expect(onApprove).toHaveBeenCalledTimes(1);
  });

  test('con isProcessing activo, pulsar Enter en el campo no envía el comentario', () => {
    const onAddComment = vi.fn().mockResolvedValue(undefined);
    render(
      <ReviewRoom
        session={mockSession}
        accountId={1}
        onAddComment={onAddComment}
        isProcessing={true}
      />
    );

    const textarea = screen.getByRole('textbox', { name: /Comentario sobre/i });
    fireEvent.change(textarea, { target: { value: 'Comentario bloqueado por procesamiento' } });
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false });

    expect(onAddComment).not.toHaveBeenCalled();
  });

  test('dos Enter seguidos en el campo envían un solo comentario', async () => {
    let resolveComment!: () => void;
    const onAddComment = vi.fn().mockImplementation(
      () => new Promise<void>((resolve) => { resolveComment = resolve; })
    );

    render(
      <ReviewRoom
        session={mockSession}
        accountId={1}
        onAddComment={onAddComment}
      />
    );

    const textarea = screen.getByRole('textbox', { name: /Comentario sobre/i });
    fireEvent.change(textarea, { target: { value: 'Comentario con doble Enter' } });
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false });
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false });

    expect(onAddComment).toHaveBeenCalledTimes(1);

    resolveComment();
    await waitFor(() => expect(textarea).not.toBeDisabled());
  });

  test('la vista previa sale sin pulsar "Editar" para piezas con estructura visual', () => {
    const mockCarouselSession: WorkshopSession = {
      id: 'sess-review-carousel',
      account_id: 1,
      workshop_type: 'rapid_reaction',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: { topic: 'Tema Carrusel' },
      substeps: [
        {
          id: 30,
          session_id: 'sess-review-carousel',
          step_key: 'piece',
          position: 3,
          status: 'done',
          payload: {
            format: 'carousel',
            angle: 'Ángulo visual',
            caption: 'Caption del carrusel en revisión',
            piece: {
              slides: [
                { index: 0, role: 'cover', text: 'Portada visible sin pulsar editar', word_count: 5 },
                { index: 1, role: 'idea', text: 'Idea clave de la lámina dos', word_count: 6 },
              ],
            },
          },
          decision_ids: [],
          created_at: '2026-10-26T10:00:00Z',
        },
      ],
      review_comments: [],
      metadata: {},
      created_at: '2026-10-26T10:00:00Z',
      updated_at: '2026-10-26T10:00:00Z',
    };

    render(
      <ReviewRoom
        session={mockCarouselSession}
        accountId={1}
        onSavePiece={vi.fn()}
      />
    );

    // El editor interactivo NO se ha abierto
    expect(screen.queryByTestId('piece-editor')).toBeNull();

    // La vista previa de las láminas está presente en la Sala
    expect(screen.getByText('Caption del carrusel en revisión')).toBeInTheDocument();
    expect(screen.getByText('Portada visible sin pulsar editar')).toBeInTheDocument();
    expect(screen.getByText('Idea clave de la lámina dos')).toBeInTheDocument();
  });

  test('en la Sala la vista previa usa content_structure del post del Editorial antes que el payload', async () => {
    const mockEditorialSession: WorkshopSession = {
      id: 'sess-review-editorial-post',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      substeps: [
        {
          id: 40,
          session_id: 'sess-review-editorial-post',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              {
                day: 'Lunes',
                theme: 'Carrusel semanal',
                post_type: 'carousel',
                post_id: 99,
                caption: 'Caption del slot',
                slides: [
                  { index: 0, role: 'cover', text: 'Slide del payload de la sesión', word_count: 6 },
                ],
              },
            ],
          },
          decision_ids: [],
          created_at: '2026-10-26T10:00:00Z',
        },
      ],
      review_comments: [],
      metadata: {},
      created_at: '2026-10-26T10:00:00Z',
      updated_at: '2026-10-26T10:00:00Z',
    };

    // El post en base de datos tiene content_structure con láminas más actualizadas
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      id: 99,
      content: 'Caption del post editorial',
      post_type: 'carousel',
      content_structure: {
        slides: [
          { index: 0, role: 'cover', text: 'Slide actualizado desde el post editorial', word_count: 6 },
        ],
      },
    });

    render(
      <ReviewRoom
        session={mockEditorialSession}
        accountId={1}
      />
    );

    // Sin pulsar "Editar", la vista previa muestra el content_structure del post y NO el payload del slot
    await waitFor(() => {
      expect(screen.getByText('Slide actualizado desde el post editorial')).toBeInTheDocument();
    });
    expect(screen.queryByText('Slide del payload de la sesión')).toBeNull();
  });

  test('story del Editorial muestra foto vertical con aviso y sin frames ni caption aunque el post traiga frames', async () => {
    const storySession: WorkshopSession = {
      id: 'sess-editorial-story',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      substeps: [
        {
          id: 40,
          session_id: 'sess-editorial-story',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              { day: 'Martes', theme: 'Mercado', post_type: 'story', post_id: 77, caption: 'Caption de feed de la story' },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-10T10:00:00Z',
        },
      ],
      review_comments: [],
      metadata: {},
      created_at: '2026-11-10T10:00:00Z',
      updated_at: '2026-11-10T10:00:00Z',
    };

    vi.mocked(apiClient.get).mockResolvedValueOnce({
      id: 77,
      content: 'Caption de feed de la story',
      post_type: 'story',
      content_format: 'story',
      content_structure: {
        frames: [
          { index: 0, role: 'hook', text: 'Frame 1', sticker: 'none' },
          { index: 1, role: 'value', text: 'Frame 2', sticker: 'poll' },
          { index: 2, role: 'cta', text: 'Frame 3', sticker: 'dm_cta' },
        ],
      },
    });

    render(<ReviewRoom session={storySession} accountId={1} />);

    await waitFor(() => {
      expect(screen.getByText(/En Instagram se publica solo la foto/i)).toBeInTheDocument();
    });
    expect(screen.queryByText(/Secuencia de Stories/i)).toBeNull();
    expect(screen.queryByTestId('story-sequence')).toBeNull();
    expect(screen.queryByText('Caption de feed de la story')).toBeNull();
  });

  test('el título de una pieza del Editorial muestra el día en español con su fecha', async () => {
    const daySession: WorkshopSession = {
      id: 'sess-editorial-day',
      account_id: 1,
      workshop_type: 'editorial_planner',
      stage: 'review',
      status: 'review',
      trigger: 'manual',
      input: {},
      substeps: [
        {
          id: 41,
          session_id: 'sess-editorial-day',
          step_key: 'produce',
          position: 3,
          status: 'done',
          payload: {
            slots: [
              { day: 'Monday', theme: 'Linternas del templo', post_type: 'post', post_id: 78, caption: 'Caption' },
              { day: 'Tuesday', theme: 'Mercado local', post_type: 'post', caption: 'Sin post' },
            ],
          },
          decision_ids: [],
          created_at: '2026-11-10T10:00:00Z',
        },
      ],
      review_comments: [],
      metadata: {},
      created_at: '2026-11-10T10:00:00Z',
      updated_at: '2026-11-10T10:00:00Z',
    };

    // 2026-11-16 20:00 UTC es martes 17 en Kuala Lumpur (UTC+8): manda la zona de la cuenta
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      id: 78,
      content: 'Caption',
      post_type: 'post',
      scheduled_at: '2026-11-16T20:00:00Z',
    });

    render(<ReviewRoom session={daySession} accountId={1} timezone="Asia/Kuala_Lumpur" />);

    await waitFor(() => {
      expect(screen.getByRole('heading', { level: 4, name: /^mar, 17 nov · Linternas del templo$/i })).toBeInTheDocument();
    });
    expect(screen.queryByText(/Monday/)).toBeNull();

    // Sin post cargado: el día del plan traducido, sin fecha
    fireEvent.click(screen.getByRole('button', { name: /siguiente/i }));
    expect(screen.getByRole('heading', { level: 4, name: 'Martes · Mercado local' })).toBeInTheDocument();
  });
});
