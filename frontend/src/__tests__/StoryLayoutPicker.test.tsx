import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, test, vi } from 'vitest';
import StorySequenceEditor from '../components/planner/StorySequenceEditor';
import { useAuth } from '../context/AuthContext';
import type { InstagramAccount, Post } from '../types';

vi.mock('../context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const ACCOUNT: InstagramAccount = {
  id: 12,
  username: 'casa.kuching',
  primary_timezone: 'Asia/Kuala_Lumpur',
  telegram_chat_id: '987654',
  drive_folder_id: 'drv-kuching',
} as InstagramAccount;

function makeSeqPost(overrides: Partial<Post> = {}, frameState = 'pending'): Post {
  return {
    id: 101,
    user_id: 'u1',
    instagram_account_id: 12,
    content: 'Palma, de noche.',
    media_url: 'https://cdn.example.test/1.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'draft',
    scheduled_at: null,
    created_at: '2026-12-16T00:00:00Z',
    content_structure: {
      topic: 'Palma',
      delivery: 'instagram',
      frames: [
        {
          index: 1,
          role: 'hook',
          text: 'Palma, de noche. Dos veces la misma catedral.',
          sticker: null,
          media_type: 'image',
          source_path: 'stories/101/1_src.jpg',
          source_url: 'https://cdn.example.test/1_src.jpg',
          rendered_url: 'https://cdn.example.test/1.jpg?v=1',
          layout: 'auto',
          applied_layout: 'framed',
          state: frameState,
        },
        {
          index: 2,
          role: 'body',
          text: 'Vídeo de prueba.',
          sticker: null,
          media_type: 'video',
          rendered_url: 'https://cdn.example.test/2.mp4?v=1',
          cover_url: 'https://cdn.example.test/2_cover.jpg',
          state: 'pending',
        },
      ],
    } as unknown as Post['content_structure'],
    ...overrides,
  };
}

function jsonRes(data: unknown, status = 200) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(data) });
}

const renderEditor = (seq: Post = makeSeqPost(), onUpdated = vi.fn()) =>
  render(
    <MemoryRouter>
      <StorySequenceEditor
        sequence={seq}
        account={ACCOUNT}
        timezone="Asia/Kuala_Lumpur"
        onUpdated={onUpdated}
      />
    </MemoryRouter>,
  );

describe('StoryLayoutPicker (AD-17, spec story-sequences)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue({ token: 'tok' } as ReturnType<typeof useAuth>);
    // jsdom no implementa HTMLDialogElement.showModal/close
    if (!HTMLDialogElement.prototype.showModal) {
      HTMLDialogElement.prototype.showModal = function showModal() {
        this.setAttribute('open', '');
      };
    }
    if (!HTMLDialogElement.prototype.close) {
      HTMLDialogElement.prototype.close = function close() {
        this.removeAttribute('open');
      };
    }
  });

  test('opens sheet with three style thumbnails and auto checkbox, closes on Cancel without PATCH', async () => {
    const fetchMock = vi.fn(() => jsonRes({}));
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderEditor();

    const styleBtn = screen.getByRole('button', { name: /Estilo de la Story 1/i });
    expect(styleBtn).toBeInTheDocument();
    fireEvent.click(styleBtn);

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByRole('heading', { name: /Estilo de la Story 1/i })).toBeInTheDocument();
    expect(within(dialog).getByRole('radio', { name: /Titular/i })).toBeInTheDocument();
    expect(within(dialog).getByRole('radio', { name: /Etiquetas/i })).toBeInTheDocument();
    expect(within(dialog).getByRole('radio', { name: /Enmarcada/i })).toBeInTheDocument();
    const autoCheckbox = within(dialog).getByRole('checkbox', { name: /Elegir automáticamente/i });
    expect(autoCheckbox).toBeChecked();

    // Ninguna llamada PATCH hasta confirmar
    expect(fetchMock).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancelar' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test('closes sheet on Escape without calling PATCH', async () => {
    const fetchMock = vi.fn(() => jsonRes({}));
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderEditor();
    fireEvent.click(screen.getByRole('button', { name: /Estilo de la Story 1/i }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.keyDown(dialog, { key: 'Escape' });
    fireEvent(dialog, new Event('cancel', { cancelable: true }));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  test('sends PATCH with selected manual layout only when clicking Usar este estilo', async () => {
    const updatedFrame = {
      index: 1,
      text: 'Palma, de noche. Dos veces la misma catedral.',
      media_type: 'image',
      source_url: 'https://cdn.example.test/1_src.jpg',
      rendered_url: 'https://cdn.example.test/1.jpg?v=2',
      layout: 'labels',
      applied_layout: 'labels',
      state: 'pending',
    };
    const fetchMock = vi.fn(() => jsonRes(updatedFrame));
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    const onUpdated = vi.fn();

    renderEditor(makeSeqPost(), onUpdated);
    fireEvent.click(screen.getByRole('button', { name: /Estilo de la Story 1/i }));
    const dialog = await screen.findByRole('dialog');

    fireEvent.click(within(dialog).getByRole('radio', { name: /Etiquetas/i }));
    expect(fetchMock).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Usar este estilo' }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining('/api/stories/101/frames/1'),
        expect.objectContaining({
          method: 'PATCH',
          body: JSON.stringify({ layout: 'labels' }),
        }),
      );
    });
    await waitFor(() => expect(onUpdated).toHaveBeenCalled());
  });

  test('sends PATCH with layout auto when Elegir automáticamente is checked', async () => {
    const seq = makeSeqPost();
    const frames = (seq.content_structure as unknown as { frames: Record<string, unknown>[] }).frames;
    frames[0].layout = 'labels';
    frames[0].applied_layout = 'labels';

    const fetchMock = vi.fn(() =>
      jsonRes({ ...frames[0], layout: 'auto', applied_layout: 'framed' }),
    );
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    renderEditor(seq);
    fireEvent.click(screen.getByRole('button', { name: /Estilo de la Story 1/i }));
    const dialog = await screen.findByRole('dialog');
    const autoCheckbox = within(dialog).getByRole('checkbox', { name: /Elegir automáticamente/i });
    expect(autoCheckbox).not.toBeChecked();

    fireEvent.click(autoCheckbox);
    expect(autoCheckbox).toBeChecked();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Usar este estilo' }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining('/api/stories/101/frames/1'),
        expect.objectContaining({
          method: 'PATCH',
          body: JSON.stringify({ layout: 'auto' }),
        }),
      );
    });
  });

  test('shows error and preserves previous style when PATCH fails', async () => {
    const fetchMock = vi.fn(() =>
      jsonRes({ detail: 'No se pudo pintar la imagen.', code: 'STORAGE_ERROR' }, 502),
    );
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    const onUpdated = vi.fn();

    renderEditor(makeSeqPost(), onUpdated);
    fireEvent.click(screen.getByRole('button', { name: /Estilo de la Story 1/i }));
    const dialog = await screen.findByRole('dialog');

    fireEvent.click(within(dialog).getByRole('radio', { name: /Titular/i }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Usar este estilo' }));

    await waitFor(() => {
      expect(within(dialog).getByRole('alert')).toBeInTheDocument();
    });
    expect(onUpdated).not.toHaveBeenCalled();
  });

  test('does not offer Estilo button for videos or already delivered frames', () => {
    globalThis.fetch = vi.fn(() => jsonRes({})) as unknown as typeof fetch;

    // Frame 2 es vídeo: nunca lleva botón de Estilo
    const { unmount } = renderEditor(makeSeqPost());
    expect(screen.getByRole('button', { name: /Estilo de la Story 1/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Estilo de la Story 2/i })).not.toBeInTheDocument();
    unmount();

    // Frame 1 ya enviada a Telegram: tampoco lleva botón de Estilo
    renderEditor(makeSeqPost({ status: 'sent_to_telegram' }, 'sent'));
    expect(screen.queryByRole('button', { name: /Estilo de la Story 1/i })).not.toBeInTheDocument();
  });
});
