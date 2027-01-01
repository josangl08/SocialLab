import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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

function makeSeqPost(overrides: Partial<Post> = {}, framesOverride?: unknown[]): Post {
  return {
    id: 101,
    user_id: 'u1',
    instagram_account_id: 12,
    content: 'Son las seis de la mañana.',
    media_url: 'https://cdn.example.test/1.jpg',
    post_type: 'STORIES',
    content_format: 'story',
    status: 'draft',
    scheduled_at: null,
    created_at: '2026-12-15T00:00:00Z',
    content_structure: {
      topic: 'el mercado de Satok',
      delivery: 'instagram',
      frames: framesOverride ?? [
        {
          index: 1,
          role: 'hook',
          text: 'Son las seis de la mañana.',
          sticker: null,
          media_type: 'image',
          rendered_url: 'https://cdn.example.test/1.jpg?v=1',
          state: 'pending',
        },
        {
          index: 2,
          role: 'body',
          text: '¿Qué desayunas?',
          sticker: 'poll',
          sticker_payload: { question: 'Laksa / Kolo mee' },
          media_type: 'image',
          rendered_url: 'https://cdn.example.test/2.jpg?v=1',
          state: 'pending',
        },
        {
          index: 3,
          role: 'body',
          text: 'Mesa del fondo.',
          sticker: null,
          media_type: null,
          rendered_url: null,
          state: 'pending',
        },
        {
          index: 4,
          role: 'cta',
          text: 'Pregúntame.',
          sticker: 'question',
          sticker_payload: { prompt: 'Cómo llegar' },
          media_type: 'image',
          rendered_url: 'https://cdn.example.test/4.jpg?v=1',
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

const renderEditor = (
  seq: Post = makeSeqPost(),
  account: InstagramAccount = ACCOUNT,
  onUpdated = vi.fn(),
) =>
  render(
    <MemoryRouter>
      <StorySequenceEditor
        sequence={seq}
        account={account}
        timezone={account.primary_timezone ?? 'Asia/Kuala_Lumpur'}
        onUpdated={onUpdated}
      />
    </MemoryRouter>,
  );

describe('StorySequenceEditor (story-sequences)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('authToken', 'mock-token');
    vi.mocked(useAuth).mockReturnValue({ token: 'mock-token', syncCompleted: 0 } as ReturnType<typeof useAuth>);
  });

  test('cambiar el texto de una pantalla, guardar refresca la imagen y cancelar restaura sin llamar al API', async () => {
    const patchCalls: Array<{ url: string; body: unknown }> = [];
    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/frames/') && init?.method === 'PATCH') {
        const body = JSON.parse(String(init.body));
        patchCalls.push({ url, body });
        return jsonRes({
          index: 1,
          text: body.text,
          media_type: 'image',
          rendered_url: 'https://cdn.example.test/1.jpg?v=new2',
          state: 'pending',
        });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderEditor();

    // Cancelar no llama a PATCH
    const editBtns = screen.getAllByRole('button', { name: 'Cambiar texto' });
    fireEvent.click(editBtns[0]);
    const textarea = screen.getByLabelText(/Texto de la Story 1/i) as HTMLTextAreaElement;
    fireEvent.change(textarea, { target: { value: 'Texto cancelado' } });
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
    expect(patchCalls).toHaveLength(0);
    expect(screen.queryByLabelText(/Texto de la Story 1/i)).not.toBeInTheDocument();

    // Guardar llama a PATCH y muestra el texto y la imagen actualizada
    fireEvent.click(screen.getAllByRole('button', { name: 'Cambiar texto' })[0]);
    const tx2 = screen.getByLabelText(/Texto de la Story 1/i);
    fireEvent.change(tx2, { target: { value: 'Nuevo texto 😀' } });
    expect(screen.getByText(/Los emojis no se pintan en la imagen/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Guardar texto' }));

    await waitFor(() => {
      expect(patchCalls).toHaveLength(1);
    });
    expect(patchCalls[0].url).toContain('/api/stories/101/frames/1');
    expect(patchCalls[0].body).toEqual({ text: 'Nuevo texto 😀' });
    await waitFor(() => {
      expect(document.querySelector('img[src*="v=new2"]')).not.toBeNull();
    });
  });

  test('pantallas publicadas o enviadas no se pueden editar; en fallo parcial solo las pendientes son editables', () => {
    const partial = makeSeqPost(
      { status: 'failed' },
      [
        { index: 1, text: 'Uno', media_type: 'image', rendered_url: 'https://x/1.jpg', state: 'published' },
        { index: 2, text: 'Dos', media_type: 'image', rendered_url: 'https://x/2.jpg', state: 'published' },
        { index: 3, text: 'Tres', media_type: 'image', rendered_url: 'https://x/3.jpg', state: 'pending' },
        { index: 4, text: 'Cuatro', media_type: 'image', rendered_url: 'https://x/4.jpg', state: 'pending' },
      ],
    );

    renderEditor(partial);

    // Solo frames 3 y 4 tienen Cambiar texto / Cambiar
    expect(screen.getAllByRole('button', { name: 'Cambiar texto' })).toHaveLength(2);
    expect(screen.getAllByRole('button', { name: 'Cambiar' })).toHaveLength(2);
  });

  test('guarda las pantallas de una en una sin pisar escrituras concurrentes', async () => {
    let resolveFirst!: (val: unknown) => void;
    let inFlight = 0;
    let maxConcurrent = 0;

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/frames/') && init?.method === 'PATCH') {
        inFlight += 1;
        maxConcurrent = Math.max(maxConcurrent, inFlight);
        if (url.includes('/frames/1')) {
          return new Promise(r => {
            resolveFirst = res => {
              inFlight -= 1;
              r(res);
            };
          });
        }
        inFlight -= 1;
        return jsonRes({ index: 2, text: 'Ok 2', media_type: 'image', rendered_url: 'https://x/2.jpg?v=2', state: 'pending' });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderEditor();

    const btns = screen.getAllByRole('button', { name: 'Cambiar texto' });
    fireEvent.click(btns[0]);
    fireEvent.change(screen.getByLabelText(/Texto de la Story 1/i), { target: { value: 'Edit 1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Guardar texto' }));

    // Mientras frame 1 está guardándose, no dispara otra escritura en paralelo
    fireEvent.click(screen.getAllByRole('button', { name: 'Cambiar texto' })[0]);
    const save2 = screen.queryByRole('button', { name: 'Guardar texto' });
    if (save2 && !(save2 as HTMLButtonElement).disabled) {
      fireEvent.click(save2);
    }

    await act(async () => {
      resolveFirst({
        ok: true,
        status: 200,
        json: () => Promise.resolve({ index: 1, text: 'Edit 1', media_type: 'image', rendered_url: 'https://x/1.jpg?v=2', state: 'pending' }),
      });
    });

    expect(maxConcurrent).toBe(1);
  });

  test('selector de Drive: cargando, carpeta vacía, desconectado, error y selección válida (desactiva vídeo > 60 s)', async () => {
    let driveMode: 'load' | 'empty' | 'off' | 'err' | 'ok' = 'load';
    let resolveLoad!: (v: unknown) => void;

    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/api/drive/images')) {
        if (driveMode === 'load') return new Promise(r => { resolveLoad = r; });
        if (driveMode === 'empty') return jsonRes([]);
        if (driveMode === 'off') return jsonRes({ detail: 'Drive desconectado' }, 503);
        if (driveMode === 'err') return jsonRes({ detail: 'Error de Drive' }, 500);
        return jsonRes([
          { id: 'drv-21', name: 'kuching-21.jpg', mime_type: 'image/jpeg' },
          { id: 'drv-26', name: 'largo.mp4', mime_type: 'video/mp4', duration_seconds: 102 },
        ]);
      }
      if (url.includes('/frames/3') && init?.method === 'PATCH') {
        return jsonRes({ index: 3, text: 'Mesa del fondo.', media_type: 'image', rendered_url: 'https://x/3.jpg?v=1', state: 'pending' });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    renderEditor();
    fireEvent.click(screen.getByRole('button', { name: 'Elegir de Drive' }));

    const dlg = await screen.findByRole('dialog', { name: /Foto o vídeo de la Story 3/i });
    expect(within(dlg).getByText(/Cargando tus archivos de Drive/i)).toBeInTheDocument();
    await act(async () => {
      resolveLoad({ ok: true, status: 200, json: () => Promise.resolve([]) });
    });
    fireEvent.click(within(dlg).getByRole('button', { name: 'Cerrar' }));

    // Carpeta vacía
    driveMode = 'empty';
    fireEvent.click(screen.getByRole('button', { name: 'Elegir de Drive' }));
    expect(await screen.findByText(/No quedan fotos ni vídeos sin usar/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Cerrar' }));

    // Drive desconectado
    driveMode = 'off';
    fireEvent.click(screen.getByRole('button', { name: 'Elegir de Drive' }));
    expect(await screen.findByText(/Drive no está conectado/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Conectar Drive/i })).toHaveAttribute('href', '/settings');
    fireEvent.click(screen.getByRole('button', { name: 'Cerrar' }));

    // Error y reintento
    driveMode = 'err';
    fireEvent.click(screen.getByRole('button', { name: 'Elegir de Drive' }));
    expect(await screen.findByText(/No se han cargado tus archivos de Drive/i)).toBeInTheDocument();
    driveMode = 'ok';
    fireEvent.click(screen.getByRole('button', { name: 'Volver a cargar' }));

    const longVideoBtn = await screen.findByRole('button', { name: /1:42|demasiado largo|largo\.mp4/i });
    expect(longVideoBtn).toBeDisabled();

    const photoBtn = screen.getByRole('button', { name: /Foto 1|kuching-21/i });
    fireEvent.click(photoBtn);
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  });

  test('vídeo del dispositivo: valida duración (3–60 s), captura portada y sube sin portada si falla', async () => {
    const uploads: FormData[] = [];
    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/frames/3/media') && init?.method === 'POST') {
        uploads.push(init.body as FormData);
        return jsonRes({
          index: 3,
          text: 'Mesa del fondo.',
          media_type: 'video',
          rendered_url: 'https://cdn.example.test/3.mp4',
          cover_url: uploads[uploads.length - 1].has('cover') ? 'https://cdn.example.test/3_cover.jpg' : null,
          state: 'pending',
        });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    const origCreateEl = document.createElement.bind(document);
    let mockDuration = 2; // < 3 s
    let captureWorks = true;
    const createSpy = vi.spyOn(document, 'createElement').mockImplementation((tag: string) => {
      if (tag === 'video') {
        const v = origCreateEl('video');
        Object.defineProperty(v, 'duration', { get: () => mockDuration });
        Object.defineProperty(v, 'videoWidth', { get: () => 1080 });
        Object.defineProperty(v, 'videoHeight', { get: () => 1920 });
        setTimeout(() => {
          v.onloadedmetadata?.(new Event('loadedmetadata'));
          v.onseeked?.(new Event('seeked'));
        }, 0);
        return v;
      }
      if (tag === 'canvas') {
        const c = origCreateEl('canvas');
        c.getContext = (() => ({ drawImage: vi.fn() })) as unknown as HTMLCanvasElement['getContext'];
        c.toBlob = ((cb: BlobCallback) => cb(captureWorks ? new Blob(['jpg'], { type: 'image/jpeg' }) : null)) as unknown as HTMLCanvasElement['toBlob'];
        return c;
      }
      return origCreateEl(tag);
    });
    URL.createObjectURL = vi.fn(() => 'blob:mock-video');
    URL.revokeObjectURL = vi.fn();

    try {
      const { container } = renderEditor();
      const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;

      // 1. Duración < 3 s -> error y no sube
      mockDuration = 2;
      fireEvent.change(fileInput, { target: { files: [new File(['mp4'], 'corto.mp4', { type: 'video/mp4' })] } });
      expect(await screen.findByRole('alert')).toHaveTextContent(/3.*60/i);
      expect(uploads).toHaveLength(0);

      // 2. Duración > 60 s -> error y no sube
      mockDuration = 75;
      fireEvent.change(fileInput, { target: { files: [new File(['mp4'], 'largo.mp4', { type: 'video/mp4' })] } });
      await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(/3.*60/i));
      expect(uploads).toHaveLength(0);

      // 3. Duración válida (12 s) con captura de portada
      mockDuration = 12;
      captureWorks = true;
      fireEvent.change(fileInput, { target: { files: [new File(['mp4'], 'ok.mp4', { type: 'video/mp4' })] } });
      await waitFor(() => expect(uploads).toHaveLength(1));
      expect(uploads[0].get('file')).toBeTruthy();
      expect(uploads[0].get('cover')).toBeTruthy();
      expect(await screen.findByText(/El texto no se pinta en los vídeos/i)).toBeInTheDocument();

      // 4. Duración ilegible (NaN) y captura fallida -> sube igual sin portada
      mockDuration = Number.NaN;
      captureWorks = false;
      fireEvent.change(fileInput, { target: { files: [new File(['mp4'], 'codec.mp4', { type: 'video/mp4' })] } });
      await waitFor(() => expect(uploads).toHaveLength(2));
      expect(uploads[1].get('cover')).toBeNull();
    } finally {
      createSpy.mockRestore();
    }
  });

  test('programar secuencia: desactivado si faltan fotos, aviso de stickers, sin Telegram y hora en zona de cuenta', async () => {
    const schedBodies: unknown[] = [];
    globalThis.fetch = vi.fn().mockImplementation((url: string, init?: RequestInit) => {
      if (url.includes('/schedule') && init?.method === 'PUT') {
        schedBodies.push(JSON.parse(String(init.body)));
        return jsonRes({ ...makeSeqPost({ status: 'scheduled' }) });
      }
      return jsonRes({});
    }) as unknown as typeof fetch;

    // 1. Con 1 foto faltante: botón desactivado e indica cuántas faltan; sin Telegram desactiva móvil
    const { rerender } = renderEditor(
      makeSeqPost(),
      { ...ACCOUNT, telegram_chat_id: null } as InstagramAccount,
    );
    expect(screen.getByRole('button', { name: 'Programar secuencia' })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Recibirlas en el móvil/i })).toBeDisabled();
    expect(screen.getByText(/Vincula Telegram en el Studio/i)).toBeInTheDocument();
    expect(screen.getByText(/Hora de Kuala Lumpur/i)).toBeInTheDocument();

    // Aviso de stickers al tener "Publicar desde SocialLab"
    expect(screen.getByText(/sin encuesta ni preguntas/i)).toBeInTheDocument();

    // 2. Completa (4 fotos) y con Telegram: permite programar y convierte hora de pared de Kuching (UTC+8) a UTC
    const fullSeq = makeSeqPost({}, [
      { index: 1, text: '1', media_type: 'image', rendered_url: 'https://x/1.jpg', state: 'pending' },
      { index: 2, text: '2', sticker: 'poll', media_type: 'image', rendered_url: 'https://x/2.jpg', state: 'pending' },
      { index: 3, text: '3', media_type: 'image', rendered_url: 'https://x/3.jpg', state: 'pending' },
      { index: 4, text: '4', media_type: 'image', rendered_url: 'https://x/4.jpg', state: 'pending' },
    ]);
    rerender(
      <MemoryRouter>
        <StorySequenceEditor sequence={fullSeq} account={ACCOUNT} timezone="Asia/Kuala_Lumpur" onUpdated={vi.fn()} />
      </MemoryRouter>,
    );

    const progBtn = screen.getByRole('button', { name: 'Programar secuencia' });
    expect(progBtn).toBeEnabled();

    const dateInput = screen.getByLabelText(/Día y hora/i) as HTMLInputElement;
    fireEvent.change(dateInput, { target: { value: '2026-12-20T18:00' } });
    fireEvent.click(progBtn);

    await waitFor(() => expect(schedBodies).toHaveLength(1));
    expect(schedBodies[0]).toEqual({
      delivery: 'instagram',
      scheduled_at: '2026-12-20T10:00:00.000Z',
    });
  });
});
