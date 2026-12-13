import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, test, expect, vi, beforeEach } from 'vitest';
import EditPostForm from '../components/posts/EditPostForm';
import { apiClient } from '../api/client';
import type { Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ token: 'tok' }),
}));

vi.mock('../api/client', () => ({
  apiClient: { get: vi.fn(), putForm: vi.fn() },
  ApiError: class ApiError extends Error {
    detail = '';
  },
}));

const basePost: Post = {
  id: 5,
  user_id: 'u1',
  content: 'Caption',
  media_url: 'https://mock.storage.test/drafts/a.png',
  post_type: 'post',
  status: 'draft',
  scheduled_at: null,
  created_at: '2026-10-01T10:00:00',
  content_format: 'post',
  content_structure: null,
};

const sentForm = () => vi.mocked(apiClient.putForm).mock.calls[0][1] as FormData;

describe('EditPostForm colaboradores sin Enter (specs/colaboradores-post, AD-13.7)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockResolvedValue([{ id: 1, username: 'acc' }]);
    vi.mocked(apiClient.putForm).mockResolvedValue({});
  });

  test('añade el username pendiente al salir del campo (blur) y se envía al guardar', async () => {
    const onSave = vi.fn();
    render(<EditPostForm post={basePost} onSave={onSave} onCancel={vi.fn()} />);
    await screen.findByText('Cuenta de Instagram');

    const input = screen.getByTestId('collaborators-input') as HTMLInputElement;
    fireEvent.change(input, { target: { value: '@Ana.Foto' } });
    fireEvent.blur(input);

    const chips = screen.getAllByTestId('collaborator-chip');
    expect(chips).toHaveLength(1);
    expect(chips[0]).toHaveTextContent('ana.foto');
    expect(input.value).toBe('');

    fireEvent.click(screen.getByRole('button', { name: /Guardar cambios/i }));
    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(JSON.parse(sentForm().get('collaborators') as string)).toEqual(['ana.foto']);
  });

  test('al salir del campo con un username inválido muestra error y no añade chip', async () => {
    render(<EditPostForm post={basePost} onSave={vi.fn()} onCancel={vi.fn()} />);
    await screen.findByText('Cuenta de Instagram');

    const input = screen.getByTestId('collaborators-input');
    fireEvent.change(input, { target: { value: 'ana foto$' } });
    fireEvent.blur(input);

    expect(screen.queryAllByTestId('collaborator-chip')).toHaveLength(0);
    expect(screen.getByText(/Usernames de Instagram válidos/i)).toBeInTheDocument();
  });

  test('guarda un colaborador pendiente aunque el usuario envíe el formulario sin pulsar Enter ni disparar blur', async () => {
    const onSave = vi.fn();
    const { container } = render(
      <EditPostForm
        post={{ ...basePost, collaborators: ['ana.foto'] }}
        onSave={onSave}
        onCancel={vi.fn()}
      />,
    );
    await screen.findByText('Cuenta de Instagram');

    const input = screen.getByTestId('collaborators-input');
    fireEvent.change(input, { target: { value: '@Luis_99' } });
    const form = container.querySelector('form');
    if (!form) throw new Error('Form not found');
    fireEvent.submit(form);

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(JSON.parse(sentForm().get('collaborators') as string)).toEqual(['ana.foto', 'luis_99']);
  });

  test('si el texto pendiente al guardar no es válido, no guarda el post y muestra el error', async () => {
    const onSave = vi.fn();
    const { container } = render(<EditPostForm post={basePost} onSave={onSave} onCancel={vi.fn()} />);
    await screen.findByText('Cuenta de Instagram');

    const input = screen.getByTestId('collaborators-input');
    fireEvent.change(input, { target: { value: 'ana foto$' } });
    const form = container.querySelector('form');
    if (!form) throw new Error('Form not found');
    fireEvent.submit(form);

    expect(apiClient.putForm).not.toHaveBeenCalled();
    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByText(/Usernames de Instagram válidos/i)).toBeInTheDocument();
  });

  test('si el texto pendiente supera el máximo de 3 colaboradores al guardar, no guarda y muestra error', async () => {
    const onSave = vi.fn();
    const { container } = render(
      <EditPostForm
        post={{ ...basePost, collaborators: ['uno', 'dos'] }}
        onSave={onSave}
        onCancel={vi.fn()}
      />,
    );
    await screen.findByText('Cuenta de Instagram');

    const input = screen.getByTestId('collaborators-input');
    fireEvent.change(input, { target: { value: 'tres, cuatro' } });
    const form = container.querySelector('form');
    if (!form) throw new Error('Form not found');
    fireEvent.submit(form);

    expect(apiClient.putForm).not.toHaveBeenCalled();
    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByText(/Usernames de Instagram válidos/i)).toBeInTheDocument();
  });
});
