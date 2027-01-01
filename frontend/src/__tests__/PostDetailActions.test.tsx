import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import PostDetailModal from '../components/posts/PostDetailModal';
import EditPostForm from '../components/posts/EditPostForm';
import { apiClient, ApiError } from '../api/client';
import { contentApi } from '../api/content';
import type { Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'test-token' }),
}));

vi.mock('../api/client', async () => {
  const actual = await vi.importActual<typeof import('../api/client')>('../api/client');
  return {
    ...actual,
    apiClient: {
      get: vi.fn(),
      post: vi.fn(),
      putForm: vi.fn(),
      delete: vi.fn(),
      getUrl: (p: string) => p,
    },
  };
});

vi.mock('../api/content', () => ({
  contentApi: {
    getCommentsTriage: vi.fn().mockResolvedValue({ source: 'api', comments: [] }),
    triageManualComments: vi.fn().mockResolvedValue({}),
    generateDmFunnel: vi.fn().mockResolvedValue({}),
  },
}));

const makePost = (overrides: Partial<Post> = {}): Post => ({
  id: 40,
  user_id: 'u1',
  content: 'El mercado de Satok abre temprano.',
  media_url: 'https://cdn.example.test/kuching-1.jpg',
  post_type: 'post',
  content_format: 'post',
  status: 'draft',
  scheduled_at: null,
  created_at: '2026-12-01T10:00:00Z',
  instagram_account_id: 12,
  ...overrides,
});

const makeSequence = (status: Post['status'] = 'draft'): Post =>
  makePost({
    id: 99,
    post_type: 'STORIES',
    content_format: 'story',
    status,
    content: 'Son las seis de la mañana.',
    content_structure: {
      topic: 'el mercado de Satok',
      delivery: 'instagram',
      frames: [
        { index: 1, role: 'hook', text: 'Son las seis de la mañana.', rendered_url: 'https://cdn.example.test/1.jpg', state: status === 'published' ? 'published' : 'pending' },
        { index: 2, role: 'body', text: '¿Qué desayunas?', rendered_url: 'https://cdn.example.test/2.jpg', state: status === 'published' ? 'published' : 'pending' },
        { index: 3, role: 'body', text: 'Mesa del fondo.', rendered_url: 'https://cdn.example.test/3.jpg', state: status === 'published' ? 'published' : 'pending' },
        { index: 4, role: 'cta', text: 'Pregúntame cómo llegar.', rendered_url: 'https://cdn.example.test/4.jpg', state: status === 'published' ? 'published' : 'pending' },
      ],
    } as unknown as Post['content_structure'],
  });

const renderDetail = (post: Post, extraProps: Partial<React.ComponentProps<typeof PostDetailModal>> = {}) =>
  render(
    <MemoryRouter>
      <PostDetailModal show onHide={vi.fn()} post={post} onEdit={vi.fn()} {...extraProps} />
    </MemoryRouter>,
  );

describe('Detalle de pieza y confirmaciones (Block 4)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue(null);
    vi.mocked(apiClient.post).mockResolvedValue({});
    vi.mocked(apiClient.putForm).mockResolvedValue({});
    vi.mocked(apiClient.delete).mockResolvedValue({});
    vi.mocked(contentApi.getCommentsTriage).mockResolvedValue({ source: 'api', comments: [] });
  });

  test('muestra role="dialog", etiqueta en español por estado y solo las acciones válidas de cada estado', () => {
    const onViewProposal = vi.fn();

    // proposal
    const { rerender } = renderDetail(makePost({ status: 'draft', is_ai_generated: true }), { onViewProposal });
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ver en la propuesta' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Programar pieza' })).not.toBeInTheDocument();

    // draft
    rerender(
      <MemoryRouter>
        <PostDetailModal show onHide={vi.fn()} post={makePost({ status: 'draft' })} onEdit={vi.fn()} />
      </MemoryRouter>,
    );
    expect(screen.getByRole('button', { name: 'Programar pieza' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Editar pieza' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Eliminar' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Pasar a borrador' })).not.toBeInTheDocument();

    // scheduled
    rerender(
      <MemoryRouter>
        <PostDetailModal
          show
          onHide={vi.fn()}
          post={makePost({ status: 'scheduled', scheduled_at: '2026-12-20T18:00:00Z' })}
          onEdit={vi.fn()}
        />
      </MemoryRouter>,
    );
    expect(screen.getByRole('button', { name: 'Cambiar fecha' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Pasar a borrador' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Editar pieza' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Eliminar' })).toBeInTheDocument();

    // published
    rerender(
      <MemoryRouter>
        <PostDetailModal
          show
          onHide={vi.fn()}
          post={makePost({ status: 'published', publication_date: '2026-12-05T18:00:00Z' })}
          onEdit={vi.fn()}
        />
      </MemoryRouter>,
    );
    expect(screen.getByRole('button', { name: 'Editar pieza' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Eliminar' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Programar pieza' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Pasar a borrador' })).not.toBeInTheDocument();

    // failed
    rerender(
      <MemoryRouter>
        <PostDetailModal show onHide={vi.fn()} post={makePost({ status: 'failed' })} onEdit={vi.fn()} />
      </MemoryRouter>,
    );
    expect(screen.getByRole('button', { name: 'Reintentar publicación' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cambiar fecha' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Editar pieza' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Eliminar' })).toBeInTheDocument();
  });

  test('publish_uncertain muestra "Sin confirmar", "Se publicó" y "No se publicó", sin opción de publicar', async () => {
    renderDetail(makePost({ id: 55, status: 'publish_uncertain' }));

    expect(screen.getByText('Sin confirmar')).toBeInTheDocument();
    const yesBtn = screen.getByRole('button', { name: 'Se publicó' });
    const noBtn = screen.getByRole('button', { name: 'No se publicó' });
    expect(yesBtn).toBeInTheDocument();
    expect(noBtn).toBeInTheDocument();

    expect(screen.queryByRole('button', { name: /publicar ahora|programar pieza|reintentar publicación|editar pieza/i })).not.toBeInTheDocument();

    fireEvent.click(yesBtn);
    await waitFor(() => {
      expect(apiClient.post).toHaveBeenCalledWith('/api/posts/55/resolve-uncertain', { published: true });
    });

    fireEvent.click(noBtn);
    await waitFor(() => {
      expect(apiClient.post).toHaveBeenCalledWith('/api/posts/55/resolve-uncertain', { published: false });
    });
  });

  test('eliminar exige confirmación; "Conservar" cancela sin llamar a la API y "Eliminar pieza" sí elimina', async () => {
    const onActionSuccess = vi.fn();
    renderDetail(makePost({ id: 77, status: 'draft' }), { onActionSuccess });

    fireEvent.click(screen.getByRole('button', { name: 'Eliminar' }));
    expect(screen.getByText('¿Eliminar esta pieza?')).toBeInTheDocument();
    expect(apiClient.delete).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Conservar' }));
    expect(screen.queryByText('¿Eliminar esta pieza?')).not.toBeInTheDocument();
    expect(apiClient.delete).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Eliminar' }));
    fireEvent.click(screen.getByRole('button', { name: 'Eliminar pieza' }));

    await waitFor(() => {
      expect(apiClient.delete).toHaveBeenCalledWith('/api/posts/77');
    });
  });

  test('secuencia de 2+ pantallas (también en borrador) enlaza a Stories y no abre editor general ni "Programar pieza"', () => {
    const onEdit = vi.fn();
    const onOpenStories = vi.fn();
    const { rerender } = renderDetail(makeSequence('draft'), { onEdit, onOpenStories } as Parameters<typeof renderDetail>[1]);

    expect(screen.queryByRole('button', { name: 'Editar pieza' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Programar pieza' })).not.toBeInTheDocument();
    const openBtn = screen.getByRole('button', { name: 'Abrir en Stories' });
    fireEvent.click(openBtn);
    expect(onEdit).not.toHaveBeenCalled();

    rerender(
      <MemoryRouter>
        <PostDetailModal show onHide={vi.fn()} post={makeSequence('published')} onEdit={onEdit} />
      </MemoryRouter>,
    );
    expect(screen.getByRole('button', { name: 'Ver en Stories' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Editar pieza' })).not.toBeInTheDocument();
  });

  test('secuencia publicada muestra métricas por pantalla sin ocultar las demás cuando una aún no tiene cifras', async () => {
    const seq = makeSequence('published');
    vi.mocked(apiClient.get).mockImplementation((url: string) => {
      if (url === '/api/posts/99') {
        return Promise.resolve({
          ...seq,
          sequence_metrics: [
            { views: 412, reach: 388, replies: 6 },
            { views: 365, reach: 341, replies: 11 },
            null,
            { views: 120, reach: 100, replies: 2 },
          ],
        });
      }
      return Promise.resolve(null);
    });

    renderDetail(seq);

    expect(await screen.findByText(/412/)).toBeInTheDocument();
    expect(screen.getByText(/365/)).toBeInTheDocument();
    expect(screen.getByText(/120/)).toBeInTheDocument();
    expect(screen.getByText(/Métricas disponibles en la próxima sincronización/i)).toBeInTheDocument();
  });

  test('Escape cierra el diálogo de detalle y el campo de nueva fecha tiene etiqueta asociada', () => {
    const onHide = vi.fn();
    renderDetail(makePost({ status: 'draft' }), { onHide });

    fireEvent.click(screen.getByRole('button', { name: 'Programar pieza' }));
    expect(screen.getByLabelText(/Nueva fecha y hora/i)).toBeInTheDocument();

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onHide).toHaveBeenCalled();
  });

  test('EditPostForm: 409 STORY_SEQUENCE y error de red muestran mensaje en español y dejan el formulario intacto', async () => {
    vi.mocked(apiClient.get).mockResolvedValue([{ id: 12, username: 'casa.kuching' }]);
    const onSave = vi.fn();

    // 1. 409 STORY_SEQUENCE
    vi.mocked(apiClient.putForm).mockRejectedValueOnce(
      new ApiError(409, 'Esta secuencia solo se edita desde Stories.', { code: 'STORY_SEQUENCE' }),
    );
    render(<EditPostForm post={makePost({ content: 'Texto inicial' })} onSave={onSave} onCancel={vi.fn()} />);
    await screen.findByLabelText(/Cuenta de Instagram/i);

    const captionInput = screen.getByLabelText(/Texto/i) as HTMLTextAreaElement;
    fireEvent.change(captionInput, { target: { value: 'Texto editado por el usuario' } });
    fireEvent.click(screen.getByRole('button', { name: 'Guardar cambios' }));

    const alert1 = await screen.findByRole('alert');
    expect(alert1).toHaveTextContent(/Stories/i);
    expect(onSave).not.toHaveBeenCalled();
    expect(captionInput.value).toBe('Texto editado por el usuario');

    // 2. Error de red
    vi.mocked(apiClient.putForm).mockRejectedValueOnce(new Error('Failed to fetch'));
    fireEvent.click(screen.getByRole('button', { name: 'Guardar cambios' }));

    const alert2 = await screen.findByRole('alert');
    expect(alert2).toHaveTextContent(/No se ha guardado|Vuelve a intentarlo/i);
    expect(onSave).not.toHaveBeenCalled();
    expect(captionInput.value).toBe('Texto editado por el usuario');
  });

  test('EditPostForm asocia etiquetas a sus campos de formulario', async () => {
    vi.mocked(apiClient.get).mockResolvedValue([{ id: 12, username: 'casa.kuching' }]);
    render(<EditPostForm post={makePost()} onSave={vi.fn()} onCancel={vi.fn()} />);

    await screen.findByLabelText(/Cuenta de Instagram/i);
    expect(screen.getByLabelText(/Texto/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Fecha y hora/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Colaboradores/i)).toBeInTheDocument();
  });
});
