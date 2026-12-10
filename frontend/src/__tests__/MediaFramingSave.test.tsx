import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest';
import EditPostForm from '../components/posts/EditPostForm';
import ContentStudio from '../components/studio/ContentStudio';
import { useAuth } from '../context/AuthContext';
import { apiClient } from '../api/client';
import { contentApi } from '../api/content';
import { cropImageFile } from '../utils/imageCrop';
import type { Post } from '../types';

vi.mock('../utils/imageCrop', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../utils/imageCrop')>()),
  cropImageFile: vi.fn(),
}));

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));

vi.mock('../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), postForm: vi.fn(), putForm: vi.fn() },
  ApiError: class ApiError extends Error {
    status = 0;
    detail = '';
  },
}));

vi.mock('../api/content', () => ({
  contentApi: {
    lintCaption: vi.fn(),
    getHookFormulas: vi.fn(),
    generateRepurpose: vi.fn(),
    generateReel: vi.fn(),
    generateCarousel: vi.fn(),
  },
}));

const centered = { zoom: 1, x: 0.5, y: 0.5 };
const photo = (name = 'foto.png') => new File(['x'], name, { type: 'image/png' });

const post = (over: Partial<Post> = {}): Post => ({
  id: 9,
  user_id: 'u1',
  content: 'Caption',
  media_url: 'https://mock.storage.test/drafts/a.png',
  post_type: 'post',
  status: 'draft',
  scheduled_at: null,
  created_at: '2026-10-01T10:00:00',
  ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(useAuth).mockReturnValue({
    token: 'tok', isAuthenticated: true, user: { id: 'u1' }, logout: vi.fn(),
  } as unknown as ReturnType<typeof useAuth>);
  vi.mocked(apiClient.get).mockImplementation((url: string) =>
    Promise.resolve(url.includes('/instagram/accounts')
      ? [{ id: 1, username: 'u1', account_name: 'Cuenta', sector: 'moda', telegram_chat_id: null }]
      : [])
  );
  vi.mocked(apiClient.putForm).mockResolvedValue({});
  vi.mocked(apiClient.postForm).mockResolvedValue({ id: 10 });
  vi.mocked(contentApi.getHookFormulas).mockResolvedValue([]);
  vi.mocked(contentApi.lintCaption).mockResolvedValue({
    visible_text: '', visible_length: 0, truncated: false, hashtag_count: 0, hashtag_limit: 5,
    hashtags_over_limit: [], keywords_missing_in_visible: [],
    slop: { score: 0, hits: [], invisible_chars: 0, em_dash_count: 0 },
    hook: { formula_id: null, formula_name: null, score: 0, dealbreakers: [] }, warnings: [],
  } as never);
  vi.mocked(cropImageFile).mockImplementation(async (file: File) =>
    file.type.startsWith('video/') ? file : new File(['c'], 'recortada.jpg', { type: 'image/jpeg' })
  );
});

afterEach(() => vi.unstubAllGlobals());

const fileInput = (c: HTMLElement) => c.querySelector('input[type="file"]') as HTMLInputElement;
const choose = (c: HTMLElement, file: File) => fireEvent.change(fileInput(c), { target: { files: [file] } });
const zoomTo = async (value: string) =>
  fireEvent.change(await screen.findByRole('slider', { name: /Zoom/i }), { target: { value } });
const previewShows = (prefix: string) =>
  waitFor(() =>
    expect(
      screen.getByTestId('safe-zone-media-frame').querySelector('img, video')?.getAttribute('src')
    ).toContain(prefix)
  );

const save = async () => {
  fireEvent.click(screen.getByRole('button', { name: /Guardar cambios/i }));
  await waitFor(() => expect(apiClient.putForm).toHaveBeenCalledTimes(1));
  return vi.mocked(apiClient.putForm).mock.calls[0][1] as FormData;
};
const sentName = (form: FormData) => (form.get('media_file') as File | null)?.name ?? null;

describe('Planner: lo que se ve es lo que se sube', () => {
  const renderForm = (over: Partial<Post> = {}) =>
    render(<EditPostForm post={post(over)} onSave={vi.fn()} onCancel={vi.fn()} />);

  test('imagen guardada sin tocar: no se vuelve a subir ni se recorta', async () => {
    renderForm();

    const form = await save();

    expect(form.get('media_file')).toBeNull();
    expect(cropImageFile).not.toHaveBeenCalled();
  });

  test('imagen nueva sin ajustar: se sube recortada al centro', async () => {
    const { container } = renderForm();
    choose(container, photo());
    await previewShows('data:image');

    const form = await save();

    expect(sentName(form)).toBe('recortada.jpg');
    expect(cropImageFile).toHaveBeenCalledWith(expect.objectContaining({ name: 'foto.png' }), 'feed', centered);
  });

  test('el recorte usa el tipo elegido y el zoom del usuario', async () => {
    const { container } = renderForm();
    choose(container, photo());
    await previewShows('data:image');
    fireEvent.click(screen.getByRole('button', { name: /Story/i }));
    await zoomTo('2');

    await save();

    expect(cropImageFile).toHaveBeenCalledWith(expect.anything(), 'story', { zoom: 2, x: 0.5, y: 0.5 });
  });

  test('al elegir otro archivo el encuadre vuelve al centro', async () => {
    const { container } = renderForm();
    choose(container, photo('una.png'));
    await previewShows('data:image');
    await zoomTo('3');
    choose(container, photo('otra.png'));
    await waitFor(() => expect(screen.getByRole('slider', { name: /Zoom/i })).toHaveValue('1'));

    await save();

    expect(cropImageFile).toHaveBeenLastCalledWith(expect.objectContaining({ name: 'otra.png' }), 'feed', centered);
  });

  test('un vídeo nuevo se sube sin modificar', async () => {
    const { container } = renderForm({ post_type: 'reel' });
    choose(container, new File(['x'], 'clip.mp4', { type: 'video/mp4' }));
    await previewShows('data:video');

    const form = await save();

    expect(sentName(form)).toBe('clip.mp4');
  });

  test('ajustar la imagen guardada sube la versión recortada', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true, blob: () => Promise.resolve(new Blob(['x'], { type: 'image/png' })),
    }));
    renderForm();
    await zoomTo('2');

    const form = await save();

    expect(fetch).toHaveBeenCalledWith('https://mock.storage.test/drafts/a.png');
    expect(sentName(form)).toBe('recortada.jpg');
  });

  test.each([
    ['red caída', () => Promise.reject(new Error('network'))],
    ['404', () => Promise.resolve({ ok: false, status: 404, blob: () => Promise.resolve(new Blob(['no'])) })],
  ])('si no se puede descargar la imagen guardada (%s), no se guarda y se avisa', async (_, response) => {
    vi.stubGlobal('fetch', vi.fn().mockImplementation(response));
    const { container } = renderForm();
    await zoomTo('2');

    fireEvent.click(screen.getByRole('button', { name: /Guardar cambios/i }));

    await waitFor(() => expect(container.querySelector('.cp-msg-error')).toBeInTheDocument());
    expect(apiClient.putForm).not.toHaveBeenCalled();
  });
});

describe('Studio: lo que se ve es lo que se sube', () => {
  const renderStudio = async () => {
    const view = render(<MemoryRouter><ContentStudio /></MemoryRouter>);
    await waitFor(() => expect(screen.getByLabelText(/Cuenta de Instagram/i)).toHaveValue('1'));
    return view;
  };

  const saveDraft = async () => {
    fireEvent.click(screen.getByRole('button', { name: /Guardar borrador/i }));
    await waitFor(() => expect(apiClient.postForm).toHaveBeenCalledTimes(1));
    return vi.mocked(apiClient.postForm).mock.calls[0][1] as FormData;
  };

  test('imagen sin ajustar: se sube recortada al centro', async () => {
    const { container } = await renderStudio();
    choose(container, photo());
    await previewShows('data:image');

    const form = await saveDraft();

    expect(sentName(form)).toBe('recortada.jpg');
    expect(cropImageFile).toHaveBeenCalledWith(expect.objectContaining({ name: 'foto.png' }), 'feed', centered);
  });

  test('el zoom elegido llega al recorte', async () => {
    const { container } = await renderStudio();
    choose(container, photo());
    await previewShows('data:image');
    await zoomTo('2');

    await saveDraft();

    expect(cropImageFile).toHaveBeenCalledWith(expect.anything(), 'feed', { zoom: 2, x: 0.5, y: 0.5 });
  });
});
